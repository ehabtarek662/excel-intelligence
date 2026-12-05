import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, type Analysis, type Dataset } from "./api";

export type AnalysisRow = { id: string; dataset_id: string; filename: string; created_at: number; sheets: string[]; summary: { overview?: string; rows?: number; insights?: number; calculations?: number } };

type Ctx = {
  dark: boolean;
  toggleTheme: () => void;
  analysisId: string | null;
  setAnalysisId: (id: string | null) => void;
  analyses: AnalysisRow[];
  datasets: Dataset[];
  refresh: () => Promise<void>;
  loadingLists: boolean;
};

const AppCtx = createContext<Ctx | null>(null);
const LS_A = "ei.analysis";
const LS_T = "ei.theme";

export function AppProvider({ children }: { children: ReactNode }) {
  const [dark, setDark] = useState<boolean>(() => (localStorage.getItem(LS_T) ?? "dark") === "dark");
  const [analysisId, setAnalysisIdState] = useState<string | null>(() => localStorage.getItem(LS_A));
  const [analyses, setAnalyses] = useState<AnalysisRow[]>([]);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [loadingLists, setLoading] = useState(true);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem(LS_T, dark ? "dark" : "light");
  }, [dark]);

  const refresh = useCallback(async () => {
    try {
      const [a, d] = await Promise.all([api.analyses(), api.datasets()]);
      setAnalyses(a.analyses || []);
      setDatasets(d.datasets || []);
    } catch {
      /* lists are non-critical; pages surface their own errors */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const setAnalysisId = useCallback((id: string | null) => {
    setAnalysisIdState(id);
    if (id) localStorage.setItem(LS_A, id);
    else localStorage.removeItem(LS_A);
  }, []);

  const value = useMemo<Ctx>(
    () => ({ dark, toggleTheme: () => setDark((d) => !d), analysisId, setAnalysisId, analyses, datasets, refresh, loadingLists }),
    [dark, analysisId, setAnalysisId, analyses, datasets, refresh, loadingLists],
  );
  return <AppCtx.Provider value={value}>{children}</AppCtx.Provider>;
}

export function useApp() {
  const c = useContext(AppCtx);
  if (!c) throw new Error("useApp outside AppProvider");
  return c;
}

/** Loads one analysis and keeps it while the page is mounted. */
export function useAnalysis(id: string | null) {
  const [data, setData] = useState<Analysis | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!id) { setData(null); return; }
    let alive = true;
    setLoading(true);
    setError(null);
    api.analysis(id)
      .then((a) => { if (alive) setData(a); })
      .catch((e: Error) => { if (alive) setError(e.message); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [id]);
  return { analysis: data, error, loading };
}
