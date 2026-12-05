import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Download, FileSpreadsheet, History as HistoryIcon, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Empty, toast } from "@/components/ui/feedback";
import { bytes, when } from "@/lib/format";

export default function History() {
  const { analyses, datasets, refresh, setAnalysisId, analysisId } = useApp();
  const nav = useNavigate();
  const [busy, setBusy] = useState<string | null>(null);

  async function open(id: string) {
    setAnalysisId(id);
    nav("/dashboard");
  }

  async function delAnalysis(id: string, name: string) {
    if (!window.confirm(`Delete the analysis of "${name}"? The uploaded file is kept.`)) return;
    setBusy(id);
    try {
      await api.deleteAnalysis(id);
      if (analysisId === id) setAnalysisId(null);
      await refresh();
      toast.ok("Analysis deleted.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not delete.");
    } finally { setBusy(null); }
  }

  async function delDataset(id: string, name: string) {
    if (!window.confirm(`Delete "${name}" and every analysis built from it? This cannot be undone.`)) return;
    setBusy(id);
    try {
      await api.deleteDataset(id);
      if (analysisId && analyses.find((a) => a.id === analysisId)?.dataset_id === id) setAnalysisId(null);
      await refresh();
      toast.ok("Dataset deleted.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not delete.");
    } finally { setBusy(null); }
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="flex items-center gap-2 text-lg font-semibold"><HistoryIcon className="h-4.5 w-4.5 text-accent" /> Analysis History</h1>
        <p className="mt-0.5 text-[12.5px] text-muted">Everything you have uploaded and analyzed on this machine.</p>
      </div>

      <Card>
        <CardHeader title="Analyses" sub={`${analyses.length} saved`} />
        {analyses.length === 0 ? (
          <Empty icon={<FileSpreadsheet className="h-5 w-5" />} title="No analyses yet" body="Upload a workbook and it will show up here." action={<Button variant="primary" onClick={() => nav("/upload")}>Upload a file</Button>} />
        ) : (
          <div className="divide-y divide-line">
            {analyses.map((a) => (
              <div key={a.id} className="flex flex-wrap items-center gap-3 px-3.5 py-2.5">
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13px] font-medium">{a.filename}</div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
                    <span>{when(a.created_at)}</span>
                    <span>·</span>
                    <span>{a.sheets?.length ?? 0} sheet(s)</span>
                    {a.summary?.rows ? <><span>·</span><span>{a.summary.rows.toLocaleString()} rows</span></> : null}
                    {a.summary?.calculations ? <><span>·</span><span>{a.summary.calculations} calculations</span></> : null}
                  </div>
                </div>
                <Button size="sm" variant="secondary" onClick={() => open(a.id)}>Open</Button>
                <Button size="icon" variant="ghost" onClick={() => delAnalysis(a.id, a.filename)} loading={busy === a.id} title="Delete analysis" aria-label="Delete analysis"><Trash2 className="h-3.5 w-3.5" /></Button>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card>
        <CardHeader title="Uploaded files" sub={`${datasets.length} stored`} />
        {datasets.length === 0 ? (
          <div className="px-4 py-8 text-center text-[13px] text-muted">No files stored.</div>
        ) : (
          <div className="divide-y divide-line">
            {datasets.map((d) => (
              <div key={d.id} className="flex flex-wrap items-center gap-3 px-3.5 py-2.5">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-[13px] font-medium">{d.filename}</span>
                    <Badge tone={d.status === "ready" ? "ok" : d.status === "error" ? "bad" : "warn"}>{d.status}</Badge>
                  </div>
                  <div className="mt-0.5 text-[11px] text-muted">{bytes(d.size)} · {when(d.uploaded_at)} · {d.analyses} analysis(es){d.meta?.error ? ` · ${d.meta.error}` : ""}</div>
                </div>
                <a href={`/api/datasets/${d.id}/original`} download={d.filename}><Button size="sm" variant="ghost"><Download className="h-3.5 w-3.5" /> Original</Button></a>
                <Button size="icon" variant="ghost" onClick={() => delDataset(d.id, d.filename)} loading={busy === d.id} title="Delete file and its analyses" aria-label="Delete file"><Trash2 className="h-3.5 w-3.5" /></Button>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
