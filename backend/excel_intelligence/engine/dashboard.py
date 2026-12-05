"""Dashboard specification built from the actual data (no predefined chart data)."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .calcs import (Calc, agg_for, group_table, key_dimensions, measures_of, primary_measure, primary_time, time_series, GRAIN_NAMES)
from .common import clean_num, fmt_num, jsonable
from .profiler import SheetProfile
from .stats import correlations, distribution


def _chart(id_: str, title: str, ctype: str, data: dict[str, Any], desc: str, sources: list[str], allowed: list[str] | None = None,
           drill: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": id_, "title": title, "type": ctype, "allowed_types": allowed or [ctype], "data": data, "description": desc,
            "sources": sources, "drill": drill}


def build_dashboard(sp: SheetProfile, df: pd.DataFrame, calcs: list[Calc], stats: dict[str, Any], params: dict[str, Any] | None = None,
                    total_rows: int | None = None) -> dict[str, Any]:
    params = params or {}
    sn = sp.name
    measures = measures_of(sp)
    pm = next((c for c in measures if c.name == params.get("measure")), None) or primary_measure(sp)
    how = params.get("agg") or (agg_for(pm) if pm else "count")
    if how not in ("sum", "mean", "median", "min", "max", "count"):
        how = "sum"
    charts: list[dict[str, Any]] = []
    cid = {c.id: c for c in calcs}
    dims = key_dimensions(sp, 4)
    if params.get("dimension"):
        sel = sp.col(params["dimension"])
        if sel is not None and sel.role == "dimension":
            dims = [sel] + [d for d in dims if d.name != sel.name]
    tcol = next((c for c in sp.columns if c.name == params.get("date_column") and c.role == "time"), None) or primary_time(sp)
    verb = {"sum": "Total", "mean": "Average", "median": "Median", "min": "Minimum", "max": "Maximum", "count": "Count of"}[how]

    # ---------- KPI cards
    kpis: list[dict[str, Any]] = []

    def kpi(label: str, c: Calc | None = None, value: Any = None, display: str | None = None, tone: str = "neutral", sub: str = "") -> None:
        if c is not None:
            kpis.append({"label": label, "display": c.display, "value": c.value, "calc_id": c.id, "confidence": c.confidence, "tone": tone, "sub": sub or c.description})
        else:
            kpis.append({"label": label, "display": display or fmt_num(value), "value": value, "calc_id": None, "confidence": "high", "tone": tone, "sub": sub})

    rows_c = cid.get(f"{sn.lower()}:rows")
    kpi("Records", None, len(df), f"{len(df):,}", sub=(f"of {total_rows:,} (filtered)" if total_rows and total_rows != len(df) else f"{len(sp.columns)} columns"))
    if pm is not None and len(df):
        s = df[pm.name].dropna()
        if len(s):
            val = {"sum": s.sum, "mean": s.mean, "median": s.median, "min": s.min, "max": s.max, "count": s.count}[how]()
            kpi(f"{verb} {pm.name}", None, float(val), fmt_num(float(val), "%" if pm.dtype == "percentage" else ""), sub=f"{len(s):,} values, {pm.missing} empty (full file)")
            if how != "mean" and pm.additive is False or how == "sum":
                kpi(f"Average {pm.name}", None, float(s.mean()), fmt_num(float(s.mean())), sub="mean of non-empty values")
    for c in calcs:
        if c.id.endswith(":pop") and pm is not None and c.detail.get("measure") == pm.name:
            kpi(c.name, c, tone="up" if (c.value or 0) > 0 else "down")
        if c.id.endswith(":fin:margin"):
            kpi("Profit margin", c, tone="up" if (c.value or 0) > 0 else "down")
        if c.id.endswith(":inv:below_reorder"):
            kpi("Below reorder level", c, tone="down" if c.value else "neutral")
        if c.id.endswith(":cust:repeat"):
            kpi("Repeat customers", c)
    for c in calcs:
        if ":top:" in c.id and len([k for k in kpis if k["label"].startswith("Top ")]) < 1:
            kpi(c.name, c)
    kpis.append({"label": "Data quality", "display": f"{sp.quality_score:.0f}/100", "value": sp.quality_score, "calc_id": None,
                 "confidence": "high", "tone": "up" if sp.quality_score >= 90 else "down" if sp.quality_score < 70 else "neutral",
                 "sub": f"{sp.missing_pct:.1f}% empty cells, {sp.duplicate_rows} duplicate rows"})

    # ---------- time charts
    if tcol is not None and pm is not None and df[tcol.name].notna().sum() >= 3:
        ts, grain = time_series(df, tcol.name, pm.name, how if how != "count" else "sum", params.get("grain"))
        if len(ts) >= 2:
            gname = GRAIN_NAMES[grain][0]
            cats = ts["period"].tolist()
            vals = [clean_num(v) for v in ts["value"]]
            charts.append(_chart("trend", f"{verb} {pm.name} by {gname}", "line", {"categories": cats, "series": [{"name": pm.name, "values": vals}], "coverage": [float(c) for c in ts["coverage"]]},
                                 f"{verb} {pm.name} for each {gname}. Partial periods are shown but excluded from growth rates.", [pm.name, tcol.name], ["line", "area", "bar"],
                                 {"column": tcol.name, "kind": "period", "grain": grain}))
            if how == "sum":
                run = np.cumsum(np.nan_to_num(ts["value"].to_numpy(dtype=float)))
                tot = run[-1] if run[-1] else 1
                charts.append(_chart("cumulative", f"Running total of {pm.name}", "area", {"categories": cats, "series": [{"name": "Running total", "values": [clean_num(v) for v in run]}, {"name": "Cumulative %", "values": [clean_num(v / tot * 100) for v in run], "axis": "right"}]},
                                     "Cumulative sum over time and the percentage of the final total reached.", [pm.name, tcol.name], ["area", "line"]))
            comp = ts[ts["coverage"] >= 0.9].tail(13)
            if len(comp) >= 3:
                v = comp["value"].astype(float).to_numpy()
                deltas = np.diff(v)
                charts.append(_chart("waterfall", f"Change in {pm.name} {gname} to {gname}", "waterfall", {"categories": comp["period"].tolist()[1:], "start": clean_num(v[0]), "start_label": comp["period"].iloc[0], "deltas": [clean_num(d) for d in deltas], "end": clean_num(v[-1])},
                                     "How each period moved the value relative to the previous one.", [pm.name, tcol.name]))
            if dims:
                d2 = next((d for d in dims if d.distinct <= 8), None)
                if d2 is not None and how in ("sum", "mean"):
                    top_vals = df[d2.name].astype(str).value_counts().head(6).index.tolist()
                    sub = df[df[d2.name].astype(str).isin(top_vals)][[tcol.name, pm.name, d2.name]].dropna(subset=[tcol.name])
                    if len(sub):
                        series = []
                        for val in top_vals:
                            t2, _ = time_series(sub[sub[d2.name].astype(str) == val], tcol.name, pm.name, "sum" if how == "sum" else "mean", grain)
                            m = dict(zip(t2["period"], t2["value"]))
                            series.append({"name": str(val), "values": [clean_num(m.get(p, 0.0)) for p in cats]})
                        charts.append(_chart("stacked_time", f"{pm.name} by {d2.name} over time", "stacked", {"categories": cats, "series": series},
                                             f"{verb} {pm.name} per {gname}, split by {d2.name} (top {len(top_vals)} values).", [pm.name, d2.name, tcol.name], ["stacked", "line", "area"]))

    # ---------- category charts
    for d in dims[:3]:
        gt = group_table(df, d.name, pm.name if pm else None, how if pm else "count")
        if len(gt) < 2:
            continue
        top = gt.head(12)
        title = f"{verb} {pm.name} by {d.name}" if pm else f"Records by {d.name}"
        charts.append(_chart(f"bar_{d.name}", title, "bar", {"categories": [str(x) for x in top[d.name]], "series": [{"name": pm.name if pm else "Records", "values": [clean_num(v) for v in top["value"]]}],
                                                              "items": [{"name": str(r[d.name]), "value": clean_num(r["value"])} for _, r in top.iterrows()], "other": len(gt) - len(top)},
                             f"Top {len(top)} of {len(gt)} {d.name} values." + (f" Click a bar to see the records behind it." if True else ""), [d.name] + ([pm.name] if pm else []),
                             ["bar", "donut", "pie", "treemap"], {"column": d.name, "kind": "category"}))
    # waterfall of category contribution on first dim
    if dims and pm is not None and how == "sum":
        gt = group_table(df, dims[0].name, pm.name, "sum")
        if 3 <= len(gt) and (gt["value"] >= 0).all():
            top = gt.head(8)
            rest = gt["value"].iloc[8:].sum()
            cats = [str(x) for x in top[dims[0].name]] + (["Other"] if rest else [])
            deltas = [clean_num(v) for v in top["value"]] + ([clean_num(rest)] if rest else [])
            charts.append(_chart("waterfall_cat", f"How {dims[0].name} builds up total {pm.name}", "waterfall", {"categories": cats, "start": 0, "start_label": "Start", "deltas": deltas, "end": clean_num(gt["value"].sum()), "end_label": "Total"},
                                 f"Each {dims[0].name} adds its share to the total.", [dims[0].name, pm.name]))
    # frequency charts when no measure
    if pm is None:
        for d in dims[:2]:
            vc = df[d.name].dropna().astype(str).value_counts().head(12)
            charts.append(_chart(f"freq_{d.name}", f"Frequency of {d.name}", "bar", {"categories": vc.index.tolist(), "series": [{"name": "Records", "values": [int(v) for v in vc.values]}], "items": [{"name": k, "value": int(v)} for k, v in vc.items()]},
                                 f"How often each {d.name} value appears.", [d.name], ["bar", "donut", "pie", "treemap"], {"column": d.name, "kind": "category"}))

    # ---------- distributions
    dist_cols = measures[:6]
    if pm is not None:
        d = distribution(df[pm.name])
        if d and d["n"] >= 8:
            charts.append(_chart("hist", f"Distribution of {pm.name}", "histogram", {"bins": d["bins"], "mean": d["mean"], "median": d["median"]},
                                 f"How {pm.name} values are spread. Mean {fmt_num(d['mean'])}, median {fmt_num(d['median'])}.", [pm.name], ["histogram"], {"column": pm.name, "kind": "bin"}))
    boxes = []
    for c in dist_cols:
        d = distribution(df[c.name])
        if d and d["n"] >= 8 and d["iqr"] > 0:
            out = [clean_num(v) for v in df[c.name].dropna() if v < d["whisker_low"] or v > d["whisker_high"]][:40]
            boxes.append({"name": c.name, "low": d["whisker_low"], "q1": d["q1"], "median": d["median"], "q3": d["q3"], "high": d["whisker_high"], "outliers": out})
    if len(boxes) >= 1 and (len(measures) >= 1):
        charts.append(_chart("box", "Box plots of numeric columns", "box", {"boxes": boxes}, "Median, quartiles, whiskers (1.5 x IQR) and outlier points. Columns on very different scales are best read one by one.", [b["name"] for b in boxes]))
    # scatter / heatmap
    num = [c.name for c in measures][:8]
    cor = correlations(df, num)
    if cor:
        top = cor[0]
        sample = df[[top["a"], top["b"]]].dropna()
        if len(sample) > 600:
            sample = sample.sample(600, random_state=0)
        charts.append(_chart("scatter", f"{top['a']} vs {top['b']}", "scatter", {"x": top["a"], "y": top["b"], "points": [[clean_num(a), clean_num(b)] for a, b in sample.itertuples(index=False)], "r": top["r"], "n": top["n"]},
                             f"Strongest linear relationship among numeric columns: r = {top['r']:.2f} (n = {top['n']}). Correlation is not causation.", [top["a"], top["b"]]))
    if len(num) >= 3:
        mat = df[num].corr(numeric_only=True)
        labels = list(mat.columns)
        charts.append(_chart("heatmap", "Correlation heatmap", "heatmap", {"labels": labels, "cells": [[i, j, clean_num(mat.iloc[i, j])] for i in range(len(labels)) for j in range(len(labels))]},
                             "Pearson correlation between numeric columns (-1 to 1).", labels))
    # stacked dim x dim and pivot
    pivot = None
    if len(dims) >= 2 and pm is not None and how in ("sum", "mean", "count"):
        a, b = dims[0], next((d for d in dims[1:] if d.distinct <= 10), None)
        if b is not None:
            piv = df.pivot_table(index=a.name, columns=b.name, values=pm.name, aggfunc="sum" if how == "sum" else "mean", observed=True)
            piv = piv.loc[piv.sum(axis=1).sort_values(ascending=False).index].head(12)
            piv = piv[piv.sum().sort_values(ascending=False).index]
            charts.append(_chart("stacked_cat", f"{pm.name} by {a.name} and {b.name}", "stacked", {"categories": [str(i) for i in piv.index], "series": [{"name": str(c), "values": [clean_num(v) for v in piv[c]]} for c in piv.columns]},
                                 f"{verb} {pm.name} split by two dimensions.", [a.name, b.name, pm.name], ["stacked", "bar"], {"column": a.name, "kind": "category"}))
            pivot = {"row": a.name, "column": b.name, "measure": pm.name, "agg": how, "columns": [str(c) for c in piv.columns],
                     "rows": [{"key": str(i), "values": [clean_num(v) for v in piv.loc[i]], "total": clean_num(piv.loc[i].sum())} for i in piv.index]}

    rankings = []
    for d in dims[:2]:
        if pm is None:
            break
        gt = group_table(df, d.name, pm.name, how)
        if len(gt) >= 2:
            rankings.append({"dimension": d.name, "measure": pm.name, "agg": how,
                             "top": [_rank_row(r, d.name) for _, r in gt.head(5).iterrows()], "bottom": [_rank_row(r, d.name) for _, r in gt.tail(5).iloc[::-1].iterrows()] if len(gt) > 5 else []})

    findings = []
    anomalies = []
    for k, v in stats.get("outliers", {}).items():
        anomalies.append({"type": "outlier", "column": k, "count": v["count"], "rows": v["rows"][:10], "text": f"{v['count']} unusual value(s) in {k}"})
    for a in stats.get("time_anomalies", []):
        anomalies.append({"type": "period_change", "text": f"Unusually large change into {a['period']}", **a})
    for a in stats.get("multivariate_anomalies", [])[:10]:
        anomalies.append({"type": "multivariate", "row": a["row"], "text": f"Row {a['row'] + 1} is unusual across several measures"})
    return jsonable({
        "sheet": sn, "rows": len(df), "params": {"measure": pm.name if pm else None, "agg": how, "dimension": dims[0].name if dims else None, "date_column": tcol.name if tcol else None},
        "options": {"measures": [c.name for c in measures], "dimensions": [c.name for c in sp.columns if c.role == "dimension"], "date_columns": [c.name for c in sp.columns if c.role == "time"], "aggs": ["sum", "mean", "median", "min", "max", "count"]},
        "kpis": kpis[:8], "charts": charts, "pivot": pivot, "rankings": rankings, "anomalies": anomalies[:30],
        "quality": {"score": sp.quality_score, "missing_pct": sp.missing_pct, "duplicate_rows": sp.duplicate_rows, "issues": [i.__dict__ for i in sp.issues][:30]},
    })


def _rank_row(r: pd.Series, dim: str) -> dict[str, Any]:
    return {"name": str(r[dim]), "value": clean_num(r["value"]), "share_pct": clean_num(r.get("share_pct")), "rank": int(r["rank"])}
