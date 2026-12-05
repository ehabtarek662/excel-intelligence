import os, subprocess, shutil, tempfile
OUT = os.path.dirname(os.path.abspath(__file__))
import random, datetime as dt
import numpy as np, pandas as pd
rng = np.random.default_rng(42)
random.seed(42)
products = [("P001","Laptop Pro","Electronics",950,700),("P002","Phone X","Electronics",650,430),("P003","Desk Chair","Furniture",180,95),
            ("P004","Standing Desk","Furniture",420,260),("P005","Notebook Pack","Stationery",12,5),("P006","Pen Set","Stationery",8,3),
            ("P007","Monitor 27","Electronics",320,210),("P008","Bookshelf","Furniture",150,80)]
regions = ["North","South","East","West"]
custs = [f"C{1000+i}" for i in range(60)]
rows=[]
start = dt.date(2024,1,1)
for i in range(600):
    d = start + dt.timedelta(days=int(rng.integers(0, 700)))
    p = products[int(rng.integers(0,len(products)))]
    q = int(rng.integers(1,12))
    price = p[3]*(1+rng.normal(0,0.03))
    disc = float(rng.choice([0,0,0,0.05,0.1]))
    rev = round(q*price*(1-disc),2)
    cost = round(q*p[4],2)
    # growth trend: boost later orders
    rows.append([f"ORD-{10000+i}", d, random.choice(custs), p[0], regions[int(rng.integers(0,4))], q, rev, cost])
df = pd.DataFrame(rows, columns=["Order ID","Order Date","Customer ID","Product ID","Region","Quantity","Revenue","Cost"])
# messy bits
df.loc[5,"Revenue"] = None
df.loc[17,"Revenue"] = 250000.0   # outlier
df = pd.concat([df, df.iloc[[3,3]]])   # duplicates
prod = pd.DataFrame(products, columns=["Product ID","Product Name","Category","List Price","Unit Cost"])
cust = pd.DataFrame({"Customer ID": custs, "Segment": [random.choice(["Enterprise","SMB","Consumer"]) for _ in custs],
                     "Country":[random.choice(["Egypt","UAE","KSA"]) for _ in custs]})
# Inventory sheet
inv = pd.DataFrame({"SKU":[p[0] for p in products], "Stock On Hand":[int(rng.integers(0,200)) for _ in products],
                    "Reorder Level":[40]*len(products), "COGS":[round(float(rng.uniform(300,1500)),0) for _ in products]})
with pd.ExcelWriter(os.path.join(OUT,"sales_demo.xlsx"), engine="openpyxl") as w:
    # title rows above header on Sales
    df.to_excel(w, sheet_name="Sales", index=False, startrow=2)
    w.sheets["Sales"]["A1"] = "Sales ledger 2024-2025 (generated sample)"
    prod.to_excel(w, sheet_name="Products", index=False)
    cust.to_excel(w, sheet_name="Customers", index=False)
    inv.to_excel(w, sheet_name="Inventory", index=False)
df.to_csv(os.path.join(OUT,"sales_demo.csv"), index=False)
print(len(df))

# --- workbook with real formulas (recalculated through LibreOffice so values are cached)
from openpyxl import Workbook
wb = Workbook(); ws = wb.active; ws.title = "Budget"
ws.append(["Department","Month","Budget","Actual","Variance","Variance %"])
depts = ["IT","HR","Finance","Ops"]
for m in range(1, 13):
    for d in depts:
        b = int(rng.integers(8000, 20000)); a = int(b*(1+rng.normal(0.04,0.08)))
        r = ws.max_row + 1
        ws.append([d, dt.date(2025, m, 1), b, a, f"=D{r}-C{r}", f"=E{r}/C{r}*100"])
tmp = tempfile.mkdtemp()
wb.save(os.path.join(tmp, "budget_formulas.xlsx"))
try:
    subprocess.run(["soffice","--headless","--convert-to","xlsx","--outdir",os.path.join(tmp,"out"),os.path.join(tmp,"budget_formulas.xlsx")],check=True,capture_output=True,timeout=120)
    shutil.copy(os.path.join(tmp,"out","budget_formulas.xlsx"), os.path.join(OUT,"budget_formulas.xlsx"))
except Exception as e:
    print("LibreOffice recalculation unavailable:", e); shutil.copy(os.path.join(tmp,"budget_formulas.xlsx"), os.path.join(OUT,"budget_formulas.xlsx"))
