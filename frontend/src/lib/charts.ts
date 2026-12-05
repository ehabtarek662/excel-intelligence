import type { ChartSpec } from "./api";

export const PALETTE = ["#5b8cff", "#22c3a6", "#f5a524", "#f2617a", "#a78bfa", "#38bdf8", "#84cc16", "#fb923c", "#e879f9", "#94a3b8"];
export type ChartType = "line" | "area" | "bar" | "stacked" | "donut" | "pie" | "treemap" | "waterfall" | "histogram" | "box" | "scatter" | "heatmap";

const axisStyle = (dark: boolean) => ({
  axisLine: { lineStyle: { color: dark ? "#2b3342" : "#dfe3ec" } },
  axisTick: { show: false },
  axisLabel: { color: dark ? "#98a2b8" : "#5c6577", fontSize: 11 },
  splitLine: { lineStyle: { color: dark ? "#1c222e" : "#eef1f6" } },
});

export function compact(n: number): string {
  const a = Math.abs(n);
  if (a >= 1e9) return `${(n / 1e9).toFixed(a >= 1e10 ? 0 : 1)}B`;
  if (a >= 1e6) return `${(n / 1e6).toFixed(a >= 1e7 ? 0 : 1)}M`;
  if (a >= 1e4) return `${(n / 1e3).toFixed(0)}k`;
  if (a >= 1e3) return `${(n / 1e3).toFixed(1)}k`;
  return Number.isInteger(n) ? String(n) : n.toFixed(2);
}

type Datum = Record<string, unknown>;
const arr = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);

export function buildOption(spec: ChartSpec, type: ChartType, dark: boolean): Record<string, unknown> {
  const d = (spec.data || {}) as Datum;
  const ax = axisStyle(dark);
  const textColor = dark ? "#e8ebf2" : "#1b2233";
  const base = {
    color: PALETTE,
    backgroundColor: "transparent",
    textStyle: { fontFamily: "Inter, system-ui, sans-serif", color: textColor },
    animationDuration: 420,
    grid: { left: 8, right: 12, top: 28, bottom: 8, containLabel: true },
    tooltip: { trigger: "axis" as const, confine: true, backgroundColor: dark ? "#161b25" : "#fff", borderColor: dark ? "#2b3342" : "#e3e6ee", textStyle: { color: textColor, fontSize: 12 } },
  };
  const legend = { show: true, top: 0, right: 0, type: "scroll" as const, textStyle: { color: dark ? "#98a2b8" : "#5c6577", fontSize: 11 }, itemWidth: 8, itemHeight: 8 };

  if (type === "histogram") {
    const bins = arr<{ from: number; to: number; count: number }>(d.bins);
    return {
      ...base,
      tooltip: { ...base.tooltip, trigger: "axis", formatter: (p: { dataIndex: number }[]) => { const b = bins[p[0]?.dataIndex ?? 0]; return b ? `${compact(b.from)} - ${compact(b.to)}<br/><b>${b.count}</b> records` : ""; } },
      xAxis: { type: "category", data: bins.map((b) => compact(b.from)), ...ax, axisLabel: { ...ax.axisLabel, interval: Math.max(0, Math.floor(bins.length / 8)) } },
      yAxis: { type: "value", ...ax },
      series: [{ type: "bar", data: bins.map((b) => b.count), itemStyle: { color: PALETTE[0], borderRadius: [3, 3, 0, 0] }, barCategoryGap: "12%" }],
      graphic: d.mean !== undefined ? undefined : undefined,
    };
  }

  if (type === "box") {
    const boxes = arr<{ name: string; low: number; q1: number; median: number; q3: number; high: number; outliers: number[] }>(d.boxes);
    return {
      ...base,
      tooltip: { ...base.tooltip, trigger: "item" },
      xAxis: { type: "category", data: boxes.map((b) => b.name), ...ax, axisLabel: { ...ax.axisLabel, rotate: boxes.length > 3 ? 20 : 0 } },
      yAxis: { type: "value", ...ax },
      series: [{
        type: "boxplot",
        data: boxes.map((b) => [b.low, b.q1, b.median, b.q3, b.high]),
        itemStyle: { color: "rgba(91,140,255,.18)", borderColor: PALETTE[0], borderWidth: 1.5 },
        boxWidth: [8, 40],
      }, {
        type: "scatter",
        data: boxes.flatMap((b, i) => b.outliers.map((v) => [i, v])),
        symbolSize: 5,
        itemStyle: { color: PALETTE[3], opacity: 0.75 },
      }],
    };
  }

  if (type === "scatter") {
    const pts = arr<[number, number]>(d.points);
    return {
      ...base,
      tooltip: { ...base.tooltip, trigger: "item", formatter: (p: { value: [number, number] }) => `${String(d.x)}: ${compact(p.value[0])}<br/>${String(d.y)}: ${compact(p.value[1])}` },
      xAxis: { type: "value", name: String(d.x ?? ""), nameLocation: "middle", nameGap: 24, nameTextStyle: { color: dark ? "#98a2b8" : "#5c6577", fontSize: 11 }, ...ax },
      yAxis: { type: "value", name: String(d.y ?? ""), nameTextStyle: { color: dark ? "#98a2b8" : "#5c6577", fontSize: 11 }, ...ax },
      series: [{ type: "scatter", data: pts, symbolSize: 6, itemStyle: { color: PALETTE[0], opacity: 0.65 } }],
      graphic: d.r !== undefined ? [{ type: "text", right: 14, bottom: 6, style: { text: `r = ${Number(d.r).toFixed(2)}  (n = ${d.n})`, fill: dark ? "#98a2b8" : "#5c6577", fontSize: 11 } }] : undefined,
    };
  }

  if (type === "heatmap") {
    const labels = arr<string>(d.labels);
    const cells = arr<[number, number, number]>(d.cells);
    return {
      ...base,
      tooltip: { ...base.tooltip, trigger: "item", formatter: (p: { value: [number, number, number] }) => `${labels[p.value[0]]} x ${labels[p.value[1]]}<br/><b>${p.value[2]?.toFixed(2)}</b>` },
      grid: { left: 8, right: 8, top: 8, bottom: 60, containLabel: true },
      xAxis: { type: "category", data: labels, ...ax, splitArea: { show: false } },
      yAxis: { type: "category", data: labels, ...ax, splitArea: { show: false } },
      visualMap: { min: -1, max: 1, calculable: true, orient: "horizontal", left: "center", bottom: 0, itemHeight: 90, textStyle: { color: dark ? "#98a2b8" : "#5c6577", fontSize: 10 }, inRange: { color: ["#3b82f6", "#0b0e14", "#f2617a"] } },
      series: [{ type: "heatmap", data: cells, label: { show: labels.length <= 8, fontSize: 10, color: textColor, formatter: (p: { value: [number, number, number] }) => p.value[2]?.toFixed(2) }, itemStyle: { borderColor: dark ? "#0b0e14" : "#fff", borderWidth: 1 } }],
    };
  }

  if (type === "waterfall") {
    const cats = arr<string>(d.categories);
    const deltas = arr<number>(d.deltas);
    const start = Number(d.start ?? 0);
    const labels = [`${d.start_label ?? "Start"}`, ...cats, `${d.end_label ?? "Total"}`];
    const bases: number[] = [];
    const values: number[] = [];
    let run = start;
    bases.push(0); values.push(start);
    for (const x of deltas) { bases.push(Math.min(run, run + x)); values.push(Math.abs(x)); run += x; }
    bases.push(0); values.push(run);
    const colors = [PALETTE[9], ...deltas.map((x) => (x >= 0 ? PALETTE[1] : PALETTE[3])), PALETTE[0]];
    return {
      ...base,
      tooltip: { ...base.tooltip, trigger: "axis", formatter: (p: { dataIndex: number }[]) => { const i = p[0]?.dataIndex ?? 0; const v = i === 0 ? start : i === labels.length - 1 ? run : deltas[i - 1]; return `${labels[i]}<br/><b>${v >= 0 && i > 0 && i < labels.length - 1 ? "+" : ""}${compact(v)}</b>`; } },
      xAxis: { type: "category", data: labels, ...ax, axisLabel: { ...ax.axisLabel, interval: 0, rotate: labels.length > 8 ? 25 : 0 } },
      yAxis: { type: "value", ...ax, axisLabel: { ...ax.axisLabel, formatter: (v: number) => compact(v) } },
      series: [
        { type: "bar", stack: "w", silent: true, data: bases, itemStyle: { color: "transparent" }, emphasis: { itemStyle: { color: "transparent" } } },
        { type: "bar", stack: "w", data: values.map((v, i) => ({ value: v, itemStyle: { color: colors[i], borderRadius: [3, 3, 0, 0] } })), barCategoryGap: "30%" },
      ],
    };
  }

  const cats = arr<string>(d.categories);
  const series = arr<{ name: string; values: number[]; axis?: string }>(d.series);
  const isCircular = type === "donut" || type === "pie" || type === "treemap";

  if (isCircular) {
    const items = arr<{ name: string; value: number }>(d.items).length
      ? arr<{ name: string; value: number }>(d.items)
      : (series[0]?.values || []).map((v, i) => ({ name: cats[i] ?? String(i), value: v }));
    if (type === "treemap") {
      return {
        ...base,
        tooltip: { ...base.tooltip, trigger: "item", formatter: (p: { name: string; value: number }) => `${p.name}<br/><b>${compact(p.value)}</b>` },
        series: [{ type: "treemap", roam: false, nodeClick: false, breadcrumb: { show: false }, data: items, label: { color: "#fff", fontSize: 11, formatter: (p: { name: string }) => p.name }, itemStyle: { borderColor: dark ? "#0b0e14" : "#fff", borderWidth: 2, gapWidth: 2 } }],
      };
    }
    return {
      ...base,
      tooltip: { ...base.tooltip, trigger: "item", formatter: (p: { name: string; value: number; percent: number }) => `${p.name}<br/><b>${compact(p.value)}</b> (${p.percent}%)` },
      legend: { ...legend, orient: "vertical", right: 0, top: "middle" },
      series: [{
        type: "pie", radius: type === "donut" ? ["48%", "72%"] : ["0%", "68%"], center: ["38%", "52%"],
        data: items.map((x, i) => ({ ...x, itemStyle: { color: PALETTE[i % PALETTE.length] } })),
        label: { show: items.length <= 10, color: textColor, fontSize: 10, formatter: "{b}: {d}%" },
        labelLine: { length: 6, length2: 6 },
        itemStyle: { borderColor: dark ? "#0b0e14" : "#fff", borderWidth: 2 },
      }],
    };
  }

  if (type === "bar" || type === "stacked") {
    const horizontal = cats.length > 0 && cats.some((c) => String(c).length > 14) && type === "bar" && series.length === 1;
    const cat = { type: "category", data: cats, ...ax, axisLabel: { ...ax.axisLabel, interval: 0, rotate: !horizontal && cats.length > 7 ? 30 : 0, width: horizontal ? 140 : undefined, overflow: "truncate" } };
    const val = { type: "value", ...ax, axisLabel: { ...ax.axisLabel, formatter: (v: number) => compact(v) } };
    return {
      ...base,
      tooltip: { ...base.tooltip, trigger: "axis", axisPointer: { type: "shadow" } },
      legend: series.length > 1 ? legend : { show: false },
      grid: { ...base.grid, top: series.length > 1 ? 28 : 12 },
      xAxis: horizontal ? val : cat,
      yAxis: horizontal ? cat : val,
      series: series.map((s, i) => ({
        name: s.name, type: "bar", data: s.values,
        stack: type === "stacked" ? "total" : undefined,
        barMaxWidth: 34,
        itemStyle: { color: PALETTE[i % PALETTE.length], borderRadius: type === "stacked" ? 0 : horizontal ? [0, 3, 3, 0] : [3, 3, 0, 0] },
        emphasis: { focus: "series" },
      })),
    };
  }

  // line / area
  return {
    ...base,
    tooltip: { ...base.tooltip, trigger: "axis" },
    legend: series.length > 1 ? legend : { show: false },
    grid: { ...base.grid, top: series.length > 1 ? 30 : 12 },
    xAxis: { type: "category", data: cats, boundaryGap: false, ...ax, axisLabel: { ...ax.axisLabel, interval: Math.max(0, Math.floor(cats.length / 8)) } },
    yAxis: [
      { type: "value", ...ax, axisLabel: { ...ax.axisLabel, formatter: (v: number) => compact(v) } },
      { type: "value", show: series.some((s) => s.axis === "right"), ...ax, axisLabel: { ...ax.axisLabel, formatter: (v: number) => `${compact(v)}%` }, splitLine: { show: false } },
    ],
    series: series.map((s, i) => ({
      name: s.name, type: "line", data: s.values, smooth: 0.25, symbol: "circle", symbolSize: 5, showSymbol: cats.length <= 24,
      yAxisIndex: s.axis === "right" ? 1 : 0,
      lineStyle: { width: 2, color: PALETTE[i % PALETTE.length] },
      itemStyle: { color: PALETTE[i % PALETTE.length] },
      areaStyle: type === "area" ? { opacity: 0.18, color: PALETTE[i % PALETTE.length] } : undefined,
      emphasis: { focus: "series" },
    })),
  };
}

/** Turn a Q&A result (table + chart hint) into a ChartSpec so it renders with the same component. */
export function specFromTable(table: Record<string, unknown>[], chart: Record<string, unknown> | null): ChartSpec | null {
  if (!table?.length || !chart) return null;
  const x = String(chart.x ?? Object.keys(table[0])[0]);
  const y = String(chart.y ?? Object.keys(table[0])[1]);
  const cats = table.map((r) => String(r[x] ?? ""));
  const vals = table.map((r) => Number(r[y] ?? 0));
  const type = String(chart.type ?? "bar");
  return {
    id: "answer", title: "", type: type === "line" || type === "pie" || type === "donut" ? type : "bar",
    allowed_types: ["bar", "line", "donut"], data: { categories: cats, series: [{ name: y, values: vals }], items: table.map((r) => ({ name: String(r[x]), value: Number(r[y] ?? 0) })) },
    description: "", sources: [],
  };
}
