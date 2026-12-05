import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import {
  BarChart3, Brain, Calculator, FileSpreadsheet, FileText, Home, Menu, Moon, Settings, Sun, Table2, UploadCloud, Workflow, X,
} from "lucide-react";
import { useApp } from "@/lib/store";
import { cn, HOSTED } from "@/lib/utils";
import { Button } from "./ui/button";
import { Select } from "./ui/input";

const NAV = [
  { to: "/", label: "Home", icon: Home, end: true },
  { to: "/upload", label: "Upload Excel", icon: UploadCloud },
  { to: "/dashboard", label: "Dashboard", icon: BarChart3 },
  { to: "/explorer", label: "Data Explorer", icon: Table2 },
  { to: "/calculations", label: "Calculations", icon: Calculator },
  { to: "/insights", label: "AI Insights", icon: Brain },
  { to: "/flowcharts", label: "Flowcharts", icon: Workflow },
  { to: "/reports", label: "Reports", icon: FileText },
  { to: "/history", label: "Analysis History", icon: FileSpreadsheet },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function Layout({ children }: { children: React.ReactNode }) {
  const { dark, toggleTheme, analysisId, setAnalysisId, analyses } = useApp();
  const [open, setOpen] = useState(false);
  const loc = useLocation();

  useEffect(() => setOpen(false), [loc.pathname]);

  const nav = (
    <nav className="flex flex-col gap-0.5 px-2">
      {NAV.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          className={({ isActive }) =>
            cn(
              "group flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium transition-colors",
              isActive ? "bg-accent/12 text-accent" : "text-muted hover:bg-panel2 hover:text-fg",
            )
          }
        >
          <Icon className="h-4 w-4 shrink-0" />
          {label}
        </NavLink>
      ))}
    </nav>
  );

  return (
    <div className="flex min-h-screen">
      {/* desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen w-56 shrink-0 flex-col border-r border-line bg-panel/60 backdrop-blur lg:flex">
        <Brand />
        <div className="flex-1 overflow-y-auto py-2">{nav}</div>
        <SidebarFooter />
      </aside>

      {/* mobile drawer */}
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-black/50" onClick={() => setOpen(false)} />
          <aside className="relative flex h-full w-64 flex-col border-r border-line bg-panel">
            <div className="flex items-center justify-between pr-2">
              <Brand />
              <Button variant="ghost" size="icon" onClick={() => setOpen(false)} aria-label="Close menu"><X className="h-4 w-4" /></Button>
            </div>
            <div className="flex-1 overflow-y-auto py-2">{nav}</div>
            <SidebarFooter />
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-line bg-bg/85 px-3 backdrop-blur md:px-5">
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu"><Menu className="h-4.5 w-4.5" /></Button>
          <div className="min-w-0 flex-1">
            {analyses.length > 0 ? (
              <div className="flex items-center gap-2">
                <span className="hidden text-xs text-muted sm:inline">Analysis</span>
                <Select
                  value={analysisId ?? ""}
                  onChange={(e) => setAnalysisId(e.target.value || null)}
                  className="h-8 max-w-[16rem] text-[12.5px]"
                  aria-label="Current analysis"
                >
                  <option value="">Select an analysis…</option>
                  {analyses.map((a) => (
                    <option key={a.id} value={a.id}>{a.filename} · {new Date(a.created_at * 1000).toLocaleDateString()}</option>
                  ))}
                </Select>
              </div>
            ) : (
              <span className="text-xs text-muted">No analysis yet</span>
            )}
          </div>
          <span className="hidden items-center gap-1.5 rounded-full border border-line px-2 py-1 text-[11px] text-muted sm:flex">
            <span className="h-1.5 w-1.5 rounded-full bg-ok" /> {HOSTED ? "Hosted · files are processed on this server" : "Local · files stay on this machine"}
          </span>
          <Button variant="ghost" size="icon" onClick={toggleTheme} title={dark ? "Light mode" : "Dark mode"} aria-label="Toggle theme">
            {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </Button>
          <Link to="/upload"><Button size="sm" variant="primary"><UploadCloud className="h-3.5 w-3.5" /> Upload</Button></Link>
        </header>
        <main className="min-w-0 flex-1 px-3 py-4 md:px-5 md:py-5">{children}</main>
      </div>
    </div>
  );
}

function Brand() {
  return (
    <Link to="/" className="flex items-center gap-2.5 px-4 py-4">
      <span className="grid h-8 w-8 place-items-center rounded-lg bg-accent text-accentfg shadow-sm">
        <BarChart3 className="h-4.5 w-4.5" />
      </span>
      <span className="leading-tight">
        <span className="block text-[13.5px] font-semibold">Excel Intelligence</span>
        <span className="block text-[10.5px] text-muted">Analyze · Visualize · Explain</span>
      </span>
    </Link>
  );
}

function SidebarFooter() {
  return (
    <div className="border-t border-line px-4 py-3 text-[10.5px] leading-relaxed text-muted">
      {HOSTED
        ? "Hosted deployment: uploaded files are processed and stored on this server, not on your machine. Nothing is sent anywhere else unless you connect an AI provider."
        : "Runs offline on your machine. Nothing is uploaded unless you connect an AI provider."}
    </div>
  );
}
