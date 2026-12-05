# Excel Intelligence

Upload a spreadsheet and get the analysis, a dashboard, plain-language answers and an Excel report
you can hand to someone else. It runs on your own machine: no account, no upload to a server.

![Dashboard](docs/screenshots/dashboard.png)

## What it does

- **Reads your workbook as it is.** Finds the real header row, merges title rows, converts text
  numbers and dates, flags duplicates (without deleting them) and scores data quality per sheet.
- **Works out the business numbers.** Growth, margins, ABC/Pareto concentration, repeat-customer
  rate, inventory cover and reorder alerts, seasonality, outliers, correlations. Every figure carries
  its formula, the columns it used and a confidence level.
- **Builds a dashboard from your columns**, not from a template: KPI cards, time series with a
  running total and period changes, category breakdowns, waterfall, histogram, box plots, scatter,
  correlation heatmap, cross-tabs, rankings. Filters, drill-down to the underlying rows, per-chart
  type switching and PNG export.
- **Answers questions in plain words** ("which region sells the most?") by mapping the question to a
  calculation. Numbers always come from the engine.
- **Draws flowcharts**: sheet relationships, process maps, sankey, reporting structure, decision
  trees, or steps from a description. Editable, exportable as PNG/SVG/PDF.
- **Writes a real Excel report**: 12+ sheets, native charts, and live formulas (SUMIF, growth, share)
  that point at the copied source data instead of pasting values.

AI is optional. Without a model every number and sentence comes from the engine; with Ollama (local)
or any OpenAI-compatible API the model only rewrites prose, and any number it invents is rejected.

## Run it

### Local, one command

```bash
cd backend && pip install -r requirements.txt
cd ../frontend && npm install && npm run build
cd ../backend && python -m excel_intelligence --port 8000
# open http://127.0.0.1:8000
```

For development, run the API on :8000 and `npm run dev` in `frontend/` (Vite proxies `/api`).


### Hosted demo (try it without installing anything)

https://excel-intelligence-production.up.railway.app

The same app, running on a server instead of your machine. On this hosted copy your spreadsheet is
uploaded to and processed on the host's servers (and kept in that server's data folder), so it is not
private to your computer the way the local and desktop versions are. The app says so in its own header
when it detects it is being served from a host. Use it to try the flow with `samples/sales_demo.xlsx`;
use the local or desktop version for real work.

### Docker

```bash
docker compose up --build      # http://localhost:8000
```

### Windows desktop app

`desktop/` wraps the same app in Electron with a bundled Python runtime, so nothing has to be
installed. See `desktop/README.md`.

## How it is built

| Part | Stack |
| --- | --- |
| Frontend | React 18, TypeScript, Vite 6, Tailwind 4, ECharts, React Flow + dagre |
| Backend | FastAPI, pandas, NumPy, SciPy, scikit-learn, DuckDB, OpenPyXL, XlsxWriter |
| Storage | SQLite history + pickled frames, files in the data folder |
| Desktop | Electron 33 with contextIsolation, sandbox and a four-call IPC surface |

```
backend/excel_intelligence/
  engine/    loader, profiler, calcs, stats, insights, relationships, dashboard, report, qa, flow
  ai/        providers (Ollama / OpenAI-compatible), assistant (numbers verified)
  api/       FastAPI app, SQLite store, config
frontend/src/
  pages/     Home, Upload, Dashboard, Explorer, Calculations, Insights, Flowcharts, Reports, History, Settings
desktop/     Electron main + preload + Windows runtime builder
```

## Tests

```bash
cd backend && PYTHONPATH=. python3 -m pytest -q tests
```

Covers uploads (including hostile files), sheet selection, relationships, filters, drill-down,
custom formulas, Q&A, flowcharts, report contents and settings.

The report's formulas are verified by recalculating the generated workbook in LibreOffice and
comparing every formula cell with the engine's own value: 732 formulas across three sample workbooks,
0 mismatches.

## Limits (read these)

- Reports are built from the **unfiltered** selected sheets. Dashboard filters do not change the report.
- Duplicate rows are flagged, never removed. The report keeps the original sheet untouched.
- `.xls` files are read but their formulas cannot be inspected.
- CSV files above 20 MB are handled in pandas, not DuckDB.
- Flowchart edges come from value overlap (>= 80%), so treat them as suggestions to confirm.
- No macros are executed and no uploaded formula is ever evaluated as code.

## Sample data

`backend/../samples/generate_samples.py` writes `sales_demo.xlsx` (4 sheets with a title row, a
duplicate, an outlier and a missing value), `sales_demo.csv` and `budget_formulas.xlsx` (real
formulas). Regenerate with `python samples/generate_samples.py`.
