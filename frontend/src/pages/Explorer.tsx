import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Columns3, Download, Search, Table2, X } from "lucide-react";
import { api, type Filter, type Records } from "@/lib/api";
import { useAnalysis, useApp } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Alert, Skeleton, toast } from "@/components/ui/feedback";
import { Tabs } from "@/components/ui/tabs";
import { FilterBar } from "@/components/FilterBar";
import { Badge } from "@/components/ui/badge";
import { download } from "@/lib/utils";
import { cn } from "@/lib/utils";

type NavState = { sheet?: string; filter?: Filter; from?: string } | null;

export default function Explorer() {
  const { analysisId } = useApp();
  const { analysis, error: errorA } = useAnalysis(analysisId);
  const loc = useLocation();
  const nav = useNavigate();
  const incoming = (loc.state || null) as NavState;

  const [sheet, setSheet] = useState<string | null>(incoming?.sheet ?? null);
  const [filters, setFilters] = useState<Filter[]>(incoming?.filter ? [incoming.filter] : []);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(50);
  const [sort, setSort] = useState<{ column: string; desc: boolean } | null>(null);
  const [hidden, setHidden] = useState<string[]>([]);
  const [showCols, setShowCols] = useState(false);
  const [data, setData] = useState<Records | null>(null);
  const [defs, setDefs] = useState<import("@/lib/api").Dashboard["filter_defs"]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!analysis) return;
    setSheet((s) => (s && analysis.sheets.includes(s) ? s : analysis.sheets[0]));
  }, [analysis]);

  const columns = useMemo(() => {
    if (!data) return [];
    return data.columns.filter((c) => !hidden.includes(c));
  }, [data, hidden]);

  const load = useCallback(async () => {
    if (!analysisId || !sheet) return;
    setLoading(true);
    setError(null);
    try {
      const r = await api.records(analysisId, { sheet, filters, page, page_size: size, search: search.trim() || undefined, sort: sort ?? undefined });
      setData(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load rows.");
    } finally {
      setLoading(false);
    }
  }, [analysisId, sheet, filters, page, size, search, sort]);

  useEffect(() => {
    const t = setTimeout(() => void load(), search ? 300 : 0);
    return () => clearTimeout(t);
  }, [load, search]);

  useEffect(() => {
    if (!analysisId || !sheet) return;
    let alive = true;
    api.dashboard(analysisId, { sheet })
      .then((d) => { if (alive) setDefs(d.filter_defs); })
      .catch(() => { if (alive) setDefs([]); });
    return () => { alive = false; };
  }, [analysisId, sheet]);

  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  const exportCsv = () => {
    if (!data) return;
    const esc = (v: unknown) => {
      const s = v === null || v === undefined ? "" : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const idx = data.columns.map((c, i) => ({ c, i })).filter(({ c }) => columns.includes(c));
    const csv = [idx.map(({ c }) => esc(c)).join(","), ...data.rows.map((r) => idx.map(({ i }) => esc(r[i])).join(","))].join("\n");
    download(`${(sheet || "rows").replace(/[^a-z0-9]+/gi, "_")}_page${data.page}.csv`, csv, "text/csv");
    toast.info("Exported the rows on this page.");
  };

  if (errorA) return <Alert tone="error" title="Could not open the analysis">{errorA}</Alert>;
  if (!analysis) return <Skeleton className="h-64" />;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-semibold"><Table2 className="h-4.5 w-4.5 text-accent" /> Data Explorer</h1>
          <p className="mt-0.5 text-[12.5px] text-muted">
            Every row of the selected sheet, searched and paged with DuckDB.
            {incoming?.from ? <> Showing the records behind <span className="text-fg">{incoming.from}</span>.</> : null}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="secondary" onClick={exportCsv} disabled={!data}><Download className="h-3.5 w-3.5" /> Export page (CSV)</Button>
        </div>
      </div>

      {analysis.sheets.length > 1 && (
        <Tabs tabs={analysis.sheets.map((s) => ({ value: s, label: s, count: analysis.profiles[s]?.rows }))} value={sheet ?? ""} onChange={(s) => { setSheet(s); setPage(1); setSort(null); setFilters([]); }} />
      )}

      <div className="card space-y-2 px-3 py-2.5">
        <FilterBar defs={defs} value={filters} onChange={(f) => { setFilters(f); setPage(1); }} />
        <div className="grid items-center gap-2 sm:grid-cols-[minmax(0,1fr)_auto_auto_auto]">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
            <Input value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} placeholder="Search every column…" className="h-8 pl-8 text-[12.5px]" />
          </div>
          <Select value={String(size)} onChange={(e) => { setSize(Number(e.target.value)); setPage(1); }} className="h-8 w-28 text-[12px]">
            {[25, 50, 100, 250].map((n) => <option key={n} value={n}>{n} / page</option>)}
          </Select>
          <Button size="sm" variant="secondary" onClick={() => setShowCols((v) => !v)}><Columns3 className="h-3.5 w-3.5" /> Columns</Button>
          {(filters.length > 0 || search) && (
            <Button size="sm" variant="ghost" onClick={() => { setFilters([]); setSearch(""); setPage(1); }}><X className="h-3.5 w-3.5" /> Reset</Button>
          )}
        </div>
        {showCols && (
          <div className="flex flex-wrap gap-1.5 border-t border-line pt-2">
            {data?.columns.map((c) => {
              const off = hidden.includes(c);
              return (
                <button key={c} onClick={() => setHidden((h) => (off ? h.filter((x) => x !== c) : [...h, c]))}
                  className={cn("rounded-md border px-1.5 py-0.5 text-[11px]", off ? "border-line text-muted line-through" : "border-accent/40 bg-accent/10 text-accent")}>
                  {c === "__row" ? "Row" : c}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {error && <Alert tone="error" title="Could not load rows">{error}</Alert>}

      <Card className="overflow-hidden">
        <div className="max-h-[62vh] overflow-auto">
          <table className="w-full border-collapse text-[12px]">
            <thead className="sticky top-0 z-10 bg-panel2">
              <tr className="text-left text-muted">
                {columns.map((c) => (
                  <th key={c} className="whitespace-nowrap border-b border-line px-2.5 py-1.5 font-medium">
                    <button className="inline-flex items-center gap-1 hover:text-fg" onClick={() => { setSort((s) => (s?.column === c ? { column: c, desc: !s.desc } : { column: c, desc: false })); setPage(1); }}>
                      {c === "__row" ? "#" : c}
                      {sort?.column === c && (sort.desc ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />)}
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading && !data && (
                <tr><td colSpan={Math.max(1, columns.length)} className="p-4"><Skeleton className="h-24" /></td></tr>
              )}
              {data?.rows.map((r, i) => (
                <tr key={i} className="hover:bg-panel2/60">
                  {data.columns.map((c, j) => columns.includes(c) ? (
                    <td key={c} className={cn("max-w-64 truncate border-b border-line/50 px-2.5 py-1", typeof r[j] === "number" && "tabnum text-right")} title={r[j] === null ? "" : String(r[j])}>
                      {r[j] === null || r[j] === undefined ? <span className="text-muted/50">—</span> : cell(r[j])}
                    </td>
                  ) : null)}
                </tr>
              ))}
              {data && data.rows.length === 0 && (
                <tr><td colSpan={Math.max(1, columns.length)} className="px-4 py-10 text-center text-[13px] text-muted">No rows match these filters.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-3 py-2">
          <div className="text-[11.5px] text-muted">
            {data ? <>{((data.page - 1) * data.page_size + 1).toLocaleString()}–{Math.min(data.page * data.page_size, data.total).toLocaleString()} of <span className="font-medium text-fg">{data.total.toLocaleString()}</span> rows</> : "…"}
            {loading && <span className="ml-2">loading…</span>}
          </div>
          <div className="flex items-center gap-1">
            <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}><ChevronLeft className="h-3.5 w-3.5" /> Prev</Button>
            <span className="px-1 text-[11.5px] text-muted tabnum">{page} / {pages}</span>
            <Button size="sm" variant="ghost" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next <ChevronRight className="h-3.5 w-3.5" /></Button>
          </div>
        </div>
      </Card>

      <div className="flex items-center gap-2 text-[11px] text-muted">
        <Badge tone="accent">read-only</Badge>
        The uploaded file is never changed. Filters here do not affect the dashboard or the report.
        {incoming?.filter && <button className="ml-auto text-accent hover:underline" onClick={() => { setFilters([]); nav(loc.pathname, { replace: true }); }}>Clear the drill-down filter</button>}
      </div>
    </div>
  );
}

function cell(v: string | number | null) {
  if (typeof v !== "string") return String(v);
  const m = /^(\d{4}-\d{2}-\d{2})T00:00:00$/.exec(v);
  if (m) return m[1];
  const m2 = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(v);
  if (m2) return `${m2[1]} ${m2[2]}`;
  return v;
}
