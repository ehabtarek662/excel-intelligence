import { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Layout } from "./components/Layout";
import { AppProvider, useApp } from "./lib/store";
import { Toaster } from "./components/ui/feedback";
import Home from "./pages/Home";
import Upload from "./pages/Upload";
import Dashboard from "./pages/Dashboard";
import Explorer from "./pages/Explorer";
import Calculations from "./pages/Calculations";
import Insights from "./pages/Insights";
const Flowcharts = lazy(() => import("./pages/Flowcharts"));
import Reports from "./pages/Reports";
import History from "./pages/History";
import Settings from "./pages/Settings";
import { NoAnalysis } from "./pages/NoAnalysis";

function NeedsAnalysis({ children }: { children: React.ReactNode }) {
  const { analysisId } = useApp();
  const loc = useLocation();
  if (!analysisId) return <NoAnalysis next={loc.pathname} />;
  return <>{children}</>;
}

export default function App() {
  return (
    <AppProvider>
      <BrowserRouter>
        <Layout>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/upload" element={<Upload />} />
            <Route path="/dashboard" element={<NeedsAnalysis><Dashboard /></NeedsAnalysis>} />
            <Route path="/explorer" element={<NeedsAnalysis><Explorer /></NeedsAnalysis>} />
            <Route path="/calculations" element={<NeedsAnalysis><Calculations /></NeedsAnalysis>} />
            <Route path="/insights" element={<NeedsAnalysis><Insights /></NeedsAnalysis>} />
            <Route path="/flowcharts" element={<NeedsAnalysis><Suspense fallback={<div className="p-6 text-sm text-muted">Loading the diagram editor…</div>}><Flowcharts /></Suspense></NeedsAnalysis>} />
            <Route path="/reports" element={<NeedsAnalysis><Reports /></NeedsAnalysis>} />
            <Route path="/history" element={<History />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Layout>
        <Toaster />
      </BrowserRouter>
    </AppProvider>
  );
}
