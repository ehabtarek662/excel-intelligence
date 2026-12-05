import { useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, Loader2, X } from "lucide-react";
import { cn } from "@/lib/utils";

export function Spinner({ label, className }: { label?: string; className?: string }) {
  return (
    <div className={cn("flex items-center gap-2 text-sm text-muted", className)}>
      <Loader2 className="h-4 w-4 animate-spin" />
      {label}
    </div>
  );
}

export function Progress({ value, label }: { value: number; label?: string }) {
  return (
    <div className="w-full">
      <div className="h-2 w-full overflow-hidden rounded-full bg-panel2">
        <div className="h-full rounded-full bg-accent transition-[width] duration-300" style={{ width: `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%` }} />
      </div>
      {label && <div className="mt-1.5 text-xs text-muted">{label}</div>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("skeleton", className)} />;
}

export function Empty({ icon, title, body, action }: { icon?: ReactNode; title: string; body?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      {icon && <div className="mb-3 grid h-12 w-12 place-items-center rounded-xl bg-panel2 text-muted">{icon}</div>}
      <div className="text-[15px] font-semibold">{title}</div>
      {body && <div className="mt-1.5 max-w-md text-sm text-muted">{body}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Alert({ tone = "info", title, children, onClose }: { tone?: "info" | "warn" | "error" | "ok"; title?: string; children?: ReactNode; onClose?: () => void }) {
  const map = {
    info: { cls: "border-accent/30 bg-accent/8 text-fg", Icon: Info, ic: "text-accent" },
    warn: { cls: "border-warn/30 bg-warn/8 text-fg", Icon: AlertTriangle, ic: "text-warn" },
    error: { cls: "border-bad/30 bg-bad/8 text-fg", Icon: AlertTriangle, ic: "text-bad" },
    ok: { cls: "border-ok/30 bg-ok/8 text-fg", Icon: CheckCircle2, ic: "text-ok" },
  }[tone];
  return (
    <div className={cn("flex items-start gap-2.5 rounded-lg border px-3 py-2.5 text-sm", map.cls)}>
      <map.Icon className={cn("mt-0.5 h-4 w-4 shrink-0", map.ic)} />
      <div className="min-w-0 flex-1">
        {title && <div className="font-medium">{title}</div>}
        {children && <div className={cn("text-[13px] text-muted", title && "mt-0.5")}>{children}</div>}
      </div>
      {onClose && (
        <button onClick={onClose} className="text-muted hover:text-fg" aria-label="Dismiss">
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}

// Toast queue kept tiny and dependency-free.
type Toast = { id: number; text: string; tone: "info" | "ok" | "error" };
let listeners: ((t: Toast) => void)[] = [];
let seq = 0;
export const toast = {
  info: (text: string) => listeners.forEach((l) => l({ id: ++seq, text, tone: "info" })),
  ok: (text: string) => listeners.forEach((l) => l({ id: ++seq, text, tone: "ok" })),
  error: (text: string) => listeners.forEach((l) => l({ id: ++seq, text, tone: "error" })),
};
export function Toaster() {
  const [items, setItems] = useState<Toast[]>([]);
  useEffect(() => {
    const l = (t: Toast) => {
      setItems((p) => [...p, t]);
      setTimeout(() => setItems((p) => p.filter((x) => x.id !== t.id)), 4200);
    };
    listeners.push(l);
    return () => { listeners = listeners.filter((x) => x !== l); };
  }, [setItems]);
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2">
      {items.map((t) => (
        <div key={t.id} className={cn("pointer-events-auto fade-in rounded-lg border px-3 py-2.5 text-[13px] shadow-lg", t.tone === "error" ? "border-bad/40 bg-panel text-bad" : t.tone === "ok" ? "border-ok/40 bg-panel text-fg" : "border-line bg-panel text-fg")}>
          {t.text}
        </div>
      ))}
    </div>
  );
}
