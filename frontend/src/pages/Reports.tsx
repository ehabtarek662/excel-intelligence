import { useEffect, useState } from "react";
import { CheckCircle2, Download, FileSpreadsheet, FileText, RefreshCw, Sigma } from "lucide-react";
import { api, waitJob } from "@/lib/api";
import { useAnalysis, useApp } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Alert, Progress, Skeleton, toast } from "@/components/ui/feedback";
import { Badge } from "@/components/ui/badge";
import { titleCase } from "@/lib/format";

const CORE = [
  ["Contents", "Index of every sheet with links"],
  ["Executive Summary", "Overview, main findings and recommendations"],
  ["Data Overview", "Column inventory, types, completeness"],
  ["Data Cleaning", "What was converted or flagged, and why"],
  ["Detailed Analysis", "Every business calculation with its formula"],
  ["KPI Dashboard", "Charts written as native Excel charts"],
  ["Trends and Comparisons", "Period growth with live formulas"],
  ["Statistical Analysis", "Distribution, correlation, outliers"],
  ["AI Insights", "Findings, recommendations, limitations"],
  ["Pivot Analysis", "Cross-tab of the key dimensions"],
  ["Chart Data", "The numbers behind every chart"],
  ["Methodology", "How each figure was produced and its limits"],
];

export default function Reports() {
  const { analysisId, refresh } = useApp();
  const { analysis } = useAnalysis(analysisId);
  const [state, setState] = useState<"idle" | "building" | "ready">("idle");
  const [pct, setPct] = useState(0);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [fileName, setFileName] = useState<string>("analysis_report.xlsx");

  useEffect(() => { setState("idle"); setPct(0); setError(null); }, [analysisId]);

  async function build() {
    if (!analysisId) return;
    setState("building");
    setPct(0.05);
    setError(null);
    try {
      const { job_id } = await api.report(analysisId);
      const job = await waitJob(job_id, (j) => { setPct(Math.max(0.05, j.progress)); setMsg(j.message); });
      if (job.status === "error") throw new Error(job.error || "The report could not be built.");
      setState("ready");
      setPct(1);
      setFileName(`${(analysis?.filename || "analysis").replace(/\.[^.]+$/, "")}_analysis.xlsx`);
      toast.ok("Report ready.");
      void refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The report could not be built.");
      setState("idle");
    }
  }

  return (
    <div className="space-y-3">
      <div>
        <h1 className="flex items-center gap-2 text-lg font-semibold"><FileText className="h-4.5 w-4.5 text-accent" /> Reports</h1>
        <p className="mt-0.5 text-[12.5px] text-muted">A real Excel workbook: your data, the calculations, charts and insights, with formulas that keep working after you edit them.</p>
      </div>

      <div className="grid gap-3 lg:grid-cols-[1.2fr_1fr]">
        <Card>
          <CardHeader title="Build the workbook" sub={analysis ? `${analysis.filename} · ${analysis.sheets.length} sheet(s) · ${analysis.calculation_count} calculations` : "…"} />
          <CardBody className="space-y-3">
            {error && <Alert tone="error" title="Report failed">{error}</Alert>}
            {state === "building" && <Progress value={pct} label={msg || "Building the workbook…"} />}
            {state === "ready" ? (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-[13px] text-ok"><CheckCircle2 className="h-4 w-4" /> Workbook built and saved.</div>
                <div className="flex flex-wrap gap-2">
                  <a href={api.reportUrl(analysisId!)} download={fileName}>
                    <Button variant="primary"><Download className="h-4 w-4" /> Download {fileName}</Button>
                  </a>
                  <Button variant="secondary" onClick={build}><RefreshCw className="h-4 w-4" /> Rebuild</Button>
                </div>
                <p className="text-[11.5px] text-muted">The download link keeps working for this analysis. Rebuild it if you changed the source file.</p>
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="primary" onClick={build} loading={state === "building"} disabled={!analysis}>
                  <FileSpreadsheet className="h-4 w-4" /> {state === "building" ? "Building…" : "Generate Excel report"}
                </Button>
                <span className="text-[11.5px] text-muted">Takes a few seconds. Runs locally.</span>
              </div>
            )}
            <div className="rounded-lg border border-line bg-panel2 px-3 py-2.5 text-[11.5px] leading-relaxed text-muted">
              <span className="font-medium text-fg">Why formulas matter.</span> The report writes SUMIF, growth and share formulas that point at the
              data sheets, not pasted numbers, so a corrected row updates the totals. In testing, every generated formula was recalculated in
              LibreOffice and matched the engine's own figures.
            </div>
            {analysis && (
              <a className="inline-flex items-center gap-1.5 text-[11.5px] text-accent hover:underline" href={`/api/datasets/${analysis.dataset_id}/original`}>
                <Download className="h-3.5 w-3.5" /> Download the original file instead
              </a>
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="What is inside" sub="Sheets appear only when the data supports them" />
          <div className="divide-y divide-line">
            {CORE.map(([name, text]) => (
              <div key={name} className="flex items-start gap-2 px-3.5 py-1.5">
                <Sigma className="mt-0.5 h-3 w-3 shrink-0 text-accent/70" />
                <div>
                  <div className="text-[12px] font-medium">{name}</div>
                  <div className="text-[11px] text-muted">{text}</div>
                </div>
              </div>
            ))}
            {analysis && (
              <div className="px-3.5 py-2">
                <div className="text-[11px] text-muted">Plus one <span className="text-fg">Orig - {analysis.sheets[0]}</span> sheet per source worksheet, copied exactly.</div>
              </div>
            )}
          </div>
        </Card>
      </div>

      {analysis && (
        <Card>
          <CardHeader title="Sheets in this report" sub="Based on what the analysis found" />
          <CardBody className="flex flex-wrap gap-1.5">
            {[...CORE.map((c) => c[0]), ...analysis.sheets.map((s) => `Orig - ${s}`)].map((s) => (
              <Badge key={s} tone={s.startsWith("Orig") ? "neutral" : "accent"}>{titleCase(s)}</Badge>
            ))}
          </CardBody>
        </Card>
      )}

      {!analysis && <Skeleton className="h-40" />}
    </div>
  );
}
