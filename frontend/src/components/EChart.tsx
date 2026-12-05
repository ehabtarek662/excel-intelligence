import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import * as echarts from "echarts";

export type EChartHandle = { png: () => string | null; chart: () => echarts.ECharts | null };
export type PointEvent = { name?: string; dataIndex?: number; seriesName?: string };

export const EChart = forwardRef<EChartHandle, { option: Record<string, unknown>; height?: number | string; className?: string; onClick?: (p: PointEvent) => void }>(
  ({ option, height = 260, className, onClick }, ref) => {
    const el = useRef<HTMLDivElement>(null);
    const inst = useRef<echarts.ECharts | null>(null);
    const clickRef = useRef(onClick);
    clickRef.current = onClick;

    useImperativeHandle(ref, () => ({
      png: () => {
        const c = inst.current;
        if (!c) return null;
        const bg = getComputedStyle(document.documentElement).getPropertyValue("--panel").trim() || "#ffffff";
        return c.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: bg });
      },
      chart: () => inst.current,
    }));

    useEffect(() => {
      if (!el.current) return;
      const c = echarts.init(el.current, undefined, { renderer: "canvas" });
      inst.current = c;
      const ro = new ResizeObserver(() => c.resize());
      ro.observe(el.current);
      c.on("click", (p) => clickRef.current?.(p as PointEvent));
      return () => { ro.disconnect(); c.dispose(); inst.current = null; };
    }, []);

    useEffect(() => {
      inst.current?.setOption(option, true);
    }, [option]);

    return <div ref={el} className={className} style={{ height, width: "100%" }} />;
  },
);
EChart.displayName = "EChart";
