import { useState } from "react";
import { ChevronDown, Filter as FilterIcon, X } from "lucide-react";
import type { Dashboard, Filter } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Badge } from "./ui/badge";

type Def = Dashboard["filter_defs"][number];

export function FilterBar({ defs, value, onChange }: { defs: Def[]; value: Filter[]; onChange: (f: Filter[]) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const shown = showAll ? defs : defs.slice(0, 4);
  const get = (c: string) => value.find((f) => f.column === c);

  const put = (col: string, f: Filter | null) => {
    const rest = value.filter((x) => x.column !== col);
    onChange(f ? [...rest, f] : rest);
  };

  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="inline-flex items-center gap-1.5 text-[11.5px] font-medium text-muted"><FilterIcon className="h-3.5 w-3.5" /> Filters</span>
      {shown.map((d) => {
        const f = get(d.column);
        const active = Boolean(f);
        return (
          <div key={d.column} className="relative">
            <button
              onClick={() => setOpen(open === d.column ? null : d.column)}
              className={cn(
                "inline-flex max-w-56 items-center gap-1 rounded-lg border px-2 py-1 text-[11.5px] transition-colors",
                active ? "border-accent/50 bg-accent/10 text-accent" : "border-line bg-panel2 text-muted hover:text-fg",
              )}
            >
              <span className="truncate">{d.column}</span>
              {active && <span className="rounded bg-accent/20 px-1 text-[10px]">{label(f!)}</span>}
              <ChevronDown className="h-3 w-3 shrink-0" />
            </button>
            {open === d.column && (
              <div className="absolute left-0 top-full z-30 mt-1 w-64 rounded-lg border border-line bg-panel p-2.5 shadow-xl">
                {d.kind === "category" ? (
                  <CategoryPicker def={d} current={f} onPick={(vals) => put(d.column, vals.length ? { column: d.column, op: "in", value: vals } : null)} />
                ) : d.kind === "date" ? (
                  <RangePicker
                    type="date" from={String(d.min ?? "")} to={String(d.max ?? "")} current={f}
                    onPick={(lo, hi) => put(d.column, !lo && !hi ? null : lo && hi ? { column: d.column, op: "between", value: [lo, hi] } : lo ? { column: d.column, op: "gte", value: lo } : { column: d.column, op: "lte", value: hi })}
                  />
                ) : (
                  <RangePicker
                    type="number" from={String(d.min ?? "")} to={String(d.max ?? "")} current={f}
                    onPick={(lo, hi) => put(d.column, !lo && !hi ? null : lo !== "" && hi !== "" ? { column: d.column, op: "between", value: [Number(lo), Number(hi)] } : lo !== "" ? { column: d.column, op: "gte", value: Number(lo) } : { column: d.column, op: "lte", value: Number(hi) })}
                  />
                )}
                <div className="mt-2 flex items-center justify-between">
                  <button className="text-[11px] text-muted hover:text-fg" onClick={() => { put(d.column, null); setOpen(null); }}>Clear</button>
                  <button className="text-[11px] text-accent hover:underline" onClick={() => setOpen(null)}>Done</button>
                </div>
              </div>
            )}
          </div>
        );
      })}
      {defs.length > 4 && (
        <button className="text-[11.5px] text-muted hover:text-fg" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Fewer filters" : `+${defs.length - 4} more`}
        </button>
      )}
      {value.length > 0 && (
        <button className="inline-flex items-center gap-1 rounded-lg border border-bad/30 bg-bad/10 px-2 py-1 text-[11.5px] text-bad" onClick={() => onChange([])}>
          <X className="h-3 w-3" /> Clear all
        </button>
      )}
    </div>
  );
}

function label(f: Filter): string {
  if (f.op === "in") return `${(f.value as string[]).length}`;
  if (f.op === "between") return (f.value as string[]).join(" – ");
  return String(f.value);
}

function RangePicker({ type, from, to, current, onPick }: { type: "date" | "number"; from: string; to: string; current?: Filter; onPick: (lo: string, hi: string) => void }) {
  const cv = current?.value;
  const [lo, setLo] = useState<string>(Array.isArray(cv) ? String(cv[0]) : current?.op === "gte" ? String(cv) : "");
  const [hi, setHi] = useState<string>(Array.isArray(cv) ? String(cv[1]) : current?.op === "lte" ? String(cv) : "");
  return (
    <div className="space-y-1.5">
      <div className="text-[10.5px] text-muted">Range · data goes {from} → {to}</div>
      <input type={type} value={lo} onChange={(e) => { setLo(e.target.value); onPick(e.target.value, hi); }} placeholder="from" className="h-8 w-full rounded-md border border-line bg-panel2 px-2 text-[12px]" />
      <input type={type} value={hi} onChange={(e) => { setHi(e.target.value); onPick(lo, e.target.value); }} placeholder="to" className="h-8 w-full rounded-md border border-line bg-panel2 px-2 text-[12px]" />
    </div>
  );
}

function CategoryPicker({ def, current, onPick }: { def: Def; current?: Filter; onPick: (v: string[]) => void }) {
  const [q, setQ] = useState("");
  const sel = current?.op === "in" ? (current.value as string[]) : [];
  const values = (def.values || []).filter((v) => v.toLowerCase().includes(q.toLowerCase()));
  const toggle = (v: string) => onPick(sel.includes(v) ? sel.filter((x) => x !== v) : [...sel, v]);
  return (
    <div>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search values" className="mb-1.5 h-7 w-full rounded-md border border-line bg-panel2 px-2 text-[11.5px]" />
      <div className="max-h-52 overflow-y-auto pr-1">
        {values.slice(0, 200).map((v) => (
          <label key={v} className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-[12px] hover:bg-panel2">
            <input type="checkbox" checked={sel.includes(v)} onChange={() => toggle(v)} className="h-3.5 w-3.5 accent-[var(--accent)]" />
            <span className="truncate">{v}</span>
          </label>
        ))}
        {values.length === 0 && <div className="px-1 py-2 text-[11.5px] text-muted">No match</div>}
      </div>
      {sel.length > 0 && <Badge tone="accent" className="mt-1.5">{sel.length} selected</Badge>}
    </div>
  );
}
