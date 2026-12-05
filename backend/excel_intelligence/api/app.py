"""FastAPI application: same engine for the browser app and the desktop app."""
from __future__ import annotations

import dataclasses
import os
import re
import shutil
import threading
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..ai import assistant
from ..ai.providers import AISettings, ProviderError, check_url
from ..engine import pipeline as P
from ..engine.calcs import custom_calc, FormulaError
from ..engine.common import jsonable
from ..engine.dashboard import build_dashboard
from ..engine.flow import generate_flow
from ..engine.loader import FileRejected, validate_file
from ..engine.report import build_report
from . import config, store

_cache_lock = threading.RLock()
_frames_cache: "OrderedDict[str, dict]" = OrderedDict()
_analysis_cache: "OrderedDict[str, P.WorkbookAnalysis]" = OrderedDict()


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.ensure_dirs()
    yield


app = FastAPI(title="Excel Intelligence", version=__version__, lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")


def _err(status: int, msg: str):
    raise HTTPException(status_code=status, detail=msg)


def _dataset_frames(did: str) -> dict[str, Any]:
    with _cache_lock:
        if did in _frames_cache:
            _frames_cache.move_to_end(did)
            return _frames_cache[did]
    try:
        d = store.load_frames(did)
    except (OSError, ValueError):
        _err(404, "Dataset not found or not ready.")
    with _cache_lock:
        _frames_cache[did] = d
        while len(_frames_cache) > 4:
            _frames_cache.popitem(last=False)
    return d


def _analysis(aid: str, sheet_filters: dict | None = None, with_stats: bool = True) -> P.WorkbookAnalysis:
    try:
        rec = store.get_analysis(aid)
    except ValueError:
        _err(400, "Invalid analysis id.")
    if not rec:
        _err(404, "Analysis not found.")
    key = f"{aid}:{P.filters_key(sheet_filters)}:{int(with_stats)}"
    with _cache_lock:
        if key in _analysis_cache:
            _analysis_cache.move_to_end(key)
            return _analysis_cache[key]
    fr = _dataset_frames(rec["dataset_id"])
    ds = store.get_dataset(rec["dataset_id"])
    an = P.analyze_workbook(fr["profiles"], fr["frames"], rec["sheets"], sheet_filters, ds["filename"] if ds else "workbook", with_stats=with_stats)
    with _cache_lock:
        _analysis_cache[key] = an
        while len(_analysis_cache) > 12:
            _analysis_cache.popitem(last=False)
    return an


def profile_dict(sp) -> dict[str, Any]:
    d = dataclasses.asdict(sp)
    d.pop("row_numbers", None)
    return jsonable(d)


def _safe_filename(name: str) -> str:
    name = os.path.basename(name or "upload")
    name = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]", "_", name).strip(" .")
    return name[:150] or "upload"


# ------------------------------------------------------------------ meta
@app.get("/api/health")
def health():
    return {"status": "ok", "version": __version__}


@app.get("/api/config")
def get_config():
    return {"version": __version__, "max_upload_mb": config.MAX_UPLOAD_MB, "max_rows": config.MAX_ROWS, "privacy": config.PRIVACY_TEXT,
            "formats": [".xlsx", ".xls", ".csv"], "retention_days": config.RETENTION_DAYS}


@app.get("/api/settings")
def get_settings():
    return {"ai": AISettings.from_dict(store.load_settings().get("ai")).public(), **{k: v for k, v in store.load_settings().items() if k not in ("ai",)}}


@app.put("/api/settings")
def put_settings(body: dict = Body(...)):
    cur = store.load_settings()
    ai = body.get("ai")
    if isinstance(ai, dict):
        old = cur.get("ai", {})
        merged = {**old, **{k: ai[k] for k in ("provider", "base_url", "model", "allow_external") if k in ai}}
        if ai.get("api_key"):  # write-only: never echoed back
            merged["api_key"] = ai["api_key"]
        if ai.get("clear_api_key"):
            merged.pop("api_key", None)
        if merged.get("provider") not in (None, "", "none", "ollama", "openai"):
            _err(400, "provider must be none, ollama or openai")
        if merged.get("base_url"):
            try:
                check_url(merged["base_url"])
            except ProviderError as e:
                _err(400, str(e))
        cur["ai"] = merged
    store.save_settings(cur)
    return get_settings()


@app.post("/api/settings/ai/test")
def test_ai():
    s = AISettings.from_dict(store.load_settings().get("ai"))
    if not s.enabled:
        return {"ok": False, "message": "No AI provider configured. Basic analysis works without one."}
    try:
        from ..ai.providers import chat
        out = chat(s, "Reply with the single word OK.", "ping")
        return {"ok": True, "message": f"Connected. Model replied: {out[:40]}"}
    except ProviderError as e:
        return {"ok": False, "message": str(e)}


# ------------------------------------------------------------------ datasets
@app.post("/api/datasets")
async def upload(file: UploadFile = File(...)):
    store.ensure_dirs()
    name = _safe_filename(file.filename or "upload")
    did = store.new_id()
    tmp = config.DATA_DIR / "tmp" / f"{did}.part"
    max_bytes = config.MAX_UPLOAD_MB * 1024 * 1024
    size = 0
    with open(tmp, "wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                out.close()
                tmp.unlink(missing_ok=True)
                _err(413, f"The file is larger than the configured limit of {config.MAX_UPLOAD_MB} MB. Split the workbook, export the largest sheet to CSV, or raise EI_MAX_UPLOAD_MB.")
            out.write(chunk)
    try:
        kind, warns = validate_file(str(tmp), max_bytes, name)
    except FileRejected as e:
        tmp.unlink(missing_ok=True)
        _err(422, str(e))
    d = store.dataset_dir(did)
    d.mkdir(parents=True, exist_ok=True)
    ext = Path(name).suffix.lower()
    dest = d / f"original{ext}"
    shutil.move(str(tmp), dest)
    try:
        os.chmod(dest, 0o444)  # the original is never modified
    except OSError:
        pass
    store.add_dataset(did, name, size, kind)

    def work(progress):
        try:
            lf, profiles, frames = P.load_workbook_frames(str(dest), name, max_bytes, config.MAX_ROWS, progress)
            raw = {s.name: s.df for s in lf.sheets}
            store.save_frames(did, {"profiles": profiles, "frames": frames, "raw": raw, "warnings": lf.warnings})
            meta = {"warnings": lf.warnings, "sheets": [{"name": n, "rows": sp.rows, "columns": len(sp.columns), "quality": sp.quality_score} for n, sp in profiles.items()]}
            store.update_dataset(did, status="ready", meta=meta)
            return {"dataset_id": did}
        except Exception as e:  # noqa: BLE001
            store.update_dataset(did, status="error", meta={"error": str(e) if isinstance(e, FileRejected) else e.__class__.__name__})
            raise

    jid = store.submit(work)
    return {"dataset_id": did, "job_id": jid, "filename": name, "size": size, "warnings": warns}


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    j = store.JOBS.get(job_id)
    if not j:
        _err(404, "Job not found.")
    return {k: v for k, v in j.items() if k != "started"}


@app.get("/api/datasets")
def datasets():
    return {"datasets": store.list_datasets()}


@app.get("/api/datasets/{did}")
def dataset(did: str):
    try:
        ds = store.get_dataset(did)
    except ValueError:
        _err(400, "Invalid id.")
    if not ds:
        _err(404, "Dataset not found.")
    if ds["status"] != "ready":
        return {"dataset": ds}
    fr = _dataset_frames(did)
    return {"dataset": ds, "warnings": fr.get("warnings", []), "sheets": {n: profile_dict(sp) for n, sp in fr["profiles"].items()}}


@app.get("/api/datasets/{did}/original")
def original(did: str):
    try:
        p = store.original_path(did)
        ds = store.get_dataset(did)
    except ValueError:
        _err(400, "Invalid id.")
    if not p or not ds:
        _err(404, "Original not found.")
    return FileResponse(p, filename=ds["filename"])


@app.delete("/api/datasets/{did}")
def del_dataset(did: str):
    try:
        store.delete_dataset(did)
    except ValueError:
        _err(400, "Invalid id.")
    with _cache_lock:
        _frames_cache.pop(did, None)
        _analysis_cache.clear()
    return {"deleted": did}


@app.get("/api/datasets/{did}/sheets/{sheet}/preview")
def preview(did: str, sheet: str, limit: int = 20):
    fr = _dataset_frames(did)
    if sheet not in fr["raw"]:
        _err(404, "Sheet not found.")
    df = fr["raw"][sheet].head(max(1, min(limit, 100)))
    return {"columns": list(df.columns), "rows": jsonable(df.astype(object).where(df.notna(), None).values.tolist())}


# ------------------------------------------------------------------ analyses
@app.post("/api/datasets/{did}/analyses")
def create_analysis(did: str, body: dict = Body(default={})):
    try:
        ds = store.get_dataset(did)
    except ValueError:
        _err(400, "Invalid id.")
    if not ds or ds["status"] != "ready":
        _err(409, "The dataset is not ready yet.")
    fr = _dataset_frames(did)
    sheets = [s for s in (body.get("sheets") or list(fr["profiles"])) if s in fr["profiles"]]
    if not sheets:
        _err(400, "Select at least one worksheet.")
    aid = store.new_id()

    def work(progress):
        an = P.analyze_workbook(fr["profiles"], fr["frames"], sheets, None, ds["filename"], progress)
        with _cache_lock:
            _analysis_cache[f"{aid}:{P.filters_key(None)}:1"] = an
        store.add_analysis(aid, did, sheets, {"sheets": sheets, "overview": an.summary["overview"], "rows": sum(sp.rows for sp in an.profiles.values()),
                                              "insights": len(an.insights), "calculations": len(an.all_calcs())})
        return {"analysis_id": aid}

    # the analysis row is written when the job finishes; reserve the id by writing a placeholder now
    store.add_analysis(aid, did, sheets, {"sheets": sheets, "status": "running"})
    jid = store.submit(work)
    return {"analysis_id": aid, "job_id": jid}


@app.get("/api/analyses")
def analyses():
    return {"analyses": store.list_analyses()}


@app.delete("/api/analyses/{aid}")
def del_analysis(aid: str):
    try:
        store.delete_analysis(aid)
    except ValueError:
        _err(400, "Invalid id.")
    with _cache_lock:
        for k in [k for k in _analysis_cache if k.startswith(aid)]:
            _analysis_cache.pop(k, None)
    return {"deleted": aid}


@app.get("/api/analyses/{aid}")
def get_analysis(aid: str):
    an = _analysis(aid)
    rec = store.get_analysis(aid)
    return jsonable({
        "id": aid, "dataset_id": rec["dataset_id"], "filename": an.filename, "sheets": list(an.profiles), "profiles": {n: profile_dict(sp) for n, sp in an.profiles.items()},
        "relationships": an.relationships, "summary": an.summary, "insights": an.insights, "warnings": an.warnings,
        "calculation_count": len(an.all_calcs()),
    })


@app.get("/api/analyses/{aid}/calculations")
def calculations(aid: str, sheet: str | None = None):
    an = _analysis(aid)
    out = {s: [c.to_dict() for c in cl] for s, cl in an.calcs.items() if not sheet or s == sheet}
    return jsonable({"calculations": out})


@app.post("/api/analyses/{aid}/custom-calc")
def custom(aid: str, body: dict = Body(...)):
    an = _analysis(aid, with_stats=False)
    sheet, formula, name = body.get("sheet"), str(body.get("formula") or ""), str(body.get("name") or "Custom formula")[:80]
    if sheet not in an.profiles:
        _err(400, "Unknown worksheet.")
    try:
        c = custom_calc(an.profiles[sheet], an.frames[sheet], name, formula)
    except FormulaError as e:
        _err(422, str(e))
    return jsonable(c.to_dict())


def _filters_for(an_sheets: list[str], sheet: str, filters: list | None) -> dict[str, list]:
    return {sheet: filters or []} if filters else {}


@app.post("/api/analyses/{aid}/dashboard")
def dashboard(aid: str, body: dict = Body(default={})):
    base = _analysis(aid)
    sheet = body.get("sheet") or next(iter(base.profiles))
    if sheet not in base.profiles:
        _err(400, "Unknown worksheet.")
    filters = _filters_for(list(base.profiles), sheet, body.get("filters"))
    an = _analysis(aid, filters) if filters else base
    total = base.profiles[sheet].rows
    dash = build_dashboard(an.profiles[sheet], an.frames[sheet], an.calcs[sheet], an.stats.get(sheet, {}), body.get("params"), total)
    dash["filter_defs"] = _filter_defs(base.profiles[sheet], base.frames[sheet])
    dash["calculations"] = [c.to_dict() for c in an.calcs[sheet] if c.category != "time_series"][:60]
    return jsonable(dash)


def _filter_defs(sp, df) -> list[dict[str, Any]]:
    out = []
    for c in sp.columns:
        if c.role == "time" and c.count:
            out.append({"column": c.name, "kind": "date", "min": c.stats.get("min"), "max": c.stats.get("max")})
        elif c.role == "measure" and c.count:
            out.append({"column": c.name, "kind": "number", "min": c.stats.get("min"), "max": c.stats.get("max")})
        elif c.role == "dimension" and 1 < c.distinct <= 60:
            vals = df[c.name].dropna().astype(str).value_counts().index.tolist()
            out.append({"column": c.name, "kind": "category", "values": vals})
    return out


@app.post("/api/analyses/{aid}/records")
def records(aid: str, body: dict = Body(default={})):
    base = _analysis(aid, with_stats=False)
    sheet = body.get("sheet") or next(iter(base.profiles))
    if sheet not in base.profiles:
        _err(400, "Unknown worksheet.")
    sp = base.profiles[sheet]
    df = P.apply_filters(base.frames[sheet], sp, body.get("filters"))
    calc_id = body.get("calc_id")
    if calc_id:
        c = next((c for c in base.calcs[sheet] if c.id == calc_id), None)
        if c is None:
            _err(404, "Calculation not found.")
        for col in c.columns:
            if col in df.columns:
                df = df[df[col].notna()]
    cols = [c for c in (body.get("columns") or [c.name for c in sp.columns]) if c in df.columns] or list(df.columns)
    df = df.copy()
    df["__row"] = [sp.row_numbers[i] if i < len(sp.row_numbers) else i + sp.header_row + 1 for i in df.index]
    page, size = max(1, int(body.get("page", 1))), max(1, min(500, int(body.get("page_size", 50))))
    con = duckdb.connect()
    con.register("t", df)
    q = lambda s: '"' + s.replace('"', '""') + '"'  # noqa: E731
    where, params = "", []
    search = (body.get("search") or "").strip()
    if search:
        where = "WHERE " + " OR ".join(f"CAST({q(c)} AS VARCHAR) ILIKE ?" for c in cols)
        params = [f"%{search[:100]}%"] * len(cols)
    order = ""
    sort = body.get("sort")
    if isinstance(sort, dict) and sort.get("column") in df.columns:
        order = f"ORDER BY {q(sort['column'])} {'DESC' if sort.get('desc') else 'ASC'} NULLS LAST"
    total = con.execute(f"SELECT COUNT(*) FROM t {where}", params).fetchone()[0]
    sel = ", ".join(q(c) for c in ["__row"] + cols)
    rows = con.execute(f"SELECT {sel} FROM t {where} {order} LIMIT {size} OFFSET {(page - 1) * size}", params).fetchall()
    con.close()
    return jsonable({"columns": ["__row"] + cols, "rows": rows, "total": total, "page": page, "page_size": size,
                     "col_types": {c.name: c.dtype for c in sp.columns}})


@app.post("/api/analyses/{aid}/ask")
def ask(aid: str, body: dict = Body(...)):
    an = _analysis(aid)
    q = str(body.get("question") or "").strip()
    if not q:
        _err(400, "Ask a question about your data.")
    settings = AISettings.from_dict(store.load_settings().get("ai"))
    res = assistant.ask(an, q[:500], body.get("sheet"), settings, lambda a, p, s: generate_flow(a, p, s))
    return jsonable(res)


@app.post("/api/analyses/{aid}/flowchart")
def flowchart(aid: str, body: dict = Body(default={})):
    an = _analysis(aid, with_stats=False)
    kind = body.get("kind")
    if kind and kind not in ("sheet_relationships", "process", "sankey", "org", "decision_tree", "steps"):
        _err(400, "Unknown diagram kind.")
    return jsonable(generate_flow(an, str(body.get("prompt") or "")[:1000], body.get("sheet"), kind))


@app.post("/api/analyses/{aid}/narrative")
def narrative(aid: str):
    an = _analysis(aid)
    return jsonable(assistant.narrate(an, AISettings.from_dict(store.load_settings().get("ai"))))


@app.post("/api/analyses/{aid}/report")
def make_report(aid: str):
    an = _analysis(aid)
    rec = store.get_analysis(aid)
    fr = _dataset_frames(rec["dataset_id"])
    ds = store.get_dataset(rec["dataset_id"])
    out = config.DATA_DIR / "reports" / f"{aid}.xlsx"

    def work(progress):
        progress(0.1, "Building workbook")
        notes = assistant.narrate(an, AISettings.from_dict(store.load_settings().get("ai")))
        raw = {s: fr["raw"][s] for s in an.profiles}
        tmp = out.with_suffix(".tmp.xlsx")
        build_report(str(tmp), an, raw, ds["filename"], {"mode": notes["mode"], "provider": notes.get("provider")})
        os.replace(tmp, out)
        progress(1.0, "Report ready")
        return {"ready": True}

    return {"job_id": store.submit(work)}


@app.get("/api/analyses/{aid}/report.xlsx")
def download_report(aid: str):
    try:
        store.valid_id(aid)
    except ValueError:
        _err(400, "Invalid id.")
    p = config.DATA_DIR / "reports" / f"{aid}.xlsx"
    if not p.exists():
        _err(404, "Report not generated yet. Use POST /report first.")
    rec = store.get_analysis(aid)
    ds = store.get_dataset(rec["dataset_id"]) if rec else None
    base = Path(ds["filename"]).stem if ds else "analysis"
    return FileResponse(p, filename=f"{base}_analysis.xlsx", media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ------------------------------------------------------------------ static frontend
def mount_static() -> None:
    d = config.STATIC_DIR
    if not d:
        for cand in (Path(__file__).resolve().parents[3] / "frontend" / "dist", Path(__file__).resolve().parents[2] / "static"):
            if (cand / "index.html").exists():
                d = str(cand)
                break
    if d and (Path(d) / "index.html").exists():
        root = Path(d)
        app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets") if (root / "assets").exists() else None

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            f = (root / full_path).resolve()
            if full_path and f.is_file() and root.resolve() in f.parents:
                return FileResponse(f)
            return FileResponse(root / "index.html")


mount_static()
