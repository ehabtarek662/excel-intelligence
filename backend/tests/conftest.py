import os, sys, tempfile
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "samples"
os.environ["EI_DATA_DIR"] = tempfile.mkdtemp(prefix="ei-test-")
os.environ["EI_MAX_UPLOAD_MB"] = "5"
sys.path.insert(0, str(ROOT / "backend"))


@pytest.fixture(scope="session", autouse=True)
def samples():
    if not (SAMPLES / "sales_demo.xlsx").exists():
        import subprocess
        subprocess.run([sys.executable, str(SAMPLES / "generate_samples.py")], check=True)
    return SAMPLES


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from excel_intelligence.api.app import app
    with TestClient(app) as c:
        yield c
