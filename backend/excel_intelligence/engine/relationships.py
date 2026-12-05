"""Detect likely links (foreign keys) between worksheets."""
from __future__ import annotations

from typing import Any

import pandas as pd

from .profiler import SheetProfile, ColumnProfile, ID_NAME

_KEYISH = {"identifier", "dimension", "text"}


def _name_norm(n: str) -> str:
    return "".join(ch for ch in n.lower() if ch.isalnum())


def detect_relationships(profiles: dict[str, SheetProfile], frames: dict[str, pd.DataFrame]) -> list[dict[str, Any]]:
    rels: list[dict[str, Any]] = []
    names = list(profiles)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            best: dict[str, Any] | None = None
            for ca in profiles[a].columns:
                if not _candidate(ca):
                    continue
                va = _values(frames[a][ca.name])
                for cb in profiles[b].columns:
                    if not _candidate(cb) or ca.dtype != cb.dtype and not ({ca.dtype, cb.dtype} <= {"integer", "identifier", "categorical", "text"}):
                        continue
                    vb = _values(frames[b][cb.name])
                    if not va or not vb:
                        continue
                    inter = va & vb
                    if len(inter) < 2 and min(len(va), len(vb)) > 2:
                        continue
                    small = va if len(va) <= len(vb) else vb
                    containment = len(inter) / len(small)
                    same_name = _name_norm(ca.name) == _name_norm(cb.name)
                    name_hint = same_name or (bool(ID_NAME.search(ca.name)) and bool(ID_NAME.search(cb.name)) and _name_norm(ca.name) in _name_norm(cb.name) + _name_norm(b) + _name_norm(a))
                    if containment < 0.8:
                        continue
                    if min(len(va), len(vb)) < 3 and not name_hint:
                        continue
                    a_unique = ca.distinct == ca.count and ca.count > 0
                    b_unique = cb.distinct == cb.count and cb.count > 0
                    if a_unique and b_unique:
                        kind = "one-to-one"
                    elif a_unique:
                        kind = "one-to-many"
                    elif b_unique:
                        kind = "many-to-one"
                    else:
                        kind = "many-to-many"
                        if not name_hint:
                            continue
                    conf = "high" if (name_hint and containment >= 0.95) or (containment == 1.0 and (a_unique or b_unique) and len(inter) >= 5) else "medium"
                    score = containment + (0.5 if name_hint else 0) + (0.3 if (a_unique or b_unique) else 0)
                    cand = {
                        "from_sheet": a, "from_column": ca.name, "to_sheet": b, "to_column": cb.name, "kind": kind,
                        "containment": round(containment, 3), "matching_values": len(inter), "confidence": conf, "score": score,
                        "orphans_from": len(va - vb), "orphans_to": len(vb - va),
                        "explanation": (f"{len(inter)} distinct value(s) of '{a}'.'{ca.name}' also appear in '{b}'.'{cb.name}' "
                                        f"({containment:.0%} of the smaller side); relationship looks {kind}."),
                    }
                    if best is None or cand["score"] > best["score"]:
                        best = cand
            if best:
                rels.append(best)
    for r in rels:
        r.pop("score", None)
    return rels


def _candidate(c: ColumnProfile) -> bool:
    return c.role in _KEYISH or (c.dtype == "integer" and c.role != "measure") or (c.dtype == "integer" and bool(ID_NAME.search(c.name)))


def _values(s: pd.Series) -> set[str]:
    d = s.dropna()
    if len(d) == 0 or d.nunique() > 100_000:
        return set()
    return {str(v).strip().lower() if not isinstance(v, float) or not float(v).is_integer() else str(int(v)) for v in d.unique()}
