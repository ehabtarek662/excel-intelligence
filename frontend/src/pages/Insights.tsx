import { useMemo, useState } from "react";
import { AlertTriangle, ArrowRight, Brain, CircleCheck, Info, Lightbulb, Send, Sparkles, Wand2 } from "lucide-react";
import { api, type AskResult, type Insight } from "@/lib/api";
import { useAnalysis, useApp } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Badge, severityTone } from "@/components/ui/badge";
import { Alert, Skeleton, toast } from "@/components/ui/feedback";
import { Tabs } from "@/components/ui/tabs";
import { ChartCard } from "@/components/ChartCard";
import { specFromTable } from "@/lib/charts";

const SUGGESTIONS = [
  "What is the total revenue?",
  "Which region sells the most?",
  "Show the monthly trend",
  "What changed compared to last year?",
  "Which products are underperforming?",
  "Summarize this workbook",
];

export default function Insights() {
  const { analysisId } = useApp();
  const { analysis, loading, error } = useAnalysis(analysisId);
  const [tab, setTab] = useState("findings");
  const [notes, setNotes] = useState<{ text: string; mode: string; note: string } | null>(null);
  const [busyNotes, setBusyNotes] = useState(false);
  const [q, setQ] = useState("");
  const [ask, setAsk] = useState<AskResult | null>(null);
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);

  const groups = useMemo(() => {
    const s = analysis?.summary;
    return {
      findings: s?.findings ?? [],
      recommendations: s?.recommendations ?? [],
      limitations: s?.limitations ?? [],
    };
  }, [analysis]);

  async function narrate() {
    if (!analysisId) return;
    setBusyNotes(true);
    try {
      const r = await api.narrative(analysisId);
      setNotes(r);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not write the summary.");
    } finally {
      setBusyNotes(false);
    }
  }

  async function runAsk(question?: string) {
    const text = (question ?? q).trim();
    if (!analysisId || !text) return;
    setAsking(true);
    setAskError(null);
    setQ(text);
    try {
      setAsk(await api.ask(analysisId, text));
    } catch (e) {
      setAskError(e instanceof Error ? e.message : "The question could not be answered.");
    } finally {
      setAsking(false);
    }
  }

  if (error) return <Alert tone="error" title="Could not open the analysis">{error}</Alert>;
  if (loading || !analysis) return <div className="space-y-3"><Skeleton className="h-28" /><Skeleton className="h-64" /></div>;

  const spec = ask?.table && ask.chart ? specFromTable(ask.table, ask.chart) : null;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="flex items-center gap-2 text-lg font-semibold"><Brain className="h-4.5 w-4.5 text-accent" /> AI Insights</h1>
        <p className="mt-0.5 text-[12.5px] text-muted">Findings are computed by the engine. An AI model is optional and only rewrites sentences, never numbers.</p>
      </div>

      <Card>
        <CardHeader
          title="Executive summary"
          sub={notes ? (notes.mode === "llm" ? `Written by ${notes.note}` : notes.note) : "The engine's own summary of what is in this workbook"}
          right={<Button size="sm" variant="secondary" onClick={narrate} loading={busyNotes}><Wand2 className="h-3.5 w-3.5" /> {notes ? "Regenerate" : "Write it up"}</Button>}
        />
        <CardBody>
          <p className="text-[13.5px] leading-relaxed">{notes?.text ?? analysis.summary.overview}</p>
          {notes?.mode === "llm" && <Badge tone="accent" className="mt-2"><Sparkles className="h-2.5 w-2.5" /> model-written, numbers verified</Badge>}
          {analysis.warnings.length > 0 && (
            <div className="mt-3 space-y-1">
              {analysis.warnings.slice(0, 4).map((w, i) => (
                <div key={i} className="flex items-start gap-2 text-[11.5px] text-muted"><Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />{w}</div>
              ))}
            </div>
          )}
        </CardBody>
      </Card>

      <Card>
        <div className="px-3 pt-2">
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              { value: "findings", label: "Findings", count: groups.findings.length },
              { value: "recommendations", label: "Recommendations", count: groups.recommendations.length },
              { value: "limitations", label: "Limitations", count: groups.limitations.length },
            ]}
          />
        </div>
        <div className="divide-y divide-line">
          {(groups[tab as keyof typeof groups] || []).map((i: Insight) => (
            <div key={i.id} className="px-3.5 py-2.5">
              <div className="flex items-start gap-2.5">
                <span className="mt-0.5 shrink-0">
                  {i.kind === "risk" || i.kind === "anomaly" ? <AlertTriangle className="h-3.5 w-3.5 text-warn" />
                    : i.kind === "limitation" ? <Info className="h-3.5 w-3.5 text-muted" />
                    : i.kind === "recommendation" ? <Lightbulb className="h-3.5 w-3.5 text-accent" />
                    : <CircleCheck className="h-3.5 w-3.5 text-ok" />}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] leading-relaxed">{i.text}</div>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                    <Badge tone={severityTone(i.severity)}>{i.severity}</Badge>
                    <Badge>{i.kind}</Badge>
                    {i.sheet && <Badge tone="accent">{i.sheet}</Badge>}
                    {i.evidence.slice(0, 2).map((e, n) => <span key={n} className="text-[10.5px] text-muted">{e}</span>)}
                  </div>
                </div>
              </div>
            </div>
          ))}
          {(groups[tab as keyof typeof groups] || []).length === 0 && (
            <div className="px-4 py-10 text-center text-[13px] text-muted">Nothing here for this workbook.</div>
          )}
        </div>
      </Card>

      <Card>
        <CardHeader title="Ask your data" sub="Plain-language questions. The engine maps them to a calculation, the model never does the maths." right={<Badge tone="accent">natural language</Badge>} />
        <CardBody className="space-y-3">
          <div className="flex gap-2">
            <Input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") void runAsk(); }}
              placeholder="e.g. Which city had the highest growth last quarter?"
              className="h-9"
            />
            <Button variant="primary" onClick={() => void runAsk()} loading={asking} disabled={!q.trim()}><Send className="h-3.5 w-3.5" /> Ask</Button>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {SUGGESTIONS.map((s) => (
              <button key={s} onClick={() => void runAsk(s)} className="rounded-full border border-line bg-panel2 px-2.5 py-1 text-[11.5px] text-muted hover:text-fg">
                {s}
              </button>
            ))}
          </div>

          {askError && <Alert tone="error" title="Could not answer">{askError}</Alert>}

          {asking && <Skeleton className="h-24" />}

          {ask && !asking && (
            <div className="space-y-3 rounded-lg border border-line bg-panel2/50 p-3">
              <div className="whitespace-pre-line text-[13.5px] leading-relaxed">{ask.answer}</div>
              {ask.answer_plain && <div className="rounded-md border border-accent/25 bg-accent/5 px-2.5 py-2 text-[12.5px] leading-relaxed text-muted">{ask.answer_plain}</div>}
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge tone={ask.source === "engine" ? "ok" : "accent"}>{ask.source === "engine" ? "computed by the engine" : "engine + AI plan"}</Badge>
                <Badge>{ask.plan.op}</Badge>
                {ask.plan.measure && <Badge>{ask.plan.measure}</Badge>}
                {ask.plan.dimension && <Badge>{ask.plan.dimension}</Badge>}
                <Badge tone="neutral">{ask.plan.sheet}</Badge>
              </div>
              {ask.limitations.length > 0 && (
                <ul className="space-y-0.5 text-[11.5px] text-muted">
                  {ask.limitations.map((l, i) => <li key={i}>· {l}</li>)}
                </ul>
              )}
              {ask.table && ask.table.length > 0 && (
                <div className="overflow-x-auto rounded-md border border-line bg-panel">
                  <table className="w-full text-[12px]">
                    <thead><tr className="border-b border-line text-left text-muted">{Object.keys(ask.table[0]).map((k) => <th key={k} className="px-2 py-1.5 font-medium">{k}</th>)}</tr></thead>
                    <tbody>
                      {ask.table.slice(0, 12).map((r, i) => (
                        <tr key={i} className="border-b border-line/50 last:border-0">
                          {Object.keys(ask.table![0]).map((k) => <td key={k} className="px-2 py-1 tabnum">{r[k] === null ? "—" : String(r[k])}</td>)}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {spec && <ChartCard spec={spec} height={230} />}
              {ask.evidence.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {ask.evidence.slice(0, 6).map((e, i) => <Badge key={i}>{e}</Badge>)}
                </div>
              )}
            </div>
          )}
          {!ask && !asking && (
            <div className="flex items-center gap-2 text-[11.5px] text-muted"><ArrowRight className="h-3.5 w-3.5" /> Answers come from your uploaded data only. If a question does not match a column, it says so instead of guessing.</div>
          )}
        </CardBody>
      </Card>
    </div>
  );
}
