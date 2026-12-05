import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, ArrowDownRight, ArrowUpRight, BarChart3, RefreshCw, ShieldAlert } from "lucide-react";
import { api, type ChartSpec, type Dashboard as Dash, type Filter } from "@/lib/api";
import { useAnalysis, useApp } from "@/lib/store";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { Badge, severityTone } from "@/components/ui/badge";
import { Alert, Empty, Skeleton } from "@/components/ui/feedback";
import { Tabs } from "@/components/ui/tabs";
import { ChartCard } from "@/components/ChartCard";
import { FilterBar } from "@/components/FilterBar";
import { fmt, titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";

export default function Dashboard() {
  const { analysisId } = useApp();
  const { analysis, loading: loadingA, error: errorA } = useAnalysis(analysisId);
  const [sheet, setSheet] = useState<string | null>(null);
  const [dash, setDash] = useState<Dash | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState<Filter[]>([]);
  const [params, setParams] = useState<{ measure?: string | null; agg?: string; dimension?: string | null; date_column?: string | null }>({});
  const nav = useNavigate();

  useEffect(() => {
    if (!analysis) return;
    setSheet((s) => (s && analysis.sheets.includes(s) ? s : analysis.sheets[0]));
    setFilters([]);
    setParams({});
  }, [analysis]);

  const load = useCallback(async () => {
    if (!analysisId || !sheet) return;
    setLoading(true);
    setError(null);
    try {
      const d = await api.dashboard(analysisId, { sheet, filters, params: { measure: params.measure ?? undefined, agg: params.agg, dimension: params.dimension ?? undefined } });
      setDash(d);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The dashboard could not be built.");
    } finally {
      setLoading(false);
    }
  }, [analysisId, sheet, filters, params]);

  useEffect(() => {
    const t = setTimeout(() => void load(), filters.length || params.measure || params.agg || params.dimension ? 250 : 0);
    return () => clearTimeout(t);
  }, [load, filters.length, params.measure, params.agg, params.dimension]);

  const drill = (spec: ChartSpec, name?: string) => {
    const col = spec.drill?.column;
    if (!col) return;
    const filter: Filter = name ? { column: col, op: "eq", value: name } : { column: col, op: "notnull", value: null };
    nav("/explorer", { state: { sheet, filter, from: spec.title } });
  };

  if (loadingA && !analysis) return <PageSkeleton />;
  if (errorA) return <Alert tone="error" title="Could not open the analysis">{errorA}</Alert>;
  if (!analysis) return null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="flex items-center gap-2 text-lg font-semibold"><BarChart3 className="h-4.5 w-4.5 text-accent" /> Dashboard</h1>
          <p className="mt-0.5 truncate text-[12.5px] text-muted">{analysis.filename} · {analysis.sheets.length} sheet(s) · built from your columns, not a template</p>
        </div>
        <Button size="sm" variant="secondary" onClick={() => void load()} loading={loading}><RefreshCw className="h-3.5 w-3.5" /> Refresh</Button>
      </div>

      {analysis.sheets.length > 1 && (
        <Tabs tabs={analysis.sheets.map((s) => ({ value: s, label: s, count: analysis.profiles[s]?.rows }))} value={sheet ?? ""} onChange={(s) => { setSheet(s); setFilters([]); setParams({}); }} />
      )}

      {error && <Alert tone="error" title="Dashboard error">{error}</Alert>}

      <div className="card flex flex-wrap items-center gap-2 px-3 py-2.5">
        <FilterBar defs={dash?.filter_defs ?? []} value={filters} onChange={setFilters} />
      </div>

      <div className="card flex flex-wrap items-end gap-3 px-3 py-2.5">
        <div className="min-w-40">
          <div className="mb-1 text-[10.5px] font-medium text-muted">Measure</div>
          <Select value={params.measure ?? dash?.params.measure ?? ""} onChange={(e) => setParams((p) => ({ ...p, measure: e.target.value || null }))} className="h-8 text-[12px]">
            {(dash?.options.measures ?? []).length === 0 && <option value="">No numeric column</option>}
            {(dash?.options.measures ?? []).map((m) => <option key={m} value={m}>{m}</option>)}
          </Select>
        </div>
        <div className="w-28">
          <div className="mb-1 text-[10.5px] font-medium text-muted">Summary</div>
          <Select value={params.agg ?? dash?.params.agg ?? "sum"} onChange={(e) => setParams((p) => ({ ...p, agg: e.target.value }))} className="h-8 text-[12px]">
            {["sum", "mean", "median", "min", "max", "count"].map((a) => <option key={a} value={a}>{titleCase(a)}</option>)}
          </Select>
        </div>
        <div className="min-w-40">
          <div className="mb-1 text-[10.5px] font-medium text-muted">Group by</div>
          <Select value={params.dimension ?? dash?.params.dimension ?? ""} onChange={(e) => setParams((p) => ({ ...p, dimension: e.target.value || null }))} className="h-8 text-[12px]">
            {(dash?.options.dimensions ?? []).length === 0 && <option value="">No category column</option>}
            {(dash?.options.dimensions ?? []).map((d) => <option key={d} value={d}>{d}</option>)}
          </Select>
        </div>
        <div className="ml-auto text-[11px] text-muted">
          {dash ? <>{dash.rows.toLocaleString()} rows{dash.rows !== analysis.profiles[sheet ?? ""]?.rows ? " after filters" : ""}</> : "…"}
        </div>
      </div>

      {loading && !dash ? (
        <PageSkeleton />
      ) : dash ? (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {dash.kpis.map((k, i) => (
              <Card key={`${k.label}-${i}`} className="p-3.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="text-[11.5px] font-medium text-muted">{k.label}</div>
                  {k.tone === "up" && <ArrowUpRight className="h-3.5 w-3.5 text-ok" />}
                  {k.tone === "down" && <ArrowDownRight className="h-3.5 w-3.5 text-bad" />}
                </div>
                <div className="tabnum mt-1 text-[22px] font-semibold leading-tight">{k.display}</div>
                <div className="mt-1 line-clamp-2 text-[11px] leading-snug text-muted">{k.sub}</div>
                {k.confidence !== "high" && <Badge tone={k.confidence === "medium" ? "warn" : "bad"} className="mt-1.5">{k.confidence} confidence</Badge>}
              </Card>
            ))}
          </div>

          {dash.charts.length === 0 ? (
            <Card><Empty icon={<BarChart3 className="h-5 w-5" />} title="No charts for this selection" body="This sheet has no usable numeric or category columns for a chart. Try another sheet or clear the filters." /></Card>
          ) : (
            <div className="grid gap-3 lg:grid-cols-2">
              {dash.charts.map((c, i) => (
                <ChartCard
                  key={c.id}
                  spec={c}
                  onDrill={(s) => drill(s)}
                  onPoint={(s, name) => drill(s, name)}
                  height={i === 0 || c.type === "heatmap" || c.type === "box" ? 280 : 250}
                  className={cn(c.type === "heatmap" && "lg:col-span-2")}
                />
              ))}
            </div>
          )}

          <div className="grid gap-3 lg:grid-cols-2">
            {dash.rankings.map((r) => (
              <Card key={r.dimension}>
                <CardHeader title={`Top and bottom ${r.dimension}`} sub={`${titleCase(r.agg)} of ${r.measure}`} />
                <CardBody className="space-y-2">
                  <RankTable rows={r.top} label="Top" tone="ok" />
                  {r.bottom.length > 0 && <RankTable rows={r.bottom} label="Bottom" tone="bad" />}
                </CardBody>
              </Card>
            ))}
            {dash.anomalies.length > 0 && (
              <Card>
                <CardHeader title="What looks unusual" sub="Statistical outliers and abrupt changes" />
                <CardBody className="space-y-1.5">
                  {dash.anomalies.slice(0, 8).map((a, i) => (
                    <div key={i} className="flex items-start gap-2 text-[12px]">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warn" />
                      <span>{a.text}{a.column ? <span className="text-muted"> · {a.column}</span> : null}</span>
                    </div>
                  ))}
                  {dash.anomalies.length > 8 && <div className="text-[11px] text-muted">+{dash.anomalies.length - 8} more on the Insights page</div>}
                </CardBody>
              </Card>
            )}
            <Card>
              <CardHeader title="Data quality" sub={`Score ${dash.quality.score.toFixed(0)} / 100`} />
              <CardBody className="space-y-2">
                <div className="h-2 w-full overflow-hidden rounded-full bg-panel2">
                  <div className={cn("h-full rounded-full", dash.quality.score >= 90 ? "bg-ok" : dash.quality.score >= 70 ? "bg-warn" : "bg-bad")} style={{ width: `${dash.quality.score}%` }} />
                </div>
                <div className="grid grid-cols-2 gap-2 text-[12px]">
                  <div className="rounded-lg bg-panel2 px-2.5 py-2"><div className="text-[10.5px] text-muted">Empty cells</div><div className="tabnum font-medium">{dash.quality.missing_pct.toFixed(1)}%</div></div>
                  <div className="rounded-lg bg-panel2 px-2.5 py-2"><div className="text-[10.5px] text-muted">Duplicate rows</div><div className="tabnum font-medium">{dash.quality.duplicate_rows}</div></div>
                </div>
                {dash.quality.issues.slice(0, 4).map((i, n) => (
                  <div key={n} className="flex items-start gap-2 text-[11.5px] text-muted">
                    <Badge tone={severityTone(i.severity)}>{i.severity}</Badge>
                    <span>{i.message}</span>
                  </div>
                ))}
              </CardBody>
            </Card>
          </div>

          {dash.pivot && (
            <Card>
              <CardHeader title={`${dash.pivot.measure} by ${dash.pivot.row} and ${dash.pivot.column}`} sub={`${titleCase(dash.pivot.agg)} · click a row to see its records`} />
              <div className="overflow-x-auto px-1 pb-2">
                <table className="w-full text-[12px]">
                  <thead>
                    <tr className="border-b border-line text-muted">
                      <th className="sticky left-0 bg-panel px-2.5 py-1.5 text-left font-medium">{dash.pivot.row}</th>
                      {dash.pivot.columns.map((c) => <th key={c} className="px-2.5 py-1.5 text-right font-medium whitespace-nowrap">{c}</th>)}
                      <th className="px-2.5 py-1.5 text-right font-medium">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dash.pivot.rows.map((r) => (
                      <tr key={r.key} className="border-b border-line/60 last:border-0 hover:bg-panel2">
                        <td className="sticky left-0 bg-panel px-2.5 py-1.5 font-medium">
                          <button className="hover:text-accent hover:underline" onClick={() => nav("/explorer", { state: { sheet, filter: { column: dash.pivot!.row, op: "eq", value: r.key } } })}>{r.key}</button>
                        </td>
                        {r.values.map((v, i) => <td key={i} className="tabnum px-2.5 py-1.5 text-right">{v === null ? "—" : fmt(v)}</td>)}
                        <td className="tabnum px-2.5 py-1.5 text-right font-medium">{r.total === null ? "—" : fmt(r.total)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          <div className="flex items-center gap-2 text-[11px] text-muted">
            <ShieldAlert className="h-3.5 w-3.5" />
            Charts and figures are computed from the selected sheet{analysis.sheets.length > 1 ? " only; use the tabs above for other sheets" : ""}. Filters apply to the dashboard, not to the Excel report.
          </div>
        </>
      ) : null}
    </div>
  );
}

function RankTable({ rows, label, tone }: { rows: Dash["rankings"][number]["top"]; label: string; tone: "ok" | "bad" }) {
  if (!rows.length) return null;
  return (
    <div>
      <div className="mb-1 text-[10.5px] font-medium uppercase tracking-wide text-muted">{label}</div>
      <div className="space-y-1">
        {rows.map((r) => (
          <div key={`${label}-${r.name}`} className="flex items-center gap-2 text-[12px]">
            <span className="w-4 text-right text-[10.5px] text-muted tabnum">{r.rank}</span>
            <span className="min-w-0 flex-1 truncate">{r.name}</span>
            <span className={cn("tabnum font-medium", tone === "ok" ? "text-fg" : "text-fg")}>{fmt(r.value)}</span>
            {r.share_pct !== null && <span className="w-11 text-right text-[10.5px] text-muted tabnum">{r.share_pct.toFixed(1)}%</span>}
          </div>
        ))}
      </div>
    </div>
  );
}

function PageSkeleton() {
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24" />)}
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-64" />)}
      </div>
    </div>
  );
}
