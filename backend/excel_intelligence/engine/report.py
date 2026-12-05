"""Excel report generation (XlsxWriter). Uses live formulas that point at the
preserved data sheets so every result can be verified inside Excel."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

import numpy as np
import pandas as pd
import xlsxwriter
from xlsxwriter.utility import xl_col_to_name, xl_rowcol_to_cell

from .calcs import Calc, GRAIN_NAMES, agg_for, group_table, key_dimensions, measures_of, primary_measure, primary_time, time_series
from .common import clean_num, fmt_num
from .pipeline import WorkbookAnalysis
from .profiler import SheetProfile

C_NAVY, C_BLUE, C_GREY, C_PURPLE, C_GREEN, C_LIGHT = "#1F2A44", "#1F5FBF", "#6B7280", "#6D28D9", "#047857", "#EEF2FF"


def _safe_name(name: str, used: set[str]) -> str:
    base = re.sub(r"[\[\]\:\*\?\/\\]", "_", name)[:31] or "Sheet"
    n, i = base, 2
    while n.lower() in used:
        suffix = f" ({i})"
        n = base[: 31 - len(suffix)] + suffix
        i += 1
    used.add(n.lower())
    return n


def _q(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


class _Ref:
    """Where a source sheet's data lives in the report."""

    def __init__(self, orig: str, ref: str, sp: SheetProfile, n: int):
        self.orig, self.ref, self.sp, self.n = orig, ref, sp, n

    def rng(self, col: str) -> str:
        j = next(i for i, c in enumerate(self.sp.columns) if c.name == col)
        L = xl_col_to_name(j)
        return f"{_q(self.ref)}!${L}$2:${L}${self.n + 1}"

    def src_text(self, col: str) -> str:
        c = self.sp.col(col)
        if c is None:
            return ""
        first = self.sp.row_numbers[0] if self.sp.row_numbers else self.sp.header_row + 1
        last = self.sp.row_numbers[-1] if self.sp.row_numbers else first
        return f"{self.sp.name}!{c.excel_col}{first}:{c.excel_col}{last} (original file)"


def _needs_clean(sp: SheetProfile, raw: pd.DataFrame) -> bool:
    for c in sp.columns:
        if c.dtype == "empty":
            continue
        col = raw[c.name].dropna()
        if c.role == "measure":
            if not all(isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool) for v in col):
                return True
        elif c.role == "time":
            if not all(hasattr(v, "year") and not isinstance(v, str) for v in col):
                return True
    return False


def build_report(path: str, an: WorkbookAnalysis, raw_frames: dict[str, pd.DataFrame], source_filename: str, ai_notes: dict[str, Any] | None = None) -> dict[str, Any]:
    """Write the workbook to `path`. Returns a manifest used by tests (formula cells and expected values)."""
    wb = xlsxwriter.Workbook(path, {"nan_inf_to_errors": True, "default_date_format": "yyyy-mm-dd", "strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False})
    wb.set_properties({"title": f"Excel Intelligence report: {source_filename}", "author": "Excel Intelligence", "comments": "Generated report. Original data sheets are preserved copies; every other sheet is generated."})
    F = _formats(wb)
    used: set[str] = set()
    names = {k: _safe_name(k, used) for k in ["Contents", "Executive Summary", "Data Overview", "Data Cleaning", "Detailed Analysis", "KPI Dashboard"]}
    sheets = list(an.profiles)
    has_time = {s for s in sheets if primary_time(an.profiles[s]) is not None and primary_measure(an.profiles[s]) is not None and an.calcs[s] and any(c.category == "time_series" for c in an.calcs[s])}
    has_pivot = {s for s in sheets if key_dimensions(an.profiles[s]) and primary_measure(an.profiles[s]) is not None}
    has_stats = {s for s in sheets if an.stats.get(s, {}).get("measures")}
    if has_time:
        names["Trends and Comparisons"] = _safe_name("Trends and Comparisons", used)
    if has_stats:
        names["Statistical Analysis"] = _safe_name("Statistical Analysis", used)
    names["AI Insights"] = _safe_name("AI Insights", used)
    if has_pivot:
        names["Pivot Analysis"] = _safe_name("Pivot Analysis", used)
    names["Chart Data"] = _safe_name("Chart Data", used)
    names["Methodology"] = _safe_name("Methodology", used)
    order = ["Contents", "Executive Summary", "Data Overview", "Data Cleaning", "Detailed Analysis", "KPI Dashboard", "Trends and Comparisons", "Statistical Analysis", "AI Insights", "Pivot Analysis", "Chart Data", "Methodology"]
    wss: dict[str, Any] = {}
    for k in order:
        if k in names:
            wss[k] = wb.add_worksheet(names[k])
    # source sheets
    refs: dict[str, _Ref] = {}
    for s in sheets:
        orig = _safe_name(f"Orig - {s}", used)
        wss[f"orig:{s}"] = wb.add_worksheet(orig)
    for s in sheets:
        sp, raw = an.profiles[s], raw_frames[s]
        n = len(raw)
        ref = _Ref(f"Orig - {s}", f"Orig - {s}", sp, n)
        ref.orig = wss[f"orig:{s}"].get_name()
        ref.ref = ref.orig
        if _needs_clean(sp, raw):
            cname = _safe_name(f"Clean - {s}", used)
            wss[f"clean:{s}"] = wb.add_worksheet(cname)
            ref.ref = cname
        refs[s] = ref
    for sname, w in wss.items():
        w.set_tab_color({"orig": C_GREY, "clea": "#9CA3AF"}.get(sname[:4], C_BLUE))
    for k in ("AI Insights",):
        wss[k].set_tab_color(C_PURPLE)
    # ---- source sheets (original + cleaned)
    full_clean = {s: _full_clean_frame(an, s) for s in sheets}
    for s in sheets:
        _write_original(wss[f"orig:{s}"], raw_frames[s], an.profiles[s], F, names)
        if f"clean:{s}" in wss:
            _write_cleaned(wss[f"clean:{s}"], full_clean[s], an.profiles[s], F, names)
    manifest: dict[str, Any] = {"formulas": [], "sheet_names": {k: w.get_name() for k, w in wss.items()}, "refs": {s: {"ref": r.ref, "n": r.n} for s, r in refs.items()}}
    # ---- analysis sheets
    calc_cells = _detailed_analysis(wss["Detailed Analysis"], an, refs, F, names, manifest, full_clean)
    _data_overview(wss["Data Overview"], an, refs, F, names)
    _data_cleaning(wss["Data Cleaning"], an, raw_frames, F, names, refs)
    trend_cells: dict[tuple[str, str], dict[str, str]] = {}
    chart_data = _chart_data(wss["Chart Data"], an, refs, F, names, manifest)
    if has_time:
        _trends(wb, wss["Trends and Comparisons"], an, refs, F, names, manifest, sorted(has_time, key=sheets.index))
    if has_stats:
        _stats_sheet(wss["Statistical Analysis"], an, refs, F, names, manifest, sorted(has_stats, key=sheets.index))
    _finish_detailed(manifest, an, manifest.get("_trend_cells", {}), F)
    manifest.pop("_trend_cells", None)
    _ai_sheet(wss["AI Insights"], an, calc_cells, F, names, ai_notes)
    if has_pivot:
        _pivot(wss["Pivot Analysis"], an, refs, F, names, manifest, sorted(has_pivot, key=sheets.index))
    _kpi_dashboard(wb, wss["KPI Dashboard"], an, calc_cells, chart_data, F, names)
    _summary(wss["Executive Summary"], an, calc_cells, F, names, source_filename)
    _methodology(wss["Methodology"], an, F, names)
    _contents(wss["Contents"], wss, names, an, F, source_filename)
    for k, w in wss.items():
        if not k.startswith(("orig:", "clean:")):
            w.hide_gridlines(2)
    wss["Contents"].activate()
    wb.close()
    return manifest


# ------------------------------------------------------------------ formats

def _formats(wb: xlsxwriter.Workbook) -> dict[str, Any]:
    base = {"font_name": "Calibri", "font_size": 10, "valign": "top"}
    def f(**kw):
        return wb.add_format({**base, **kw})
    return {
        "title": f(bold=True, font_size=18, font_color=C_NAVY),
        "subtitle": f(italic=True, font_color=C_GREY),
        "h": f(bold=True, font_color="#FFFFFF", bg_color=C_NAVY, border=1, text_wrap=True, valign="vcenter"),
        "h2": f(bold=True, font_size=12, font_color=C_NAVY, bottom=2, bottom_color=C_NAVY),
        "text": f(text_wrap=True),
        "plain": f(),
        "bold": f(bold=True),
        "orig": f(font_color="#374151", bg_color="#F3F4F6", border=1, border_color="#D1D5DB"),
        "orig_date": f(font_color="#374151", bg_color="#F3F4F6", border=1, border_color="#D1D5DB", num_format="yyyy-mm-dd hh:mm"),
        "orig_num": f(font_color="#374151", bg_color="#F3F4F6", border=1, border_color="#D1D5DB", num_format="#,##0.00"),
        "calc": f(font_color=C_BLUE, num_format="#,##0.00", border=1, border_color="#D1D5DB"),
        "calc_int": f(font_color=C_BLUE, num_format="#,##0", border=1, border_color="#D1D5DB"),
        "calc_pct": f(font_color=C_BLUE, num_format='0.0"%"', border=1, border_color="#D1D5DB"),
        "calc_x": f(font_color=C_BLUE, num_format='0.00"x"', border=1, border_color="#D1D5DB"),
        "calc_r": f(font_color=C_BLUE, num_format="0.00", border=1, border_color="#D1D5DB"),
        "calc_txt": f(font_color=C_BLUE, border=1, border_color="#D1D5DB", text_wrap=True),
        "calc_date": f(font_color=C_BLUE, num_format="yyyy-mm-dd", border=1, border_color="#D1D5DB"),
        "cell": f(border=1, border_color="#D1D5DB", text_wrap=True),
        "cell_num": f(border=1, border_color="#D1D5DB", num_format="#,##0.00"),
        "cell_pct": f(border=1, border_color="#D1D5DB", num_format='0.0"%"'),
        "ai": f(font_color=C_PURPLE, italic=True, text_wrap=True, border=1, border_color="#DDD6FE", bg_color="#F5F3FF"),
        "rec": f(font_color=C_GREEN, text_wrap=True, border=1, border_color="#A7F3D0", bg_color="#ECFDF5"),
        "warn": f(font_color="#B45309", text_wrap=True, border=1, border_color="#FDE68A", bg_color="#FFFBEB"),
        "link": f(font_color="#2563EB", underline=1),
        "kpi_label": f(font_color=C_GREY, font_size=9, bg_color=C_LIGHT, border=1, border_color="#C7D2FE", text_wrap=True),
        "kpi_val": f(bold=True, font_size=16, font_color=C_NAVY, bg_color=C_LIGHT, border=1, border_color="#C7D2FE", num_format="#,##0.##"),
        "kpi_pct": f(bold=True, font_size=16, font_color=C_NAVY, bg_color=C_LIGHT, border=1, border_color="#C7D2FE", num_format='0.0"%"'),
        "bad": wb.add_format({"bg_color": "#FEE2E2", "font_color": "#991B1B"}),
        "good": wb.add_format({"bg_color": "#DCFCE7", "font_color": "#166534"}),
        "mid": wb.add_format({"bg_color": "#FEF9C3", "font_color": "#854D0E"}),
    }


def _title(ws, F, names, text: str, sub: str, width: int = 8) -> int:
    ws.write_string(0, 0, text, F["title"])
    ws.write_string(1, 0, sub, F["subtitle"])
    ws.write_url(0, width, f"internal:{_q(names['Contents'])}!A1", F["link"], "Back to Contents")
    ws.set_row(0, 26)
    return 3


def _link(ws, r, c, sheet, cell, text, F):
    ws.write_url(r, c, f"internal:{_q(sheet)}!{cell}", F["link"], text)


# ------------------------------------------------------------------ source sheets

def _write_original(ws, raw: pd.DataFrame, sp: SheetProfile, F, names) -> None:
    for j, c in enumerate(raw.columns):
        ws.write_string(0, j, str(c), F["h"])
    for j, c in enumerate(raw.columns):
        col = raw[c].tolist()
        for i, v in enumerate(col):
            if v is None or (isinstance(v, float) and np.isnan(v)):
                continue
            if isinstance(v, (bool, np.bool_)):
                ws.write_boolean(i + 1, j, bool(v), F["orig"])
            elif isinstance(v, (int, float, np.integer, np.floating)):
                ws.write_number(i + 1, j, float(v), F["orig_num"] if not float(v).is_integer() else F["orig"])
            elif isinstance(v, (dt.datetime, dt.date, pd.Timestamp)):
                ws.write_datetime(i + 1, j, pd.Timestamp(v).to_pydatetime(), F["orig_date"])
            else:
                ws.write_string(i + 1, j, str(v)[:32000], F["orig"])  # always a string: never evaluated as a formula
        ws.set_column(j, j, min(40, max(10, len(str(c)) + 4)))
    ws.freeze_panes(1, 0)
    if len(raw.columns):
        ws.autofilter(0, 0, max(len(raw), 1), len(raw.columns) - 1)
    ws.write_string(0, len(raw.columns) + 1, "ORIGINAL DATA: preserved copy, grey cells. Nothing here was changed.", F["subtitle"])
    ws.write_url(1, len(raw.columns) + 1, f"internal:{_q(names['Contents'])}!A1", F["link"], "Back to Contents")


def _full_clean_frame(an: WorkbookAnalysis, s: str) -> pd.DataFrame:
    return an.frames[s]


def _write_cleaned(ws, df: pd.DataFrame, sp: SheetProfile, F, names) -> None:
    for j, c in enumerate(df.columns):
        ws.write_string(0, j, str(c), F["h"])
        cp = sp.columns[j]
        for i, v in enumerate(df[c].tolist()):
            if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NaT:
                continue
            if cp.role == "time":
                ws.write_datetime(i + 1, j, pd.Timestamp(v).to_pydatetime(), F["calc_date"])
            elif cp.role == "measure":
                ws.write_number(i + 1, j, float(v), F["calc"])
            elif isinstance(v, (bool, np.bool_)):
                ws.write_boolean(i + 1, j, bool(v))
            else:
                ws.write_string(i + 1, j, str(v)[:32000])
        ws.set_column(j, j, min(40, max(10, len(str(c)) + 4)))
    ws.freeze_panes(1, 0)
    if len(df.columns):
        ws.autofilter(0, 0, max(len(df), 1), len(df.columns) - 1)
    ws.write_string(0, len(df.columns) + 1, "CLEANED COPY (generated): same rows as the original sheet, with text numbers/dates converted so formulas can use them.", F["subtitle"])


# ------------------------------------------------------------------ detailed analysis

def _formula_for(c: Calc, ref: _Ref, an: WorkbookAnalysis, trend_cells: dict) -> str | None:
    ex = c.excel
    if not ex:
        return None
    op = ex["op"]
    try:
        if op == "rows":
            first = ref.sp.columns[0].name
            return f"=ROWS({ref.rng(first)})"
        if op == "agg":
            return f"={ex['fn']}({ref.rng(ex['column'])})"
        if op == "profit":
            return f"=SUM({ref.rng(ex['revenue'])})-SUM({ref.rng(ex['cost'])})"
        if op == "margin_from_cost":
            return f"=(SUM({ref.rng(ex['revenue'])})-SUM({ref.rng(ex['cost'])}))/SUM({ref.rng(ex['revenue'])})*100"
        if op == "margin_from_profit":
            return f"=SUM({ref.rng(ex['profit'])})/SUM({ref.rng(ex['revenue'])})*100"
        if op == "ratio_cols":
            return f"=SUM({ref.rng(ex['num'])})/SUM({ref.rng(ex['den'])})*100"
        if op == "diff_cols":
            return f"=SUM({ref.rng(ex['a'])})-SUM({ref.rng(ex['b'])})"
        if op == "ratio_agg":
            return f"={ex['num'][0]}({ref.rng(ex['num'][1])})/{ex['den'][0]}({ref.rng(ex['den'][1])})"
        if op == "count_lt":
            return f"=SUMPRODUCT(--({ref.rng(ex['a'])}<{ref.rng(ex['b'])}))"
        if op == "correl":
            return f"=CORREL({ref.rng(ex['a'])},{ref.rng(ex['b'])})"
        if op == "pct_change":
            cells = trend_cells.get(ex.get("series_id"))
            if cells and ex["new_period"] in cells and ex["old_period"] in cells:
                return f"=({cells[ex['new_period']]}-{cells[ex['old_period']]})/ABS({cells[ex['old_period']]})*100"
    except StopIteration:
        return None
    return None


def _detailed_analysis(ws, an: WorkbookAnalysis, refs: dict[str, _Ref], F, names, manifest, full_clean) -> dict[str, str]:
    r0 = _title(ws, F, names, "Detailed Analysis", "Every calculation with its formula, sources and explanation. Blue = calculated value. 'Live formula' rows recalculate from the data sheets.", 10)
    heads = ["Worksheet", "Group", "Calculation", "Result", "What it measures", "Source columns", "Source range (original file)", "Formula (plain text)", "Explanation", "Reliability", "How computed"]
    widths = [14, 12, 34, 16, 38, 22, 30, 38, 60, 22, 14]
    for j, (h, w) in enumerate(zip(heads, widths)):
        ws.write_string(r0, j, h, F["h"])
        ws.set_column(j, j, w)
    ws.set_row(r0, 28)
    r = r0 + 1
    cells: dict[str, str] = {}
    trend_cells = manifest.setdefault("_trend_cells", {})
    # trend cell map is filled by _trends() later; resolve lazily via a second pass for pct_change
    pending = []
    for s, cl in an.calcs.items():
        for c in cl:
            if c.category == "time_series":
                continue
            ref = refs[s]
            cells[c.id] = f"{_q(ws.get_name())}!$D${r + 1}"
            ws.write_string(r, 0, s, F["cell"])
            ws.write_string(r, 1, c.category, F["cell"])
            ws.write_string(r, 2, c.name, F["cell"])
            fmt = {"%": F["calc_pct"], "x": F["calc_x"]}.get(c.unit) or (F["calc_int"] if isinstance(c.value, (int, float)) and float(c.value).is_integer() else F["calc"])
            if c.id.endswith(":corr") or ":corr:" in c.id or c.id.endswith(":skew"):
                fmt = F["calc_r"]
            if isinstance(c.value, (int, float)):
                pending.append((r, c, ref, fmt))
                ws.write_number(r, 3, float(c.value), fmt)
            else:
                ws.write_string(r, 3, c.display, F["calc_txt"])
            ws.write_string(r, 4, c.description, F["cell"])
            ws.write_string(r, 5, ", ".join(c.columns), F["cell"])
            ws.write_string(r, 6, "; ".join(ref.src_text(col) for col in c.columns[:3]), F["cell"])
            ws.write_string(r, 7, c.formula, F["cell"])
            ws.write_string(r, 8, c.explanation, F["cell"])
            ws.write_string(r, 9, f"{c.confidence}: {c.confidence_reason}", F["cell"])
            ws.write_string(r, 10, "Engine value", F["cell"])
            if c.confidence_reason:
                ws.write_comment(r, 9, f"Reliability {c.confidence}. {c.confidence_reason}", {"x_scale": 2})
            r += 1
    ws.freeze_panes(r0 + 1, 3)
    ws.autofilter(r0, 0, r - 1, len(heads) - 1)
    ws.conditional_format(r0 + 1, 9, r - 1, 9, {"type": "text", "criteria": "begins with", "value": "low", "format": F["bad"]})
    ws.conditional_format(r0 + 1, 9, r - 1, 9, {"type": "text", "criteria": "begins with", "value": "medium", "format": F["mid"]})
    ws.conditional_format(r0 + 1, 9, r - 1, 9, {"type": "text", "criteria": "begins with", "value": "high", "format": F["good"]})
    manifest["_pending_formulas"] = (ws, pending, refs, r0)
    manifest["_detail_sheet"] = ws.get_name()
    return cells


def _finish_detailed(manifest, an, trend_cells, F) -> None:
    ws, pending, refs, r0 = manifest.pop("_pending_formulas")
    sheet = manifest.pop("_detail_sheet")
    for r, c, ref, fmt in pending:
        f = _formula_for(c, ref, an, trend_cells)
        if f:
            ws.write_formula(r, 3, f, fmt, float(c.value))
            ws.write_string(r, 10, "Live formula", F["cell"])
            manifest["formulas"].append({"sheet": sheet, "cell": xl_rowcol_to_cell(r, 3), "formula": f, "expected": float(c.value), "calc_id": c.id, "name": c.name})


# ------------------------------------------------------------------ overview / cleaning

def _data_overview(ws, an, refs, F, names) -> None:
    r = _title(ws, F, names, "Data Overview", "Worksheets, columns, detected types and data quality. Counts are live formulas on the data sheets.", 10)
    ws.write_string(r, 0, "Worksheets analysed", F["h2"])
    r += 1
    for j, h in enumerate(["Worksheet", "Rows", "Columns", "Empty cells %", "Duplicate rows", "Quality score (0-100)", "Detected domain", "Purpose (detected)", "Possible primary key", "Formulas in source"]):
        ws.write_string(r, j, h, F["h"])
    r += 1
    for s, sp in an.profiles.items():
        ref = refs[s]
        ws.write_url(r, 0, f"internal:{_q(ref.orig)}!A1", F["link"], s)
        ws.write_formula(r, 1, f"=ROWS({ref.rng(sp.columns[0].name)})", F["calc_int"], sp.rows)
        ws.write_number(r, 2, len(sp.columns), F["calc_int"])
        ws.write_number(r, 3, sp.missing_pct, F["calc_pct"])
        ws.write_number(r, 4, sp.duplicate_rows, F["calc_int"])
        ws.write_number(r, 5, sp.quality_score, F["calc"])
        ws.write_string(r, 6, sp.domain, F["cell"])
        ws.write_string(r, 7, sp.purpose, F["cell"])
        ws.write_string(r, 8, ", ".join("+".join(k) for k in sp.primary_keys[:2]) or "none found", F["cell"])
        ws.write_number(r, 9, sp.formula_count, F["calc_int"])
        r += 1
    ws.conditional_format(r - len(an.profiles), 5, r - 1, 5, {"type": "3_color_scale", "min_color": "#FCA5A5", "mid_color": "#FDE68A", "max_color": "#86EFAC", "min_type": "num", "min_value": 50, "mid_type": "num", "mid_value": 80, "max_type": "num", "max_value": 100})
    r += 1
    if an.relationships:
        ws.write_string(r, 0, "Relationships between worksheets", F["h2"])
        r += 1
        for j, h in enumerate(["From sheet", "From column", "To sheet", "To column", "Type", "Overlap", "Matching values", "Confidence", "Explanation"]):
            ws.write_string(r, j, h, F["h"])
        r += 1
        for rel in an.relationships:
            vals = [rel["from_sheet"], rel["from_column"], rel["to_sheet"], rel["to_column"], rel["kind"], f"{rel['containment']:.0%}", rel["matching_values"], rel["confidence"], rel["explanation"]]
            for j, v in enumerate(vals):
                (ws.write_number if isinstance(v, int) else ws.write_string)(r, j, v, F["cell"])
            r += 1
        r += 1
    for s, sp in an.profiles.items():
        ref = refs[s]
        ws.write_string(r, 0, f"Columns of '{s}'", F["h2"])
        r += 1
        heads = ["Column", "Excel column (original)", "Detected type", "Role", "Meaning guessed from name", "Non-empty", "Empty", "Empty %", "Distinct", "Sample values", "Issues"]
        for j, h in enumerate(heads):
            ws.write_string(r, j, h, F["h"])
        r += 1
        first = r
        for c in sp.columns:
            ws.write_string(r, 0, c.name, F["cell"])
            ws.write_string(r, 1, c.excel_col, F["cell"])
            ws.write_string(r, 2, c.dtype, F["cell"])
            ws.write_string(r, 3, c.role, F["cell"])
            ws.write_string(r, 4, c.semantic or "", F["cell"])
            ws.write_formula(r, 5, f"=COUNTA({ref.rng(c.name)})" if ref.ref == ref.orig or c.role not in ("measure", "time") else f"=COUNT({ref.rng(c.name)})", F["calc_int"], c.count)
            ws.write_number(r, 6, c.missing, F["calc_int"])
            ws.write_number(r, 7, c.missing_pct, F["calc_pct"])
            ws.write_number(r, 8, c.distinct, F["calc_int"])
            ws.write_string(r, 9, ", ".join(str(x) for x in c.sample[:4]), F["cell"])
            ws.write_string(r, 10, ", ".join(c.issues), F["cell"])
            r += 1
        ws.conditional_format(first, 7, r - 1, 7, {"type": "data_bar", "bar_color": "#FCA5A5"})
        r += 1
    for j, w in enumerate([22, 16, 16, 14, 24, 12, 10, 12, 30, 40, 36]):
        ws.set_column(j, j, w)


def _data_cleaning(ws, an, raw_frames, F, names, refs) -> None:
    r = _title(ws, F, names, "Data Cleaning", "What was found in the data and what was changed for analysis. Duplicates are flagged, never removed. The original sheets are untouched.", 6)
    for j, w in enumerate([16, 22, 22, 12, 12, 80, 16]):
        ws.set_column(j, j, w)
    ws.write_string(r, 0, "Data quality issues", F["h2"])
    r += 1
    for j, h in enumerate(["Worksheet", "Column", "Issue type", "Severity", "Count", "Description"]):
        ws.write_string(r, j, h, F["h"])
    r += 1
    first = r
    for s, sp in an.profiles.items():
        for it in sp.issues:
            for j, v in enumerate([s, it.column or "(whole sheet)", it.type, it.severity, it.count, it.message]):
                (ws.write_number if isinstance(v, int) else ws.write_string)(r, j, v, F["cell"])
            r += 1
    if r == first:
        ws.write_string(r, 0, "No data quality issues were detected.", F["cell"])
        r += 1
    else:
        ws.conditional_format(first, 3, r - 1, 3, {"type": "text", "criteria": "containing", "value": "critical", "format": F["bad"]})
        ws.conditional_format(first, 3, r - 1, 3, {"type": "text", "criteria": "containing", "value": "warning", "format": F["mid"]})
    r += 1
    ws.write_string(r, 0, "Cleaning operations applied to the analysis copy", F["h2"])
    r += 1
    any_clean = False
    for s, sp in an.profiles.items():
        for line in sp.cleaning:
            ws.write_string(r, 0, s, F["cell"])
            ws.merge_range(r, 1, r, 5, line, F["cell"])
            r += 1
            any_clean = True
        for note in sp.notes:
            ws.write_string(r, 0, s, F["cell"])
            ws.merge_range(r, 1, r, 5, note, F["cell"])
            r += 1
            any_clean = True
    if not any_clean:
        ws.write_string(r, 0, "No cleaning was needed.", F["cell"])
        r += 1
    r += 1
    dup_any = False
    for s, sp in an.profiles.items():
        if sp.duplicate_rows:
            if not dup_any:
                ws.write_string(r, 0, "Duplicate records (flagged, not removed)", F["h2"])
                r += 1
                for j, h in enumerate(["Worksheet", "Row in data sheet", "Row in original file", "", "", "Link"]):
                    ws.write_string(r, j, h, F["h"])
                r += 1
                dup_any = True
            d = an.frames[s]
            mask = d.duplicated(keep="first").to_numpy()
            for idx in np.where(mask)[0][:100]:
                orig_row = sp.row_numbers[idx] if idx < len(sp.row_numbers) else idx + sp.header_row + 1
                ws.write_string(r, 0, s, F["cell"])
                ws.write_number(r, 1, int(idx) + 2, F["cell"])
                ws.write_number(r, 2, int(orig_row), F["cell"])
                ws.write_url(r, 5, f"internal:{_q(refs[s].orig)}!A{int(idx) + 2}", F["link"], "Open the row")
                r += 1
    fc = [(s, sp) for s, sp in an.profiles.items() if sp.formula_count]
    if fc:
        r += 1
        ws.write_string(r, 0, "Formulas found in the uploaded file (listed, never executed by this tool)", F["h2"])
        r += 1
        for j, h in enumerate(["Worksheet", "Column", "Formula cells", "Example cell", "", "Example formula"]):
            ws.write_string(r, j, h, F["h"])
        r += 1
        for s, sp in fc:
            raw_info = raw_frames[s].attrs.get("formula_columns", {})
            for col, info in raw_info.items():
                ex = info["examples"][0] if info["examples"] else {"cell": "", "formula": ""}
                ws.write_string(r, 0, s, F["cell"])
                ws.write_string(r, 1, col, F["cell"])
                ws.write_number(r, 2, info["count"], F["cell"])
                ws.write_string(r, 3, ex["cell"], F["cell"])
                ws.write_string(r, 5, ex["formula"], F["cell"])  # stored as text
                r += 1


# ------------------------------------------------------------------ chart data / trends / stats / pivot

def _chart_data(ws, an, refs, F, names, manifest) -> dict[str, Any]:
    r = _title(ws, F, names, "Chart Data", "The numbers behind every chart in this workbook. Category totals are live formulas.", 6)
    ws.set_column(0, 0, 28)
    ws.set_column(1, 4, 16)
    out: dict[str, Any] = {}
    for s, sp in an.profiles.items():
        pm = primary_measure(sp)
        if pm is None:
            continue
        ref = refs[s]
        how = agg_for(pm)
        for d in key_dimensions(sp, 2):
            gt = group_table(an.frames[s], d.name, pm.name, how, top=12)
            if len(gt) < 2:
                continue
            ws.write_string(r, 0, f"{s}: {'total' if how == 'sum' else 'average'} {pm.name} by {d.name}", F["h2"])
            r += 1
            ws.write_string(r, 0, d.name, F["h"])
            ws.write_string(r, 1, pm.name, F["h"])
            r += 1
            r1 = r
            for _, row in gt.iterrows():
                ws.write_string(r, 0, str(row[d.name]), F["cell"])
                fn = "SUMIFS" if how == "sum" else "AVERAGEIFS"
                f = f"={fn}({ref.rng(pm.name)},{ref.rng(d.name)},A{r + 1})"
                ws.write_formula(r, 1, f, F["calc"], float(row["value"]))
                manifest["formulas"].append({"sheet": ws.get_name(), "cell": xl_rowcol_to_cell(r, 1), "formula": f, "expected": float(row["value"]), "calc_id": f"chart:{s}:{d.name}", "name": f"{d.name}={row[d.name]}"})
                r += 1
            out[(s, d.name)] = {"sheet": ws.get_name(), "r1": r1, "r2": r - 1, "title": f"{'Total' if how == 'sum' else 'Average'} {pm.name} by {d.name}", "measure": pm.name}
            r += 1
    return out


def _period_formula(grain: str, a: str) -> str:
    return {"M": f"EDATE({a},1)", "Q": f"EDATE({a},3)", "W": f"{a}+7", "D": f"{a}+1"}[grain]


def _trends(wb, ws, an, refs, F, names, manifest, sheets) -> None:
    r = _title(ws, F, names, "Trends and Comparisons", "Time-based totals (live SUMIFS on the date column), period-over-period change and a straight-line forecast.", 8)
    ws.set_column(0, 0, 14)
    ws.set_column(1, 8, 17)
    trend_cells: dict[str, dict[str, str]] = manifest.setdefault("_trend_cells", {})
    for s in sheets:
        sp, ref = an.profiles[s], refs[s]
        for c in an.calcs[s]:
            if c.category != "time_series":
                continue
            d = c.detail
            m, tcol, how, grain = d["measure"], d["date_column"], d["how"], d["grain"]
            gname = GRAIN_NAMES[grain][0]
            series = d["series"]
            ws.write_string(r, 0, f"{s}: {'total' if how == 'sum' else 'average'} {m} by {gname}", F["h2"])
            r += 1
            for j, h in enumerate([gname.title(), "Period start", "Value", "Change vs previous", "Change %", "Running total" if how == "sum" else "Records", "Coverage", "Note"]):
                ws.write_string(r, j, h, F["h"])
            r += 1
            r1 = r
            ts_df, _ = time_series(an.frames[s], tcol, m, how, grain)
            cmap: dict[str, str] = {}
            for i, row in enumerate(ts_df.itertuples()):
                ws.write_string(r, 0, row.period, F["cell"])
                ws.write_datetime(r, 1, row.start.to_pydatetime(), F["calc_date"])
                a = f"B{r + 1}"
                fn = "SUMIFS" if how == "sum" else "AVERAGEIFS"
                inner = f'{fn}({ref.rng(m)},{ref.rng(tcol)},">="&{a},{ref.rng(tcol)},"<"&{_period_formula(grain, a)})'
                f = f"={inner}" if how == "sum" else f'=IFERROR({inner},0)'
                ws.write_formula(r, 2, f, F["calc"], float(row.value) if not pd.isna(row.value) else 0.0)
                manifest["formulas"].append({"sheet": ws.get_name(), "cell": xl_rowcol_to_cell(r, 2), "formula": f, "expected": float(row.value) if not pd.isna(row.value) else 0.0, "calc_id": c.id, "name": row.period})
                cmap[row.period] = f"{_q(ws.get_name())}!$C${r + 1}"
                if i > 0:
                    ws.write_formula(r, 3, f"=C{r + 1}-C{r}", F["calc"], float(row.value - ts_df.value.iloc[i - 1]))
                    ws.write_formula(r, 4, f'=IF(C{r}=0,"",(C{r + 1}-C{r})/ABS(C{r})*100)', F["calc_pct"])
                if how == "sum":
                    ws.write_formula(r, 5, f"=SUM(C${r1 + 1}:C{r + 1})", F["calc"], float(ts_df.value.iloc[: i + 1].sum()))
                else:
                    ws.write_number(r, 5, int(row.count), F["calc_int"])
                ws.write_number(r, 6, float(row.coverage) * 100, F["calc_pct"])
                if row.coverage < 0.9:
                    ws.write_string(r, 7, "Partial period: excluded from growth comparisons", F["warn"])
                r += 1
            trend_cells[c.id] = cmap
            ws.conditional_format(r1, 4, r - 1, 4, {"type": "cell", "criteria": ">", "value": 0, "format": F["good"]})
            ws.conditional_format(r1, 4, r - 1, 4, {"type": "cell", "criteria": "<", "value": 0, "format": F["bad"]})
            ch = wb.add_chart({"type": "line"})
            ch.add_series({"name": m, "categories": [ws.get_name(), r1, 0, r - 1, 0], "values": [ws.get_name(), r1, 2, r - 1, 2], "line": {"color": C_BLUE, "width": 2.25}})
            ch.set_title({"name": f"{'Total' if how == 'sum' else 'Average'} {m} by {gname}", "name_font": {"size": 11}})
            ch.set_legend({"none": True})
            ch.set_size({"width": 620, "height": 280})
            ws.insert_chart(r1 - 2, 9, ch)
            r += 1
            exp = [x for x in an.calcs[s] if x.id.startswith(c.id.rsplit(":", 1)[0]) and x.category in ("trend", "forecast")]
            for x in exp:
                ws.write_string(r, 0, x.name, F["bold"])
                ws.merge_range(r, 2, r, 7, x.explanation, F["ai"] if x.category == "forecast" else F["text"])
                ws.set_row(r, 30)
                r += 1
            r += 2


def _stats_sheet(ws, an, refs, F, names, manifest, sheets) -> None:
    r = _title(ws, F, names, "Statistical Analysis", "Descriptive statistics (live formulas), correlations, outliers and distribution notes. Correlation does not prove causation.", 12)
    ws.set_column(0, 0, 26)
    ws.set_column(1, 14, 13)
    for s in sheets:
        sp, ref, st = an.profiles[s], refs[s], an.stats[s]
        ws.write_string(r, 0, f"{s}: descriptive statistics", F["h2"])
        r += 1
        heads = ["Column", "Count", "Mean", "Median", "Std dev", "Variance", "Min", "Q1", "Q3", "Max", "Skewness", "Low fence", "High fence", "Outliers"]
        for j, h in enumerate(heads):
            ws.write_string(r, j, h, F["h"])
        r += 1
        for m in st["measures"]:
            d = st["distributions"].get(m)
            if not d:
                continue
            R = ref.rng(m)
            row1 = r + 1
            ws.write_string(r, 0, m, F["cell"])
            fs = [("COUNT", d["n"], "calc_int"), ("AVERAGE", d["mean"], "calc"), ("MEDIAN", d["median"], "calc"), ("STDEV", d["std"], "calc"), ("VAR", d["variance"], "calc"), ("MIN", d["min"], "calc")]
            for j, (fn, val, fmt) in enumerate(fs, start=1):
                if val is None:
                    continue
                f = f"={fn}({R})"
                ws.write_formula(r, j, f, F[fmt], float(val))
                manifest["formulas"].append({"sheet": ws.get_name(), "cell": xl_rowcol_to_cell(r, j), "formula": f, "expected": float(val), "calc_id": f"stat:{s}:{m}:{fn}", "name": f"{fn} {m}"})
            for j, (q, val) in zip((7, 8), ((1, d["q1"]), (3, d["q3"]))):
                f = f"=QUARTILE({R},{q})"
                ws.write_formula(r, j, f, F["calc"], float(val))
                manifest["formulas"].append({"sheet": ws.get_name(), "cell": xl_rowcol_to_cell(r, j), "formula": f, "expected": float(val), "calc_id": f"stat:{s}:{m}:Q{q}", "name": f"Q{q} {m}"})
            f = f"=MAX({R})"
            ws.write_formula(r, 9, f, F["calc"], float(d["max"]))
            manifest["formulas"].append({"sheet": ws.get_name(), "cell": xl_rowcol_to_cell(r, 9), "formula": f, "expected": float(d["max"]), "calc_id": f"stat:{s}:{m}:MAX", "name": f"MAX {m}"})
            if d.get("skew") is not None:
                f = f"=SKEW({R})"
                ws.write_formula(r, 10, f, F["calc_r"], float(d["skew"]))
                manifest["formulas"].append({"sheet": ws.get_name(), "cell": xl_rowcol_to_cell(r, 10), "formula": f, "expected": float(d["skew"]), "calc_id": f"stat:{s}:{m}:SKEW", "name": f"SKEW {m}"})
            lo, hi = d["q1"] - 1.5 * d["iqr"], d["q3"] + 1.5 * d["iqr"]
            ws.write_formula(r, 11, f"=H{row1}-1.5*(I{row1}-H{row1})", F["calc"], lo)
            ws.write_formula(r, 12, f"=I{row1}+1.5*(I{row1}-H{row1})", F["calc"], hi)
            n_out = st["outliers"].get(m, {}).get("count", 0)
            f = f'=COUNTIF({R},"<"&L{row1})+COUNTIF({R},">"&M{row1})'
            ws.write_formula(r, 13, f, F["calc_int"], n_out)
            manifest["formulas"].append({"sheet": ws.get_name(), "cell": xl_rowcol_to_cell(r, 13), "formula": f, "expected": float(n_out), "calc_id": f"stat:{s}:{m}:outliers", "name": f"outliers {m}"})
            r += 1
        r += 1
        ms = st["measures"]
        if len(ms) >= 2:
            ws.write_string(r, 0, f"{s}: correlation matrix (CORREL)", F["h2"])
            r += 1
            ws.write_string(r, 0, "", F["h"])
            for j, m in enumerate(ms):
                ws.write_string(r, j + 1, m, F["h"])
            r += 1
            top = r
            cmap = {(x["a"], x["b"]): x["r"] for x in st["correlations"]}
            for i, a in enumerate(ms):
                ws.write_string(r, 0, a, F["h"])
                for j, b in enumerate(ms):
                    f = f"=CORREL({ref.rng(a)},{ref.rng(b)})"
                    val = 1.0 if a == b else cmap.get((a, b), cmap.get((b, a)))
                    ws.write_formula(r, j + 1, f, F["calc_r"], val if val is not None else 0)
                    if val is not None and i < j:
                        manifest["formulas"].append({"sheet": ws.get_name(), "cell": xl_rowcol_to_cell(r, j + 1), "formula": f, "expected": float(val), "calc_id": f"corr:{s}:{a}:{b}", "name": f"CORREL {a},{b}", "tol": 1e-6})
                r += 1
            ws.conditional_format(top, 1, r - 1, len(ms), {"type": "3_color_scale", "min_color": "#F87171", "mid_color": "#FFFFFF", "max_color": "#60A5FA", "min_type": "num", "min_value": -1, "mid_type": "num", "mid_value": 0, "max_type": "num", "max_value": 1})
            r += 1
        if st["outliers"]:
            ws.write_string(r, 0, f"{s}: most extreme outliers (click to open the row)", F["h2"])
            r += 1
            for j, h in enumerate(["Column", "Value", "Row in data sheet", "Link", "Fence low", "Fence high"]):
                ws.write_string(r, j, h, F["h"])
            r += 1
            for m, o in st["outliers"].items():
                for x in o["rows"][:5]:
                    ws.write_string(r, 0, m, F["cell"])
                    ws.write_number(r, 1, x["value"], F["calc"])
                    ws.write_number(r, 2, x["row"] + 2, F["cell"])
                    col = next(i for i, c in enumerate(sp.columns) if c.name == m)
                    ws.write_url(r, 3, f"internal:{_q(refs[s].ref)}!{xl_col_to_name(col)}{x['row'] + 2}", F["link"], "Open")
                    ws.write_number(r, 4, o["low"], F["calc"])
                    ws.write_number(r, 5, o["high"], F["calc"])
                    r += 1
            r += 1
        notes = []
        for m, d in st["distributions"].items():
            if "looks_normal" in d:
                notes.append(f"{m}: Shapiro-Wilk p = {d['normality_p']:.3g}, so the values {'are consistent with' if d['looks_normal'] else 'do not follow'} a normal distribution.")
        if notes:
            ws.write_string(r, 0, f"{s}: distribution notes", F["h2"])
            r += 1
            for n_ in notes[:12]:
                ws.merge_range(r, 0, r, 8, n_, F["ai"])
                r += 1
        r += 2


def _pivot(ws, an, refs, F, names, manifest, sheets) -> None:
    r = _title(ws, F, names, "Pivot Analysis", "Grouped totals built with SUMIFS/AVERAGEIFS/COUNTIFS on the data sheets. Share and cumulative % are formulas too.", 8)
    ws.set_column(0, 0, 28)
    ws.set_column(1, 8, 16)
    for s in sheets:
        sp, ref = an.profiles[s], refs[s]
        pm = primary_measure(sp)
        how = agg_for(pm)
        for d in key_dimensions(sp, 3):
            gt = group_table(an.frames[s], d.name, pm.name, how)
            if len(gt) < 2:
                continue
            gt = gt.head(30)
            ws.write_string(r, 0, f"{s}: {pm.name} by {d.name}", F["h2"])
            r += 1
            heads = [d.name, "Records", f"{'Total' if how == 'sum' else 'Average'} {pm.name}"] + (["Share %", "Cumulative %"] if how == "sum" else []) + ["Rank"]
            for j, h in enumerate(heads):
                ws.write_string(r, j, h, F["h"])
            r += 1
            r1 = r
            for i, row in enumerate(gt.itertuples(index=False)):
                key = str(gt.iloc[i][d.name])
                ws.write_string(r, 0, key, F["cell"])
                f = f"=COUNTIFS({ref.rng(d.name)},A{r + 1})"
                nrec = int((an.frames[s][d.name].astype(str) == key).sum())
                ws.write_formula(r, 1, f, F["calc_int"], nrec)
                manifest["formulas"].append({"sheet": ws.get_name(), "cell": xl_rowcol_to_cell(r, 1), "formula": f, "expected": float(nrec), "calc_id": f"pivot:{s}:{d.name}:count", "name": key})
                fn = "SUMIFS" if how == "sum" else "AVERAGEIFS"
                f = f"={fn}({ref.rng(pm.name)},{ref.rng(d.name)},A{r + 1})"
                val = float(gt.iloc[i]["value"])
                ws.write_formula(r, 2, f, F["calc"], val)
                manifest["formulas"].append({"sheet": ws.get_name(), "cell": xl_rowcol_to_cell(r, 2), "formula": f, "expected": val, "calc_id": f"pivot:{s}:{d.name}:value", "name": key})
                if how == "sum":
                    tot = float(gt["value"].sum())
                    ws.write_formula(r, 3, f"=C{r + 1}/SUM(C${r1 + 1}:C${r1 + len(gt)})*100", F["calc_pct"], val / tot * 100 if tot else 0)
                    ws.write_formula(r, 4, f"=SUM(D${r1 + 1}:D{r + 1})", F["calc_pct"], float(gt['share_pct'].iloc[: i + 1].sum()) if 'share_pct' in gt else 0)
                    ws.write_formula(r, 5, f"=RANK(C{r + 1},C${r1 + 1}:C${r1 + len(gt)})", F["calc_int"], i + 1)
                else:
                    ws.write_formula(r, 3, f"=RANK(C{r + 1},C${r1 + 1}:C${r1 + len(gt)})", F["calc_int"], i + 1)
                r += 1
            ws.conditional_format(r1, 2, r - 1, 2, {"type": "data_bar", "bar_color": "#93C5FD"})
            r += 1
            if len(gt) < len(an.frames[s].groupby(d.name)):
                ws.write_string(r - 1, 0, f"Top {len(gt)} shown; other values omitted.", F["subtitle"])
                r += 1
            r += 1


def _ai_sheet(ws, an, calc_cells, F, names, ai_notes) -> None:
    r = _title(ws, F, names, "AI Insights", "Purple = AI-generated explanation. Green = recommendation. Every number is taken from a calculation in 'Detailed Analysis' (see the Evidence link).", 4)
    ws.set_column(0, 0, 14)
    ws.set_column(1, 1, 16)
    ws.set_column(2, 2, 110)
    ws.set_column(3, 3, 18)
    ws.set_column(4, 4, 14)
    ws.write_string(r, 0, "Method", F["h2"])
    r += 1
    mode = (ai_notes or {}).get("mode", "rules")
    ws.merge_range(r, 0, r, 3, "These statements were written by the built-in rule-based assistant from verified calculations." if mode == "rules" else f"Narrative generated with {ai_notes.get('provider')} from verified facts; numbers were checked against the calculations.", F["text"])
    r += 2
    for j, h in enumerate(["Worksheet", "Type", "Statement", "Evidence"]):
        ws.write_string(r, j, h, F["h"])
    r += 1
    first = r
    for i in an.insights:
        ws.write_string(r, 0, i["sheet"], F["cell"])
        ws.write_string(r, 1, i["kind"].replace("_", " "), F["cell"])
        fm = F["rec"] if i["kind"] in ("next_step", "opportunity", "question") else F["warn"] if i["severity"] == "warning" else F["ai"]
        ws.write_string(r, 2, i["text"], fm)
        ws.set_row(r, 30 if len(i["text"]) > 110 else 18)
        if i["evidence"] and i["evidence"][0] in calc_cells:
            ws.write_url(r, 3, f"internal:{calc_cells[i['evidence'][0]].replace('$', '')}", F["link"], "See calculation")
        else:
            ws.write_string(r, 3, "n/a", F["cell"])
        r += 1
    ws.autofilter(first - 1, 0, r - 1, 3)
    ws.freeze_panes(first, 0)


# ------------------------------------------------------------------ dashboard / summary

def _kpi_dashboard(wb, ws, an, calc_cells, chart_data, F, names) -> None:
    r = _title(ws, F, names, "KPI Dashboard", "Key metrics link to their calculation in 'Detailed Analysis'. Charts use the 'Chart Data' sheet.", 12)
    ws.set_column(0, 12, 14)
    col = 0
    row = r
    for s, sp in an.profiles.items():
        ws.merge_range(row, 0, row, 11, f"Worksheet: {s}", F["h2"])
        row += 1
        picks = [c for c in an.calcs[s] if c.id.endswith(":rows") or (c.id.endswith(":sum") and c.id.count(":") == 2) or c.id.endswith(":fin:margin") or c.id.endswith(":pop") or c.id.endswith(":inv:below_reorder")][:8]
        if not picks:
            picks = an.calcs[s][:4]
        col = 0
        for c in picks:
            if col > 9:
                col, row = 0, row + 3
            ws.merge_range(row, col, row, col + 1, c.name, F["kpi_label"])
            cell = calc_cells[c.id]
            if isinstance(c.value, (int, float)):
                ws.merge_range(row + 1, col, row + 1, col + 1, "", F["kpi_pct"] if c.unit == "%" else F["kpi_val"])
                ws.write_formula(row + 1, col, f"={cell}", F["kpi_pct"] if c.unit == "%" else F["kpi_val"], float(c.value))
            else:
                ws.merge_range(row + 1, col, row + 1, col + 1, c.display, F["kpi_val"])
            ws.write_url(row + 2, col, f"internal:{cell.replace('$', '')}", F["link"], "calculation")
            ws.set_row(row + 1, 28)
            col += 2
        row += 4
        for (cs, dname), info in chart_data.items():
            if cs != s:
                continue
            ch = wb.add_chart({"type": "column"})
            ch.add_series({"name": info["measure"], "categories": [info["sheet"], info["r1"], 0, info["r2"], 0], "values": [info["sheet"], info["r1"], 1, info["r2"], 1], "fill": {"color": C_BLUE}})
            ch.set_title({"name": info["title"], "name_font": {"size": 11}})
            ch.set_legend({"none": True})
            ch.set_size({"width": 520, "height": 260})
            ws.insert_chart(row, 0 if dname == [k for (a, k) in chart_data if a == s][0] else 7, ch)
        row += 15 if any(cs == s for (cs, _) in chart_data) else 0


def _summary(ws, an, calc_cells, F, names, filename) -> None:
    r = _title(ws, F, names, "Executive Summary", "Plain-language overview. Purple text is AI-generated from verified calculations; green is a recommendation.", 3)
    ws.set_column(0, 0, 22)
    ws.set_column(1, 1, 110)
    ws.set_column(2, 2, 22)
    sm = an.summary
    ws.write_string(r, 0, "Overview", F["h2"])
    r += 1
    ws.merge_range(r, 0, r, 2, sm["overview"], F["text"])
    r += 1
    ws.merge_range(r, 0, r, 2, "This report covers the selected worksheets with no dashboard filters applied. Your original file was not modified.", F["subtitle"])
    r += 2
    ws.write_string(r, 0, "Important KPIs", F["h2"])
    r += 1
    for s in an.profiles:
        for c in [x for x in an.calcs[s] if x.id.endswith(":rows") or (x.id.endswith(":sum") and x.id.count(":") == 2) or x.id.endswith(":fin:margin")][:4]:
            ws.write_string(r, 0, f"{s}: {c.name}", F["cell"])
            if isinstance(c.value, (int, float)):
                ws.write_formula(r, 1, f"={calc_cells[c.id]}", F["calc_pct"] if c.unit == "%" else F["calc"], float(c.value))
            else:
                ws.write_string(r, 1, c.display, F["calc_txt"])
            ws.write_url(r, 2, f"internal:{calc_cells[c.id].replace('$', '')}", F["link"], "see calculation")
            r += 1
    r += 1
    ws.write_string(r, 0, "Main findings", F["h2"])
    r += 1
    for i in sm["findings"]:
        ws.write_string(r, 0, i["kind"].replace("_", " ").title() + f" ({i['sheet']})", F["cell"])
        ws.write_string(r, 1, i["text"], F["warn"] if i["severity"] == "warning" else F["ai"])
        ws.set_row(r, 30 if len(i["text"]) > 115 else 18)
        if i["evidence"] and i["evidence"][0] in calc_cells:
            ws.write_url(r, 2, f"internal:{calc_cells[i['evidence'][0]].replace('$', '')}", F["link"], "evidence")
        r += 1
    r += 1
    ws.write_string(r, 0, "Key recommendations", F["h2"])
    r += 1
    for i in sm["recommendations"] or []:
        ws.write_string(r, 0, "Recommendation", F["cell"])
        ws.write_string(r, 1, i["text"], F["rec"])
        ws.set_row(r, 30 if len(i["text"]) > 115 else 18)
        r += 1
    if not sm["recommendations"]:
        ws.write_string(r, 1, "No data-backed recommendations were generated.", F["cell"])
        r += 1
    r += 1
    ws.write_string(r, 0, "Important limitations", F["h2"])
    r += 1
    for i in sm["limitations"] or []:
        ws.write_string(r, 0, "Limitation", F["cell"])
        ws.write_string(r, 1, i["text"], F["warn"])
        r += 1
    for w in an.warnings:
        ws.write_string(r, 0, "Warning", F["cell"])
        ws.write_string(r, 1, w, F["warn"])
        r += 1
    ws.write_string(r, 0, "Always", F["cell"])
    ws.write_string(r, 1, "Statistical results describe the data you uploaded. Correlations do not prove causation; forecasts are straight-line projections.", F["warn"])


def _methodology(ws, an, F, names) -> None:
    r = _title(ws, F, names, "Methodology", "How the numbers in this workbook were produced, and what they cannot tell you.", 2)
    ws.set_column(0, 0, 30)
    ws.set_column(1, 1, 120)
    items = [
        ("Type detection", "Each column is classified from its values: numbers, currency and percentages (including text like '$1,200' or '12%'), dates, booleans, categories, identifiers and free text. Roles: measure (numeric), dimension (category), time (date), identifier, text."),
        ("Missing values", "Empty cells and placeholders (N/A, null, -, none) count as missing."),
        ("Duplicates", "A duplicate is a row identical to an earlier row in every column. Duplicates are flagged and never removed."),
        ("Data quality score", "100 - 100 x (empty cells / all cells) - min(20, 100 x duplicate rows / rows) - min(20, 5 x columns with inconsistent formats). Never below 0."),
        ("Aggregates", "SUM, AVERAGE, MEDIAN, MIN, MAX, COUNT, STDEV (sample), VAR (sample). Columns that should not be added (prices, rates, percentages, scores) get averages instead of totals."),
        ("Period comparisons", "Values are grouped by day, week, month or quarter depending on the date span. Growth = (new - old) / |old| x 100 between the latest two complete periods. A period counts as complete when the data covers at least 90% of its days."),
        ("Trend and forecast", "Least-squares line through period values (needs 6+ periods). The forecast is that line extended one period with a 95% prediction interval. It assumes the past pattern continues."),
        ("Correlation", "Pearson r (Spearman rho is stored as a cross-check). Listed only when |r| >= 0.4 and p < 0.05 with at least 10 paired values. Correlation does not show cause."),
        ("Outliers", "Values below Q1 - 1.5 x IQR or above Q3 + 1.5 x IQR. A multivariate screen (Isolation Forest, 100 trees, seed 0) flags unusual rows across several measures when 50+ rows exist."),
        ("Relationships between sheets", "Two columns are linked when at least 80% of the smaller side's distinct values appear in the other and the values look like keys or categories."),
        ("Reliability indicator", "high: 30+ values; medium: 10-29 values; low: fewer than 10. Lowered one level when over 20% of the column is empty or when a calculation rests on an assumption."),
        ("Colour code", "Grey = original data. Blue text = calculated value. Purple italic = AI-generated explanation. Green = recommendation. Amber = warning."),
        ("Live formulas", "Where a calculation maps to an Excel formula it is written as one, pointing at the data sheets, with the engine's value cached so it also displays in viewers that do not recalculate."),
        ("AI statements", "Written from verified calculations. No statement contains a number that is not in 'Detailed Analysis'. Where data is insufficient the statement says so."),
        ("Security", "Uploaded files were opened read-only. Macros were not executed, external links were not followed, and text cells beginning with = + - @ are written as plain text."),
        ("Limitations", "Heuristics guess column meaning from names and values; check them against your own knowledge. Ambiguous dates (e.g. 03/04/2025) are read month-first unless a value proves otherwise. Reports are built on the unfiltered selected sheets."),
    ]
    r += 0
    for k, v in items:
        ws.write_string(r, 0, k, F["bold"])
        ws.write_string(r, 1, v, F["text"])
        ws.set_row(r, 15 * (1 + len(v) // 125))
        r += 1
    r += 1
    ws.write_string(r, 0, "Per-sheet settings", F["h2"])
    r += 1
    for s, sp in an.profiles.items():
        ws.write_string(r, 0, s, F["bold"])
        ws.write_string(r, 1, f"{sp.rows:,} rows, header at original row {sp.header_row}, first column {xl_col_to_name(sp.first_col)}; domain: {sp.domain}.", F["text"])
        r += 1


def _contents(ws, wss, names, an, F, filename) -> None:
    ws.write_string(0, 0, "Excel Intelligence report", F["title"])
    ws.write_string(1, 0, f"Source file: {filename}", F["subtitle"])
    ws.write_string(2, 0, f"Generated {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}", F["subtitle"])
    ws.set_column(0, 0, 32)
    ws.set_column(1, 1, 100)
    desc = {
        "Executive Summary": "Overview, main findings, key KPIs, recommendations, limitations",
        "Data Overview": "Worksheets, columns, detected types, relationships, quality",
        "Data Cleaning": "Issues found and cleaning operations applied",
        "Detailed Analysis": "Every calculation: result, formula, sources, explanation, reliability",
        "KPI Dashboard": "Key metrics and charts",
        "Trends and Comparisons": "Period totals, growth and decline, trend line, forecast",
        "Statistical Analysis": "Descriptive statistics, correlations, outliers",
        "AI Insights": "AI-generated findings, risks, recommendations with evidence links",
        "Pivot Analysis": "Grouped totals and category comparisons",
        "Chart Data": "The numbers behind every chart",
        "Methodology": "Methods, assumptions, definitions, limitations",
    }
    r = 4
    ws.write_string(r, 0, "Navigation", F["h2"])
    r += 1
    for k, d in desc.items():
        if k in names:
            ws.write_url(r, 0, f"internal:{_q(names[k])}!A1", F["link"], names[k])
            ws.write_string(r, 1, d, F["text"])
            r += 1
    r += 1
    ws.write_string(r, 0, "Original data (preserved copies)", F["h2"])
    r += 1
    for s in an.profiles:
        ws.write_url(r, 0, f"internal:{_q(wss['orig:' + s].get_name())}!A1", F["link"], wss["orig:" + s].get_name())
        ws.write_string(r, 1, "Unchanged copy of the uploaded data (grey cells)", F["text"])
        r += 1
        if f"clean:{s}" in wss:
            ws.write_url(r, 0, f"internal:{_q(wss['clean:' + s].get_name())}!A1", F["link"], wss["clean:" + s].get_name())
            ws.write_string(r, 1, "Generated: same rows with text numbers and dates converted, used by the formulas", F["text"])
            r += 1
    r += 1
    ws.write_string(r, 0, "Colour legend", F["h2"])
    r += 1
    for lab, fm, txt in [("Original data", F["orig"], "preserved, never modified"), ("Calculated value", F["calc_txt"], "number computed by a formula or the engine"), ("AI-generated", F["ai"], "explanation written from verified calculations"), ("Recommendation", F["rec"], "suggested next step"), ("Warning", F["warn"], "risk or limitation")]:
        ws.write_string(r, 0, lab, fm)
        ws.write_string(r, 1, txt, F["text"])
        r += 1
