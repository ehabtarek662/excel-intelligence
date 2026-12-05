from __future__ import annotations

import math
import re
from typing import Any

import numpy as np
import pandas as pd


def slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", str(text)).strip("_").lower()
    return s or "x"


def is_nan(v: Any) -> bool:
    try:
        return v is None or (isinstance(v, float) and math.isnan(v)) or bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def clean_num(v: Any) -> Any:
    """JSON-safe number (no NaN / inf / numpy types)."""
    if is_nan(v):
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if math.isinf(f) else f
    if isinstance(v, (pd.Timestamp,)):
        return v.isoformat()
    return v


def jsonable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, (np.ndarray,)):
        return [jsonable(v) for v in obj.tolist()]
    if isinstance(obj, (pd.Timestamp,)):
        return obj.isoformat()
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if hasattr(obj, "to_dict") and callable(obj.to_dict) and not isinstance(obj, (pd.DataFrame, pd.Series)):
        return jsonable(obj.to_dict())
    return clean_num(obj)


def fmt_num(v: Any, unit: str = "", digits: int | None = None) -> str:
    """Human display of a number. Deterministic so insights can be verified."""
    if v is None or is_nan(v):
        return "n/a"
    if isinstance(v, str):
        return v
    f = float(v)
    if unit == "%":
        return f"{f:,.1f}%"
    a = abs(f)
    if digits is None:
        if float(f).is_integer() and a < 1e15:
            digits = 0
        elif a >= 1000:
            digits = 0
        elif a >= 100:
            digits = 1
        elif a >= 1:
            digits = 2
        else:
            digits = 3
    s = f"{f:,.{digits}f}"
    return f"{s} {unit}".strip() if unit and unit != "%" else s


def confidence_for(n: int, missing_ratio: float = 0.0, extra: str | None = None) -> tuple[str, str]:
    """Reliability indicator from sample size and missing data."""
    if n < 10:
        level, why = "low", f"only {n} values"
    elif n < 30:
        level, why = "medium", f"{n} values (small sample)"
    else:
        level, why = "high", f"{n} values"
    if missing_ratio > 0.2:
        level = {"high": "medium", "medium": "low", "low": "low"}[level]
        why += f", {missing_ratio:.0%} of the column is empty"
    if extra:
        why += f"; {extra}"
    return level, why
