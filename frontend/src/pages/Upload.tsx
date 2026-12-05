import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, Check, FileSpreadsheet, Info, UploadCloud, X } from "lucide-react";
import { api, ApiError, waitJob, type Config, type SheetProfile } from "@/lib/api";
import { useApp } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Progress, Alert, Spinner } from "@/components/ui/feedback";
import { Badge } from "@/components/ui/badge";
import { toast } from "@/components/ui/feedback";
import { bytes, titleCase } from "@/lib/format";
import { HOSTED } from "@/lib/utils";
import { cn } from "@/lib/utils";

type Stage = "idle" | "uploading" | "reading" | "choose" | "analyzing";

export default function Upload() {
  const [config, setConfig] = useState<Config | null>(null);
  const [stage, setStage] = useState<Stage>("idle");
  const [pct, setPct] = useState(0);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [dataset, setDataset] = useState<{ id: string; filename: string; size: number; warnings: string[] } | null>(null);
  const [sheets, setSheets] = useState<Record<string, SheetProfile>>({});
  const [selected, setSelected] = useState<string[]>([]);
  const [preview, setPreview] = useState<{ sheet: string; columns: string[]; rows: unknown[][] } | null>(null);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const { setAnalysisId, refresh } = useApp();
  const nav = useNavigate();

  useEffect(() => { api.config().then(setConfig).catch(() => setConfig(null)); }, []);

  const reset = () => { setStage("idle"); setPct(0); setMsg(""); setError(null); setDataset(null); setSheets({}); setSelected([]); setPreview(null); };

  async function handleFile(file: File) {
    setError(null);
    const ext = "." + (file.name.split(".").pop() || "").toLowerCase();
    if (![".xlsx", ".xls", ".csv"].includes(ext)) {
      setError("That file type is not supported. Use .xlsx, .xls or .csv.");
      return;
    }
    if (config && file.size > config.max_upload_mb * 1024 * 1024) {
      setError(`This file is ${bytes(file.size)}. The limit is ${config.max_upload_mb} MB.`);
      return;
    }
    setStage("uploading");
    setMsg("Uploading…");
    try {
      const up = await api.upload(file, (p) => setPct(p));
      setStage("reading");
      setPct(0);
      setMsg("Reading the workbook…");
      const job = await waitJob(up.job_id, (j) => { setPct(j.progress); setMsg(j.message || "Reading the workbook…"); });
      if (job.status === "error") throw new ApiError(job.error || "The file could not be read.", 0);
      const ds = await api.dataset(up.dataset_id);
      setDataset({ id: up.dataset_id, filename: up.filename, size: file.size, warnings: ds.warnings || [] });
      const prof = ds.sheets || {};
      setSheets(prof);
      setSelected(Object.keys(prof));
      setStage("choose");
      void refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed.");
      setStage("idle");
    }
  }

  async function analyze() {
    if (!dataset || selected.length === 0) return;
    setStage("analyzing");
    setPct(0);
    setMsg("Profiling columns and calculating…");
    try {
      const res = await api.createAnalysis(dataset.id, selected);
      const job = await waitJob(res.job_id, (j) => { setPct(j.progress); setMsg(j.message || "Working…"); });
      if (job.status === "error") throw new ApiError(job.error || "The analysis failed.", 0);
      await refresh();
      setAnalysisId(res.analysis_id);
      toast.ok("Analysis ready.");
      nav("/dashboard");
    } catch (e) {
      setError(e instanceof Error ? e.message : "The analysis failed.");
      setStage("choose");
    }
  }

  const busy = stage === "uploading" || stage === "reading" || stage === "analyzing";

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Upload Excel</h1>
        <p className="mt-0.5 text-[13px] text-muted">Excel (.xlsx, .xls) or CSV. {HOSTED ? "Your file is uploaded to this server's data folder and processed there; the original is never modified." : "Your file is copied into this app's data folder and the original is never modified."}</p>
      </div>

      {error && <Alert tone="error" title="That did not work" onClose={() => setError(null)}>{error}</Alert>}

      {stage === "idle" && (
        <Card
          className={cn("border-dashed transition-colors", drag && "border-accent bg-accent/5")}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files?.[0]; if (f) void handleFile(f); }}
        >
          <button className="flex w-full flex-col items-center justify-center px-6 py-16 text-center" onClick={() => input.current?.click()}>
            <div className="mb-3 grid h-12 w-12 place-items-center rounded-xl bg-accentsoft text-accent"><UploadCloud className="h-6 w-6" /></div>
            <div className="text-[15px] font-semibold">Drop your spreadsheet here</div>
            <div className="mt-1 text-[13px] text-muted">or click to choose a file</div>
            <div className="mt-3 flex flex-wrap justify-center gap-1.5">
              {[".xlsx", ".xls", ".csv"].map((f) => <Badge key={f}>{f}</Badge>)}
              {config && <Badge>max {config.max_upload_mb} MB</Badge>}
            </div>
          </button>
          <input ref={input} type="file" accept=".xlsx,.xls,.csv" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) void handleFile(f); e.target.value = ""; }} />
        </Card>
      )}

      {busy && (
        <Card>
          <CardBody className="py-8">
            <div className="mx-auto max-w-md">
              <Spinner label={msg} className="mb-4 justify-center" />
              <Progress value={pct} label={`${Math.round(pct * 100)}%`} />
              <p className="mt-4 text-center text-[11.5px] text-muted">
                {stage === "analyzing" ? "Profiling every column, running business calculations and building the dashboard." : "Reading sheets, detecting headers and types."}
              </p>
            </div>
          </CardBody>
        </Card>
      )}

      {stage === "choose" && dataset && (
        <>
          <Card>
            <CardHeader
              title={<span className="flex items-center gap-2"><FileSpreadsheet className="h-4 w-4 text-ok" /> {dataset.filename}</span>}
              sub={`${bytes(dataset.size)} · ${Object.keys(sheets).length} worksheet(s)`}
              right={<Button size="sm" variant="ghost" onClick={reset}><X className="h-3.5 w-3.5" /> Start over</Button>}
            />
            <CardBody className="space-y-2">
              {dataset.warnings.length > 0 && <Alert tone="warn" title="Read with notes">{dataset.warnings.slice(0, 4).join(" · ")}</Alert>}
              <div className="text-[12.5px] font-medium">Choose the worksheets to analyze</div>
              <div className="grid gap-2 md:grid-cols-2">
                {Object.entries(sheets).map(([name, sp]) => {
                  const on = selected.includes(name);
                  return (
                    <div key={name} className={cn("rounded-lg border p-3 transition-colors", on ? "border-accent/50 bg-accent/5" : "border-line bg-panel2")}>
                      <div className="flex items-start gap-2.5">
                        <button
                          onClick={() => setSelected((s) => (on ? s.filter((x) => x !== name) : [...s, name]))}
                          className={cn("mt-0.5 grid h-4.5 w-4.5 shrink-0 place-items-center rounded border", on ? "border-accent bg-accent text-accentfg" : "border-line bg-panel")}
                          aria-label={`${on ? "Deselect" : "Select"} ${name}`}
                        >
                          {on && <Check className="h-3 w-3" />}
                        </button>
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[13px] font-medium">{name}</div>
                          <div className="mt-0.5 text-[11.5px] text-muted">
                            {sp.rows.toLocaleString()} rows · {sp.columns.length} columns
                            {sp.header_row > 0 ? ` · header on row ${sp.header_row + 1}` : ""}
                          </div>
                          <div className="mt-1.5 flex flex-wrap gap-1">
                            <Badge tone={sp.quality_score >= 90 ? "ok" : sp.quality_score >= 70 ? "warn" : "bad"}>quality {sp.quality_score.toFixed(0)}</Badge>
                            {sp.domain && <Badge tone="accent">{titleCase(sp.domain)}</Badge>}
                            {sp.formula_count > 0 && <Badge>{sp.formula_count} formulas</Badge>}
                            {sp.duplicate_rows > 0 && <Badge tone="warn">{sp.duplicate_rows} duplicate rows</Badge>}
                          </div>
                          <button className="mt-1.5 text-[11px] text-accent hover:underline" onClick={async () => {
                            try { const p = await api.preview(dataset.id, name); setPreview({ sheet: name, ...p }); } catch { toast.error("Preview failed."); }
                          }}>Preview rows</button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <Button variant="primary" onClick={analyze} disabled={selected.length === 0}>
                  Analyze {selected.length} sheet{selected.length === 1 ? "" : "s"}
                </Button>
                <span className="text-[11.5px] text-muted">Every selected sheet gets its own calculations, charts and report section.</span>
              </div>
            </CardBody>
          </Card>

          {preview && (
            <Card>
              <CardHeader title={`Preview · ${preview.sheet}`} sub="First rows as read from the file" right={<Button size="sm" variant="ghost" onClick={() => setPreview(null)}><X className="h-3.5 w-3.5" /></Button>} />
              <div className="overflow-x-auto px-1 pb-2">
                <table className="w-full text-[12px]">
                  <thead>
                    <tr className="border-b border-line text-left text-muted">
                      {preview.columns.map((c) => <th key={c} className="whitespace-nowrap px-2 py-1.5 font-medium">{c}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {preview.rows.slice(0, 6).map((r, i) => (
                      <tr key={i} className="border-b border-line/60 last:border-0">
                        {r.map((v, j) => <td key={j} className="max-w-52 truncate px-2 py-1.5">{v === null || v === undefined ? <span className="text-muted/60">—</span> : String(v)}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </>
      )}

      {stage === "idle" && (
        <Card className="p-4">
          <div className="flex items-start gap-3 text-[12.5px] leading-relaxed text-muted">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
            <div>
              <span className="font-medium text-fg">What happens to your file.</span> It is stored under the app's data folder on this
              machine and never sent anywhere. The analysis runs on a copy, and the original file stays read-only.
              {config?.privacy ? ` ${config.privacy}` : ""}
            </div>
          </div>
        </Card>
      )}

      {stage === "choose" && Object.keys(sheets).length === 0 && (
        <Alert tone="warn" title="No worksheets found"><AlertTriangle className="hidden" />The file opened but contained no data sheets.</Alert>
      )}
    </div>
  );
}
