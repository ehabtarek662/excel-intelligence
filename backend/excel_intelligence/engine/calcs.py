"""Verified calculations. Every Calc carries name, value, description, sources,
formula text, explanation and a reliability indicator."""
from __future__ import annotations

import ast
import math
import operator
import re
from dataclasses import dataclass, field, asdict
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as sps

from .common import clean_num, confidence_for, fmt_num, slug
from .profiler import ColumnProfile, SheetProfile

PRIMARY_PRIORITY = ["revenue", "amount", "profit", "cost", "salary", "budget", "actual", "quantity", "inventory", "hours"]


@dataclass
class Calc:
    id: str
    name: str
    category: str
    value: Any
    display: str
    unit: str
    description: str
    sheet: str
    columns: list[str]
    formula: str
    explanation: str
    confidence: str = "high"
    confidence_reason: str = ""
    excel: dict[str, Any] | None = None  # how the report rebuilds it as a live formula
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def mk(id_: str, name: str, category: str, value: Any, unit: str, description: str, sheet: str, columns: list[str],
       formula: str, explanation: str, n: int = 0, missing_ratio: float = 0.0, extra: str | None = None,
       excel: dict | None = None, detail: dict | None = None, display: str | None = None,
       confidence: tuple[str, str] | None = None) -> Calc:
    conf = confidence or confidence_for(n, missing_ratio, extra)
    v = clean_num(value) if not isinstance(value, str) else value
    return Calc(
        id=id_, name=name, category=category, value=v, display=display if display is not None else fmt_num(v, unit),
        unit=unit, description=description, sheet=sheet, columns=columns, formula=formula, explanation=explanation,
        confidence=conf[0], confidence_reason=conf[1], excel=excel, detail=detail or {},
    )


# ------------------------------------------------------------ selection helpers

def measures_of(sp: SheetProfile) -> list[ColumnProfile]:
    return [c for c in sp.columns if c.role == "measure" and c.count > 0]


def primary_measure(sp: SheetProfile) -> ColumnProfile | None:
    ms = measures_of(sp)
    if not ms:
        return None
    add = [c for c in ms if c.additive]
    pool = add or ms
    for sem in PRIMARY_PRIORITY:
        for c in pool:
            if c.semantic == sem:
                return c
    return pool[0]


def key_dimensions(sp: SheetProfile, limit: int = 3) -> list[ColumnProfile]:
    dims = [c for c in sp.columns if c.role == "dimension" and 2 <= c.distinct <= 60 and c.missing_pct < 50]
    dims.sort(key=lambda c: (c.distinct < 3 and c.dtype != "boolean", c.distinct > 25, c.index))
    return dims[:limit]


def primary_time(sp: SheetProfile) -> ColumnProfile | None:
    ts = [c for c in sp.columns if c.role == "time" and c.count >= 3]
    if not ts:
        return None
    ts.sort(key=lambda c: (c.semantic not in ("date",) and "order" not in c.name.lower(), -c.count, c.index))
    return ts[0]


def agg_for(col: ColumnProfile) -> str:
    return "sum" if col.additive else "mean"


def apply_agg(s: pd.Series, how: str) -> float:
    s = s.dropna()
    if not len(s):
        return float("nan")
    return float({"sum": s.sum, "mean": s.mean, "median": s.median, "min": s.min, "max": s.max, "count": s.count}[how]())


# ------------------------------------------------------------ time series

def grain_for(dates: pd.Series) -> str:
    span = (dates.max() - dates.min()).days
    if span < 21:
        return "D"
    if span < 120:
        return "W"
    if span > 365 * 6:
        return "Q"
    return "M"


GRAIN_NAMES = {"D": ("day", "day-over-day"), "W": ("week", "week-over-week"), "M": ("month", "month-over-month"), "Q": ("quarter", "quarter-over-quarter")}
PERIODS_PER_YEAR = {"D": 365, "W": 52, "M": 12, "Q": 4}


def time_series(df: pd.DataFrame, date_col: str, measure: str, how: str, grain: str | None = None) -> tuple[pd.DataFrame, str]:
    d = df[[date_col, measure]].dropna(subset=[date_col])
    if d.empty:
        return pd.DataFrame(columns=["period", "start", "value", "count", "coverage"]), "M"
    grain = grain or grain_for(d[date_col])
    freq = {"D": "D", "W": "W-SUN", "M": "M", "Q": "Q"}[grain]
    per = d[date_col].dt.to_period(freq)
    g = d.groupby(per)[measure]
    vals = g.agg("sum" if how == "sum" else how)
    cnt = g.count()
    out = pd.DataFrame({"value": vals, "count": cnt})
    # fill empty periods in between so growth compares adjacent periods honestly
    full = pd.period_range(out.index.min(), out.index.max(), freq=freq)
    out = out.reindex(full)
    out["count"] = out["count"].fillna(0).astype(int)
    if how == "sum":
        out["value"] = out["value"].fillna(0.0)
    out["start"] = [p.start_time for p in out.index]
    out["end"] = [p.end_time.normalize() for p in out.index]
    maxd = d[date_col].max().normalize()
    plen = [(e - s).days + 1 for s, e in zip(out["start"], out["end"])]
    covered = [min((min(maxd, e) - s).days + 1, pl) / pl if maxd >= s else 0 for s, e, pl in zip(out["start"], out["end"], plen)]
    out["coverage"] = covered
    out["period"] = [_label(p, grain) for p in out.index]
    out = out.reset_index(drop=True)
    return out, grain


def _label(p: pd.Period, grain: str) -> str:
    if grain == "M":
        return p.strftime("%Y-%m")
    if grain == "Q":
        return f"{p.year}-Q{p.quarter}"
    if grain == "W":
        return p.start_time.strftime("%Y-%m-%d")
    return p.start_time.strftime("%Y-%m-%d")


def pct_change(new: float, old: float) -> float | None:
    if old is None or new is None or old == 0 or math.isnan(old) or math.isnan(new):
        return None
    return (new - old) / abs(old) * 100.0


# ------------------------------------------------------------ group tables

def group_table(df: pd.DataFrame, dim: str, measure: str | None, how: str = "sum", top: int | None = None) -> pd.DataFrame:
    if measure is None or how == "count":
        t = df.groupby(dim, dropna=True).size().rename("value").reset_index()
    else:
        t = df.groupby(dim, dropna=True)[measure].agg("sum" if how == "sum" else how).rename("value").reset_index()
        t["count"] = df.groupby(dim, dropna=True)[measure].count().values
    t = t.sort_values("value", ascending=False).reset_index(drop=True)
    tot = t["value"].sum()
    if how in ("sum", "count") and tot:
        t["share_pct"] = t["value"] / tot * 100
        t["cumulative_pct"] = t["share_pct"].cumsum()
    t["rank"] = np.arange(1, len(t) + 1)
    return t.head(top) if top else t


# ------------------------------------------------------------ sheet calculations

def sheet_calculations(sp: SheetProfile, df: pd.DataFrame, max_measures: int = 8) -> list[Calc]:
    out: list[Calc] = []
    sn = sp.name
    sid = slug(sn)
    n = len(df)
    out.append(mk(f"{sid}:rows", "Number of records", "overview", n, "", "How many data rows the sheet holds after the header.", sn, [],
                  "COUNT(rows)", f"The sheet '{sn}' contains {n:,} records and {len(sp.columns)} columns.", n=n,
                  excel={"op": "rows"}))
    if n == 0:
        return out
    measures = measures_of(sp)
    measures_sorted = sorted(measures, key=lambda c: (c is not primary_measure(sp), c.index))[:max_measures]
    for c in measures_sorted:
        s = df[c.name].dropna().astype(float)
        if not len(s):
            continue
        mr = c.missing_pct / 100
        unit = "%" if c.dtype == "percentage" else ""
        base = f"{sid}:{slug(c.name)}"
        src = [c.name]
        if c.additive:
            out.append(mk(f"{base}:sum", f"Total {c.name}", "aggregate", s.sum(), unit,
                          f"Sum of all {c.name} values.", sn, src, f"SUM([{c.name}])",
                          f"Adding every non-empty value of '{c.name}' ({len(s):,} values) gives {fmt_num(s.sum(), unit)}.",
                          n=len(s), missing_ratio=mr, excel={"op": "agg", "fn": "SUM", "column": c.name}))
        out.append(mk(f"{base}:mean", f"Average {c.name}", "aggregate", s.mean(), unit,
                      f"Arithmetic mean of {c.name}.", sn, src, f"AVERAGE([{c.name}])",
                      f"The mean of {len(s):,} values is {fmt_num(s.mean(), unit)}; the median is {fmt_num(s.median(), unit)}.",
                      n=len(s), missing_ratio=mr, excel={"op": "agg", "fn": "AVERAGE", "column": c.name}))
        out.append(mk(f"{base}:median", f"Median {c.name}", "aggregate", s.median(), unit,
                      f"Middle value of {c.name}; less sensitive to outliers than the mean.", sn, src, f"MEDIAN([{c.name}])",
                      f"Half of the values are below {fmt_num(s.median(), unit)}.", n=len(s), missing_ratio=mr,
                      excel={"op": "agg", "fn": "MEDIAN", "column": c.name}))
        out.append(mk(f"{base}:min", f"Minimum {c.name}", "aggregate", s.min(), unit, f"Smallest {c.name}.", sn, src, f"MIN([{c.name}])",
                      f"The lowest value is {fmt_num(s.min(), unit)}.", n=len(s), missing_ratio=mr, excel={"op": "agg", "fn": "MIN", "column": c.name}))
        out.append(mk(f"{base}:max", f"Maximum {c.name}", "aggregate", s.max(), unit, f"Largest {c.name}.", sn, src, f"MAX([{c.name}])",
                      f"The highest value is {fmt_num(s.max(), unit)}.", n=len(s), missing_ratio=mr, excel={"op": "agg", "fn": "MAX", "column": c.name}))
        out.append(mk(f"{base}:count", f"Count of {c.name}", "aggregate", len(s), "", f"Number of non-empty {c.name} values.", sn, src, f"COUNT([{c.name}])",
                      f"{len(s):,} of {n:,} rows have a value ({c.missing} empty).", n=len(s), missing_ratio=mr,
                      excel={"op": "agg", "fn": "COUNT", "column": c.name}))
    # dimensions
    pm = primary_measure(sp)
    for d in key_dimensions(sp):
        out.append(mk(f"{sid}:{slug(d.name)}:distinct", f"Distinct {d.name}", "aggregate", d.distinct, "", f"Number of different {d.name} values.", sn, [d.name],
                      f"DISTINCTCOUNT([{d.name}])", f"'{d.name}' has {d.distinct} different values.", n=d.count, missing_ratio=d.missing_pct / 100))
        freq = df[d.name].dropna().astype(str).value_counts()
        if len(freq):
            top, cnt = freq.index[0], int(freq.iloc[0])
            out.append(mk(f"{sid}:{slug(d.name)}:freq", f"Most frequent {d.name}", "frequency", cnt, "", f"The {d.name} value that appears in the most rows.", sn, [d.name],
                          f"COUNTIF([{d.name}], value) for each value, take the largest",
                          f"'{top}' appears in {cnt:,} rows ({cnt / d.count:.1%} of rows with a {d.name}).", n=d.count, missing_ratio=d.missing_pct / 100,
                          display=f"{top} ({cnt:,} rows, {cnt / d.count:.1%})",
                          detail={"top": str(top), "table": [{"value": str(k), "count": int(v), "pct": float(v / d.count * 100)} for k, v in freq.head(10).items()]}))
        if pm is not None and pm.name != d.name:
            how = agg_for(pm)
            gt = group_table(df, d.name, pm.name, how)
            if len(gt) >= 2:
                verb = "Total" if how == "sum" else "Average"
                top_row, bot_row = gt.iloc[0], gt.iloc[-1]
                tab = [{"rank": int(r["rank"]), d.name: str(r[d.name]), "value": clean_num(r["value"]), "share_pct": clean_num(r.get("share_pct")), "records": int(r.get("count", 0))} for _, r in gt.iterrows()]
                out.append(mk(f"{sid}:{slug(d.name)}:top:{slug(pm.name)}", f"Top {d.name} by {verb.lower()} {pm.name}", "ranking", top_row["value"], "",
                              f"The {d.name} with the highest {verb.lower()} {pm.name}.", sn, [d.name, pm.name],
                              f"{'SUMIF' if how == 'sum' else 'AVERAGEIF'}([{d.name}], value, [{pm.name}]) for each value, rank descending",
                              f"'{top_row[d.name]}' ranks first with {fmt_num(top_row['value'])}"
                              + (f", {top_row['share_pct']:.1f}% of the total." if how == "sum" and "share_pct" in gt else "."),
                              n=len(df), missing_ratio=pm.missing_pct / 100,
                              display=f"{top_row[d.name]} ({fmt_num(top_row['value'])})", detail={"table": tab, "how": how, "dimension": d.name, "measure": pm.name}))
                out.append(mk(f"{sid}:{slug(d.name)}:bottom:{slug(pm.name)}", f"Bottom {d.name} by {verb.lower()} {pm.name}", "ranking", bot_row["value"], "",
                              f"The {d.name} with the lowest {verb.lower()} {pm.name}.", sn, [d.name, pm.name],
                              f"Same grouping as the top ranking, ranked ascending", f"'{bot_row[d.name]}' ranks last with {fmt_num(bot_row['value'])}.",
                              n=len(df), missing_ratio=pm.missing_pct / 100, display=f"{bot_row[d.name]} ({fmt_num(bot_row['value'])})",
                              detail={"dimension": d.name, "measure": pm.name}))
                if how == "sum" and len(gt) >= 4 and "share_pct" in gt:
                    top3 = float(gt["share_pct"].head(3).sum())
                    out.append(mk(f"{sid}:{slug(d.name)}:top3share:{slug(pm.name)}", f"Top 3 {d.name} share of {pm.name}", "ranking", top3, "%",
                                  f"Concentration: how much of the total comes from the three largest {d.name} values.", sn, [d.name, pm.name],
                                  f"(sum of the 3 largest group totals / total {pm.name}) x 100",
                                  f"The three largest {d.name} values account for {top3:.1f}% of total {pm.name}.", n=len(df), missing_ratio=pm.missing_pct / 100,
                                  detail={"members": [str(x) for x in gt[d.name].head(3)]}))
    # time-based
    out.extend(time_calculations(sp, df))
    out.extend(domain_calculations(sp, df))
    return out


def time_calculations(sp: SheetProfile, df: pd.DataFrame) -> list[Calc]:
    out: list[Calc] = []
    tcol = primary_time(sp)
    if tcol is None:
        return out
    sn, sid = sp.name, slug(sp.name)
    ms = sorted(measures_of(sp), key=lambda c: (c is not primary_measure(sp), c.index))[:3]
    # reliability: skip when the date column barely varies
    dates = df[tcol.name].dropna()
    if dates.nunique() < 3:
        return out
    for m in ms:
        how = agg_for(m)
        ts, grain = time_series(df, tcol.name, m.name, how)
        if len(ts) < 2:
            continue
        gname, pop = GRAIN_NAMES[grain]
        verb = "Total" if how == "sum" else "Average"
        base = f"{sid}:time:{slug(m.name)}"
        series_detail = [{"period": r.period, "value": clean_num(r.value), "records": int(r.count), "coverage": float(r.coverage)} for r in ts.itertuples()]
        complete = ts[ts["coverage"] >= 0.9].reset_index(drop=True)
        partial_note = None
        if len(ts) and ts.iloc[-1]["coverage"] < 0.9:
            partial_note = f"The latest {gname} ({ts.iloc[-1]['period']}) is only {ts.iloc[-1]['coverage']:.0%} covered by the data, so it was left out of comparisons"
        if len(complete) >= 2:
            last, prev = complete.iloc[-1], complete.iloc[-2]
            ch = pct_change(last["value"], prev["value"])
            if ch is not None:
                out.append(mk(f"{base}:pop", f"{pop.title()} change in {verb.lower()} {m.name}", "trend", ch, "%",
                              f"Percentage change of {m.name} between the latest complete {gname} and the one before it.", sn, [tcol.name, m.name],
                              f"(value[{last['period']}] - value[{prev['period']}]) / |value[{prev['period']}]| x 100",
                              f"{verb} {m.name} went from {fmt_num(prev['value'])} in {prev['period']} to {fmt_num(last['value'])} in {last['period']}, a change of {ch:+.1f}%."
                              + (f" Note: {partial_note}." if partial_note else ""),
                              n=len(complete), extra=partial_note,
                              excel={"op": "pct_change", "new": float(last["value"]), "old": float(prev["value"]), "series_id": f"{base}:series", "new_period": last["period"], "old_period": prev["period"]},
                              detail={"latest_period": last["period"], "previous_period": prev["period"], "latest": clean_num(last["value"]), "previous": clean_num(prev["value"]),
                                      "series": series_detail, "grain": grain, "date_column": tcol.name, "measure": m.name, "how": how}))
            ppy = PERIODS_PER_YEAR[grain]
            if grain in ("M", "Q", "W") and len(complete) > ppy:
                ly = complete.iloc[-1 - ppy]
                chy = pct_change(last["value"], ly["value"])
                if chy is not None:
                    out.append(mk(f"{base}:yoy", f"Year-over-year change in {verb.lower()} {m.name}", "trend", chy, "%",
                                  f"Percentage change of {m.name} versus the same {gname} one year earlier.", sn, [tcol.name, m.name],
                                  f"(value[{last['period']}] - value[{ly['period']}]) / |value[{ly['period']}]| x 100",
                                  f"{verb} {m.name} was {fmt_num(ly['value'])} in {ly['period']} and {fmt_num(last['value'])} in {last['period']}: {chy:+.1f}%.",
                                  n=len(complete), excel={"op": "pct_change", "new": float(last["value"]), "old": float(ly["value"]), "series_id": f"{base}:series", "new_period": last["period"], "old_period": ly["period"]}))
        if len(complete) >= 3:
            vals = complete["value"].astype(float)
            changes = [pct_change(b, a) for a, b in zip(vals[:-1], vals[1:])]
            changes = [c for c in changes if c is not None and abs(c) < 1e6]
            if len(changes) >= 2:
                avg = float(np.mean(changes))
                out.append(mk(f"{base}:avg_growth", f"Average {gname}ly growth rate of {m.name}", "trend", avg, "%",
                              f"Mean of the {pop} percentage changes across all complete {gname}s.", sn, [tcol.name, m.name],
                              f"AVERAGE of ((value[t] - value[t-1]) / |value[t-1]|) x 100 over {len(changes)} steps",
                              f"Across {len(changes)} {pop} steps the average change is {avg:+.1f}% (volatility, standard deviation {np.std(changes, ddof=1):.1f} points).",
                              n=len(changes)))
        if len(complete) >= 6:
            y = complete["value"].astype(float).to_numpy()
            x = np.arange(len(y), dtype=float)
            res = sps.linregress(x, y)
            r2 = float(res.rvalue ** 2)
            direction = "rising" if res.slope > 0 else "falling"
            level, why = ("high" if (r2 >= 0.6 and len(y) >= 12) else "medium" if r2 >= 0.3 else "low", f"R squared {r2:.2f} over {len(y)} {gname}s")
            sig = res.pvalue < 0.05
            out.append(mk(f"{base}:trend", f"Trend of {m.name} per {gname}", "trend", res.slope, "",
                          f"Slope of a straight line fitted through the {gname}ly {verb.lower()} values.", sn, [tcol.name, m.name],
                          "SLOPE(values, period_index) (least squares)",
                          f"The fitted line is {direction} by {fmt_num(abs(res.slope))} per {gname}; the fit explains {r2:.0%} of the variation"
                          + (" and the slope is statistically distinguishable from zero (p<0.05)." if sig else " but the slope is not statistically significant (p>=0.05), so the direction may be noise."),
                          confidence=(level, why),
                          detail={"r2": r2, "p_value": clean_num(res.pvalue), "intercept": clean_num(res.intercept), "n": int(len(y)), "significant": bool(sig), "grain": grain}))
            n_ = len(y)
            pred = res.intercept + res.slope * n_
            resid = y - (res.intercept + res.slope * x)
            se = float(np.sqrt(np.sum(resid ** 2) / (n_ - 2))) if n_ > 2 else 0.0
            tcrit = float(sps.t.ppf(0.975, n_ - 2)) if n_ > 2 else 0.0
            half = tcrit * se * math.sqrt(1 + 1 / n_ + (n_ - np.mean(x)) ** 2 / np.sum((x - np.mean(x)) ** 2))
            nxt = _next_label(ts.iloc[-1]["period"], grain) if not partial_note else _next_label(complete.iloc[-1]["period"], grain)
            out.append(mk(f"{base}:forecast", f"Forecast of {m.name} for {nxt}", "forecast", pred, "",
                          f"Linear extrapolation of the {gname}ly trend one {gname} ahead. A projection, not a promise.", sn, [tcol.name, m.name],
                          "intercept + slope x (n + 1), with a 95% prediction interval from the regression residuals",
                          f"If the straight-line trend continues, {nxt} would be about {fmt_num(pred)} (95% range {fmt_num(pred - half)} to {fmt_num(pred + half)}). "
                          f"Reliability is {level} because the trend line explains {r2:.0%} of past variation.",
                          confidence=(level, why), detail={"low": clean_num(pred - half), "high": clean_num(pred + half), "period": nxt}))
        # attach series to a dedicated calc so charts can use it regardless of branches above
        out.append(mk(f"{base}:series", f"{verb} {m.name} by {gname}", "time_series", float(ts["value"].sum()) if how == "sum" else float(ts["value"].mean()), "",
                      f"{verb} {m.name} for each {gname} between {ts.iloc[0]['period']} and {ts.iloc[-1]['period']}.", sn, [tcol.name, m.name],
                      f"{'SUMIFS' if how == 'sum' else 'AVERAGEIFS'}([{m.name}], [{tcol.name}] within the {gname})",
                      f"{len(ts)} {gname}s from {ts.iloc[0]['period']} to {ts.iloc[-1]['period']}.", n=len(ts),
                      detail={"series": series_detail, "grain": grain, "date_column": tcol.name, "measure": m.name, "how": how}))
    return out


def _next_label(label: str, grain: str) -> str:
    if grain == "M":
        p = pd.Period(label, freq="M") + 1
        return p.strftime("%Y-%m")
    if grain == "Q":
        y, q = label.split("-Q")
        p = pd.Period(f"{y}Q{q}", freq="Q") + 1
        return f"{p.year}-Q{p.quarter}"
    step = 7 if grain == "W" else 1
    return (pd.Timestamp(label) + pd.Timedelta(days=step)).strftime("%Y-%m-%d")


# ------------------------------------------------------------ domain KPIs

def _col_by_sem(sp: SheetProfile, *sems: str, additive_only: bool = False) -> ColumnProfile | None:
    for sem in sems:
        for c in sp.columns:
            if c.role == "measure" and c.semantic == sem and (c.additive or not additive_only):
                return c
    return None


def domain_calculations(sp: SheetProfile, df: pd.DataFrame) -> list[Calc]:
    out: list[Calc] = []
    sn, sid = sp.name, slug(sp.name)
    rev = _col_by_sem(sp, "revenue", "amount", additive_only=True)
    cost = _col_by_sem(sp, "cost", additive_only=True)
    cogs = _col_by_sem(sp, "cogs", additive_only=True)
    profit = _col_by_sem(sp, "profit", additive_only=True)
    if rev is not None and (profit is not None or cost is not None):
        R = float(df[rev.name].sum())
        if profit is not None and profit.name != rev.name:
            P = float(df[profit.name].sum())
            pname, pformula, cols = profit.name, f"SUM([{profit.name}])", [rev.name, profit.name]
            ex = {"op": "margin_from_profit", "revenue": rev.name, "profit": profit.name}
        else:
            C = float(df[cost.name].sum()) if cost is not None else 0.0
            P = R - C
            pname, pformula, cols = "Profit", f"SUM([{rev.name}]) - SUM([{cost.name}])", [rev.name, cost.name]
            ex = {"op": "margin_from_cost", "revenue": rev.name, "cost": cost.name}
            out.append(mk(f"{sid}:fin:profit", "Profit", "financial", P, "", f"Revenue minus cost ({rev.name} - {cost.name}).", sn, cols, pformula,
                          f"Total {rev.name} {fmt_num(R)} minus total {cost.name} {fmt_num(C)} leaves {fmt_num(P)}.", n=len(df),
                          excel={"op": "profit", "revenue": rev.name, "cost": cost.name}))
        if R:
            out.append(mk(f"{sid}:fin:margin", "Profit margin", "financial", P / R * 100, "%", "Profit as a share of revenue.", sn, cols, f"{pformula} / SUM([{rev.name}]) x 100",
                          f"Profit of {fmt_num(P)} on revenue of {fmt_num(R)} is a margin of {P / R * 100:.1f}%.", n=len(df), excel=ex))
            if cost is not None and profit is None:
                out.append(mk(f"{sid}:fin:cost_ratio", "Cost-to-revenue ratio", "financial", float(df[cost.name].sum()) / R * 100, "%",
                              "How much of each unit of revenue is consumed by cost.", sn, [rev.name, cost.name], f"SUM([{cost.name}]) / SUM([{rev.name}]) x 100",
                              f"Costs equal {float(df[cost.name].sum()) / R * 100:.1f}% of revenue.", n=len(df),
                              excel={"op": "ratio_cols", "num": cost.name, "den": rev.name}))
    budget = _col_by_sem(sp, "budget", additive_only=True)
    actual = _col_by_sem(sp, "actual", additive_only=True)
    if budget is not None and actual is not None and budget.name != actual.name:
        B, A = float(df[budget.name].sum()), float(df[actual.name].sum())
        out.append(mk(f"{sid}:fin:variance", "Budget variance", "financial", A - B, "", f"Actual minus budget ({actual.name} - {budget.name}).", sn, [budget.name, actual.name],
                      f"SUM([{actual.name}]) - SUM([{budget.name}])", f"Actual {fmt_num(A)} versus budget {fmt_num(B)}: {fmt_num(A - B)}"
                      + (f" ({(A - B) / B * 100:+.1f}%)." if B else "."), n=len(df),
                      excel={"op": "diff_cols", "a": actual.name, "b": budget.name}))
    if cogs is not None:
        inv = _col_by_sem(sp, "inventory")
        if inv is not None:
            avg_inv = float(df[inv.name].mean())
            if avg_inv:
                out.append(mk(f"{sid}:inv:turnover", "Inventory turnover", "operations", float(df[cogs.name].sum()) / avg_inv, "x",
                              "How many times stock is sold and replaced over the data period.", sn, [cogs.name, inv.name],
                              f"SUM([{cogs.name}]) / AVERAGE([{inv.name}])",
                              f"Cost of goods {fmt_num(float(df[cogs.name].sum()))} divided by average inventory {fmt_num(avg_inv)}. Valid only if the rows cover one full period.",
                              n=len(df), extra="assumes one row per item for a single period",
                              excel={"op": "ratio_agg", "num": ("SUM", cogs.name), "den": ("AVERAGE", inv.name)}))
    inv = _col_by_sem(sp, "inventory")
    reorder = _col_by_sem(sp, "reorder")
    if inv is not None and reorder is not None:
        below = int((df[inv.name] < df[reorder.name]).sum())
        out.append(mk(f"{sid}:inv:below_reorder", "Items below reorder level", "operations", below, "", "Rows whose stock is under the reorder level.", sn, [inv.name, reorder.name],
                      f"COUNT of rows where [{inv.name}] < [{reorder.name}]", f"{below:,} of {len(df):,} rows are below their reorder level.", n=len(df),
                      excel={"op": "count_lt", "a": inv.name, "b": reorder.name}))
    # customers
    cust = next((c for c in sp.columns if c.semantic == "customer" and c.role in ("identifier", "dimension", "text") and c.count > 0), None)
    if cust is not None and cust.distinct > 1 and cust.distinct < cust.count:
        counts = df[cust.name].dropna().value_counts()
        rep = float((counts >= 2).sum() / len(counts) * 100)
        out.append(mk(f"{sid}:cust:repeat", "Repeat customer rate", "customer", rep, "%",
                      "Share of distinct customers that appear in more than one row (a retention proxy).", sn, [cust.name],
                      f"customers with 2+ rows / distinct customers x 100",
                      f"{int((counts >= 2).sum()):,} of {len(counts):,} customers appear more than once ({rep:.1f}%). This counts repeat rows, not verified repeat purchases over time.",
                      n=len(counts), extra="proxy metric"))
    # status completion
    st = next((c for c in sp.columns if c.semantic == "status" and c.role == "dimension"), None)
    if st is not None:
        vals = df[st.name].dropna().astype(str)
        done_mask = vals.str.lower().str.contains(r"done|complete|closed|resolved|finished|delivered|paid", regex=True)
        if done_mask.any() and len(vals) >= 5:
            r = float(done_mask.mean() * 100)
            out.append(mk(f"{sid}:status:done", f"Share of '{st.name}' marked finished", "operations", r, "%",
                          "Rows whose status text contains done, complete, closed, resolved, finished, delivered or paid.", sn, [st.name],
                          f"COUNT of matching status values / COUNT([{st.name}]) x 100", f"{int(done_mask.sum()):,} of {len(vals):,} rows ({r:.1f}%) have a finished-type status.", n=len(vals),
                          extra="matched by keyword"))
        left_mask = vals.str.lower().str.contains(r"terminat|resign|left|exited|inactive", regex=True)
        if left_mask.any() and sp.domain.startswith("HR"):
            r = float(left_mask.mean() * 100)
            out.append(mk(f"{sid}:status:exit", f"Share of employees with an exit status", "hr", r, "%", "Rows whose status text signals terminated, resigned, left or inactive.", sn, [st.name],
                          f"COUNT of matching status values / COUNT([{st.name}]) x 100", f"{int(left_mask.sum()):,} of {len(vals):,} employees ({r:.1f}%). This is a snapshot share, not an annual attrition rate.",
                          n=len(vals), extra="snapshot share, not annualised"))
    # operational maxima
    for sem in ("cpu", "memory", "disk", "latency", "uptime", "errors"):
        c = _col_by_sem(sp, sem)
        if c is not None and c.count >= 5:
            s = df[c.name].dropna().astype(float)
            idx = s.idxmax()
            when = ""
            t = primary_time(sp)
            if t is not None and not pd.isna(df.loc[idx, t.name]):
                when = f" on {pd.Timestamp(df.loc[idx, t.name]).strftime('%Y-%m-%d %H:%M').replace(' 00:00', '')}"
            out.append(mk(f"{sid}:ops:peak:{slug(c.name)}", f"Peak {c.name}", "operations", s.max(), "", f"Highest recorded {c.name}.", sn, [c.name], f"MAX([{c.name}])",
                          f"The highest {c.name} is {fmt_num(s.max())}{when} (average {fmt_num(s.mean())}).", n=len(s), excel={"op": "agg", "fn": "MAX", "column": c.name},
                          detail={"row": int(idx)}))
            break
    return out


# ------------------------------------------------------------ custom formulas (safe)

_ALLOWED_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow}
_FUNCS = {"SUM": lambda s: float(pd.Series(s).sum()), "AVG": lambda s: float(pd.Series(s).mean()), "AVERAGE": lambda s: float(pd.Series(s).mean()),
          "MEAN": lambda s: float(pd.Series(s).mean()), "MIN": lambda s: float(pd.Series(s).min()), "MAX": lambda s: float(pd.Series(s).max()),
          "COUNT": lambda s: float(pd.Series(s).count()), "MEDIAN": lambda s: float(pd.Series(s).median()), "STD": lambda s: float(pd.Series(s).std()),
          "DISTINCT": lambda s: float(pd.Series(s).nunique())}


class FormulaError(ValueError):
    pass


def evaluate_formula(expr: str, df: pd.DataFrame, columns: list[str]) -> tuple[Any, list[str]]:
    """Evaluate e.g. SUM([Revenue]) - SUM([Cost]) or ([Revenue]-[Cost])/[Revenue].
    Only column refs, numbers, + - * / **, and whitelisted aggregate functions are allowed.
    Returns (scalar, used_columns). A row-wise result is summed."""
    if len(expr) > 400:
        raise FormulaError("Formula is too long (400 characters max).")
    used: list[str] = []

    def repl(m: re.Match) -> str:
        name = m.group(1)
        if name not in columns:
            raise FormulaError(f"Unknown column [{name}]. Available: {', '.join(columns[:12])}")
        used.append(name)
        return f"__col{len(used) - 1}__"

    prepared = re.sub(r"\[([^\]]+)\]", repl, expr.strip().lstrip("="))
    try:
        tree = ast.parse(prepared, mode="eval")
    except SyntaxError:
        raise FormulaError("Could not parse the formula. Example: SUM([Revenue]) - SUM([Cost])")

    def ev(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name) and re.fullmatch(r"__col\d+__", node.id):
            col = df[used[int(node.id[5:-2])]]
            return pd.to_numeric(col, errors="coerce")
        if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BIN:
            a, b = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and (not np.isscalar(b) or abs(b) > 10):
                raise FormulaError("Exponent must be a small constant.")
            return _ALLOWED_BIN[type(node.op)](a, b)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id.upper() in _FUNCS and len(node.args) == 1 and not node.keywords:
            return _FUNCS[node.func.id.upper()](ev(node.args[0]))
        raise FormulaError("Only column references like [Revenue], numbers, + - * / **, parentheses and SUM/AVG/MIN/MAX/COUNT/MEDIAN/STD/DISTINCT are allowed.")

    with np.errstate(divide="ignore", invalid="ignore"):
        res = ev(tree)
    if isinstance(res, pd.Series):
        res = float(res.replace([np.inf, -np.inf], np.nan).sum())
        row_wise = True
    else:
        row_wise = False
    if res is None or (isinstance(res, float) and (math.isnan(res) or math.isinf(res))):
        raise FormulaError("The formula produced no valid number (division by zero or empty data).")
    return (float(res), used) if not row_wise else (float(res), used + ["(row-wise, summed)"])


def custom_calc(sp: SheetProfile, df: pd.DataFrame, name: str, expr: str) -> Calc:
    cols = [c.name for c in sp.columns if c.role == "measure"] + [c.name for c in sp.columns if c.role != "measure"]
    value, used = evaluate_formula(expr, df, cols)
    real = [u for u in used if not u.startswith("(")]
    note = " Row-wise results are summed over all rows." if any(u.startswith("(") for u in used) else ""
    return mk(f"{slug(sp.name)}:custom:{slug(name)}", name or "Custom formula", "custom", value, "", "User-defined formula.", sp.name, real, expr.strip(),
              f"Evaluated {expr.strip()} on {len(df):,} rows of '{sp.name}' = {fmt_num(value)}.{note}", n=len(df))
