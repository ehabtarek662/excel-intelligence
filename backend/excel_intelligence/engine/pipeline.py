"""Orchestration: load -> profile -> filter -> calculate -> statistics -> insights."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Callable

import pandas as pd

from .calcs import Calc, sheet_calculations
from .insights import executive_summary, generate_insights
from .loader import LoadedFile, load_file
from .profiler import SheetProfile, profile_sheet
from .relationships import detect_relationships
from .stats import stats_for_sheet

ProgressFn = Callable[[float, str], None]


@dataclass
class WorkbookAnalysis:
    filename: str
    profiles: dict[str, SheetProfile]
    frames: dict[str, pd.DataFrame]  # typed frames used for the analysis (already filtered)
    relationships: list[dict[str, Any]]
    calcs: dict[str, list[Calc]]
    stats: dict[str, dict[str, Any]]
    insights: list[dict[str, Any]]
    summary: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    filters: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def all_calcs(self) -> list[Calc]:
        return [c for cl in self.calcs.values() for c in cl]


def load_workbook_frames(path: str, original_name: str | None = None, max_bytes: int = 50 * 1024 * 1024, max_rows: int = 1_000_000,
                         progress: ProgressFn | None = None) -> tuple[LoadedFile, dict[str, SheetProfile], dict[str, pd.DataFrame]]:
    progress = progress or (lambda p, m: None)
    progress(0.05, "Reading workbook")
    lf = load_file(path, original_name, max_bytes, max_rows)
    profiles: dict[str, SheetProfile] = {}
    frames: dict[str, pd.DataFrame] = {}
    for i, raw in enumerate(lf.sheets):
        progress(0.1 + 0.8 * i / max(len(lf.sheets), 1), f"Profiling '{raw.name}'")
        sp, df = profile_sheet(raw)
        profiles[raw.name] = sp
        frames[raw.name] = df
    progress(0.95, "Detecting relationships")
    return lf, profiles, frames


def apply_filters(df: pd.DataFrame, sp: SheetProfile, filters: list[dict[str, Any]] | None) -> pd.DataFrame:
    """Filters: {column, op, value}. ops: in, eq, ne, between, gte, lte, contains, notnull."""
    if not filters:
        return df
    mask = pd.Series(True, index=df.index)
    for f in filters:
        col, op, val = f.get("column"), f.get("op", "eq"), f.get("value")
        if col not in df.columns:
            continue
        s = df[col]
        cp = sp.col(col)
        if cp is not None and cp.role == "time":
            def tdate(v):
                return pd.to_datetime(v, errors="coerce")
            if op == "between" and isinstance(val, (list, tuple)) and len(val) == 2:
                lo, hi = tdate(val[0]), tdate(val[1])
                if pd.notna(hi) and hi == hi.normalize():
                    hi = hi + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
                if pd.notna(lo):
                    mask &= s >= lo
                if pd.notna(hi):
                    mask &= s <= hi
            elif op == "gte":
                mask &= s >= tdate(val)
            elif op == "lte":
                mask &= s <= tdate(val)
            continue
        if op == "in":
            vals = {str(v) for v in (val or [])}
            if vals:
                mask &= s.astype(str).isin(vals)
        elif op == "eq":
            mask &= s.astype(str) == str(val)
        elif op == "ne":
            mask &= s.astype(str) != str(val)
        elif op == "between" and isinstance(val, (list, tuple)) and len(val) == 2:
            x = pd.to_numeric(s, errors="coerce")
            if val[0] is not None:
                mask &= x >= float(val[0])
            if val[1] is not None:
                mask &= x <= float(val[1])
        elif op == "gte":
            mask &= pd.to_numeric(s, errors="coerce") >= float(val)
        elif op == "lte":
            mask &= pd.to_numeric(s, errors="coerce") <= float(val)
        elif op == "contains":
            mask &= s.astype(str).str.contains(str(val), case=False, regex=False, na=False)
        elif op == "notnull":
            mask &= s.notna()
    return df[mask]


def filters_key(filters: dict[str, list[dict[str, Any]]] | None) -> str:
    return hashlib.sha1(json.dumps(filters or {}, sort_keys=True, default=str).encode()).hexdigest()[:12]


def analyze_workbook(profiles: dict[str, SheetProfile], frames: dict[str, pd.DataFrame], sheets: list[str] | None = None,
                     filters: dict[str, list[dict[str, Any]]] | None = None, filename: str = "workbook",
                     progress: ProgressFn | None = None, with_stats: bool = True) -> WorkbookAnalysis:
    progress = progress or (lambda p, m: None)
    chosen = [s for s in (sheets or list(profiles)) if s in profiles]
    if not chosen:
        raise ValueError("No valid worksheet selected.")
    profs = {s: profiles[s] for s in chosen}
    fr = {s: apply_filters(frames[s], profiles[s], (filters or {}).get(s)) for s in chosen}
    calcs: dict[str, list[Calc]] = {}
    stats: dict[str, dict[str, Any]] = {}
    for i, s in enumerate(chosen):
        progress(0.1 + 0.7 * i / len(chosen), f"Calculating '{s}'")
        cl = sheet_calculations(profs[s], fr[s])
        if with_stats and len(fr[s]) >= 3:
            st, scalcs = stats_for_sheet(profs[s], fr[s])
            stats[s] = st
            cl.extend(scalcs)
        calcs[s] = cl
    progress(0.85, "Detecting relationships between worksheets")
    rels = detect_relationships(profs, fr) if len(chosen) > 1 else []
    progress(0.92, "Writing insights")
    insights = generate_insights(profs, calcs, stats, rels)
    summary = executive_summary(profs, insights, filename)
    warns = []
    for s in chosen:
        if not any(c.role == "measure" for c in profs[s].columns):
            warns.append(f"'{s}' has no numeric columns; only counts and frequencies are available.")
    progress(1.0, "Done")
    return WorkbookAnalysis(filename, profs, fr, rels, calcs, stats, insights, summary, warns, filters or {})
