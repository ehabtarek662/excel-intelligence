"""Rule-based insight generation. Every sentence is assembled from verified
calculations and cites the calculation ids that support it."""
from __future__ import annotations

import re
from typing import Any

from .calcs import Calc
from .common import fmt_num
from .profiler import SheetProfile

NUM_RE = re.compile(r"-?\d[\d,]*\.?\d*")


def _by_id(calcs: list[Calc]) -> dict[str, Calc]:
    return {c.id: c for c in calcs}


def numbers_in(text: str) -> set[str]:
    return {m.group(0).rstrip(".,").replace(",", "") for m in NUM_RE.finditer(text)}


def allowed_numbers(calcs: list[Calc]) -> set[str]:
    out: set[str] = set()
    for c in calcs:
        out |= numbers_in(c.display) | numbers_in(c.explanation) | numbers_in(c.name)
        if isinstance(c.value, (int, float)):
            out |= {fmt_num(c.value).replace(",", ""), fmt_num(c.value, "", 0).replace(",", ""), f"{c.value:.1f}", f"{c.value:.2f}", f"{c.value:.0f}"}
        for k, v in (c.detail or {}).items():
            if isinstance(v, (int, float)):
                out |= {fmt_num(v).replace(",", ""), f"{v:.2f}", f"{v:.1f}"}
    return out


def ins(id_: str, kind: str, sheet: str, text: str, evidence: list[str], severity: str = "info") -> dict[str, Any]:
    return {"id": id_, "kind": kind, "sheet": sheet, "text": text, "evidence": evidence, "severity": severity, "source": "rules"}


def generate_insights(profiles: dict[str, SheetProfile], calcs: dict[str, list[Calc]], stats: dict[str, dict], relationships: list[dict]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for sn, sp in profiles.items():
        cl = calcs.get(sn, [])
        byid = _by_id(cl)
        st = stats.get(sn, {})
        k = 0

        def add(kind: str, text: str, ev: list[str], sev: str = "info") -> None:
            nonlocal k
            k += 1
            out.append(ins(f"{sn}:{kind}:{k}", kind, sn, text, ev, sev))

        # --- overview finding
        add("finding", f"'{sn}' holds {sp.rows:,} records and {len(sp.columns)} columns. {sp.purpose}", [c.id for c in cl if c.category == "overview"][:1])
        # --- totals
        totals = [c for c in cl if c.category == "aggregate" and c.id.endswith(":sum")][:2]
        for c in totals:
            add("finding", f"{c.name} is {c.display}. {c.explanation.split('.')[0]}.", [c.id])
        # --- rankings
        tops = [c for c in cl if c.category == "ranking" and ":top:" in c.id]
        for c in tops[:2]:
            tab = c.detail.get("table", [])
            if tab:
                first = tab[0]
                if c.detail.get("how") == "sum" and first.get("share_pct") is not None:
                    add("finding", f"{c.detail['dimension']} '{first[c.detail['dimension']]}' leads on {c.detail['measure']} with {fmt_num(first['value'])}, {first['share_pct']:.1f}% of the total.", [c.id])
                else:
                    add("finding", f"{c.detail['dimension']} '{first[c.detail['dimension']]}' has the highest average {c.detail['measure']} ({fmt_num(first['value'])}).", [c.id])
        for c in [c for c in cl if ":top3share:" in c.id]:
            sev = "warning" if c.value is not None and c.value >= 70 else "info"
            if sev == "warning":
                add("risk", f"Concentration: the top 3 {c.columns[0]} values make up {c.display} of {c.columns[1]}. Losing one of them would hit the total hard.", [c.id], "warning")
            else:
                add("finding", f"The top 3 {c.columns[0]} values make up {c.display} of {c.columns[1]}, so the total is fairly spread out.", [c.id])
        for c in tops[:1]:
            tab = c.detail.get("table", [])
            if len(tab) >= 4 and c.detail.get("how") == "sum" and tab[-1].get("share_pct") is not None:
                last = tab[-1]
                add("opportunity", f"'{last[c.detail['dimension']]}' contributes only {last['share_pct']:.1f}% of {c.detail['measure']}. Review whether it needs support or can be deprioritised.", [c.id])
        # --- trends
        for c in [c for c in cl if c.id.endswith(":pop")]:
            m = c.detail
            word = "rose" if c.value > 0 else "fell" if c.value < 0 else "was flat"
            sev = "warning" if c.value is not None and c.value <= -10 else "info"
            add("trend", f"{m['measure']} {word} {abs(c.value):.1f}% from {m['previous_period']} ({fmt_num(m['previous'])}) to {m['latest_period']} ({fmt_num(m['latest'])}).", [c.id], sev)
            if sev == "warning":
                add("risk", f"{m['measure']} dropped {abs(c.value):.1f}% in the latest comparison. Check what changed between {m['previous_period']} and {m['latest_period']}.", [c.id], "warning")
        for c in [c for c in cl if c.id.endswith(":yoy")]:
            add("trend", f"{c.columns[1]} changed {c.value:+.1f}% versus the same period a year earlier.", [c.id])
        for c in [c for c in cl if c.id.endswith(":trend")]:
            d = c.detail
            if d.get("significant"):
                add("trend", f"The {c.columns[1]} trend is {'upward' if c.value > 0 else 'downward'}, statistically distinguishable from zero (p<0.05, R squared {d['r2']:.2f}).", [c.id])
                if c.value < 0:
                    add("risk", f"{c.columns[1]} shows a significant downward trend across the period. Look at the drivers before it continues.", [c.id], "warning")
            else:
                add("limitation", f"The {c.columns[1]} trend is not statistically significant (p>=0.05, R squared {d['r2']:.2f}); do not read a direction into it.", [c.id])
        for c in [c for c in cl if c.id.endswith(":forecast")]:
            add("trend", f"{c.explanation}", [c.id])
        # --- statistics
        for c in [c for c in cl if c.id.endswith(":outliers")][:3]:
            add("anomaly", f"{c.columns[0]} has {c.display} unusual value(s) (outside the 1.5 x IQR fences).", [c.id])
        for a in st.get("time_anomalies", [])[:3]:
            add("anomaly", f"The change into {a['period']} ({fmt_num(a['previous'])} to {fmt_num(a['value'])}) is unusually large compared with other periods (z = {a['z']:.1f}).", [c.id for c in cl if c.id.endswith(":series")][:1])
        for c in [c for c in cl if ":corr:" in c.id]:
            add("relationship", f"{c.columns[0]} and {c.columns[1]} are linked: r = {c.value:.2f}. This shows they move together, not that one causes the other.", [c.id])
        for c in [c for c in cl if c.id.endswith(":anomaly:multi")]:
            add("anomaly", f"{c.display} row(s) are unusual when several measures are considered together; they are worth a manual look.", [c.id])
        # --- domain
        for c in [c for c in cl if ":fin:margin" in c.id]:
            sev = "warning" if c.value is not None and c.value < 0 else "info"
            add("risk" if sev == "warning" else "finding", f"Profit margin is {c.display}." + (" Costs exceed revenue." if sev == "warning" else ""), [c.id], sev)
        for c in [c for c in cl if ":fin:variance" in c.id]:
            add("finding", f"Actual spending differs from budget by {c.display}.", [c.id])
        for c in [c for c in cl if ":inv:below_reorder" in c.id]:
            if c.value:
                add("risk", f"{c.display} item(s) are below their reorder level and may stock out.", [c.id], "warning")
        for c in [c for c in cl if ":cust:repeat" in c.id]:
            add("finding", f"{c.display} of customers appear more than once (retention proxy, see its limitation).", [c.id])
        # --- data quality
        if sp.duplicate_rows:
            add("risk", f"{sp.duplicate_rows:,} duplicated row(s) ({sp.duplicate_pct:.1f}%) can inflate totals. They were flagged but not removed.", [c.id for c in cl if c.category == "overview"][:1], "warning")
        if sp.missing_pct >= 10:
            add("limitation", f"{sp.missing_pct:.1f}% of all cells are empty; results on columns with many gaps are less reliable.", [c.id for c in cl if c.category == "overview"][:1])
        # --- limitations: nothing to analyse
        if not any(c.role == "measure" for c in sp.columns):
            add("limitation", f"'{sn}' has no numeric columns, so only counts and frequencies are possible; no sums or trends were computed.", [c.id for c in cl if c.category == "overview"][:1])
        elif not any(c.role == "time" for c in sp.columns):
            add("limitation", f"'{sn}' has no date column, so no time trends, growth rates or forecasts were computed.", [c.id for c in cl if c.category == "overview"][:1])
        if sp.rows < 30:
            add("limitation", f"Only {sp.rows} records: statistical results are indicative at best.", [c.id for c in cl if c.category == "overview"][:1])
        # --- questions / next steps
        wi = [i for i in out if i["sheet"] == sn]
        if any(i["kind"] == "anomaly" for i in wi):
            add("next_step", "Inspect the flagged unusual values in the Data Explorer and confirm whether they are real events or entry errors.", [])
        if sp.duplicate_rows:
            add("next_step", "Decide whether duplicated rows are legitimate repeats or should be removed before relying on totals.", [])
        if tops:
            c = tops[0]
            add("question", f"Why does {c.detail['dimension']} '{c.detail['table'][0][c.detail['dimension']]}' lead on {c.detail['measure']}? Is it volume, price, or something else in the data?" if c.detail.get("table") else f"What explains the differences between {c.detail['dimension']} values?", [c.id])
    for r in relationships:
        out.append(ins(f"rel:{r['from_sheet']}:{r['to_sheet']}", "relationship", r["from_sheet"], r["explanation"], [], "info"))
    return out


def executive_summary(profiles: dict[str, SheetProfile], insights: list[dict[str, Any]], filename: str) -> dict[str, Any]:
    rows = sum(p.rows for p in profiles.values())
    overview = f"'{filename}': {len(profiles)} worksheet(s) analysed, {rows:,} records in total."
    prio = {"risk": 0, "trend": 1, "finding": 2, "anomaly": 3, "relationship": 4}
    main = [i for i in insights if i["kind"] in prio and i["evidence"]]
    main.sort(key=lambda i: (prio[i["kind"]], i["severity"] != "warning"))
    seen_sheet: dict[str, int] = {}
    picked = []
    for i in main:
        if seen_sheet.get(i["sheet"], 0) >= 4:
            continue
        seen_sheet[i["sheet"]] = seen_sheet.get(i["sheet"], 0) + 1
        picked.append(i)
        if len(picked) >= 8:
            break
    recs = [i for i in insights if i["kind"] in ("next_step", "opportunity")][:6]
    lims = [i for i in insights if i["kind"] == "limitation"][:5]
    return {"overview": overview, "findings": picked, "recommendations": recs, "limitations": lims}
