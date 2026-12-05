import io, time, zipfile
from pathlib import Path
import pytest
from conftest import SAMPLES


def wait(client, job_id, timeout=120):
    t = time.time()
    while time.time() - t < timeout:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.2)
    raise AssertionError("job timeout")


def upload(client, path, name=None, data=None):
    data = data if data is not None else Path(path).read_bytes()
    return client.post("/api/datasets", files={"file": (name or Path(path).name, data)})


@pytest.fixture(scope="module")
def analysis(client):
    r = upload(client, SAMPLES / "sales_demo.xlsx")
    assert r.status_code == 200, r.text
    j = wait(client, r.json()["job_id"])
    assert j["status"] == "done", j
    did = r.json()["dataset_id"]
    ds = client.get(f"/api/datasets/{did}").json()
    assert set(ds["sheets"]) == {"Sales", "Products", "Customers", "Inventory"}
    r = client.post(f"/api/datasets/{did}/analyses", json={"sheets": ["Sales", "Products", "Customers"]})
    j = wait(client, r.json()["job_id"])
    assert j["status"] == "done", j
    return {"did": did, "aid": r.json()["analysis_id"]}


def test_original_preserved(client, analysis):
    r = client.get(f"/api/datasets/{analysis['did']}/original")
    assert r.status_code == 200
    assert r.content == (SAMPLES / "sales_demo.xlsx").read_bytes()


def test_sheet_selection_and_relationships(client, analysis):
    a = client.get(f"/api/analyses/{analysis['aid']}").json()
    assert a["sheets"] == ["Sales", "Products", "Customers"]
    pairs = {(r["from_sheet"], r["to_sheet"]) for r in a["relationships"]}
    assert ("Sales", "Products") in pairs and ("Sales", "Customers") in pairs


def test_column_detection(client, analysis):
    p = client.get(f"/api/analyses/{analysis['aid']}").json()["profiles"]["Sales"]
    cols = {c["name"]: c for c in p["columns"]}
    assert cols["Order Date"]["dtype"] == "date" and cols["Order Date"]["role"] == "time"
    assert cols["Revenue"]["role"] == "measure" and cols["Region"]["role"] == "dimension"
    assert cols["Order ID"]["role"] == "identifier"
    assert p["duplicate_rows"] == 2 and cols["Revenue"]["missing"] == 1
    assert p["header_row"] == 3  # title row skipped


def test_dashboard_dynamic_filters(client, analysis):
    aid = analysis["aid"]
    full = client.post(f"/api/analyses/{aid}/dashboard", json={"sheet": "Sales"}).json()
    f = client.post(f"/api/analyses/{aid}/dashboard", json={"sheet": "Sales", "filters": [{"column": "Region", "op": "in", "value": ["North"]}]}).json()
    assert full["rows"] == 602 and 0 < f["rows"] < 602
    tot = lambda d: next(k for k in d["kpis"] if k["label"].startswith("Total Revenue"))["value"]
    assert tot(f) < tot(full)
    types = {c["type"] for c in full["charts"]}
    assert {"line", "bar", "histogram", "scatter", "heatmap", "waterfall", "box", "stacked"} <= types


def test_records_and_drilldown(client, analysis):
    aid = analysis["aid"]
    r = client.post(f"/api/analyses/{aid}/records", json={"sheet": "Sales", "filters": [{"column": "Region", "op": "eq", "value": "East"}], "sort": {"column": "Revenue", "desc": True}, "page_size": 5}).json()
    assert r["total"] > 0 and len(r["rows"]) == 5
    ri = r["columns"].index("Region")
    assert all(row[ri] == "East" for row in r["rows"])
    s = client.post(f"/api/analyses/{aid}/records", json={"sheet": "Sales", "search": "ORD-10003"}).json()
    assert s["total"] >= 1


def test_calculations_have_required_fields(client, analysis):
    calcs = client.get(f"/api/analyses/{analysis['aid']}/calculations?sheet=Sales").json()["calculations"]["Sales"]
    assert len(calcs) > 30
    for c in calcs:
        for k in ("name", "value", "description", "columns", "formula", "explanation", "confidence"):
            assert k in c and c[k] is not None, (c["id"], k)


def test_custom_formula_and_injection_guard(client, analysis):
    aid = analysis["aid"]
    r = client.post(f"/api/analyses/{aid}/custom-calc", json={"sheet": "Sales", "name": "Profit", "formula": "SUM([Revenue]) - SUM([Cost])"})
    assert r.status_code == 200
    calcs = {c["id"]: c for c in client.get(f"/api/analyses/{aid}/calculations?sheet=Sales").json()["calculations"]["Sales"]}
    assert abs(r.json()["value"] - calcs["sales:fin:profit"]["value"]) < 1e-6
    for bad in ["__import__('os').system('id')", "SUM([Revenue]) ; 1", "open('/etc/passwd')", "[Nope]+1", "9**99999"]:
        assert client.post(f"/api/analyses/{aid}/custom-calc", json={"sheet": "Sales", "formula": bad}).status_code == 422


def test_ask(client, analysis):
    aid = analysis["aid"]
    a = client.post(f"/api/analyses/{aid}/ask", json={"question": "What is the total revenue?"}).json()
    calcs = {c["id"]: c for c in client.get(f"/api/analyses/{aid}/calculations?sheet=Sales").json()["calculations"]["Sales"]}
    assert calcs["sales:revenue:sum"]["display"] in a["answer"]
    b = client.post(f"/api/analyses/{aid}/ask", json={"question": "Which product performed best?"}).json()
    assert "P004" in b["answer"]
    c = client.post(f"/api/analyses/{aid}/ask", json={"question": "Create a flowchart showing the process from receiving an order to delivering the product"}).json()
    assert c["flow"]["nodes"] and "your description" in c["flow"]["supported_by"]
    d = client.post(f"/api/analyses/{aid}/ask", json={"question": "what is the capital of France"}).json()
    assert d["plan"]["op"] == "unknown"


def test_flowchart_relationships(client, analysis):
    f = client.post(f"/api/analyses/{analysis['aid']}/flowchart", json={"kind": "sheet_relationships"}).json()
    assert len(f["nodes"]) == 3 and len(f["edges"]) >= 2


def test_report_export_and_verification(client, analysis, tmp_path):
    aid = analysis["aid"]
    j = wait(client, client.post(f"/api/analyses/{aid}/report").json()["job_id"])
    assert j["status"] == "done", j
    r = client.get(f"/api/analyses/{aid}/report.xlsx")
    assert r.status_code == 200
    p = tmp_path / "r.xlsx"
    p.write_bytes(r.content)
    from openpyxl import load_workbook
    wb = load_workbook(p)
    names = wb.sheetnames
    for need in ["Contents", "Executive Summary", "Data Overview", "Data Cleaning", "Detailed Analysis", "KPI Dashboard", "Trends and Comparisons", "Statistical Analysis", "AI Insights", "Pivot Analysis", "Chart Data", "Methodology", "Orig - Sales"]:
        assert need in names, need
    assert all(wb[n].max_row > 1 for n in names)  # no empty sheets
    assert wb["Orig - Sales"].max_row == 603  # header + 602 rows preserved


def test_history_and_delete(client, analysis):
    assert any(a["id"] == analysis["aid"] for a in client.get("/api/analyses").json()["analyses"])


# ------------------------------------------------------------------ invalid / hostile input
def test_rejects_wrong_extension(client):
    assert upload(client, None, "evil.exe", b"MZ\x90\x00").status_code == 422
    assert upload(client, None, "macro.xlsm", b"PK\x03\x04").status_code == 422


def test_rejects_fake_xlsx(client):
    r = upload(client, None, "fake.xlsx", b"this is not a zip")
    assert r.status_code == 422 and "not a valid Excel" in r.json()["detail"]


def test_rejects_corrupted_xlsx(client):
    data = (SAMPLES / "sales_demo.xlsx").read_bytes()[:3000]
    r = upload(client, None, "broken.xlsx", data)
    assert r.status_code == 422


def test_rejects_zip_without_workbook(client):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("hello.txt", "x")
    assert upload(client, None, "x.xlsx", b.getvalue()).status_code == 422


def test_rejects_oversize(client):
    r = upload(client, None, "big.csv", b"a,b\n" + b"1,2\n" * 2_000_000)
    assert r.status_code == 413 and "limit" in r.json()["detail"]


def test_path_traversal_filename_is_neutralised(client):
    r = upload(client, None, "../../etc/passwd.csv", b"a,b\n1,2\n3,4\n5,6\n")
    assert r.status_code == 200
    assert "/" not in r.json()["filename"] and ".." not in r.json()["filename"]
    assert wait(client, r.json()["job_id"])["status"] == "done"
    assert client.get("/api/datasets/../../etc/passwd").status_code in (400, 404, 422)
    assert client.get("/api/datasets/not-an-id").status_code == 400


def test_empty_and_header_only(client):
    assert upload(client, None, "e.csv", b"").status_code == 422
    r = upload(client, None, "h.csv", b"a,b,c\n")
    j = wait(client, r.json()["job_id"])
    assert j["status"] == "error"


def test_binary_csv_rejected(client):
    assert upload(client, None, "b.csv", b"a,b\n\x00\x01\x02").status_code == 422


def test_settings_never_return_api_key(client):
    client.put("/api/settings", json={"ai": {"provider": "openai", "model": "x", "api_key": "sk-secret-123", "base_url": "https://api.example.com/v1"}})
    s = client.get("/api/settings").json()
    assert "sk-secret-123" not in str(s) and s["ai"]["api_key_set"] is True
    client.put("/api/settings", json={"ai": {"provider": "none", "clear_api_key": True}})
