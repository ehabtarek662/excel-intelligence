"""Safe loading of .xlsx / .xls / .csv files (treated as untrusted input).

Nothing here executes macros, follows external links, or touches the network.
The original file is only ever opened for reading.
"""
from __future__ import annotations

import csv
import io
import os
import zipfile
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv"}
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MAX_UNCOMPRESSED_BYTES = 2 * 1024**3  # zip-bomb guard
MAX_ZIP_RATIO = 400


class FileRejected(Exception):
    """The file cannot be analysed. The message is safe to show to the user."""


@dataclass
class RawSheet:
    name: str
    df: pd.DataFrame  # raw values, original dtypes (object), header applied
    header_row: int  # 1-based row of the header in the original sheet
    first_col: int  # 0-based column offset in the original sheet
    row_numbers: list[int] = field(default_factory=list)  # original row per df row
    formula_count: int = 0
    formula_columns: dict[str, dict[str, Any]] = field(default_factory=dict)
    dropped_empty_columns: int = 0
    dropped_empty_rows: int = 0
    notes: list[str] = field(default_factory=list)


@dataclass
class LoadedFile:
    filename: str
    kind: str  # xlsx | xls | csv
    sheets: list[RawSheet]
    warnings: list[str] = field(default_factory=list)


def col_letter(idx0: int) -> str:
    s, n = "", idx0 + 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def validate_file(path: str, max_bytes: int, original_name: str | None = None) -> tuple[str, list[str]]:
    """Return (kind, warnings) or raise FileRejected."""
    name = original_name or os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        if ext in (".xlsm", ".xlsb", ".xltm"):
            raise FileRejected(
                f"'{ext}' files (macro-enabled or binary workbooks) are not supported. "
                "Save a copy as .xlsx or .csv without macros and upload that."
            )
        raise FileRejected(f"Unsupported file type '{ext or 'unknown'}'. Upload .xlsx, .xls or .csv.")
    size = os.path.getsize(path)
    if size == 0:
        raise FileRejected("The file is empty.")
    if size > max_bytes:
        raise FileRejected(
            f"The file is {size / 1024 / 1024:.1f} MB, above the configured limit of {max_bytes / 1024 / 1024:.0f} MB. "
            "Split the workbook, export the largest sheet to CSV, or raise EI_MAX_UPLOAD_MB."
        )
    warnings: list[str] = []
    with open(path, "rb") as fh:
        head = fh.read(8)
    if ext == ".xlsx":
        if head[:2] != b"PK":
            raise FileRejected("This file has an .xlsx name but is not a valid Excel workbook (it is not a zip container).")
        try:
            with zipfile.ZipFile(path) as z:
                infos = z.infolist()
                total = sum(i.file_size for i in infos)
                comp = sum(i.compress_size for i in infos) or 1
                if total > MAX_UNCOMPRESSED_BYTES or (total / comp > MAX_ZIP_RATIO and total > 50 * 1024 * 1024):
                    raise FileRejected("The workbook expands to an unsafe size when unpacked (possible zip bomb). It was rejected.")
                names = [i.filename for i in infos]
                if any(n.startswith("/") or ".." in n.split("/") for n in names):
                    raise FileRejected("The workbook contains unsafe internal paths and was rejected.")
                if "xl/workbook.xml" not in names:
                    raise FileRejected("The file is a zip archive but not an Excel workbook (xl/workbook.xml is missing).")
                if any("vbaProject" in n for n in names):
                    warnings.append("The workbook contains macros. They were ignored and never executed.")
                if any(n.startswith("xl/externalLinks/") for n in names):
                    warnings.append("The workbook links to external files. Those links were not followed; cached values were used.")
        except zipfile.BadZipFile:
            raise FileRejected("The workbook is corrupted (the zip structure cannot be read).")
        return "xlsx", warnings
    if ext == ".xls":
        if head != OLE_MAGIC:
            raise FileRejected("This file has an .xls name but is not a valid legacy Excel workbook.")
        return "xls", warnings
    # csv
    with open(path, "rb") as fh:
        sample = fh.read(4096)
    if b"\x00" in sample:
        raise FileRejected("This file has a .csv name but contains binary data.")
    return "csv", warnings


# ---------------------------------------------------------------- helpers

def _is_empty(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and np.isnan(v):
        return True
    if isinstance(v, str) and v.strip() == "":
        return True
    return False


def _matrix_to_sheet(name: str, matrix: list[list[Any]], max_rows: int) -> RawSheet | None:
    # trim empty edges
    rows = [(i, r) for i, r in enumerate(matrix) if any(not _is_empty(c) for c in r)]
    if not rows:
        return None
    width = max(len(r) for _, r in rows)
    cols_used = [j for j in range(width) if any(j < len(r) and not _is_empty(r[j]) for _, r in rows)]
    first_col = cols_used[0]
    # header detection
    probe = rows[:30]
    counts = [sum(1 for j in cols_used if j < len(r) and not _is_empty(r[j])) for _, r in probe]
    widest = max(counts)
    hdr_pos = 0
    for k, (i, r) in enumerate(probe):
        vals = [r[j] for j in cols_used if j < len(r) and not _is_empty(r[j])]
        strs = sum(1 for v in vals if isinstance(v, str))
        if len(vals) >= 0.6 * widest and strs >= 0.5 * len(vals):
            hdr_pos = k
            break
    hdr_i, hdr = rows[hdr_pos]
    names: list[str] = []
    seen: dict[str, int] = {}
    for n, j in enumerate(cols_used):
        v = hdr[j] if j < len(hdr) else None
        label = str(v).strip() if not _is_empty(v) else f"Column {n + 1}"
        if label in seen:
            seen[label] += 1
            label = f"{label}_{seen[label]}"
        else:
            seen[label] = 1
        names.append(label)
    body = rows[hdr_pos + 1:]
    if len(body) > max_rows:
        raise FileRejected(
            f"Sheet '{name}' has {len(body):,} rows, above the configured limit of {max_rows:,}. "
            "Filter or split the data, or raise EI_MAX_ROWS."
        )
    data = [[(r[j] if j < len(r) else None) for j in cols_used] for _, r in body]
    df = pd.DataFrame(data, columns=names, dtype=object)
    df = df.where(df.notna(), None)
    sheet = RawSheet(
        name=name,
        df=df,
        header_row=hdr_i + 1,
        first_col=first_col,
        row_numbers=[i + 1 for i, _ in body],
    )
    skipped_cols = width - len(cols_used)
    sheet.dropped_empty_columns = max(0, skipped_cols)
    if hdr_pos > 0:
        sheet.notes.append(f"Skipped {hdr_pos} non-empty row(s) above the header (titles or notes).")
    gap_rows = (body[-1][0] - hdr_i) - len(body) if body else 0
    if gap_rows > 0:
        sheet.dropped_empty_rows = gap_rows
        sheet.notes.append(f"Ignored {gap_rows} fully empty row(s) inside the data.")
    return sheet


def _load_xlsx(path: str, max_rows: int) -> list[RawSheet]:
    from openpyxl import load_workbook

    try:
        wb_v = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise FileRejected(f"The workbook could not be read: {exc.__class__.__name__}. It may be corrupted or password protected.")
    sheets: list[RawSheet] = []
    try:
        wb_f = load_workbook(path, read_only=True, data_only=False)
    except Exception:  # noqa: BLE001
        wb_f = None
    for ws in wb_v.worksheets:
        if getattr(ws, "sheet_state", "visible") != "visible":
            continue
        matrix = [list(r) for r in ws.iter_rows(values_only=True)]
        sheet = _matrix_to_sheet(ws.title, matrix, max_rows)
        if sheet is None:
            continue
        if wb_f is not None:
            _collect_formulas(wb_f[ws.title], sheet)
        sheets.append(sheet)
    wb_v.close()
    if wb_f is not None:
        wb_f.close()
    return sheets


def _collect_formulas(ws: Any, sheet: RawSheet) -> None:
    cols = list(sheet.df.columns)
    total = 0
    info: dict[str, dict[str, Any]] = {}
    for row in ws.iter_rows(min_row=sheet.header_row + 1):
        for cell in row:
            if getattr(cell, "data_type", None) != "f":
                continue
            idx = (cell.column - 1) - sheet.first_col
            if idx < 0 or idx >= len(cols):
                continue
            total += 1
            d = info.setdefault(cols[idx], {"count": 0, "examples": []})
            d["count"] += 1
            if len(d["examples"]) < 3:
                f = cell.value if isinstance(cell.value, str) else getattr(cell.value, "text", str(cell.value))
                d["examples"].append({"cell": f"{col_letter(cell.column - 1)}{cell.row}", "formula": str(f)[:200]})
    sheet.formula_count = total
    sheet.df.attrs['formula_columns'] = info
    sheet.formula_columns = info
    if total:
        empty_cached = int(sheet.df[list(info)].isna().to_numpy().sum()) if info else 0
        if empty_cached:
            sheet.notes.append(
                f"{total} formula cell(s) found; {empty_cached} have no cached value (file was never recalculated in Excel), so they count as empty."
            )
        else:
            sheet.notes.append(f"{total} formula cell(s) found. Their cached results are analysed; formulas are listed in the report.")


def _decode_csv(path: str) -> str:
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "cp1256", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def _load_csv(path: str, max_rows: int, name: str) -> list[RawSheet]:
    text = _decode_csv(path)
    try:
        dialect = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    matrix: list[list[Any]] = []
    for r in reader:
        matrix.append([c if c != "" else None for c in r])
        if len(matrix) > max_rows + 50:
            break
    base = os.path.splitext(name)[0][:31] or "Sheet1"
    sheet = _matrix_to_sheet(base, matrix, max_rows)
    return [sheet] if sheet else []


def _load_xls(path: str, max_rows: int) -> list[RawSheet]:
    try:
        raw = pd.read_excel(path, sheet_name=None, header=None, engine="xlrd", dtype=object)
    except Exception as exc:  # noqa: BLE001
        raise FileRejected(f"The legacy workbook could not be read: {exc.__class__.__name__}. It may be corrupted or password protected.")
    sheets = []
    for nm, df in raw.items():
        matrix = df.where(df.notna(), None).values.tolist()
        s = _matrix_to_sheet(str(nm), matrix, max_rows)
        if s:
            s.notes.append("Legacy .xls: formulas are not inspectable, cached values are analysed.")
            sheets.append(s)
    return sheets


def load_file(path: str, original_name: str | None = None, max_bytes: int = 50 * 1024 * 1024, max_rows: int = 1_000_000) -> LoadedFile:
    kind, warnings = validate_file(path, max_bytes, original_name)
    name = original_name or os.path.basename(path)
    if kind == "xlsx":
        sheets = _load_xlsx(path, max_rows)
    elif kind == "xls":
        sheets = _load_xls(path, max_rows)
    else:
        sheets = _load_csv(path, max_rows, name)
    empty = [s_.name for s_ in sheets if len(s_.df) == 0]
    sheets = [s_ for s_ in sheets if len(s_.df) > 0]
    if not sheets:
        raise FileRejected("No worksheet with data rows was found" + (" (only headers or empty sheets)." if empty else "."))
    if len(sheets) > 60:
        raise FileRejected(f"The workbook has {len(sheets)} worksheets, above the supported limit of 60.")
    if empty:
        warnings.append("Skipped worksheet(s) without data rows: " + ", ".join(empty))
    return LoadedFile(filename=name, kind=kind, sheets=sheets, warnings=warnings)
