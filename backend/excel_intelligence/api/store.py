"""Local storage: preserved originals, parsed frames, history (SQLite), jobs."""
from __future__ import annotations

import json
import os
import pickle
import re
import shutil
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from . import config

ID_RE = re.compile(r"^[a-f0-9]{32}$")
_lock = threading.RLock()
_pool = ThreadPoolExecutor(max_workers=2)
JOBS: dict[str, dict[str, Any]] = {}


def valid_id(x: str) -> str:
    if not ID_RE.match(x or ""):
        raise ValueError("Invalid id")
    return x


def ensure_dirs() -> None:
    for d in (config.DATA_DIR, config.DATA_DIR / "datasets", config.DATA_DIR / "tmp", config.DATA_DIR / "reports"):
        d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(config.DATA_DIR, 0o700)
    except OSError:
        pass
    with _db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS datasets (id TEXT PRIMARY KEY, filename TEXT, size INTEGER, kind TEXT, uploaded_at REAL, status TEXT, meta TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS analyses (id TEXT PRIMARY KEY, dataset_id TEXT, created_at REAL, sheets TEXT, summary TEXT)")
    cleanup_tmp()
    purge_expired()


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(config.DATA_DIR / "history.db", timeout=10)
    con.row_factory = sqlite3.Row
    return con


def cleanup_tmp(max_age: int = 3600) -> None:
    tmp = config.DATA_DIR / "tmp"
    now = time.time()
    for p in tmp.glob("*"):
        try:
            if now - p.stat().st_mtime > max_age:
                p.unlink() if p.is_file() else shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def purge_expired() -> None:
    if not config.RETENTION_DAYS:
        return
    cutoff = time.time() - config.RETENTION_DAYS * 86400
    with _db() as c:
        for r in c.execute("SELECT id FROM datasets WHERE uploaded_at < ?", (cutoff,)).fetchall():
            delete_dataset(r["id"])


# ---------------------------------------------------------------- datasets
def dataset_dir(did: str) -> Path:
    return config.DATA_DIR / "datasets" / valid_id(did)


def new_id() -> str:
    return uuid.uuid4().hex


def add_dataset(did: str, filename: str, size: int, kind: str, status: str = "profiling") -> None:
    with _lock, _db() as c:
        c.execute("INSERT OR REPLACE INTO datasets VALUES (?,?,?,?,?,?,?)", (did, filename, size, kind, time.time(), status, "{}"))


def update_dataset(did: str, **kw: Any) -> None:
    with _lock, _db() as c:
        if "status" in kw:
            c.execute("UPDATE datasets SET status=? WHERE id=?", (kw["status"], did))
        if "meta" in kw:
            c.execute("UPDATE datasets SET meta=? WHERE id=?", (json.dumps(kw["meta"], default=str), did))
        if "kind" in kw:
            c.execute("UPDATE datasets SET kind=? WHERE id=?", (kw["kind"], did))


def get_dataset(did: str) -> dict[str, Any] | None:
    with _db() as c:
        r = c.execute("SELECT * FROM datasets WHERE id=?", (valid_id(did),)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["meta"] = json.loads(d["meta"] or "{}")
    return d


def list_datasets() -> list[dict[str, Any]]:
    with _db() as c:
        rows = c.execute("SELECT * FROM datasets ORDER BY uploaded_at DESC").fetchall()
        an = c.execute("SELECT dataset_id, COUNT(*) n FROM analyses GROUP BY dataset_id").fetchall()
    counts = {a["dataset_id"]: a["n"] for a in an}
    out = []
    for r in rows:
        d = dict(r)
        d["meta"] = json.loads(d["meta"] or "{}")
        d["analyses"] = counts.get(d["id"], 0)
        out.append(d)
    return out


def delete_dataset(did: str) -> None:
    valid_id(did)
    shutil.rmtree(dataset_dir(did), ignore_errors=True)
    with _lock, _db() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM analyses WHERE dataset_id=?", (did,)).fetchall()]
        c.execute("DELETE FROM analyses WHERE dataset_id=?", (did,))
        c.execute("DELETE FROM datasets WHERE id=?", (did,))
    for a in ids:
        for p in (config.DATA_DIR / "reports").glob(f"{a}*"):
            p.unlink(missing_ok=True)


def save_frames(did: str, payload: dict[str, Any]) -> None:
    with open(dataset_dir(did) / "frames.pkl", "wb") as f:  # our own file, never user-supplied
        pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)


def load_frames(did: str) -> dict[str, Any]:
    with open(dataset_dir(did) / "frames.pkl", "rb") as f:
        return pickle.load(f)  # noqa: S301 (written only by save_frames)


def original_path(did: str) -> Path | None:
    for p in dataset_dir(did).glob("original.*"):
        return p
    return None


# ---------------------------------------------------------------- analyses
def add_analysis(aid: str, did: str, sheets: list[str], summary: dict) -> None:
    with _lock, _db() as c:
        c.execute("INSERT OR REPLACE INTO analyses VALUES (?,?,?,?,?)", (aid, did, time.time(), json.dumps(sheets), json.dumps(summary, default=str)))


def get_analysis(aid: str) -> dict[str, Any] | None:
    with _db() as c:
        r = c.execute("SELECT * FROM analyses WHERE id=?", (valid_id(aid),)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["sheets"] = json.loads(d["sheets"])
    d["summary"] = json.loads(d["summary"] or "{}")
    return d


def list_analyses() -> list[dict[str, Any]]:
    with _db() as c:
        rows = c.execute("SELECT a.*, d.filename FROM analyses a LEFT JOIN datasets d ON d.id=a.dataset_id ORDER BY a.created_at DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["sheets"] = json.loads(d["sheets"])
        d["summary"] = json.loads(d["summary"] or "{}")
        out.append(d)
    return out


def delete_analysis(aid: str) -> None:
    valid_id(aid)
    with _lock, _db() as c:
        c.execute("DELETE FROM analyses WHERE id=?", (aid,))
    for p in (config.DATA_DIR / "reports").glob(f"{aid}*"):
        p.unlink(missing_ok=True)


# ---------------------------------------------------------------- settings
def settings_path() -> Path:
    return config.DATA_DIR / "settings.json"


def load_settings() -> dict[str, Any]:
    try:
        return json.loads(settings_path().read_text())
    except (OSError, ValueError):
        return {}


def save_settings(d: dict[str, Any]) -> None:
    p = settings_path()
    p.write_text(json.dumps(d))
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


# ---------------------------------------------------------------- jobs
def submit(fn: Callable[[Callable[[float, str], None]], Any]) -> str:
    jid = uuid.uuid4().hex
    JOBS[jid] = {"id": jid, "status": "running", "progress": 0.0, "message": "Queued", "result": None, "error": None, "started": time.time()}

    def progress(p: float, m: str) -> None:
        JOBS[jid]["progress"] = float(p)
        JOBS[jid]["message"] = m

    def run() -> None:
        try:
            JOBS[jid]["result"] = fn(progress)
            JOBS[jid].update(status="done", progress=1.0, message="Done")
        except Exception as e:  # noqa: BLE001
            msg = str(e) if e.__class__.__name__ in ("FileRejected", "ValueError") else f"Unexpected error ({e.__class__.__name__}). The file could not be processed."
            JOBS[jid].update(status="error", error=msg, message=msg)

    _pool.submit(run)
    if len(JOBS) > 200:
        for k in sorted(JOBS, key=lambda k: JOBS[k]["started"])[:100]:
            JOBS.pop(k, None)
    return jid
