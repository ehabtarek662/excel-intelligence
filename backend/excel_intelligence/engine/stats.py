"""Statistical analysis: distributions, correlation, outliers, anomalies."""
from __future__ import annotations

import warnings
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as sps

from .calcs import Calc, mk, measures_of, primary_time
from .common import clean_num, confidence_for, fmt_num, slug
from .profiler import SheetProfile


def distribution(s: pd.Series, bins: int | None = None) -> dict[str, Any]:
    s = s.dropna().astype(float)
    if len(s) == 0:
        return {}
    bins = bins or int(min(30, max(5, np.ceil(np.log2(len(s)) + 1))))
    counts, edges = np.histogram(s, bins=bins)
    q1, q2, q3 = [float(x) for x in np.percentile(s, [25, 50, 75])]
    iqr = q3 - q1
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    inside = s[(s >= lo) & (s <= hi)]
    out = {
        "n": int(len(s)), "mean": clean_num(s.mean()), "median": q2, "std": clean_num(s.std(ddof=1)) if len(s) > 1 else None,
        "variance": clean_num(s.var(ddof=1)) if len(s) > 1 else None, "min": float(s.min()), "max": float(s.max()), "q1": q1, "q3": q3, "iqr": iqr,
        "skew": clean_num(sps.skew(s)) if len(s) > 2 else None, "kurtosis": clean_num(sps.kurtosis(s)) if len(s) > 3 else None,
        "whisker_low": float(inside.min()) if len(inside) else float(s.min()), "whisker_high": float(inside.max()) if len(inside) else float(s.max()),
        "bins": [{"from": float(edges[i]), "to": float(edges[i + 1]), "count": int(counts[i])} for i in range(len(counts))],
    }
    if 8 <= len(s) <= 5000 and s.nunique() > 3:
        try:
            w, p = sps.shapiro(s)
            out["normality_p"] = clean_num(p)
            out["looks_normal"] = bool(p > 0.05)
        except Exception:  # noqa: BLE001
            pass
    return out


def outliers_iqr(s: pd.Series) -> pd.DataFrame:
    s = s.dropna().astype(float)
    if len(s) < 8:
        return pd.DataFrame(columns=["row", "value", "method"])
    q1, q3 = np.percentile(s, [25, 75])
    iqr = q3 - q1
    if iqr == 0:
        return pd.DataFrame(columns=["row", "value", "method"])
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    m = s[(s < lo) | (s > hi)]
    return pd.DataFrame({"row": m.index.to_numpy(), "value": m.to_numpy(), "method": "IQR", "low": lo, "high": hi})


def correlations(df: pd.DataFrame, cols: list[str], min_n: int = 10) -> list[dict[str, Any]]:
    out = []
    for i, a in enumerate(cols):
        for b in cols[i + 1:]:
            d = df[[a, b]].dropna()
            if len(d) < min_n or d[a].nunique() < 3 or d[b].nunique() < 3:
                continue
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                r, p = sps.pearsonr(d[a].astype(float), d[b].astype(float))
                rho, _ = sps.spearmanr(d[a].astype(float), d[b].astype(float))
            if np.isnan(r):
                continue
            out.append({"a": a, "b": b, "r": float(r), "spearman": clean_num(rho), "p_value": clean_num(p), "n": int(len(d))})
    out.sort(key=lambda x: -abs(x["r"]))
    return out


def strength(r: float) -> str:
    a = abs(r)
    return "very strong" if a >= 0.8 else "strong" if a >= 0.6 else "moderate" if a >= 0.4 else "weak" if a >= 0.2 else "negligible"


def multivariate_anomalies(df: pd.DataFrame, cols: list[str], limit: int = 15) -> list[dict[str, Any]]:
    """Rows that are unusual across several measures at once (Isolation Forest)."""
    if len(cols) < 2:
        return []
    d = df[cols].dropna()
    if len(d) < 50:
        return []
    from sklearn.ensemble import IsolationForest

    model = IsolationForest(n_estimators=100, contamination="auto", random_state=0)
    model.fit(d)
    score = model.decision_function(d)
    pred = model.predict(d)
    res = pd.DataFrame({"row": d.index, "score": score, "flag": pred}).sort_values("score")
    res = res[res["flag"] == -1].head(limit)
    return [{"row": int(r.row), "score": float(r.score)} for r in res.itertuples()]


def stats_for_sheet(sp: SheetProfile, df: pd.DataFrame, max_cols: int = 10) -> tuple[dict[str, Any], list[Calc]]:
    sn, sid = sp.name, slug(sp.name)
    ms = [c for c in measures_of(sp) if df[c.name].nunique() > 1][:max_cols]
    calcs: list[Calc] = []
    dists: dict[str, Any] = {}
    outl: dict[str, Any] = {}
    for c in ms:
        s = df[c.name]
        d = distribution(s)
        if not d:
            continue
        dists[c.name] = d
        o = outliers_iqr(s)
        if len(o):
            outl[c.name] = {
                "count": int(len(o)), "low": clean_num(o["low"].iloc[0]), "high": clean_num(o["high"].iloc[0]),
                "rows": [{"row": int(r.row), "value": clean_num(r.value)} for r in o.sort_values("value", key=lambda v: -abs(v - d["median"])).head(25).itertuples()],
            }
            pct = len(o) / d["n"] * 100
            calcs.append(mk(f"{sid}:{slug(c.name)}:outliers", f"Outliers in {c.name}", "statistics", len(o), "",
                            f"Values more than 1.5 x IQR outside the quartiles of {c.name}.", sn, [c.name],
                            "values < Q1 - 1.5 x IQR or > Q3 + 1.5 x IQR", f"{len(o)} value(s) ({pct:.1f}%) fall outside [{fmt_num(o['low'].iloc[0])}, {fmt_num(o['high'].iloc[0])}]. Unusual is not the same as wrong: check each one before removing it.",
                            n=d["n"], missing_ratio=c.missing_pct / 100, detail=outl[c.name]))
        calcs.append(mk(f"{sid}:{slug(c.name)}:std", f"Standard deviation of {c.name}", "statistics", d.get("std"), "", f"Typical spread of {c.name} around its mean.", sn, [c.name],
                        f"STDEV([{c.name}])", f"Values typically differ from the mean ({fmt_num(d['mean'])}) by about {fmt_num(d.get('std'))}.",
                        n=d["n"], missing_ratio=c.missing_pct / 100, excel={"op": "agg", "fn": "STDEV", "column": c.name}) if d.get("std") is not None else None) if d.get("std") is not None else None
        if d.get("variance") is not None:
            calcs.append(mk(f"{sid}:{slug(c.name)}:var", f"Variance of {c.name}", "statistics", d["variance"], "", f"Squared spread of {c.name}.", sn, [c.name],
                            f"VAR([{c.name}])", f"Variance is {fmt_num(d['variance'])} (the square of the standard deviation).", n=d["n"], missing_ratio=c.missing_pct / 100,
                            excel={"op": "agg", "fn": "VAR", "column": c.name}))
        if d.get("skew") is not None and abs(d["skew"]) >= 1 and d["n"] >= 20:
            side = "right (a few very large values)" if d["skew"] > 0 else "left (a few very small values)"
            calcs.append(mk(f"{sid}:{slug(c.name)}:skew", f"Skewness of {c.name}", "statistics", d["skew"], "", f"Asymmetry of the {c.name} distribution.", sn, [c.name],
                            f"SKEW([{c.name}])", f"Skewness {d['skew']:.2f}: the distribution is stretched to the {side}, so the mean ({fmt_num(d['mean'])}) differs from the median ({fmt_num(d['median'])}).",
                            n=d["n"], excel={"op": "agg", "fn": "SKEW", "column": c.name}))
    calcs = [c for c in calcs if c is not None]
    cor = correlations(df, [c.name for c in ms])
    strong = [x for x in cor if abs(x["r"]) >= 0.4 and (x["p_value"] or 1) < 0.05]
    for x in strong[:3]:
        lvl = confidence_for(x["n"])[0]
        calcs.append(mk(f"{sid}:corr:{slug(x['a'])}:{slug(x['b'])}", f"Correlation {x['a']} vs {x['b']}", "statistics", x["r"], "",
                        f"Pearson correlation between {x['a']} and {x['b']}.", sn, [x["a"], x["b"]], f"CORREL([{x['a']}], [{x['b']}])",
                        f"r = {x['r']:.2f}: a {strength(x['r'])} {'positive' if x['r'] > 0 else 'negative'} linear relationship (n = {x['n']}, p = {x['p_value']:.3g}). Correlation does not show that one causes the other.",
                        confidence=(lvl, f"n = {x['n']}, p = {x['p_value']:.3g}"), display=f"{x['r']:.2f}", excel={"op": "correl", "a": x["a"], "b": x["b"]},
                        detail={"spearman": x["spearman"], "n": x["n"], "p_value": x["p_value"]}))
    anomalies = multivariate_anomalies(df, [c.name for c in ms][:6])
    if anomalies:
        calcs.append(mk(f"{sid}:anomaly:multi", "Unusual rows across several measures", "statistics", len(anomalies), "",
                        "Rows flagged by an Isolation Forest model as unusual when several measures are considered together.", sn, [c.name for c in ms][:6],
                        "IsolationForest(n_estimators=100, random_state=0) on the measure columns", f"{len(anomalies)} row(s) look unusual in combination. This is a screening tool, not proof of error.",
                        n=len(df), extra="unsupervised model", confidence=("medium", f"unsupervised model on {len(df)} rows"), detail={"rows": anomalies}))
    # time anomaly: period change z-score
    t = primary_time(sp)
    ts_anom = []
    pm = ms[0] if ms else None
    if t is not None and pm is not None:
        from .calcs import time_series, agg_for
        ts, grain = time_series(df, t.name, pm.name, agg_for(pm))
        ts = ts[ts["coverage"] >= 0.9]
        if len(ts) >= 8:
            v = ts["value"].astype(float).to_numpy()
            ch = np.diff(v)
            sd = ch.std(ddof=1)
            if sd > 0:
                z = (ch - ch.mean()) / sd
                for i in np.where(np.abs(z) > 2.5)[0]:
                    ts_anom.append({"period": ts.iloc[i + 1]["period"], "value": clean_num(v[i + 1]), "previous": clean_num(v[i]), "z": float(z[i])})
    result = {
        "distributions": dists, "outliers": outl, "correlations": cor[:60], "multivariate_anomalies": anomalies,
        "time_anomalies": ts_anom, "measures": [c.name for c in ms],
    }
    return result, calcs
