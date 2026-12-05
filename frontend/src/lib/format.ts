export function fmt(v: number | string | null | undefined, unit = ""): string {
  if (v === null || v === undefined || v === "") return "n/a";
  if (typeof v === "string") return v;
  const a = Math.abs(v);
  const digits = Number.isInteger(v) && a < 1e15 ? 0 : a >= 1000 ? 0 : a >= 100 ? 1 : a >= 1 ? 2 : 3;
  const s = v.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: 0 });
  if (unit === "%") return `${s}%`;
  return unit && unit !== "x" ? `${s} ${unit}` : unit === "x" ? `${s}x` : s;
}
export const pct = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? "n/a" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%`);
export const bytes = (n: number) => (n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
export const when = (t: number) => new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
export const titleCase = (s: string) => s.replace(/[_-]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
export const confidenceColor = (c: string) => (c === "high" ? "text-ok" : c === "medium" ? "text-warn" : "text-bad");
