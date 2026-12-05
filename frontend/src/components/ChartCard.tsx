import { useMemo, useRef, useState } from "react";
import { Download, Info, Maximize2, X } from "lucide-react";
import type { ChartSpec } from "@/lib/api";
import { buildOption, type ChartType } from "@/lib/charts";
import { EChart, type EChartHandle } from "./EChart";
import { Card, CardHeader } from "./ui/card";
import { Select } from "./ui/input";
import { Button } from "./ui/button";
import { useApp } from "@/lib/store";
import { download } from "@/lib/utils";

const NICE: Record<string, string> = {
  line: "Line", area: "Area", bar: "Bar", stacked: "Stacked", donut: "Donut", pie: "Pie",
  treemap: "Treemap", waterfall: "Waterfall", histogram: "Histogram", box: "Box plot", scatter: "Scatter", heatmap: "Heatmap",
};

export function ChartCard({ spec, onDrill, onPoint, height = 260, className }: { spec: ChartSpec; onDrill?: (spec: ChartSpec) => void; onPoint?: (spec: ChartSpec, name: string) => void; height?: number; className?: string }) {
  const { dark } = useApp();
  const [type, setType] = useState<ChartType>((spec.type as ChartType) || "bar");
  const [zoom, setZoom] = useState(false);
  const [showInfo, setShowInfo] = useState(false);
  const ref = useRef<EChartHandle>(null);
  const zoomRef = useRef<EChartHandle>(null);
  const option = useMemo(() => buildOption(spec, type, dark), [spec, type, dark]);
  const allowed = spec.allowed_types?.length ? spec.allowed_types : [spec.type];

  const savePng = (which: "card" | "zoom") => {
    const url = (which === "zoom" ? zoomRef : ref).current?.png();
    if (url) download(`${(spec.title || spec.id).replace(/[^a-z0-9]+/gi, "_").toLowerCase()}.png`, dataUrlToBlob(url), "image/png");
  };

  return (
    <Card className={className}>
      <CardHeader
        title={spec.title || "Chart"}
        sub={spec.sources?.length ? spec.sources.slice(0, 3).join(" · ") : undefined}
        right={
          <>
            {allowed.length > 1 && (
              <Select value={type} onChange={(e) => setType(e.target.value as ChartType)} className="h-7 w-28 py-0 text-[11.5px]" aria-label="Chart type">
                {allowed.map((a) => <option key={a} value={a}>{NICE[a] || a}</option>)}
              </Select>
            )}
            {spec.description && (
              <Button variant="ghost" size="icon" className="h-7 w-7" onClick={() => setShowInfo((v) => !v)} title="What this shows" aria-label="What this shows">
                <Info className="h-3.5 w-3.5" />
              </Button>
            )}
            <Button variant="ghost" size="icon" className="h-7 w-7" onClick={() => setZoom(true)} title="Expand" aria-label="Expand">
              <Maximize2 className="h-3.5 w-3.5" />
            </Button>
            <Button variant="ghost" size="icon" className="h-7 w-7" onClick={() => savePng("card")} title="Download PNG" aria-label="Download PNG">
              <Download className="h-3.5 w-3.5" />
            </Button>
          </>
        }
      />
      <div className="px-2 pb-2">
        <EChart ref={ref} option={option} height={height} onClick={spec.drill && onPoint ? (p) => { if (p.name) onPoint(spec, String(p.name)); } : undefined} />
      </div>
      {showInfo && spec.description && (
        <div className="border-t border-line px-4 py-2 text-[12px] leading-relaxed text-muted">{spec.description}</div>
      )}
      {spec.drill && onDrill && (
        <div className="border-t border-line px-4 py-1.5">
          <button className="text-[11.5px] text-accent hover:underline" onClick={() => onDrill(spec)}>
            See the records behind this chart{onPoint ? " (or click a bar)" : ""}
          </button>
        </div>
      )}
      {zoom && (
        <div className="fixed inset-0 z-50 flex flex-col bg-black/60 p-4 backdrop-blur-sm md:p-10" onClick={() => setZoom(false)}>
          <div className="card flex min-h-0 flex-1 flex-col p-3" onClick={(e) => e.stopPropagation()}>
            <div className="mb-2 flex items-center justify-between gap-2">
              <div>
                <div className="text-sm font-semibold">{spec.title}</div>
                {spec.description && <div className="mt-0.5 text-xs text-muted">{spec.description}</div>}
              </div>
              <div className="flex items-center gap-1">
                <Button size="sm" variant="secondary" onClick={() => savePng("zoom")}><Download className="h-3.5 w-3.5" /> PNG</Button>
                <Button size="icon" variant="ghost" onClick={() => setZoom(false)} aria-label="Close"><X className="h-4 w-4" /></Button>
              </div>
            </div>
            <div className="min-h-0 flex-1"><EChart ref={zoomRef} option={option} height="100%" /></div>
          </div>
        </div>
      )}
    </Card>
  );
}

function dataUrlToBlob(url: string): Blob {
  const [head, b64] = url.split(",");
  const mime = /:(.*?);/.exec(head)?.[1] || "image/png";
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}
