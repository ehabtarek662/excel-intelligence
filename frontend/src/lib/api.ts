// Typed client for the Excel Intelligence API. All errors become ApiError with a readable message.
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) { super(message); this.status = status; }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch {
    throw new ApiError("Cannot reach the server. Is it running?", 0);
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const j = await res.json();
      if (typeof j.detail === "string") msg = j.detail;
      else if (Array.isArray(j.detail)) msg = j.detail.map((d: { msg?: string }) => d.msg).join("; ");
    } catch { /* not json */ }
    throw new ApiError(msg, res.status);
  }
  const ct = res.headers.get("content-type") || "";
  return (ct.includes("json") ? res.json() : (res as unknown)) as Promise<T>;
}
const jpost = (body: unknown) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });

export type Config = { version: string; max_upload_mb: number; max_rows: number; privacy: string; formats: string[]; retention_days: number };
export type ColumnProfile = {
  name: string; index: number; dtype: string; role: string; semantic: string | null; count: number; missing: number; missing_pct: number;
  distinct: number; unique_ratio: number; sample: unknown[]; stats: Record<string, number | string | null>; issues: string[];
  is_pk_candidate: boolean; from_formula: boolean; top_values: { value: string; count: number; pct: number }[]; excel_col: string;
};
export type SheetProfile = {
  name: string; rows: number; columns: ColumnProfile[]; duplicate_rows: number; duplicate_pct: number; missing_cells: number; missing_pct: number;
  formula_count: number; primary_keys: string[][]; domain: string; purpose: string; quality_score: number;
  issues: { severity: string; type: string; sheet: string; column: string | null; count: number; message: string }[];
  notes: string[]; header_row: number; cleaning: string[];
};
export type Dataset = { id: string; filename: string; size: number; kind: string; uploaded_at: number; status: string; analyses: number; meta: { warnings?: string[]; sheets?: { name: string; rows: number; columns: number; quality: number }[]; error?: string } };
export type Job = { id: string; status: "running" | "done" | "error"; progress: number; message: string; result: { analysis_id?: string; dataset_id?: string } | null; error: string | null };
export type Calc = {
  id: string; name: string; category: string; value: number | string | null; display: string; unit: string; description: string; sheet: string;
  columns: string[]; formula: string; explanation: string; confidence: string; confidence_reason: string; detail: Record<string, unknown>;
};
export type Insight = { id: string; kind: string; sheet: string; text: string; evidence: string[]; severity: string; source: string };
export type Analysis = {
  id: string; dataset_id: string; filename: string; sheets: string[]; profiles: Record<string, SheetProfile>;
  relationships: { from_sheet: string; from_column: string; to_sheet: string; to_column: string; kind: string; containment: number; matching_values: number; confidence: string; explanation: string }[];
  summary: { overview: string; findings: Insight[]; recommendations: Insight[]; limitations: Insight[] }; insights: Insight[]; warnings: string[]; calculation_count: number;
};
export type ChartSpec = { id: string; title: string; type: string; allowed_types: string[]; data: Record<string, unknown>; description: string; sources: string[]; drill?: { column: string; kind: string } };
export type Dashboard = {
  sheet: string; rows: number; params: { measure: string | null; agg: string; dimension: string | null; date_column: string | null };
  options: { measures: string[]; dimensions: string[]; date_columns: string[]; aggs: string[] };
  kpis: { label: string; display: string; value: number | null; calc_id: string | null; confidence: string; tone: string; sub: string }[];
  charts: ChartSpec[]; pivot: { row: string; column: string; measure: string; agg: string; columns: string[]; rows: { key: string; values: (number | null)[]; total: number | null }[] } | null;
  rankings: { dimension: string; measure: string; agg: string; top: { name: string; value: number; share_pct: number | null; rank: number }[]; bottom: { name: string; value: number; share_pct: number | null; rank: number }[] }[];
  anomalies: { type: string; text: string; column?: string; count?: number; rows?: { row: number; value: number }[] }[];
  quality: { score: number; missing_pct: number; duplicate_rows: number; issues: SheetProfile["issues"] };
  filter_defs: { column: string; kind: "date" | "number" | "category"; min?: string | number | null; max?: string | number | null; values?: string[] }[];
  calculations: Calc[];
};
export type Filter = { column: string; op: string; value: unknown };
export type AskResult = { answer: string; answer_plain?: string; plan: { op: string; sheet: string; measure: string | null; dimension: string | null; question?: string }; table: Record<string, unknown>[] | null; chart: Record<string, unknown> | null; evidence: string[]; limitations: string[]; source: string; flow: FlowGraph | null };
export type FlowGraph = { kind: string; nodes: { id: string; label: string; type: string; data: Record<string, unknown> }[]; edges: { id: string; source: string; target: string; label: string; data: Record<string, unknown> }[]; description: string; notes: string[]; supported: boolean; supported_by?: string; sankey?: { nodes: { name: string }[]; links: { source: string; target: string; value: number }[] } };
export type Records = { columns: string[]; rows: (string | number | null)[][]; total: number; page: number; page_size: number; col_types: Record<string, string> };
export type AISettings = { provider: string; base_url: string; model: string; api_key_set: boolean; allow_external: boolean };

export const api = {
  config: () => req<Config>("/api/config"),
  settings: () => req<{ ai: AISettings }>("/api/settings"),
  saveSettings: (ai: Partial<AISettings> & { api_key?: string; clear_api_key?: boolean }) => req<{ ai: AISettings }>("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ai }) }),
  testAI: () => req<{ ok: boolean; message: string }>("/api/settings/ai/test", { method: "POST" }),
  upload: (file: File, onProgress?: (p: number) => void) =>
    new Promise<{ dataset_id: string; job_id: string; filename: string; warnings: string[] }>((resolve, reject) => {
      const fd = new FormData();
      fd.append("file", file);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/datasets");
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText));
        else {
          let m = `Upload failed (${xhr.status})`;
          try { m = JSON.parse(xhr.responseText).detail || m; } catch { /* ignore */ }
          reject(new ApiError(m, xhr.status));
        }
      };
      xhr.onerror = () => reject(new ApiError("Upload failed: network error.", 0));
      xhr.send(fd);
    }),
  job: (id: string) => req<Job>(`/api/jobs/${id}`),
  datasets: () => req<{ datasets: Dataset[] }>("/api/datasets"),
  dataset: (id: string) => req<{ dataset: Dataset; sheets?: Record<string, SheetProfile>; warnings?: string[] }>(`/api/datasets/${id}`),
  deleteDataset: (id: string) => req<{ deleted: string }>(`/api/datasets/${id}`, { method: "DELETE" }),
  preview: (id: string, sheet: string) => req<{ columns: string[]; rows: unknown[][] }>(`/api/datasets/${id}/sheets/${encodeURIComponent(sheet)}/preview?limit=8`),
  createAnalysis: (did: string, sheets: string[]) => req<{ analysis_id: string; job_id: string }>(`/api/datasets/${did}/analyses`, jpost({ sheets })),
  analyses: () => req<{ analyses: { id: string; dataset_id: string; filename: string; created_at: number; sheets: string[]; summary: { overview?: string; rows?: number; insights?: number; calculations?: number } }[] }>("/api/analyses"),
  analysis: (id: string) => req<Analysis>(`/api/analyses/${id}`),
  deleteAnalysis: (id: string) => req<{ deleted: string }>(`/api/analyses/${id}`, { method: "DELETE" }),
  calculations: (id: string, sheet?: string) => req<{ calculations: Record<string, Calc[]> }>(`/api/analyses/${id}/calculations${sheet ? `?sheet=${encodeURIComponent(sheet)}` : ""}`),
  customCalc: (id: string, body: { sheet: string; name: string; formula: string }) => req<Calc>(`/api/analyses/${id}/custom-calc`, jpost(body)),
  dashboard: (id: string, body: { sheet: string; filters?: Filter[]; params?: { measure?: string | null; agg?: string; dimension?: string | null } }) => req<Dashboard>(`/api/analyses/${id}/dashboard`, jpost(body)),
  records: (id: string, body: { sheet: string; filters?: Filter[]; columns?: string[]; page?: number; page_size?: number; search?: string; sort?: { column: string; desc: boolean }; calc_id?: string }) => req<Records>(`/api/analyses/${id}/records`, jpost(body)),
  ask: (id: string, question: string, sheet?: string) => req<AskResult>(`/api/analyses/${id}/ask`, jpost({ question, sheet })),
  flowchart: (id: string, body: { prompt?: string; kind?: string; sheet?: string }) => req<FlowGraph>(`/api/analyses/${id}/flowchart`, jpost(body)),
  narrative: (id: string) => req<{ mode: string; provider: string | null; text: string; note: string }>(`/api/analyses/${id}/narrative`, { method: "POST" }),
  report: (id: string) => req<{ job_id: string }>(`/api/analyses/${id}/report`, { method: "POST" }),
  reportUrl: (id: string) => `/api/analyses/${id}/report.xlsx`,
};

export async function waitJob(id: string, onProgress?: (j: Job) => void, timeoutMs = 600000): Promise<Job> {
  const t0 = Date.now();
  for (;;) {
    const j = await api.job(id);
    onProgress?.(j);
    if (j.status !== "running") return j;
    if (Date.now() - t0 > timeoutMs) throw new ApiError("The job took too long. Try again with a smaller file.", 0);
    await new Promise((r) => setTimeout(r, 600));
  }
}
