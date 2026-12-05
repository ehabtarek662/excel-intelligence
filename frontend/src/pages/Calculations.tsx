import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Calculator, ChevronDown, Search, Sigma, Sparkles, Table2 } from "lucide-react";
import { api, type Calc } from "@/lib/api";
import { useApp } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Badge, severityTone } from "@/components/ui/badge";
import { Alert, Skeleton, toast } from "@/components/ui/feedback";
import { Tabs } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";

export default function Calculations() {
  const { analysisId } = useApp();
  const nav = useNavigate();
  const [data, setData] = useState<Record<string, Calc[]> | null>(null);
  const [sheet, setSheet] = useState<string>("");
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("all");
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [custom, setCustom] = useState<{ name: string; formula: string }>({ name: "", formula: "" });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!analysisId) return;
    api.calculations(analysisId)
      .then((r) => {
        setData(r.calculations);
        const first = Object.keys(r.calculations)[0] || "";
        setSheet((s) => (s && r.calculations[s] ? s : first));
      })
      .catch((e: Error) => setError(e.message));
  }, [analysisId]);

  const rows = useMemo(() => (data && sheet ? data[sheet] || [] : []), [data, sheet]);
  const cats = useMemo(() => ["all", ...Array.from(new Set(rows.map((r) => r.category)))], [rows]);
  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return rows.filter((r) => (cat === "all" || r.category === cat) && (!needle || `${r.name} ${r.description} ${r.columns.join(" ")}`.toLowerCase().includes(needle)));
  }, [rows, q, cat]);
  const grouped = useMemo(() => {
    const m = new Map<string, Calc[]>();
    for (const r of filtered) { const k = r.category; if (!m.has(k)) m.set(k, []); m.get(k)!.push(r); }
    return Array.from(m.entries());
  }, [filtered]);

  async function runCustom() {
    if (!analysisId || !custom.formula.trim()) return;
    setBusy(true);
    try {
      const c = await api.customCalc(analysisId, { sheet, name: custom.name || "Custom formula", formula: custom.formula });
      setData((d) => (d ? { ...d, [sheet]: [c, ...(d[sheet] || [])] } : d));
      setOpen(c.id);
      setCustom({ name: "", formula: "" });
      toast.ok("Formula evaluated.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "The formula could not be evaluated.");
    } finally {
      setBusy(false);
    }
  }

  if (error) return <Alert tone="error" title="Could not load calculations">{error}</Alert>;

  return (
    <div className="space-y-3">
      <div>
        <h1 className="flex items-center gap-2 text-lg font-semibold"><Calculator className="h-4.5 w-4.5 text-accent" /> Calculations</h1>
        <p className="mt-0.5 text-[12.5px] text-muted">Every business number the engine worked out, with the formula it used and how confident it is.</p>
      </div>

      {data && Object.keys(data).length > 1 && (
        <Tabs tabs={Object.keys(data).map((s) => ({ value: s, label: s, count: (data[s] || []).length }))} value={sheet} onChange={(s) => { setSheet(s); setCat("all"); }} />
      )}

      <div className="card flex flex-wrap items-center gap-2 px-3 py-2.5">
        <div className="relative min-w-52 flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search calculations…" className="h-8 pl-8 text-[12.5px]" />
        </div>
        <Select value={cat} onChange={(e) => setCat(e.target.value)} className="h-8 w-44 text-[12px]">
          {cats.map((c) => <option key={c} value={c}>{c === "all" ? "All categories" : c}</option>)}
        </Select>
        <span className="text-[11.5px] text-muted">{filtered.length} shown</span>
      </div>

      <Card>
        <CardHeader title="Try a formula" sub="Excel-style maths over the sheet's columns, evaluated by the engine (no macros, no code execution)" />
        <CardBody className="space-y-2">
          <div className="grid gap-2 sm:grid-cols-[1fr_2fr_auto]">
            <Input value={custom.name} onChange={(e) => setCustom((c) => ({ ...c, name: e.target.value }))} placeholder="Name (optional)" className="h-8 text-[12.5px]" />
            <Input value={custom.formula} onChange={(e) => setCustom((c) => ({ ...c, formula: e.target.value }))} placeholder="SUM(Revenue) / COUNT(Order ID)  or  AVERAGE(Price) * 1.14" className="h-8 font-mono text-[12px]" />
            <Button size="sm" variant="primary" onClick={runCustom} loading={busy}><Sigma className="h-3.5 w-3.5" /> Calculate</Button>
          </div>
          <div className="text-[11px] text-muted">Supported: SUM, AVERAGE, MEDIAN, MIN, MAX, COUNT, COUNTDISTINCT, SUMIF(col, value, target), percentages and arithmetic. Column names must exist in this sheet.</div>
        </CardBody>
      </Card>

      {!data ? (
        <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-16" />)}</div>
      ) : grouped.length === 0 ? (
        <Card><div className="px-4 py-10 text-center text-[13px] text-muted">No calculation matches this search.</div></Card>
      ) : (
        grouped.map(([category, list]) => (
          <div key={category} className="space-y-1.5">
            <div className="flex items-center gap-2 pt-1">
              <h2 className="text-[12px] font-semibold uppercase tracking-wide text-muted">{category.replace(/_/g, " ")}</h2>
              <Badge>{list.length}</Badge>
            </div>
            <Card>
              <div className="divide-y divide-line">
                {list.map((c) => (
                  <div key={c.id}>
                    <button className="flex w-full items-center gap-3 px-3.5 py-2.5 text-left hover:bg-panel2" onClick={() => setOpen(open === c.id ? null : c.id)}>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[13px] font-medium">{c.name}</span>
                          <Badge tone={c.confidence === "high" ? "ok" : c.confidence === "medium" ? "warn" : "bad"}>{c.confidence}</Badge>
                          {c.id.startsWith("custom") && <Badge tone="accent"><Sparkles className="h-2.5 w-2.5" /> custom</Badge>}
                        </div>
                        <div className="mt-0.5 line-clamp-1 text-[11.5px] text-muted">{c.description}</div>
                      </div>
                      <div className="tabnum shrink-0 text-right">
                        <div className="text-[15px] font-semibold">{c.display}</div>
                        {c.unit && c.unit !== "x" && <div className="text-[10.5px] text-muted">{c.unit}</div>}
                      </div>
                      <ChevronDown className={cn("h-3.5 w-3.5 shrink-0 text-muted transition-transform", open === c.id && "rotate-180")} />
                    </button>
                    {open === c.id && (
                      <div className="space-y-2 border-t border-line bg-panel2/40 px-3.5 py-3 text-[12px]">
                        <div>
                          <div className="mb-0.5 text-[10.5px] font-medium uppercase tracking-wide text-muted">Formula</div>
                          <code className="block rounded-md bg-panel px-2 py-1.5 font-mono text-[11.5px] text-accent">{c.formula}</code>
                        </div>
                        <div>
                          <div className="mb-0.5 text-[10.5px] font-medium uppercase tracking-wide text-muted">How it was worked out</div>
                          <div className="leading-relaxed text-muted">{c.explanation}</div>
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          {c.columns.map((col) => <Badge key={col}>{col}</Badge>)}
                          <Badge tone={severityTone(c.confidence === "high" ? "low" : c.confidence === "medium" ? "medium" : "high")}>{c.confidence_reason}</Badge>
                        </div>
                        {c.columns.length > 0 && (
                          <Button size="sm" variant="ghost" onClick={() => nav("/explorer", { state: { sheet, filter: { column: c.columns[0], op: "notnull", value: null }, from: c.name } })}>
                            <Table2 className="h-3.5 w-3.5" /> Rows used for this
                          </Button>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          </div>
        ))
      )}
    </div>
  );
}
