"""Natural-language questions answered with structured operations.

A question becomes a *plan* (an op name plus validated column names). Plans are
executed by verified code over the analysis frames; no model ever runs code and
no number in an answer comes from anywhere but these operations.
A language model may help produce the plan (see ai.assistant) but the plan is
validated against the real schema before it runs.
"""
from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from .calcs import GRAIN_NAMES, agg_for, group_table, key_dimensions, measures_of, pct_change, primary_measure, primary_time, time_series
from .common import clean_num, fmt_num, jsonable
from .dashboard import build_dashboard
from .pipeline import WorkbookAnalysis
from .profiler import SEMANTIC_KEYWORDS, SheetProfile
from .stats import correlations, strength

OPS = ["total", "average", "median", "count", "max", "min", "top", "bottom", "trend", "compare_periods", "explain_change", "correlation",
       "explain_chart", "sheet_report", "flowchart", "summary", "distinct", "unknown"]
SYN = {"sales": "revenue", "income": "revenue", "turnover": "revenue", "expenses": "cost", "expense": "cost", "spending": "cost", "spend": "cost",
       "employees": "employee", "staff": "employee", "customers": "customer", "clients": "customer", "products": "product", "pay": "salary", "wages": "salary"}
MONTHS = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"])}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
STOP = {"the", "a", "an", "of", "in", "on", "by", "for", "to", "me", "is", "are", "what", "which", "show", "how", "much", "many", "was", "were", "and", "or", "with", "per", "each", "all", "this", "that", "my", "our", "from", "total", "average", "highest", "lowest", "best", "worst", "top", "bottom"}


def _tokens(text: str) -> list[str]:
    toks = re.findall(r"[a-z0-9\u0600-\u06FF]+", text.lower())
    out = []
    for t in toks:
        t = SYN.get(t, t)
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        out.append(t)
    return out


def _col_score(name: str, q_tokens: set[str]) -> float:
    ct = {t for t in _tokens(name) if t not in STOP}
    if not ct:
        return 0.0
    inter = ct & q_tokens
    if not inter:
        return 0.0
    return len(inter) / len(ct) + 0.1 * len(inter)


def _pick_sheet(an: WorkbookAnalysis, question: str, hint: str | None) -> str:
    if hint and hint in an.profiles:
        return hint
    ql = question.lower()
    for s in an.profiles:
        if s.lower() in ql:
            return s
    qt = set(_tokens(question)) - STOP
    best, bs = next(iter(an.profiles)), -1.0
    for s, sp in an.profiles.items():
        pmx = primary_measure(sp)
        sc = sum(_col_score(c.name, qt) for c in sp.columns) + 0.05 * (len(sp.columns) > 0) + 0.00001 * sp.rows
        if pmx is not None and pmx.semantic in ("revenue", "amount", "profit", "salary") and not any(_col_score(c.name, qt) > 0 for c in measures_of(sp)):
            sc += 0.6
        if any(_col_score(c.name, qt) > 0 for c in sp.columns):
            sc += min(1.0, sp.rows / 5000)
        if sc > bs:
            best, bs = s, sc
    return best


def _pick_cols(sp: SheetProfile, question: str) -> tuple[str | None, str | None]:
    qt = set(_tokens(question)) - STOP
    meas = measures_of(sp)
    dims = [c for c in sp.columns if c.role in ("dimension", "identifier", "text")]
    def best(cands):
        sc = [(_col_score(c.name, qt), c) for c in cands]
        sc = [x for x in sc if x[0] > 0]
        if sc:
            return max(sc, key=lambda x: x[0])[1].name
        return None
    m = best(meas)
    if m is None:
        for t in qt:
            for sem, kws in SEMANTIC_KEYWORDS.items():
                if t == sem or any(t == k or (len(t) > 3 and t in k) for k in kws):
                    c = next((c for c in meas if c.semantic == sem), None)
                    if c is not None:
                        m = c.name
                        break
            if m:
                break
    d = best(dims)
    return m, d


def parse_question(an: WorkbookAnalysis, question: str, sheet_hint: str | None = None) -> dict[str, Any]:
    q = question.strip()
    ql = q.lower()
    sheet = _pick_sheet(an, q, sheet_hint)
    sp = an.profiles[sheet]
    measure, dim = _pick_cols(sp, q)
    n = None
    mn = re.search(r"\b(?:top|bottom|best|worst|first|last)\s+(\d+)\b", ql)
    if mn:
        n = int(mn.group(1))
    plan: dict[str, Any] = {"sheet": sheet, "measure": measure, "dimension": dim, "n": n, "question": q}
    has = lambda *ws: any(re.search(rf"\b{w}", ql) for w in ws)  # noqa: E731
    if has("flowchart", "flow chart", "diagram", "workflow", "process flow", "decision tree", "org chart", "sankey", "relationship between (these )?(sheet|worksheet)"):
        plan["op"] = "flowchart"
    elif has("explain (this|the) chart", "explain chart", "what does (this|the) chart"):
        plan["op"] = "explain_chart"
    elif has("report") and has("detailed", "full", "complete", "generate", "write", "about"):
        plan["op"] = "sheet_report"
    elif has("why") and has("increase", "decrease", "drop", "rise", "fall", "grow", "declin", "change", "higher", "lower", "up", "down", "jump", "spike"):
        plan["op"] = "explain_change"
    elif has("percentage change", "percent change", "% change", "change between", "growth between", "difference between", "compare", "vs", "versus"):
        plan["op"] = "compare_periods"
        plan["periods"] = _find_periods(q)
    elif has("trend", "monthly", "over time", "by month", "per month", "weekly", "daily", "yearly", "quarterly", "timeline"):
        plan["op"] = "trend"
    elif has("correlat", "relationship between", "related to", "associated"):
        plan["op"] = "correlation"
    elif has("distinct", "unique", "different"):
        plan["op"] = "distinct"
    elif has("bottom", "worst", "lowest", "least", "weakest", "underperform"):
        plan["op"] = "bottom" if dim else "min"
    elif has("top", "best", "highest", "most", "largest", "biggest", "leading", "greatest", "performed best", "perform best", "strongest", "rank"):
        plan["op"] = "top" if dim else "max"
    elif has("average", "mean", "avg", "typical"):
        plan["op"] = "average"
    elif has("median"):
        plan["op"] = "median"
    elif has("how many", "count", "number of"):
        plan["op"] = "count"
    elif has("maximum", "max", "peak"):
        plan["op"] = "max"
    elif has("minimum", "min"):
        plan["op"] = "min"
    elif has("total", "sum", "how much", "what is the"):
        plan["op"] = "total"
    elif has("summar", "overview", "tell me about", "insight"):
        plan["op"] = "summary"
    else:
        plan["op"] = "summary" if re.search(r"summar|overview|everything|workbook|file", ql) else ("total" if measure else "unknown")
    if plan["op"] in ("total", "average", "median", "max", "min") and not measure:
        plan["op"] = "unknown"
    return plan


def validate_plan(an: WorkbookAnalysis, plan: dict[str, Any]) -> dict[str, Any]:
    """Make sure a (possibly model-written) plan only references real sheets/columns/ops."""
    p = {k: plan.get(k) for k in ("op", "sheet", "measure", "dimension", "n", "periods", "question", "prompt", "chart_id")}
    if p["op"] not in OPS:
        raise ValueError(f"Unknown operation '{p['op']}'.")
    if p["sheet"] not in an.profiles:
        p["sheet"] = next(iter(an.profiles))
    sp = an.profiles[p["sheet"]]
    if p["measure"] is not None and not (sp.col(p["measure"]) and sp.col(p["measure"]).role == "measure"):
        p["measure"] = None
    if p["dimension"] is not None and sp.col(p["dimension"]) is None:
        p["dimension"] = None
    try:
        p["n"] = max(1, min(50, int(p["n"]))) if p["n"] else None
    except (TypeError, ValueError):
        p["n"] = None
    return p


def _find_periods(text: str) -> list[dict[str, Any]]:
    found = []
    ql = text.lower()
    for m in re.finditer(r"\b(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\.?\s*(\d{4})\b", ql):
        mo = MONTHS[m.group(1)[:3] if m.group(1) not in MONTHS else m.group(1)]
        start = pd.Timestamp(int(m.group(2)), mo, 1)
        found.append({"start": start.isoformat(), "end": (start + pd.offsets.MonthEnd(0) + pd.Timedelta(days=1)).isoformat(), "label": start.strftime("%B %Y"), "pos": m.start()})
    for m in re.finditer(r"\b(\d{4})-(\d{2})\b", ql):
        start = pd.Timestamp(int(m.group(1)), int(m.group(2)), 1)
        found.append({"start": start.isoformat(), "end": (start + pd.offsets.MonthEnd(0) + pd.Timedelta(days=1)).isoformat(), "label": start.strftime("%B %Y"), "pos": m.start()})
    for m in re.finditer(r"\bq([1-4])\s*(\d{4})\b", ql):
        start = pd.Timestamp(int(m.group(2)), (int(m.group(1)) - 1) * 3 + 1, 1)
        found.append({"start": start.isoformat(), "end": (start + pd.DateOffset(months=3)).isoformat(), "label": f"Q{m.group(1)} {m.group(2)}", "pos": m.start()})
    if not found:
        for m in re.finditer(r"\b(20\d{2}|19\d{2})\b", ql):
            start = pd.Timestamp(int(m.group(1)), 1, 1)
            found.append({"start": start.isoformat(), "end": (start + pd.DateOffset(years=1)).isoformat(), "label": m.group(1), "pos": m.start()})
    found.sort(key=lambda x: x["pos"])
    return found[:2]


def _agg(s: pd.Series, how: str) -> float:
    s = s.dropna()
    if not len(s):
        return float("nan")
    return float(getattr(s, {"total": "sum", "average": "mean"}.get(how, how))())


def _result(answer: str, plan: dict, table: list[dict] | None = None, chart: dict | None = None, evidence: list[str] | None = None, limitations: list[str] | None = None, flow: dict | None = None) -> dict[str, Any]:
    return jsonable({"answer": answer, "plan": plan, "table": table, "chart": chart, "evidence": evidence or [], "limitations": limitations or [], "flow": flow, "source": "engine"})


def execute_plan(an: WorkbookAnalysis, plan: dict[str, Any], sheet_flow=None) -> dict[str, Any]:
    plan = validate_plan(an, plan)
    op, sheet = plan["op"], plan["sheet"]
    sp, df = an.profiles[sheet], an.frames[sheet]
    mname, dname = plan["measure"], plan["dimension"]
    calcs = an.calcs.get(sheet, [])
    pm = sp.col(mname) if mname else primary_measure(sp)
    note = []
    if mname is None and op in ("total", "average", "median", "max", "min", "top", "bottom", "trend", "compare_periods", "explain_change") and pm is not None:
        note.append(f"No column was named in the question, so I used '{pm.name}', the main numeric column of '{sheet}'.")
    if len(df) == 0:
        return _result("There are no rows left after the current filters, so there is nothing to calculate.", plan)
    if op == "unknown":
        cols = ", ".join(c.name for c in sp.columns[:14])
        return _result(f"I could not match that question to the data. I only answer from the uploaded workbook. '{sheet}' has these columns: {cols}. Try: 'What is the total {pm.name if pm else 'amount'}?', 'Which {dname or 'category'} is highest?', or 'Show the monthly trend'.", plan, limitations=["Question not mapped to any column"])
    if op == "summary":
        sm = an.summary
        lines = [sm["overview"]] + [i["text"] for i in sm["findings"][:5]]
        return _result(" ".join(lines), plan, evidence=[e for i in sm["findings"][:5] for e in i["evidence"]], limitations=[i["text"] for i in sm["limitations"][:3]])
    if op in ("total", "average", "median", "max", "min"):
        if pm is None:
            return _result(f"'{sheet}' has no numeric column to calculate on. It has {len(df):,} rows.", plan, limitations=["No numeric column"])
        s = df[pm.name].dropna()
        unit = "%" if pm.dtype == "percentage" else ""
        how = op
        if op == "total" and not pm.additive:
            how = "average"
            note.append(f"'{pm.name}' is not something that should be added up (it is a price, rate or score), so I gave the average instead.")
        v = _agg(s, how)
        word = {"total": "total", "average": "average", "median": "median", "max": "highest value", "min": "lowest value"}[how]
        ev = [c.id for c in calcs if c.id.startswith(f"{sheet.lower().replace(' ', '_')}:{re.sub(r'[^a-z0-9]+', '_', pm.name.lower()).strip('_')}:") and c.id.split(':')[-1] in {"total": "sum", "average": "mean", "median": "median", "max": "max", "min": "min"}.get(how, "")]
        ans = f"The {word} of {pm.name} in '{sheet}' is {fmt_num(v, unit)} (based on {len(s):,} values{', ' + str(pm.missing) + ' empty' if pm.missing else ''})."
        if dname and op in ("total", "average"):
            gt = group_table(df, dname, pm.name, "sum" if how == "total" else "mean", top=10)
            tab = [{dname: str(r[dname]), "value": clean_num(r["value"]), "share_pct": clean_num(r.get("share_pct"))} for _, r in gt.iterrows()]
            return _result(ans + f" Broken down by {dname}:", plan, tab, {"type": "bar", "x": dname, "y": "value"}, ev, note)
        return _result(ans, plan, evidence=ev, limitations=note)
    if op == "count":
        if dname and df[dname].nunique() == len(df[dname].dropna()):
            return _result(f"'{sheet}' has {len(df):,} records, each with a different {dname}.", plan, evidence=[c.id for c in calcs if c.id.endswith(":rows")])
        if dname:
            vc = df[dname].dropna().astype(str).value_counts().head(10)
            tab = [{dname: k, "records": int(v)} for k, v in vc.items()]
            return _result(f"'{sheet}' has {len(df):,} records. By {dname}, the most common is '{vc.index[0]}' with {int(vc.iloc[0]):,}.", plan, tab, {"type": "bar", "x": dname, "y": "records"})
        return _result(f"'{sheet}' has {len(df):,} records and {len(sp.columns)} columns.", plan, evidence=[c.id for c in calcs if c.id.endswith(":rows")])
    if op == "distinct":
        c = sp.col(dname) if dname else None
        if c is None:
            return _result(f"Tell me which column to count distinct values in. Columns: {', '.join(x.name for x in sp.columns[:15])}.", plan)
        return _result(f"'{c.name}' has {int(df[c.name].nunique())} distinct values in {len(df):,} rows.", plan)
    if op in ("top", "bottom"):
        if dname is None:
            dims = key_dimensions(sp, 1)
            if not dims:
                return _result(f"'{sheet}' has no category column to rank.", plan)
            dname = dims[0].name
            note.append(f"No category column was named, so I ranked by '{dname}'.")
        how = agg_for(pm) if pm else "count"
        gt = group_table(df, dname, pm.name if pm else None, how)
        n = plan["n"] or (1 if re.search(r"\b(which|who|what)\b", plan.get("question", "").lower()) and not re.search(r"\b(top|bottom|\d+)\b", plan.get("question", "").lower()) else 5)
        sel = gt.head(n) if op == "top" else gt.tail(n).iloc[::-1]
        what = pm.name if pm else "records"
        tab = [{"rank": int(r["rank"]), dname: str(r[dname]), "value": clean_num(r["value"]), "share_pct": clean_num(r.get("share_pct"))} for _, r in sel.iterrows()]
        first = sel.iloc[0]
        verb = "highest" if op == "top" else "lowest"
        ans = f"By {'total' if how == 'sum' else 'average'} {what}, {dname} '{first[dname]}' is {verb} with {fmt_num(first['value'])}"
        if how == "sum" and "share_pct" in gt:
            ans += f" ({first['share_pct']:.1f}% of the total)"
        ans += f". Showing {len(sel)} of {len(gt)} {dname} values."
        return _result(ans, plan, tab, {"type": "bar", "x": dname, "y": "value"}, [c.id for c in calcs if (":top:" if op == "top" else ":bottom:") in c.id and c.columns[:1] == [dname]], note)
    if op in ("trend", "compare_periods", "explain_change"):
        t = primary_time(sp)
        if pm is None or t is None:
            return _result(f"'{sheet}' needs both a date column and a numeric column for time analysis; "
                           + ("no date column was detected." if t is None else "no numeric column was detected."), plan, limitations=["Insufficient data for time analysis"])
        how = agg_for(pm)
        ts, grain = time_series(df, t.name, pm.name, how)
        gname = GRAIN_NAMES[grain][0]
        if len(ts) < 2:
            return _result(f"Only one {gname} of data exists, so no trend can be shown.", plan)
        if op == "trend":
            tab = [{"period": r.period, "value": clean_num(r.value), "records": int(r.count)} for r in ts.itertuples()]
            first, last = ts.iloc[0], ts.iloc[-1]
            comp = ts[ts.coverage >= 0.9]
            ans = f"{'Total' if how == 'sum' else 'Average'} {pm.name} by {gname}: {len(ts)} {gname}s from {first.period} to {last.period}. "
            if len(comp) >= 2:
                ch = pct_change(comp.value.iloc[-1], comp.value.iloc[-2])
                if ch is not None:
                    ans += f"The latest complete {gname} ({comp.period.iloc[-1]}) is {fmt_num(comp.value.iloc[-1])}, {ch:+.1f}% versus {comp.period.iloc[-2]}. "
            peak = ts.loc[ts.value.idxmax()]
            ans += f"The peak was {peak.period} ({fmt_num(peak.value)})."
            lim = list(note)
            if ts.iloc[-1].coverage < 0.9:
                lim.append(f"The last {gname} ({last.period}) is only partly covered by the data.")
            return _result(ans, plan, tab, {"type": "line", "x": "period", "y": "value"}, [c.id for c in calcs if c.id.endswith(":series") and c.detail.get("measure") == pm.name], lim)
        if op == "compare_periods":
            periods = plan.get("periods") or []
            dcol = df[t.name]
            if len(periods) < 2:
                comp = ts[ts.coverage >= 0.9]
                if len(comp) >= 2:
                    a, b = comp.iloc[-2], comp.iloc[-1]
                    ch = pct_change(b.value, a.value)
                    return _result(f"No two periods were named, so I compared the last two complete {gname}s. {pm.name} went from {fmt_num(a.value)} ({a.period}) to {fmt_num(b.value)} ({b.period}): {ch:+.1f}%." if ch is not None else f"Cannot compute a percentage change from {fmt_num(a.value)}.", plan,
                                   [{"period": a.period, "value": clean_num(a.value)}, {"period": b.period, "value": clean_num(b.value)}], limitations=note)
                return _result("I need two periods to compare, for example 'between January 2025 and February 2025'.", plan)
            vals = []
            for p in periods[:2]:
                sub = df[(dcol >= pd.Timestamp(p["start"])) & (dcol < pd.Timestamp(p["end"]))]
                vals.append((p["label"], _agg(sub[pm.name], "sum" if how == "sum" else "mean"), len(sub)))
            (l1, v1, n1), (l2, v2, n2) = vals
            if n1 == 0 or n2 == 0:
                empty = l1 if n1 == 0 else l2
                return _result(f"There is no data for {empty}, so the comparison cannot be made. The data runs from {dcol.min().date()} to {dcol.max().date()}.", plan)
            ch = pct_change(v2, v1)
            ans = f"{'Total' if how == 'sum' else 'Average'} {pm.name} was {fmt_num(v1)} in {l1} ({n1:,} rows) and {fmt_num(v2)} in {l2} ({n2:,} rows)"
            ans += f": a change of {ch:+.1f}%." if ch is not None else ". The percentage change cannot be computed because the first value is zero."
            return _result(ans, plan, [{"period": l1, "value": v1, "records": n1}, {"period": l2, "value": v2, "records": n2}], {"type": "bar", "x": "period", "y": "value"}, limitations=note)
        # explain_change
        comp = ts[ts.coverage >= 0.9]
        if len(comp) < 2:
            return _result("There are not enough complete periods to explain a change.", plan)
        a, b = comp.iloc[-2], comp.iloc[-1]
        ch = pct_change(b.value, a.value)
        direction = "increased" if b.value >= a.value else "decreased"
        ans = f"{pm.name} {direction} from {fmt_num(a.value)} in {a.period} to {fmt_num(b.value)} in {b.period}" + (f" ({ch:+.1f}%). " if ch is not None else ". ")
        dims = [sp.col(dname)] if dname and sp.col(dname) else key_dimensions(sp, 3)
        tab, parts = [], []
        d0, d1 = pd.Timestamp(a.start), pd.Timestamp(b.start)
        da = df[(df[t.name] >= d0) & (df[t.name] <= pd.Timestamp(a.end) + pd.Timedelta(days=1))]
        db = df[(df[t.name] >= d1) & (df[t.name] <= pd.Timestamp(b.end) + pd.Timedelta(days=1))]
        for d in dims:
            if d is None or d.name == pm.name:
                continue
            ga = da.groupby(d.name)[pm.name].agg("sum" if how == "sum" else "mean")
            gb = db.groupby(d.name)[pm.name].agg("sum" if how == "sum" else "mean")
            diff = gb.sub(ga, fill_value=0).sort_values(key=lambda x: -abs(x))
            for k, v in diff.head(3).items():
                tab.append({"dimension": d.name, "value": str(k), "change": clean_num(v), f"{a.period}": clean_num(ga.get(k, 0)), f"{b.period}": clean_num(gb.get(k, 0))})
            if len(diff):
                k0 = diff.index[0]
                parts.append(f"by {d.name}, '{k0}' moved the most ({fmt_num(diff.iloc[0])})")
        if parts:
            ans += "The biggest contributions: " + "; ".join(parts) + ". "
        ans += "This shows where the change happened, not why it happened; the data alone cannot establish causes."
        return _result(ans, plan, tab, evidence=[c.id for c in calcs if c.id.endswith(":pop") and c.detail.get("measure") == pm.name], limitations=note + ["Descriptive breakdown only: no causal claim."])
    if op == "correlation":
        ms = [c.name for c in measures_of(sp)]
        cor = correlations(df, ms)
        if mname and dname is None:
            cor = [x for x in cor if mname in (x["a"], x["b"])]
        if not cor:
            return _result("There are not enough numeric columns with enough data to measure correlation.", plan)
        tab = [{"a": x["a"], "b": x["b"], "r": x["r"], "strength": strength(x["r"]), "n": x["n"]} for x in cor[:8]]
        x = cor[0]
        return _result(f"The strongest relationship is between {x['a']} and {x['b']}: r = {x['r']:.2f}, {strength(x['r'])} ({'positive' if x['r'] > 0 else 'negative'}, n = {x['n']}). Correlation does not show that one causes the other.", plan, tab, limitations=["Correlation is not causation"])
    if op == "explain_chart":
        dash = build_dashboard(sp, df, calcs, an.stats.get(sheet, {}))
        charts = dash["charts"]
        ql = plan.get("question", "").lower()
        cid = plan.get("chart_id")
        if not cid and re.search(r"month|trend|over time|weekly|daily|timeline|time", ql):
            cid = "trend"
        ch = next((c for c in charts if c["id"] == cid), None) or max(charts, key=lambda c: sum(1 for w in re.findall(r"\w+", c["title"].lower()) if w in ql), default=None) if charts else None
        if ch is None:
            return _result("There are no charts for this sheet yet.", plan)
        return _result(explain_chart(ch), plan)
    if op == "sheet_report":
        lines = [f"Report for '{sheet}'.", sp.purpose, f"Data quality score {sp.quality_score:.0f}/100 ({sp.missing_pct:.1f}% empty cells, {sp.duplicate_rows} duplicate rows)."]
        ins = [i for i in an.insights if i["sheet"] == sheet and i["kind"] in ("finding", "trend", "risk", "anomaly", "relationship", "limitation")]
        lines += [i["text"] for i in ins[:12]]
        recs = [i["text"] for i in an.insights if i["sheet"] == sheet and i["kind"] in ("next_step", "opportunity")][:4]
        if recs:
            lines.append("Suggested next steps: " + " ".join(recs))
        lines.append("Use Reports > Export to get the full Excel workbook with formulas and charts.")
        return _result("\n".join(lines), plan, evidence=[e for i in ins[:12] for e in i["evidence"]])
    if op == "flowchart":
        if sheet_flow is None:
            return _result("Flowchart generation is available in the Flowcharts section.", plan)
        fl = sheet_flow(an, plan.get("question", ""), sheet)
        return _result(fl.get("description", "Flowchart generated."), plan, flow=fl, limitations=fl.get("notes", []))
    return _result("I could not map that question to a calculation.", plan)


def explain_chart(ch: dict[str, Any]) -> str:
    """Plain-language description derived only from the chart's own data."""
    t, d = ch["type"], ch["data"]
    title = ch["title"]
    if t in ("line", "area") and d.get("series"):
        v = [x for x in d["series"][0]["values"] if x is not None]
        cats = d["categories"]
        if len(v) >= 2:
            i_max, i_min = int(np.argmax(v)), int(np.argmin(v))
            ch_ = pct_change(v[-1], v[0])
            s = f"'{title}' shows {len(v)} points from {cats[0]} to {cats[-1]}. It starts at {fmt_num(v[0])} and ends at {fmt_num(v[-1])}"
            s += f" ({ch_:+.1f}% overall)." if ch_ is not None else "."
            s += f" The highest point is {cats[i_max]} ({fmt_num(v[i_max])}) and the lowest is {cats[i_min]} ({fmt_num(v[i_min])})."
            if any(c < 0.9 for c in d.get("coverage", [])):
                s += " The last period is only partly covered, so a drop there may just be missing days."
            return s
    if t in ("bar", "donut", "pie", "treemap") and d.get("items"):
        items = d["items"]
        tot = sum(i["value"] for i in items if i["value"] is not None)
        top = items[0]
        s = f"'{title}' compares {len(items)} groups. '{top['name']}' is largest at {fmt_num(top['value'])}"
        if tot:
            s += f" ({top['value'] / tot * 100:.1f}% of what is shown)"
        s += f"; '{items[-1]['name']}' is smallest at {fmt_num(items[-1]['value'])}."
        return s
    if t == "histogram":
        bins = d["bins"]
        mx = max(bins, key=lambda b: b["count"])
        return f"'{title}' groups values into {len(bins)} ranges. Most values (count {mx['count']}) fall between {fmt_num(mx['from'])} and {fmt_num(mx['to'])}. The mean is {fmt_num(d['mean'])} and the median is {fmt_num(d['median'])}; when they differ a lot, a few extreme values pull the average."
    if t == "scatter":
        return f"'{title}' plots each row as a point. The correlation is r = {d['r']:.2f} ({strength(d['r'])}, n = {d['n']}). Points rising together mean the two move together; it does not prove one drives the other."
    if t == "heatmap":
        pairs = [(d["labels"][i], d["labels"][j], v) for i, j, v in d["cells"] if i < j and v is not None]
        if pairs:
            a, b, v = max(pairs, key=lambda x: abs(x[2]))
            return f"'{title}' shows how strongly each pair of numeric columns moves together (red negative, blue positive). The strongest pair is {a} and {b} (r = {v:.2f})."
    if t == "box":
        names = ", ".join(b["name"] for b in d["boxes"])
        return f"'{title}' shows, for each of {names}, the middle half of the values as a box, the median as a line, and unusually high or low values as dots."
    if t == "waterfall":
        return f"'{title}' shows how each step adds to or subtracts from the running value, from {fmt_num(d.get('start'))} to {fmt_num(d.get('end'))}."
    if t == "stacked":
        return f"'{title}' splits each bar into {len(d['series'])} parts so you can see both the total and what it is made of."
    return f"'{title}': {ch.get('description', '')}"


def ask(an: WorkbookAnalysis, question: str, sheet_hint: str | None = None, sheet_flow=None, plan_override: dict | None = None) -> dict[str, Any]:
    plan = plan_override or parse_question(an, question, sheet_hint)
    plan.setdefault("question", question)
    return execute_plan(an, plan, sheet_flow)
