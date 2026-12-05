import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

const tones: Record<string, string> = {
  neutral: "bg-panel2 text-muted border-line",
  accent: "bg-accent/10 text-accent border-accent/25",
  ok: "bg-ok/10 text-ok border-ok/25",
  warn: "bg-warn/10 text-warn border-warn/25",
  bad: "bg-bad/10 text-bad border-bad/25",
};
export function Badge({ children, tone = "neutral", className, title }: { children: ReactNode; tone?: keyof typeof tones | string; className?: string; title?: string }) {
  return (
    <span title={title} className={cn("inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[11px] font-medium leading-4", tones[tone] || tones.neutral, className)}>
      {children}
    </span>
  );
}
export const severityTone = (s: string) => (s === "high" || s === "error" ? "bad" : s === "medium" || s === "warning" ? "warn" : s === "low" ? "ok" : "neutral");
