"""Independent verification of an exported report: recalculate every live formula
with LibreOffice (headless) and compare with the engine's value."""
from __future__ import annotations

import math
import os
import shutil
import subprocess
import tempfile
from typing import Any

from openpyxl import load_workbook


def recalc_with_libreoffice(path: str, timeout: int = 180) -> str | None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    out = tempfile.mkdtemp(prefix="ei-recalc-")
    prof = tempfile.mkdtemp(prefix="ei-lo-profile-")
    subprocess.run([soffice, f"-env:UserInstallation=file://{prof}", "--headless", "--convert-to", "xlsx:Calc MS Excel 2007 XML", "--outdir", out, path],
                   check=True, capture_output=True, timeout=timeout)
    return os.path.join(out, os.path.basename(path))


def verify_report(path: str, formulas: list[dict[str, Any]], rel_tol: float = 1e-6) -> dict[str, Any]:
    recalced = recalc_with_libreoffice(path)
    if recalced is None:
        return {"checked": 0, "mismatches": [], "skipped": "LibreOffice not available"}
    wb = load_workbook(recalced, data_only=True)
    bad, ok = [], 0
    for f in formulas:
        v = wb[f["sheet"]][f["cell"]].value
        exp = f["expected"]
        tol = f.get("tol", rel_tol)
        if isinstance(v, (int, float)) and not math.isnan(exp) and abs(v - exp) <= max(tol * max(abs(exp), 1.0), 1e-6):
            ok += 1
        else:
            bad.append({**f, "recalculated": v})
    shutil.rmtree(os.path.dirname(recalced), ignore_errors=True)
    return {"checked": len(formulas), "matched": ok, "mismatches": bad}
