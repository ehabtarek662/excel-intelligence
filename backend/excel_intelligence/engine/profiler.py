"""Column type detection, roles, semantics, data-quality issues, domain detection."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

import numpy as np
import pandas as pd

from .common import clean_num, is_nan
from .loader import RawSheet

# ---------------------------------------------------------------- semantics
SEMANTIC_KEYWORDS: dict[str, list[str]] = {
    "revenue": ["revenue", "sales", "turnover", "income", "إيراد", "ايراد", "مبيعات"],
    "amount": ["amount", "total", "value", "المبلغ", "اجمالي", "إجمالي", "قيمة"],
    "cost": ["cost", "expense", "spend", "تكلفة", "مصروف", "مصاريف"],
    "profit": ["profit", "margin", "earning", "ربح", "أرباح"],
    "cogs": ["cogs", "cost of goods", "cost_of_goods"],
    "price": ["price", "rate", "سعر"],
    "quantity": ["quantity", "qty", "units", "count", "volume", "كمية", "عدد"],
    "discount": ["discount", "خصم"],
    "budget": ["budget", "plan", "target", "forecast", "ميزانية"],
    "actual": ["actual", "spent", "فعلي"],
    "inventory": ["inventory", "stock", "on hand", "on_hand", "مخزون"],
    "reorder": ["reorder", "re-order", "min stock", "safety stock"],
    "customer": ["customer", "client", "buyer", "عميل"],
    "order": ["order", "invoice", "transaction", "طلب", "فاتورة"],
    "product": ["product", "item", "sku", "منتج", "صنف"],
    "category": ["category", "type", "class", "segment", "group", "فئة", "نوع"],
    "region": ["region", "country", "city", "branch", "area", "location", "منطقة", "فرع", "مدينة"],
    "department": ["department", "dept", "team", "division", "قسم"],
    "employee": ["employee", "staff", "worker", "manager", "موظف"],
    "salary": ["salary", "wage", "pay", "compensation", "راتب"],
    "performance": ["performance", "rating", "score", "kpi", "تقييم"],
    "status": ["status", "state", "stage", "phase", "حالة"],
    "date": ["date", "time", "month", "day", "created", "تاريخ"],
    "start": ["start", "begin", "hire"],
    "end": ["end", "due", "deadline", "finish", "completed"],
    "channel": ["channel", "source", "campaign", "medium"],
    "cpu": ["cpu", "processor"],
    "memory": ["memory", "ram", "mem"],
    "disk": ["disk", "storage", "iops"],
    "latency": ["latency", "response", "ping", "duration"],
    "errors": ["error", "failure", "incident", "alert", "downtime"],
    "uptime": ["uptime", "availability"],
    "task": ["task", "ticket", "issue", "story", "milestone", "مهمة"],
    "hours": ["hours", "effort", "estimate", "duration"],
}

DOMAIN_PACKS: dict[str, list[str]] = {
    "Financial / accounting": ["amount", "cost", "profit", "budget", "actual", "revenue"],
    "Sales / revenue": ["revenue", "price", "quantity", "discount", "customer", "product", "order"],
    "Inventory / stock": ["inventory", "reorder", "product", "quantity", "cogs", "price"],
    "HR / employees": ["employee", "salary", "department", "performance", "start"],
    "Customer / marketing": ["customer", "channel", "order", "category", "revenue"],
    "IT infrastructure / operations": ["cpu", "memory", "disk", "latency", "errors", "uptime"],
    "Project management": ["task", "status", "end", "start", "hours", "budget"],
}

ID_NAME = re.compile(r"(^|[\s_\-])(id|uuid|guid|code|sku|ref|reference|number|no|num|رقم|كود)([\s_\-]|$)|(id|code)$", re.I)
CURRENCY_SYMBOLS = r"(?:\$|€|£|¥|₹|EGP|USD|EUR|GBP|SAR|AED|LE|L\.E\.|ج\.م|جنيه)"
RE_PERCENT = re.compile(r"^\(?-?\s*\d+(?:[.,]\d+)?\s*%\)?$")
RE_CURRENCY = re.compile(
    rf"^\(?-?\s*(?:{CURRENCY_SYMBOLS}\s*)?-?\s*\d{{1,3}}(?:,\d{{3}})*(?:\.\d+)?\s*(?:{CURRENCY_SYMBOLS})?\)?$|^\(?-?\s*{CURRENCY_SYMBOLS}\s*-?\d+(?:\.\d+)?\)?$|^-?\d+(?:\.\d+)?\s*{CURRENCY_SYMBOLS}$",
    re.I,
)
RE_PLAIN_NUM = re.compile(r"^-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?$")
RE_THOUSANDS = re.compile(r"^-?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
RE_DATE_LIKE = re.compile(
    r"^\s*(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[\s-][A-Za-z]{3,9}[\s,-]*\d{2,4}|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2})(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?)?\s*(?:[AP]M)?\s*$",
    re.I,
)
RE_SLASH = re.compile(r"^\s*(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})")


@dataclass
class ColumnProfile:
    name: str
    index: int
    dtype: str  # integer|decimal|currency|percentage|date|datetime|boolean|categorical|identifier|text|empty
    role: str  # measure|dimension|time|identifier|text|empty
    semantic: str | None
    count: int
    missing: int
    missing_pct: float
    distinct: int
    unique_ratio: float
    sample: list[Any]
    stats: dict[str, Any] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    additive: bool = False
    is_pk_candidate: bool = False
    from_formula: bool = False
    top_values: list[dict[str, Any]] = field(default_factory=list)
    excel_col: str = ""


@dataclass
class Issue:
    severity: str  # info|warning|critical
    type: str
    sheet: str
    column: str | None
    count: int
    message: str


@dataclass
class SheetProfile:
    name: str
    rows: int
    columns: list[ColumnProfile]
    duplicate_rows: int
    duplicate_pct: float
    missing_cells: int
    missing_pct: float
    formula_count: int
    primary_keys: list[list[str]]
    domain: str
    domain_scores: dict[str, int]
    purpose: str
    issues: list[Issue]
    quality_score: float
    notes: list[str]
    header_row: int
    first_col: int
    row_numbers: list[int]
    cleaning: list[str]  # cleaning operations applied

    def col(self, name: str) -> ColumnProfile | None:
        return next((c for c in self.columns if c.name == name), None)

    def by_role(self, role: str) -> list[ColumnProfile]:
        return [c for c in self.columns if c.role == role]


def semantic_of(name: str) -> str | None:
    low = name.lower()
    best = None
    for sem, kws in SEMANTIC_KEYWORDS.items():
        for kw in kws:
            if kw in low:
                # prefer longer keyword match (e.g. 'cost of goods' over 'cost')
                if best is None or len(kw) > best[1]:
                    best = (sem, len(kw))
    return best[0] if best else None


def _num_from_str(s: str) -> float | None:
    t = s.strip()
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()").strip()
    t = re.sub(CURRENCY_SYMBOLS, "", t, flags=re.I).strip()
    t = t.replace("%", "").strip()
    if "," in t and "." not in t and re.fullmatch(r"-?\d+,\d{1,2}", t):
        t = t.replace(",", ".")  # decimal comma
    else:
        t = t.replace(",", "")
    t = t.replace(" ", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _parse_dates(vals: pd.Series) -> tuple[pd.Series, list[str]]:
    """Parse date strings. Returns (datetime series, notes about assumptions)."""
    notes: list[str] = []
    strs = vals.astype(str)
    dayfirst = False
    first_gt12 = second_gt12 = 0
    for s in strs.head(2000):
        m = RE_SLASH.match(s)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > 12:
                first_gt12 += 1
            if b > 12:
                second_gt12 += 1
    if first_gt12 and not second_gt12:
        dayfirst = True
    elif not first_gt12 and not second_gt12 and any(RE_SLASH.match(s) for s in strs.head(200)):
        notes.append("ambiguous day/month order; month-first was assumed")
    elif first_gt12 and second_gt12:
        notes.append("mixed day-first and month-first dates")
    parsed = pd.to_datetime(strs, errors="coerce", dayfirst=dayfirst, format="mixed")
    return parsed, notes


def infer_column(name: str, index: int, s: pd.Series, n_rows: int, formula_cols: dict | None = None,
                 first_col: int = 0) -> tuple[ColumnProfile, pd.Series, list[Issue], list[str]]:
    """Return (profile, cleaned_series, issues, cleaning_notes)."""
    from .loader import col_letter

    issues: list[Issue] = []
    cleaning: list[str] = []
    obj = s.astype(object)
    # normalise empties
    def _norm(v: Any) -> Any:
        if isinstance(v, str):
            t = v.strip()
            return None if t == "" or t.lower() in ("n/a", "na", "null", "none", "-", "--", "#n/a", "nan") else t
        return v
    obj = obj.map(_norm)
    stripped = int(sum(1 for a, b in zip(s.tolist(), obj.tolist()) if isinstance(a, str) and isinstance(b, str) and a != b))
    placeholder = int(sum(1 for a, b in zip(s.tolist(), obj.tolist()) if isinstance(a, str) and a.strip() != "" and b is None))
    if stripped:
        cleaning.append(f"Trimmed leading/trailing spaces in {stripped} value(s) of '{name}'.")
        issues.append(Issue("info", "whitespace", "", name, stripped, f"{stripped} value(s) had leading or trailing spaces (trimmed for analysis)."))
    if placeholder:
        cleaning.append(f"Treated {placeholder} placeholder value(s) (N/A, null, -, ...) in '{name}' as empty.")
    nn = obj[obj.notna()]
    count = len(nn)
    missing = n_rows - count
    prof_common: dict[str, Any] = dict(
        name=name, index=index, count=count, missing=missing,
        missing_pct=(missing / n_rows * 100 if n_rows else 0.0),
        excel_col=col_letter(first_col + index),
        from_formula=bool(formula_cols and name in formula_cols),
    )
    if count == 0:
        p = ColumnProfile(dtype="empty", role="empty", semantic=semantic_of(name), distinct=0, unique_ratio=0.0, sample=[], **prof_common)
        issues.append(Issue("warning", "empty_column", "", name, n_rows, f"Column '{name}' is completely empty."))
        return p, pd.Series([np.nan] * n_rows, index=s.index, dtype=float), issues, cleaning

    vals = nn.tolist()
    is_bool = [isinstance(v, (bool, np.bool_)) for v in vals]
    is_dt = [isinstance(v, (pd.Timestamp,)) or hasattr(v, "year") and hasattr(v, "month") and not isinstance(v, str) for v in vals]
    is_numnat = [isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, (bool, np.bool_)) for v in vals]
    is_str = [isinstance(v, str) for v in vals]
    k = len(vals)
    cleaned: pd.Series
    dtype = "text"

    if sum(is_bool) / k >= 0.9:
        dtype = "boolean"
        cleaned = obj.map(lambda v: bool(v) if isinstance(v, (bool, np.bool_)) else np.nan)
    elif sum(is_dt) / k >= 0.9:
        cleaned = pd.to_datetime(obj.map(lambda v: v if not is_nan(v) and not isinstance(v, str) else pd.NaT), errors="coerce")
        has_time = bool(((cleaned.dropna().dt.hour != 0) | (cleaned.dropna().dt.minute != 0)).any())
        dtype = "datetime" if has_time else "date"
    elif sum(is_numnat) / k >= 0.9 or (sum(is_numnat) / k >= 0.5 and sum(is_str) > 0 and _share_numeric_strings(vals, is_str, k) + sum(is_numnat) / k >= 0.95):
        num = obj.map(lambda v: float(v) if isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, (bool, np.bool_)) else (_num_from_str(v) if isinstance(v, str) else np.nan))
        cleaned = pd.to_numeric(num, errors="coerce")
        bad = int((cleaned.isna() & obj.notna()).sum())
        if bad:
            issues.append(Issue("warning", "mixed_types", "", name, bad, f"{bad} text value(s) in numeric column '{name}' could not be read as numbers (treated as empty)."))
            cleaning.append(f"Converted {bad} non-numeric text value(s) in '{name}' to empty.")
        textnum = int(sum(1 for v in vals if isinstance(v, str) and _num_from_str(v) is not None))
        if textnum:
            issues.append(Issue("warning", "numbers_as_text", "", name, textnum, f"{textnum} number(s) in '{name}' are stored as text."))
            cleaning.append(f"Converted {textnum} number(s) stored as text in '{name}' to real numbers.")
        dtype = _numeric_dtype(name, cleaned)
    else:
        # string column: try percent / currency / numeric strings / dates
        strs = [v for v in vals if isinstance(v, str)]
        ns = len(strs)
        pct = sum(1 for v in strs if RE_PERCENT.match(v)) / max(ns, 1)
        cur = sum(1 for v in strs if RE_CURRENCY.match(v) and (re.search(CURRENCY_SYMBOLS, v, re.I) or RE_THOUSANDS.match(v))) / max(ns, 1)
        plain = sum(1 for v in strs if RE_PLAIN_NUM.match(v) or RE_THOUSANDS.match(v)) / max(ns, 1)
        datel = sum(1 for v in strs if RE_DATE_LIKE.match(v)) / max(ns, 1)
        if ns and ns / k >= 0.9 and pct >= 0.9:
            dtype = "percentage"
            cleaned = obj.map(lambda v: _num_from_str(v) if isinstance(v, str) else (float(v) if isinstance(v, (int, float)) else np.nan))
            cleaned = pd.to_numeric(cleaned, errors="coerce")
            cleaning.append(f"Converted percentage text in '{name}' to numbers (e.g. '12%' becomes 12).")
        elif ns and ns / k >= 0.9 and (cur >= 0.9 or plain >= 0.95):
            dtype = "currency" if cur >= 0.9 and any(re.search(CURRENCY_SYMBOLS, v, re.I) for v in strs) else _numeric_dtype(name, None)
            cleaned = pd.to_numeric(obj.map(lambda v: _num_from_str(v) if isinstance(v, str) else (float(v) if isinstance(v, (int, float)) else np.nan)), errors="coerce")
            dtype = "currency" if dtype == "currency" else _numeric_dtype(name, cleaned)
            issues.append(Issue("warning", "numbers_as_text", "", name, ns, f"Numbers in '{name}' are stored as text."))
            cleaning.append(f"Converted '{name}' from text to numbers.")
        elif ns and ns / k >= 0.9 and datel >= 0.9:
            parsed, dnotes = _parse_dates(obj.map(lambda v: v if isinstance(v, str) else (str(v) if not is_nan(v) else None)).dropna())
            cleaned = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
            cleaned.loc[parsed.index] = parsed
            ok = int(parsed.notna().sum())
            if ok / max(len(parsed), 1) >= 0.9:
                has_time = bool(((parsed.dropna().dt.hour != 0) | (parsed.dropna().dt.minute != 0)).any())
                dtype = "datetime" if has_time else "date"
                cleaning.append(f"Parsed '{name}' from text to dates.")
                for dn in dnotes:
                    issues.append(Issue("warning", "date_format", "", name, ok, f"Dates in '{name}': {dn}."))
                bad = len(parsed) - ok
                if bad:
                    issues.append(Issue("warning", "invalid_dates", "", name, bad, f"{bad} value(s) in '{name}' are not valid dates."))
                fmts = {re.sub(r"\d", "9", v) for v in strs[:2000]}
                if len(fmts) > 3:
                    issues.append(Issue("warning", "mixed_date_formats", "", name, len(fmts), f"'{name}' mixes {len(fmts)} different date layouts."))
            else:
                dtype = "text"
        else:
            dtype = "text"
        if dtype == "text":
            cleaned = obj.map(lambda v: str(v) if not is_nan(v) else np.nan)
            distinct = cleaned.nunique()
            ratio = distinct / max(count, 1)
            avg_len = float(cleaned.dropna().str.len().mean())
            has_space = float(cleaned.dropna().str.contains(" ").mean())
            idname = bool(ID_NAME.search(name))
            if idname and ratio > 0.5:
                dtype = "identifier"
            elif ratio > 0.95 and count >= 20 and avg_len <= 36 and has_space < 0.3:
                dtype = "identifier"
            elif avg_len > 60 or (ratio > 0.8 and has_space > 0.5 and avg_len > 25):
                dtype = "text"
            elif distinct <= 50 or ratio <= 0.25:
                dtype = "categorical"
            elif ratio > 0.8:
                dtype = "identifier" if has_space < 0.3 else "text"
            else:
                dtype = "categorical" if distinct <= 200 else "text"

    if dtype not in ("boolean",) and dtype in ("integer", "decimal"):
        pass
    # ---- identifier by numeric hints
    distinct = int(cleaned.nunique(dropna=True))
    ratio = distinct / max(count, 1)
    if dtype == "integer":
        arr = cleaned.dropna()
        if bool(ID_NAME.search(name)) and ratio > 0.9:
            dtype = "identifier"
        elif ratio == 1.0 and count >= 20 and (arr.diff().dropna() == 1).mean() > 0.95:
            dtype = "identifier"
    # ---- role
    semantic = semantic_of(name)
    if dtype in ("integer", "decimal", "currency", "percentage"):
        role = "measure"
        arr = cleaned.dropna()
        if dtype == "integer" and len(arr) and arr.between(1900, 2100).all() and re.search(r"year|سنة|عام", name, re.I):
            role = "dimension"
        elif dtype == "integer" and distinct <= 12 and count >= 30 and distinct <= count / 10 and semantic not in ("quantity", "revenue", "amount", "salary", "cost"):
            role = "dimension"
    elif dtype in ("date", "datetime"):
        role = "time"
    elif dtype in ("categorical", "boolean"):
        role = "dimension"
    elif dtype == "identifier":
        role = "identifier"
    else:
        role = "text"

    additive = False
    if role == "measure":
        non_additive = ("price", "discount", "performance", "cpu", "memory", "latency", "uptime", "disk")
        low = name.lower()
        additive = dtype != "percentage" and semantic not in non_additive and not re.search(r"avg|average|mean|ratio|rate|%|percent|score|age|rating|temperature|margin|per ", low)

    p = ColumnProfile(
        dtype=dtype, role=role, semantic=semantic, distinct=distinct, unique_ratio=ratio,
        sample=[_sample_val(v) for v in nn.head(5).tolist()], additive=additive, **prof_common,
    )
    # ---- stats / top values
    if role == "measure":
        arr = cleaned.dropna().astype(float)
        if len(arr):
            p.stats = {
                "min": clean_num(arr.min()), "max": clean_num(arr.max()), "mean": clean_num(arr.mean()),
                "median": clean_num(arr.median()), "std": clean_num(arr.std(ddof=1)) if len(arr) > 1 else None,
                "sum": clean_num(arr.sum()),
            }
            if (arr < 0).any() and re.search(r"quantity|qty|count|price|age|salary", name, re.I):
                n_neg = int((arr < 0).sum())
                issues.append(Issue("warning", "negative_values", "", name, n_neg, f"{n_neg} negative value(s) in '{name}', which is normally non-negative."))
    elif role == "time":
        arr = cleaned.dropna()
        p.stats = {"min": arr.min().isoformat(), "max": arr.max().isoformat(), "span_days": int((arr.max() - arr.min()).days)}
    elif role in ("dimension", "identifier", "text"):
        vc = cleaned.dropna().astype(str).value_counts().head(8)
        p.top_values = [{"value": str(k_), "count": int(v_), "pct": float(v_ / max(count, 1) * 100)} for k_, v_ in vc.items()]
    # ---- inconsistent categories (case/whitespace variants)
    if dtype == "categorical":
        raw_vals = pd.Series([v for v in vals if isinstance(v, str)])
        norm = raw_vals.str.strip().str.lower()
        variants = raw_vals.groupby(norm).nunique()
        bad = variants[variants > 1]
        if len(bad):
            examples = []
            for key in list(bad.index)[:3]:
                examples.append("/".join(sorted(set(raw_vals[norm == key]))[:3]))
            issues.append(Issue("warning", "inconsistent_categories", "", name, int(len(bad)),
                                f"'{name}' has {len(bad)} category(ies) spelled with different capitalisation ({'; '.join(examples)})."))
            p.issues.append("inconsistent_categories")
    for it in issues:
        if it.type not in p.issues:
            p.issues.append(it.type)
    return p, cleaned, issues, cleaning


def _share_numeric_strings(vals: list, is_str: list, k: int) -> float:
    return sum(1 for v, st in zip(vals, is_str) if st and _num_from_str(v) is not None) / k


def _numeric_dtype(name: str, cleaned: pd.Series | None) -> str:
    low = name.lower()
    if re.search(r"%|percent|pct|rate$|ratio", low) and cleaned is not None:
        arr = cleaned.dropna()
        if len(arr) and arr.between(0, 100).all() and re.search(r"%|percent|pct", low):
            return "percentage"
    if cleaned is not None:
        arr = cleaned.dropna()
        if len(arr) and (np.mod(arr, 1) == 0).all():
            return "integer"
    return "decimal"


def _sample_val(v: Any) -> Any:
    if isinstance(v, (pd.Timestamp,)):
        return v.isoformat()
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return clean_num(v) if not isinstance(v, str) else v[:60]


def profile_sheet(raw: RawSheet) -> tuple[SheetProfile, pd.DataFrame]:
    """Profile a raw sheet; returns the profile and the typed (cleaned) frame."""
    df = raw.df.reset_index(drop=True)
    n = len(df)
    cols: list[ColumnProfile] = []
    cleaned_cols: dict[str, pd.Series] = {}
    issues: list[Issue] = []
    cleaning: list[str] = []
    for i, name in enumerate(df.columns):
        p, c, iss, cl = infer_column(name, i, df[name], n, raw.formula_columns, raw.first_col)
        for it in iss:
            it.sheet = raw.name
        cols.append(p)
        cleaned_cols[name] = c
        issues.extend(iss)
        cleaning.extend(cl)
    clean_df = pd.DataFrame(cleaned_cols, index=df.index)
    # duplicates over the raw values
    dup = int(clean_df.duplicated(keep="first").sum()) if n else 0
    total_cells = max(n * max(len(cols), 1), 1)
    missing_cells = int(sum(c.missing for c in cols))
    if dup:
        issues.append(Issue("warning", "duplicate_rows", raw.name, None, dup, f"{dup} fully duplicated row(s) ({dup / max(n, 1):.1%}). They are flagged, not removed."))
    for c in cols:
        if c.missing_pct >= 30 and c.dtype != "empty":
            issues.append(Issue("warning" if c.missing_pct < 60 else "critical", "high_missing", raw.name, c.name, c.missing, f"'{c.name}' is {c.missing_pct:.0f}% empty."))
        elif c.missing > 0 and c.missing_pct >= 5:
            issues.append(Issue("info", "missing_values", raw.name, c.name, c.missing, f"'{c.name}' has {c.missing} empty value(s) ({c.missing_pct:.1f}%)."))
    # primary keys
    pks = _primary_keys(clean_df, cols)
    for c in cols:
        c.is_pk_candidate = [c.name] in pks
    # domain
    dom_scores = _domain_scores(raw.name, cols)
    domain = max(dom_scores, key=lambda k_: dom_scores[k_]) if dom_scores and max(dom_scores.values()) >= 2 else "General tabular data"
    inconsistent = len({it.column for it in issues if it.type in ("inconsistent_categories", "mixed_types", "numbers_as_text", "mixed_date_formats", "date_format")})
    score = 100.0 - 100.0 * (missing_cells / total_cells) - min(20.0, 100.0 * dup / max(n, 1)) - min(20.0, 5.0 * inconsistent)
    score = float(max(0.0, round(score, 1)))
    sp = SheetProfile(
        name=raw.name, rows=n, columns=cols, duplicate_rows=dup, duplicate_pct=(dup / n * 100 if n else 0.0),
        missing_cells=missing_cells, missing_pct=missing_cells / total_cells * 100, formula_count=raw.formula_count,
        primary_keys=pks, domain=domain, domain_scores=dom_scores, purpose="", issues=issues, quality_score=score,
        notes=list(raw.notes), header_row=raw.header_row, first_col=raw.first_col, row_numbers=list(raw.row_numbers),
        cleaning=cleaning,
    )
    sp.purpose = describe_purpose(sp)
    return sp, clean_df


def _primary_keys(df: pd.DataFrame, cols: list[ColumnProfile]) -> list[list[str]]:
    n = len(df)
    if n < 2:
        return []
    singles = [c for c in cols if c.role in ("identifier", "dimension", "text")
               if c.missing == 0 and c.distinct == n and c.dtype not in ("decimal", "currency", "percentage", "date", "datetime")]
    singles.sort(key=lambda c: (not bool(ID_NAME.search(c.name)), c.index))
    if singles:
        return [[c.name] for c in singles[:3]]
    cands = [c.name for c in cols if c.role in ("identifier", "dimension", "time") and c.missing == 0 and c.distinct > 1][:8]
    out = []
    for a, b in combinations(cands, 2):
        if not df.duplicated(subset=[a, b]).any():
            out.append([a, b])
        if len(out) >= 2:
            break
    return out


def _domain_scores(sheet_name: str, cols: list[ColumnProfile]) -> dict[str, int]:
    sems = {c.semantic for c in cols if c.semantic}
    sheet_sem = semantic_of(sheet_name)
    if sheet_sem:
        sems.add(sheet_sem)
    scores = {d: len(sems & set(sem_list)) for d, sem_list in DOMAIN_PACKS.items()}
    return {k: v for k, v in scores.items() if v}


def describe_purpose(sp: SheetProfile) -> str:
    measures = [c.name for c in sp.columns if c.role == "measure"][:4]
    dims = [c.name for c in sp.columns if c.role == "dimension"][:3]
    times = [c.name for c in sp.columns if c.role == "time"][:1]
    ids = [c.name for c in sp.columns if c.role == "identifier"][:1]
    parts = [f"{sp.rows:,} records"]
    if ids:
        parts.append(f"one row per {ids[0]}" if sp.primary_keys and [ids[0]] in sp.primary_keys else f"identified by {ids[0]}")
    if measures:
        parts.append("measures: " + ", ".join(measures))
    if dims:
        parts.append("broken down by " + ", ".join(dims))
    if times:
        parts.append(f"over time ({times[0]})")
    kind = sp.domain if sp.domain != "General tabular data" else "general tabular data"
    return f"Looks like {kind}: " + "; ".join(parts) + "."
