import { useCallback, useEffect, useRef, useState } from "react";
import {
  Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, ReactFlowProvider,
  useEdgesState, useNodesState, type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import dagre from "@dagrejs/dagre";
import { toPng, toSvg } from "html-to-image";
import jsPDF from "jspdf";
import { AlertTriangle, FileImage, FileText, Loader2, Maximize2, Workflow } from "lucide-react";
import { api, type FlowGraph } from "@/lib/api";
import { useApp } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Select, Textarea } from "@/components/ui/input";
import { Alert, Skeleton, toast } from "@/components/ui/feedback";
import { Badge } from "@/components/ui/badge";
import { download } from "@/lib/utils";
import { useAnalysis } from "@/lib/store";

type FlowData = { label: string; kind: string; meta?: string };
type FlowNode = Node<FlowData>;

const KINDS = [
  { value: "sheet_relationships", label: "Sheet relationships" },
  { value: "process", label: "Process map" },
  { value: "sankey", label: "Flow between two columns" },
  { value: "org", label: "Reporting structure" },
  { value: "decision_tree", label: "Decision tree" },
  { value: "steps", label: "Steps from a description" },
];

function StepNode({ data }: NodeProps<FlowNode>) {
  const tone =
    data.kind === "sheet" ? "border-accent/50 bg-accent/10"
      : data.kind === "decision" ? "border-warn/50 bg-warn/10"
      : data.kind === "person" ? "border-ok/40 bg-ok/8"
      : data.kind === "leaf" ? "border-line bg-panel2"
      : "border-line bg-panel";
  return (
    <div className={`max-w-64 rounded-lg border px-3 py-2 text-center text-[12px] leading-snug shadow-sm ${tone}`}>
      <Handle type="target" position={Position.Left} className="!h-1.5 !w-1.5 !border-0 !bg-muted" />
      <div className="font-medium whitespace-pre-line">{data.label}</div>
      {data.meta && <div className="mt-0.5 text-[10.5px] text-muted">{data.meta}</div>}
      <Handle type="source" position={Position.Right} className="!h-1.5 !w-1.5 !border-0 !bg-muted" />
    </div>
  );
}
const nodeTypes = { step: StepNode };

function layout(graph: FlowGraph, dir: "LR" | "TB"): { nodes: FlowNode[]; edges: Edge[] } {
  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  g.setGraph({ rankdir: dir, nodesep: 40, ranksep: dir === "LR" ? 130 : 70, marginx: 28, marginy: 28 });
  const sizes = new Map<string, { w: number; h: number }>();
  for (const n of graph.nodes) {
    const lines = String(n.label).split("\n");
    const w = Math.min(260, Math.max(130, Math.max(...lines.map((l) => l.length)) * 6.6 + 26));
    const h = Math.max(42, lines.length * 16 + 22);
    sizes.set(n.id, { w, h });
    g.setNode(n.id, { width: w, height: h });
  }
  for (const e of graph.edges) if (sizes.has(e.source) && sizes.has(e.target)) g.setEdge(e.source, e.target);
  dagre.layout(g);
  const nodes: FlowNode[] = graph.nodes.map((n) => {
    const p = g.node(n.id) || { x: 0, y: 0 };
    const s = sizes.get(n.id) || { w: 160, h: 42 };
    return {
      id: n.id,
      type: "step",
      position: { x: p.x - s.w / 2, y: p.y - s.h / 2 },
      data: { label: n.label, kind: n.type, meta: (n.data?.count as number | undefined) ? `${n.data.count} cases` : undefined },
      draggable: true,
    };
  });
  const edges: Edge[] = graph.edges.map((e) => ({
    id: e.id,
    source: e.source,
    target: e.target,
    label: shorten(e.label),
    type: "smoothstep",
    animated: false,
    markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
    labelStyle: { fontSize: 9, fill: "var(--muted)" },
    labelBgStyle: { fill: "var(--panel)", fillOpacity: 0.92 },
    labelBgPadding: [4, 2] as [number, number],
    labelBgBorderRadius: 3,
    style: { stroke: "var(--border)", strokeWidth: 1.4 },
  }));
  return { nodes, edges };
}

export default function Flowcharts() {
  const { analysisId } = useApp();
  const { analysis } = useAnalysis(analysisId);
  const [kind, setKind] = useState("sheet_relationships");
  const [prompt, setPrompt] = useState("");
  const [sheet, setSheet] = useState("");
  const [graph, setGraph] = useState<FlowGraph | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dir, setDir] = useState<"LR" | "TB">("LR");
  const [exporting, setExporting] = useState<string | null>(null);
  const wrap = useRef<HTMLDivElement>(null);

  const [nodes, setNodes, onNodesChange] = useNodesState<FlowNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);

  const generate = useCallback(async () => {
    if (!analysisId) return;
    setLoading(true);
    setError(null);
    try {
      const g = await api.flowchart(analysisId, { kind, prompt, sheet: sheet || undefined });
      setGraph(g);
      const laid = layout(g, kind === "decision_tree" ? "TB" : dir);
      setNodes(laid.nodes);
      setEdges(laid.edges);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not build the diagram.");
    } finally {
      setLoading(false);
    }
  }, [analysisId, kind, prompt, sheet, dir, setNodes, setEdges]);

  useEffect(() => { void generate(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [analysisId]);

  useEffect(() => {
    if (!graph) return;
    const laid = layout(graph, kind === "decision_tree" ? "TB" : dir);
    setNodes(laid.nodes);
    setEdges(laid.edges);
  }, [dir, graph, kind, setNodes, setEdges]);

  const needsPrompt = kind === "steps" || kind === "process" || kind === "org";

  async function exportAs(kindOf: "png" | "svg" | "pdf") {
    const el = wrap.current?.querySelector(".react-flow") as HTMLElement | null;
    if (!el) return;
    setExporting(kindOf);
    try {
      const bg = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim() || "#fff";
      if (kindOf === "png") {
        const url = await toPng(el, { backgroundColor: bg, pixelRatio: 2, filter: (n) => !(n instanceof HTMLElement && (n.classList?.contains("react-flow__controls") || n.classList?.contains("react-flow__minimap"))) });
        download("flowchart.png", dataUrlBlob(url), "image/png");
      } else if (kindOf === "svg") {
        const url = await toSvg(el, { backgroundColor: bg });
        download("flowchart.svg", decodeURIComponent(url.split(",")[1] || ""), "image/svg+xml");
      } else {
        const url = await toPng(el, { backgroundColor: bg, pixelRatio: 2 });
        const img = new Image();
        img.src = url;
        await new Promise((r) => { img.onload = r; img.onerror = r; });
        const pdf = new jsPDF({ orientation: img.width >= img.height ? "landscape" : "portrait", unit: "pt", format: "a4" });
        const pw = pdf.internal.pageSize.getWidth();
        const ph = pdf.internal.pageSize.getHeight();
        const scale = Math.min((pw - 40) / img.width, (ph - 40) / img.height);
        pdf.addImage(url, "PNG", (pw - img.width * scale) / 2, (ph - img.height * scale) / 2, img.width * scale, img.height * scale);
        pdf.save("flowchart.pdf");
      }
      toast.ok(`Exported ${kindOf.toUpperCase()}.`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Export failed.");
    } finally {
      setExporting(null);
    }
  }

  const empty = graph ? graph.nodes.length === 0 : false;

  return (
    <div className="space-y-3">
      <div>
        <h1 className="flex items-center gap-2 text-lg font-semibold"><Workflow className="h-4.5 w-4.5 text-accent" /> Flowcharts</h1>
        <p className="mt-0.5 text-[12.5px] text-muted">Diagrams built from your data. Drag nodes to arrange them, then export as PNG, SVG or PDF.</p>
      </div>

      <Card>
        <CardBody className="space-y-2.5 pt-3">
          <div className="flex flex-wrap items-end gap-2">
            <div className="w-52">
              <div className="mb-1 text-[10.5px] font-medium text-muted">Diagram</div>
              <Select value={kind} onChange={(e) => setKind(e.target.value)} className="h-8 text-[12px]">
                {KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
              </Select>
            </div>
            <div className="w-44">
              <div className="mb-1 text-[10.5px] font-medium text-muted">Sheet</div>
              <Select value={sheet} onChange={(e) => setSheet(e.target.value)} className="h-8 text-[12px]">
                <option value="">Best fit</option>
                {(analysis?.sheets ?? []).map((s) => <option key={s} value={s}>{s}</option>)}
              </Select>
            </div>
            <Button size="sm" variant="primary" onClick={() => void generate()} loading={loading}><Workflow className="h-3.5 w-3.5" /> Build</Button>
            <div className="ml-auto flex items-center gap-1.5">
              <Button size="sm" variant="secondary" onClick={() => exportAs("png")} loading={exporting === "png"} disabled={!graph || empty}><FileImage className="h-3.5 w-3.5" /> PNG</Button>
              <Button size="sm" variant="secondary" onClick={() => exportAs("svg")} loading={exporting === "svg"} disabled={!graph || empty}><FileImage className="h-3.5 w-3.5" /> SVG</Button>
              <Button size="sm" variant="secondary" onClick={() => exportAs("pdf")} loading={exporting === "pdf"} disabled={!graph || empty}><FileText className="h-3.5 w-3.5" /> PDF</Button>
            </div>
          </div>
          {needsPrompt && (
            <Textarea
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder={kind === "steps" ? "Describe the process, one step per line. e.g.\nOrder received\nCheck stock\nPick and pack\nShip\nInvoice" : "Optional: name the columns or people to use, e.g. 'use Employee and Manager'"}
              className="min-h-16 text-[12.5px]"
            />
          )}
          {kind === "process" && <div className="text-[11px] text-muted">A process map needs a sheet with a case ID, a step column and a date column. If none fits, the builder will say so.</div>}
        </CardBody>
      </Card>

      {error && <Alert tone="error" title="Could not build the diagram">{error}</Alert>}

      {loading && !graph && <Skeleton className="h-96" />}

      {graph && (
        <Card>
          <CardHeader
            title={KINDS.find((k) => k.value === graph.kind)?.label ?? graph.kind}
            sub={graph.description}
            right={
              <>
                {graph.supported_by && <Badge tone="accent" className="hidden md:inline-flex">from {graph.supported_by}</Badge>}
                <Button size="sm" variant="ghost" onClick={() => setDir((d) => (d === "LR" ? "TB" : "LR"))} title="Change direction"><Maximize2 className="h-3.5 w-3.5" /> {dir === "LR" ? "Switch to top-down" : "Switch to left-right"}</Button>
              </>
            }
          />
          <div ref={wrap} className="h-[68vh] w-full overflow-hidden rounded-b-xl border-t border-line bg-bg">
            {empty ? (
              <div className="flex h-full items-center justify-center px-6 text-center">
                <div className="max-w-md">
                  <AlertTriangle className="mx-auto mb-2 h-5 w-5 text-warn" />
                  <div className="text-[13px] font-medium">Nothing to draw</div>
                  <div className="mt-1 text-[12px] text-muted">{graph.notes.join(" ") || graph.description}</div>
                </div>
              </div>
            ) : (
              <ReactFlowProvider>
                <ReactFlow
                  nodes={nodes}
                  edges={edges}
                  onNodesChange={onNodesChange}
                  onEdgesChange={onEdgesChange}
                  nodeTypes={nodeTypes}
                  fitView
                  minZoom={0.2}
                  maxZoom={1.8}
                  proOptions={{ hideAttribution: true }}
                  colorMode={document.documentElement.classList.contains("dark") ? "dark" : "light"}
                >
                  <Background gap={18} size={1} />
                  <Controls showInteractive={false} />
                  <MiniMap pannable zoomable className="!bg-panel2" style={{ width: 130, height: 88 }} />
                </ReactFlow>
              </ReactFlowProvider>
            )}
          </div>
          {graph.notes.length > 0 && !empty && (
            <div className="border-t border-line px-4 py-2 text-[11.5px] text-muted">{graph.notes.join(" ")}</div>
          )}
        </Card>
      )}

      {!graph && !loading && !error && (
        <Card><div className="flex items-center justify-center gap-2 px-4 py-10 text-[13px] text-muted"><Loader2 className="h-4 w-4" /> Pick a diagram and press Build.</div></Card>
      )}
    </div>
  );
}

function shorten(l?: string): string | undefined {
  if (!l) return undefined;
  const m = /^(.*?) = (.*?) \((.*)\)$/.exec(l);
  if (!m) return l;
  const [, a, b, kind] = m;
  return a === b ? kind : `${a} → ${b} · ${kind}`;
}

function dataUrlBlob(url: string): Blob {
  const [head, b64] = url.split(",");
  const mime = /:(.*?);/.exec(head)?.[1] || "image/png";
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}
