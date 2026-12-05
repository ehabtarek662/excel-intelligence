"""Diagram generation (React Flow graphs and Sankey data) from data or from the
user's own description. Nothing is invented: every node and edge comes from the
uploaded data or from words the user wrote."""
from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from .calcs import key_dimensions, measures_of, primary_measure, primary_time
from .common import clean_num, fmt_num
from .pipeline import WorkbookAnalysis
from .profiler import ID_NAME

KINDS = ["sheet_relationships", "process", "sankey", "org", "decision_tree", "steps"]


def _node(id_: str, label: str, type_: str = "default", **data: Any) -> dict[str, Any]:
    return {"id": id_, "label": label, "type": type_, "data": data}


def _edge(a: str, b: str, label: str = "", **data: Any) -> dict[str, Any]:
    return {"id": f"{a}->{b}", "source": a, "target": b, "label": label, "data": data}


def generate_flow(an: WorkbookAnalysis, prompt: str, sheet: str | None = None, kind: str | None = None) -> dict[str, Any]:
    ql = (prompt or "").lower()
    if kind is None:
        if re.search(r"relationship|dependenc|between (the )?(sheet|worksheet|table)|data model|how .* (sheets|tables)", ql):
            kind = "sheet_relationships"
        elif re.search(r"org|hierarch|report(s)? to|manager", ql):
            kind = "org"
        elif "decision tree" in ql or "classif" in ql:
            kind = "decision_tree"
        elif "sankey" in ql:
            kind = "sankey"
        elif re.search(r"->|→|\bthen\b|\bfrom .+ to .+|steps?:|process|workflow|flow", ql):
            kind = "process" if _process_log(an, sheet) and not re.search(r"->|→|\bthen\b|\bfrom .+ to .+", ql) else "steps"
        else:
            kind = "sheet_relationships"
    fn = {"sheet_relationships": _relationships, "process": _process, "sankey": _sankey, "org": _org, "decision_tree": _tree, "steps": _steps}[kind]
    out = fn(an, prompt, sheet)
    out.setdefault("notes", [])
    out["kind"] = kind
    return out


def _unsupported(kind: str, why: str, hint: str) -> dict[str, Any]:
    return {"kind": kind, "nodes": [], "edges": [], "description": f"I could not build this diagram from the data: {why}", "notes": [hint], "supported": False}


# ---------------------------------------------------------------- relationships
def _relationships(an: WorkbookAnalysis, prompt: str, sheet: str | None) -> dict[str, Any]:
    nodes = [_node(s, s, "sheet", rows=sp.rows, columns=len(sp.columns), domain=sp.domain, keys=[k for k in sp.primary_keys[:1]]) for s, sp in an.profiles.items()]
    edges = [_edge(r["from_sheet"], r["to_sheet"], f"{r['from_column']} = {r['to_column']} ({r['kind']})", confidence=r["confidence"]) for r in an.relationships]
    desc = f"{len(nodes)} worksheet(s) and {len(edges)} detected relationship(s)." if edges else "These worksheets share no detected key columns, so no links are drawn."
    notes = ["Edges are inferred from matching values (at least 80% overlap). Confirm they match how you use the data."] if edges else ["Only worksheets that share key-like values (IDs, codes, names) can be linked."]
    return {"nodes": nodes, "edges": edges, "description": desc, "notes": notes, "supported": True, "supported_by": "value overlap between columns of different worksheets"}


# ---------------------------------------------------------------- process / event log
def _process_log(an: WorkbookAnalysis, sheet: str | None) -> dict[str, Any] | None:
    for s, sp in ([(sheet, an.profiles[sheet])] if sheet in an.profiles else []) + list(an.profiles.items()):
        act = next((c for c in sp.columns if c.role == "dimension" and 2 <= c.distinct <= 30 and re.search(r"activity|step|stage|status|state|phase|event|task|مرحلة|حالة", c.name, re.I)), None)
        case = next((c for c in sp.columns if c.role in ("identifier", "dimension", "text") and c is not act and re.search(r"case|order|ticket|request|id|project|invoice|رقم", c.name, re.I) and 2 <= c.distinct < sp.rows), None)
        t = primary_time(sp)
        if act and case and t is not None:
            return {"sheet": s, "activity": act.name, "case": case.name, "time": t.name}
    return None


def _process(an: WorkbookAnalysis, prompt: str, sheet: str | None) -> dict[str, Any]:
    spec = _process_log(an, sheet)
    if not spec:
        return _unsupported("process", "no sheet has a case ID, an activity/status column and a date column together (an event log).", "Describe the steps yourself, for example 'Order received -> Packed -> Shipped -> Delivered', or add a log sheet.")
    df = an.frames[spec["sheet"]][[spec["case"], spec["activity"], spec["time"]]].dropna().sort_values([spec["case"], spec["time"]])
    df["next"] = df.groupby(spec["case"])[spec["activity"]].shift(-1)
    df["next_t"] = df.groupby(spec["case"])[spec["time"]].shift(-1)
    pairs = df.dropna(subset=["next"])
    pairs = pairs[pairs[spec["activity"]] != pairs["next"]]
    if pairs.empty:
        return _unsupported("process", "each case has only one activity, so there are no transitions.", "Check that the case column repeats across rows.")
    pairs = pairs.assign(dur=(pairs["next_t"] - pairs[spec["time"]]).dt.total_seconds() / 3600)
    g = pairs.groupby([spec["activity"], "next"]).agg(n=("dur", "size"), median_h=("dur", "median")).reset_index()
    counts = df[spec["activity"]].value_counts()
    first = df.groupby(spec["case"])[spec["activity"]].first().value_counts()
    nodes = [_node(str(a), f"{a}", "step", count=int(c), starts=int(first.get(a, 0))) for a, c in counts.items()]
    edges = [_edge(str(r[spec["activity"]]), str(r["next"]), f"{int(r.n)} cases" + (f", median {fmt_num(r.median_h)} h" if pd.notna(r.median_h) else ""), count=int(r.n)) for r in g.itertuples(index=False) if True]
    # drop very rare edges to keep it readable (still reported)
    big = sorted(edges, key=lambda e: -e["data"]["count"])
    edges = big[:60]
    return {"nodes": nodes, "edges": edges, "supported": True, "supported_by": f"'{spec['sheet']}': cases = {spec['case']}, steps = {spec['activity']}, order = {spec['time']}",
            "description": f"Process map from '{spec['sheet']}': {len(nodes)} step(s), {len(edges)} observed transition(s) across {df[spec['case']].nunique():,} case(s). Arrow labels show how many cases moved that way and the median time.",
            "notes": ["Transitions are the order of rows by date within each case. Steps are not assumed to be in a fixed sequence."]}


# ---------------------------------------------------------------- sankey
def _flow_pair(an: WorkbookAnalysis, prompt: str, sheet: str | None):
    sheets = ([sheet] if sheet in an.profiles else []) + list(an.profiles)
    for s in sheets:
        sp = an.profiles[s]
        fr = next((c for c in sp.columns if c.role == "dimension" and re.search(r"^(from|source|origin|previous|prev|src|start)\b|from|source|origin", c.name, re.I)), None)
        to = next((c for c in sp.columns if c.role == "dimension" and c is not fr and re.search(r"^(to|target|destination|next|dest|dst|end)\b|target|destination", c.name, re.I)), None)
        if fr and to:
            return s, fr.name, to.name
    ql = prompt.lower()
    for s in sheets:
        sp = an.profiles[s]
        named = [c for c in sp.columns if c.role == "dimension" and 2 <= c.distinct <= 25 and re.search(rf"\b{re.escape(c.name.lower())}\b", ql)]
        if len(named) >= 2:
            named.sort(key=lambda c: ql.find(c.name.lower()))
            return s, named[0].name, named[1].name
    return None


def _sankey(an: WorkbookAnalysis, prompt: str, sheet: str | None) -> dict[str, Any]:
    pair = _flow_pair(an, prompt, sheet)
    if not pair:
        return _unsupported("sankey", "no pair of columns looks like a 'from' and 'to' (or you did not name two category columns).", "Name two category columns, for example 'sankey from Region to Product', or include From/To columns.")
    s, a, b = pair
    sp = an.profiles[s]
    df = an.frames[s][[a, b]].dropna()
    meas = primary_measure(sp)
    if meas is not None and meas.name not in (a, b):
        df = an.frames[s][[a, b, meas.name]].dropna()
        g = df.groupby([a, b])[meas.name].sum().reset_index(name="value")
        what = f"total {meas.name}" if meas.additive else "rows"
        if not meas.additive:
            g = df.groupby([a, b]).size().reset_index(name="value")
    else:
        g = df.groupby([a, b]).size().reset_index(name="value")
        what = "rows"
    g = g[g["value"] > 0].sort_values("value", ascending=False).head(80)
    left = [f"{a}: {x}" for x in g[a].astype(str).unique()]
    right = [f"{b}: {x}" for x in g[b].astype(str).unique()]
    nodes = [{"name": n} for n in left + [r for r in right if r not in left]]
    links = [{"source": f"{a}: {r[a]}", "target": f"{b}: {r[b]}", "value": clean_num(r["value"])} for _, r in g.iterrows()]
    rf_nodes = [_node(n["name"], n["name"], "step") for n in nodes]
    rf_edges = [_edge(l["source"], l["target"], fmt_num(l["value"]), value=l["value"]) for l in links]
    return {"nodes": rf_nodes, "edges": rf_edges, "sankey": {"nodes": nodes, "links": links}, "supported": True, "supported_by": f"'{s}': {a} -> {b}, measured as {what}",
            "description": f"Flow from {a} to {b} in '{s}' measured as {what}: {len(links)} connection(s).", "notes": ["Link width is the aggregated value for each pair of categories. It shows co-occurrence in the same row, not a time sequence unless the columns are From/To."]}


# ---------------------------------------------------------------- org chart
def _org(an: WorkbookAnalysis, prompt: str, sheet: str | None) -> dict[str, Any]:
    sheets = ([sheet] if sheet in an.profiles else []) + list(an.profiles)
    for s in sheets:
        sp = an.profiles[s]
        mgr = next((c for c in sp.columns if c.role in ("dimension", "identifier", "text") and re.search(r"manager|supervisor|reports?[ _]?to|boss|lead|مدير", c.name, re.I)), None)
        emp = next((c for c in sp.columns if c is not mgr and c.role in ("identifier", "dimension", "text") and (c.semantic == "employee" or re.search(r"name|employee|staff|id", c.name, re.I)) and c.distinct >= sp.rows * 0.9), None)
        if mgr and emp:
            df = an.frames[s][[emp.name, mgr.name]].dropna(subset=[emp.name]).drop_duplicates(subset=[emp.name])
            names = set(df[emp.name].astype(str))
            nodes = {str(e): _node(str(e), str(e), "person") for e in df[emp.name]}
            edges = []
            for e, m in zip(df[emp.name].astype(str), df[mgr.name]):
                if pd.isna(m) or str(m) == e:
                    continue
                m = str(m)
                if m not in nodes:
                    nodes[m] = _node(m, m, "person", external=True)
                edges.append(_edge(m, e, ""))
            if len(nodes) > 200:
                return _unsupported("org", f"{len(nodes)} people is too many to draw legibly.", "Filter to one department first.")
            return {"nodes": list(nodes.values()), "edges": edges, "supported": True, "supported_by": f"'{s}': {emp.name} reports to {mgr.name}",
                    "description": f"Reporting lines from '{s}': {len(nodes)} people, {len(edges)} reporting link(s).", "notes": ["People that appear only as managers (not in the list) are drawn too."] if any(n["data"].get("external") for n in nodes.values()) else []}
    return _unsupported("org", "no sheet has both an employee column and a manager / reports-to column.", "Add a 'Manager' column to build an organisation chart.")


# ---------------------------------------------------------------- decision tree
def _tree(an: WorkbookAnalysis, prompt: str, sheet: str | None) -> dict[str, Any]:
    from sklearn.tree import DecisionTreeClassifier

    ql = prompt.lower()
    sheets = ([sheet] if sheet in an.profiles else []) + list(an.profiles)
    for s in sheets:
        sp = an.profiles[s]
        df = an.frames[s]
        targets = [c for c in sp.columns if c.role == "dimension" and 2 <= c.distinct <= 6 and c.missing_pct < 20]
        named = [c for c in targets if c.name.lower() in ql]
        target = (named or sorted(targets, key=lambda c: (c.semantic != "status", c.index)))[:1]
        feats = [c.name for c in sp.columns if c.role == "measure" and c.missing_pct < 30][:8]
        if not target or not feats or len(df) < 30:
            continue
        t = target[0].name
        d = df[feats + [t]].dropna()
        if len(d) < 30 or d[t].nunique() < 2:
            continue
        X, y = d[feats], d[t].astype(str)
        clf = DecisionTreeClassifier(max_depth=3, min_samples_leaf=max(5, len(d) // 30), random_state=0).fit(X, y)
        tr = clf.tree_
        nodes, edges = [], []
        classes = list(clf.classes_)
        def walk(i: int) -> None:
            counts = tr.value[i][0]
            tot = counts.sum()
            maj = classes[int(np.argmax(counts))]
            if tr.children_left[i] == -1:
                nodes.append(_node(str(i), f"{t} = {maj}\n{counts.max() / tot:.0%} of {int(tot)} rows", "leaf", n=int(tot)))
            else:
                nodes.append(_node(str(i), f"{feats[tr.feature[i]]} <= {fmt_num(tr.threshold[i])}?\n{int(tot)} rows", "decision", n=int(tot)))
                l, r = int(tr.children_left[i]), int(tr.children_right[i])
                edges.append(_edge(str(i), str(l), "yes"))
                edges.append(_edge(str(i), str(r), "no"))
                walk(l)
                walk(r)
        walk(0)
        acc = float(clf.score(X, y))
        return {"nodes": nodes, "edges": edges, "supported": True, "supported_by": f"'{s}': scikit-learn DecisionTreeClassifier (max depth 3) predicting {t} from {', '.join(feats)}",
                "description": f"Decision tree on '{s}' predicting '{t}' from numeric columns. It classifies {acc:.0%} of the {len(d):,} rows correctly on the data it was built from.",
                "notes": ["Accuracy is measured on the same rows used to build the tree, so it overstates real-world performance.", "A tree shows patterns in this data; it does not prove cause."]}
    return _unsupported("decision_tree", "no sheet has a small category column (2 to 6 values) to predict plus numeric columns and 30+ rows.", "Name the column to predict, for example 'decision tree for Status'.")


# ---------------------------------------------------------------- user-described steps
_STEP_SPLIT = re.compile(r"\s*(?:->|→|=>|>|;|\bthen\b|\bfollowed by\b|\bafter that\b|\bnext\b)\s*|,\s*(?=then\b)", re.I)


def _steps(an: WorkbookAnalysis, prompt: str, sheet: str | None) -> dict[str, Any]:
    text = prompt.strip()
    text = re.sub(r"^(please\s+)?(create|make|draw|generate|build|show)\s+(me\s+)?(a\s+|an\s+)?(flow\s?chart|diagram|workflow|process( map)?)\s*(showing|of|for|that shows)?\s*(the\s+)?(process\s+)?", "", text, flags=re.I)
    text = re.sub(r"^steps?\s*:\s*", "", text, flags=re.I)
    steps: list[str] = []
    mfrom = re.match(r"^from\s+(.+?)\s+to\s+(.+)$", text, re.I | re.S)
    if mfrom and not re.search(r"->|→|\bthen\b", text, re.I):
        steps = [mfrom.group(1), mfrom.group(2)]
    else:
        steps = [p for p in _STEP_SPLIT.split(text) if p and p.strip()]
        if len(steps) < 2 and "," in text:
            steps = [p for p in re.split(r"\s*,\s*(?:and\s+)?", text) if p.strip()]
    steps = [re.sub(r"\s+", " ", s.strip(" .")) for s in steps if s.strip(" .")]
    steps = [s[:1].upper() + s[1:] for s in steps][:20]
    if len(steps) < 2:
        return _unsupported("steps", "I need at least two steps in your description.", "Write the steps like 'Receive order -> Pack -> Ship -> Deliver', or 'from receiving an order to delivering the product'.")
    nodes = [_node(f"s{i}", s, "start" if i == 0 else "end" if i == len(steps) - 1 else "step") for i, s in enumerate(steps)]
    edges = [_edge(f"s{i}", f"s{i + 1}") for i in range(len(steps) - 1)]
    notes = ["These steps come from your description, not from the uploaded data."]
    if len(steps) == 2:
        notes.append("You gave only a start and an end. Add the steps in between (edit the diagram or describe them) or point me at a status/activity column so I can use real steps.")
    return {"nodes": nodes, "edges": edges, "supported": True, "supported_by": "your description", "description": f"Flow of {len(steps)} step(s) taken from your description.", "notes": notes}
