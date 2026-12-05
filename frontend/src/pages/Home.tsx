import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, BarChart3, Brain, Calculator, FileText, Lock, ShieldCheck, Sparkles, Table2, UploadCloud, Workflow, Zap } from "lucide-react";
import { api, type Config } from "@/lib/api";
import { useApp } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/feedback";
import { when } from "@/lib/format";
import { HOSTED } from "@/lib/utils";

const FEATURES = [
  { icon: BarChart3, title: "Dynamic dashboard", text: "Charts are built from your actual columns, with filters, drill-down and per-chart export." },
  { icon: Calculator, title: "Business calculations", text: "Growth, margins, ABC analysis, Pareto, churn risk, inventory cover and more, each with its formula." },
  { icon: Brain, title: "AI insights & Q&A", text: "Ask questions in plain words. Numbers come from the engine, never from the model." },
  { icon: Workflow, title: "Flowcharts", text: "Sheet relationships, process maps, sankey, decision trees. Editable, exportable as PNG/SVG/PDF." },
  { icon: FileText, title: "Excel report", text: "A workbook with live formulas, not pasted values, so it keeps working when you edit it." },
  { icon: Table2, title: "Data explorer", text: "Search, sort and page through every row through DuckDB. Export what you filtered." },
];

export default function Home() {
  const { analyses, datasets, loadingLists, setAnalysisId } = useApp();
  const [config, setConfig] = useState<Config | null>(null);
  const nav = useNavigate();

  useEffect(() => { api.config().then(setConfig).catch(() => setConfig(null)); }, []);

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <section className="card relative overflow-hidden px-5 py-7 md:px-8 md:py-9">
        <div className="pointer-events-none absolute -right-20 -top-24 h-64 w-64 rounded-full bg-accent/15 blur-3xl" />
        <div className="relative max-w-2xl">
          <Badge tone="accent"><Sparkles className="h-3 w-3" /> {HOSTED ? "Hosted demo · no account needed" : "Works offline · no account needed"}</Badge>
          <h1 className="mt-3 text-2xl font-semibold leading-tight md:text-[30px]">
            Drop in a spreadsheet. Get the analysis, the dashboard and the report.
          </h1>
          <p className="mt-2.5 text-[14px] leading-relaxed text-muted">
            Excel Intelligence reads your workbook, profiles every column, works out the business numbers that matter,
            and builds a dashboard and an Excel report you can hand to someone else. {HOSTED ? "On this hosted deployment your file is uploaded to and processed on the host's servers." : "Your file stays on this machine."}
          </p>
          <div className="mt-5 flex flex-wrap items-center gap-2">
            <Button variant="primary" size="lg" onClick={() => nav("/upload")}><UploadCloud className="h-4 w-4" /> Upload Excel or CSV</Button>
            {analyses.length > 0 && (
              <Button size="lg" variant="outline" onClick={() => { setAnalysisId(analyses[0].id); nav("/dashboard"); }}>
                Open last analysis <ArrowRight className="h-4 w-4" />
              </Button>
            )}
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px] text-muted">
            <span className="inline-flex items-center gap-1"><Lock className="h-3 w-3" /> {HOSTED ? "Processed on this server" : "Local processing"}</span>
            <span className="inline-flex items-center gap-1"><ShieldCheck className="h-3 w-3" /> Files are never modified</span>
            {config && <span>Up to {config.max_upload_mb} MB · {config.max_rows.toLocaleString()} rows · .xlsx .xls .csv</span>}
          </div>
        </div>
      </section>

      <div className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader title="Your data" sub="Stored in this app's data folder" />
          <CardBody className="grid grid-cols-2 gap-3">
            <Stat label="Datasets" value={loadingLists ? null : datasets.length} />
            <Stat label="Analyses" value={loadingLists ? null : analyses.length} />
          </CardBody>
        </Card>
        <Card className="md:col-span-2">
          <CardHeader title="Recent analyses" right={<Link to="/history" className="text-[11.5px] text-accent hover:underline">See all</Link>} />
          <CardBody className="p-0">
            {loadingLists ? (
              <div className="space-y-2 px-4 pb-4"><Skeleton className="h-9" /><Skeleton className="h-9" /></div>
            ) : analyses.length === 0 ? (
              <div className="px-4 pb-4 text-[13px] text-muted">Nothing yet. Upload a workbook to start.</div>
            ) : (
              <div className="divide-y divide-line">
                {analyses.slice(0, 4).map((a) => (
                  <button key={a.id} onClick={() => { setAnalysisId(a.id); nav("/dashboard"); }} className="flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-panel2">
                    <span className="min-w-0">
                      <span className="block truncate text-[13px] font-medium">{a.filename}</span>
                      <span className="block text-[11px] text-muted">{when(a.created_at)} · {a.summary?.rows?.toLocaleString() ?? "?"} rows · {a.sheets?.length ?? 0} sheet(s)</span>
                    </span>
                    <span className="shrink-0 text-[11px] text-muted">{a.summary?.calculations ?? 0} calcs</span>
                  </button>
                ))}
              </div>
            )}
          </CardBody>
        </Card>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {FEATURES.map((f) => (
          <Card key={f.title} className="p-4">
            <div className="mb-2 grid h-8 w-8 place-items-center rounded-lg bg-accentsoft text-accent"><f.icon className="h-4 w-4" /></div>
            <div className="text-[13px] font-semibold">{f.title}</div>
            <p className="mt-1 text-[12.5px] leading-relaxed text-muted">{f.text}</p>
          </Card>
        ))}
      </div>

      <Card className="p-4">
        <div className="flex items-start gap-3">
          <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-ok/10 text-ok"><Zap className="h-4 w-4" /></div>
          <div className="text-[12.5px] leading-relaxed text-muted">
            <span className="font-medium text-fg">How it works.</span> Upload → pick the sheets → the engine profiles every column,
            calculates business metrics and finds what changed → you get a dashboard, a data explorer, an insight list and a
            formula-driven Excel report. AI is optional: without a model, every number and every sentence still comes from the engine.
          </div>
        </div>
      </Card>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="rounded-lg border border-line bg-panel2 px-3 py-2.5">
      <div className="text-[11px] text-muted">{label}</div>
      {value === null ? <Skeleton className="mt-1.5 h-6 w-10" /> : <div className="tabnum text-xl font-semibold">{value}</div>}
    </div>
  );
}
