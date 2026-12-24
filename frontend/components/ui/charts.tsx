"use client";
import { scaleBand, scaleLinear, scalePoint } from "@visx/scale";
import { Bar, LinePath } from "@visx/shape";
import { useFormatter } from "next-intl";
import { useEffect, useRef, useState } from "react";
import type { Point } from "@/lib/types";

const PAD = { top: 12, bottom: 26, left: 36 };
function useWidth(initial: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(initial);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const o = new ResizeObserver(([e]) => { if (e && e.contentRect.width > 0) setWidth(e.contentRect.width); });
    o.observe(el);
    return () => o.disconnect();
  }, []);
  return [ref, width] as const;
}
function DataTable({ title, columns, rows }: { title: string; columns: string[]; rows: (string | number)[][] }) {
  return (
    <div className="sr-only">
      <table><caption>{title}</caption><thead><tr><th scope="col">{""}</th>{columns.map((c) => <th scope="col" key={c}>{c}</th>)}</tr></thead>
        <tbody>{rows.map(([head, ...cells]) => <tr key={head}><th scope="row">{head}</th>{cells.map((c, i) => <td key={i}>{c}</td>)}</tr>)}</tbody></table>
    </div>
  );
}
function Grid({ ticks, y, width }: { ticks: number[]; y: (v: number) => number; width: number }) {
  return <>{ticks.map((v) => (
    <g key={v}><line x1={PAD.left} x2={width} y1={y(v)} y2={y(v)} stroke="var(--line)" /><text x={PAD.left - 8} y={y(v) + 4} textAnchor="end" fontSize="12" fill="var(--muted)">{v}</text></g>
  ))}</>;
}
const Readout = ({ x, width, children }: { x: number; width: number; children: React.ReactNode }) => (
  <div aria-hidden className="pointer-events-none absolute -top-2 rounded-control bg-ink px-2 py-1 text-12 whitespace-nowrap text-bg" style={{ left: Math.min(Math.max(x, 60), width - 60), transform: "translateX(-50%)" }}>{children}</div>
);

export function BarChart({ title, data, height = 220 }: { title: string; data: Point[]; height?: number }) {
  const f = useFormatter();
  const [ref, width] = useWidth(640);
  const [hover, setHover] = useState<Point | null>(null);
  const day = (d: string) => f.dateTime(new Date(d), { day: "numeric", month: "short" });
  const x = scaleBand({ domain: data.map((d) => d.date), range: [PAD.left, width], paddingInner: 0.4, paddingOuter: 0.15 });
  const y = scaleLinear({ domain: [0, Math.max(1, ...data.map((d) => d.value))], range: [height - PAD.bottom, PAD.top], nice: 4 });
  const every = Math.ceil(data.length / Math.max(2, Math.floor(width / 90)));
  return (
    <figure ref={ref} dir="ltr" className="relative">
      <svg width={width} height={height} aria-hidden className="block max-w-full" onPointerLeave={() => setHover(null)}>
        <Grid ticks={y.ticks(4)} y={y} width={width} />
        {data.map((d, i) => {
          const left = x(d.date) ?? 0, h = Math.max(0, y(0) - y(d.value));
          return (
            <g key={d.date} onPointerEnter={() => setHover(d)}>
              <rect x={left - x.bandwidth() * 0.3} y={0} width={x.step()} height={height - PAD.bottom} fill="transparent" />
              <Bar x={left} y={y(d.value)} width={x.bandwidth()} height={h} rx={Math.min(2, h)} fill="var(--chart-1)" fillOpacity={hover && hover !== d ? 0.45 : 1} />
              {i % every === 0 ? <text x={left + x.bandwidth() / 2} y={height - 6} textAnchor="middle" fontSize="12" fill="var(--muted)">{day(d.date)}</text> : null}
            </g>
          );
        })}
      </svg>
      {hover ? <Readout x={(x(hover.date) ?? 0) + x.bandwidth() / 2} width={width}>{day(hover.date)}: {hover.value}</Readout> : null}
      <DataTable title={title} columns={[title]} rows={data.map((d) => [day(d.date), d.value])} />
    </figure>
  );
}
/** At most two series; each is named at its end, so identity never depends on colour. */
export function LineChart({ title, labels, series, height = 220 }: { title: string; labels: string[]; series: { name: string; values: number[] }[]; height?: number }) {
  const [ref, width] = useWidth(640);
  const [hover, setHover] = useState<string | null>(null);
  const shown = series.slice(0, 2), right = 112;
  const x = scalePoint({ domain: labels, range: [PAD.left + 8, width - right] });
  const y = scaleLinear({ domain: [0, 1], range: [height - PAD.bottom, PAD.top] });
  const at = hover === null ? -1 : labels.indexOf(hover);
  return (
    <figure ref={ref} dir="ltr" className="relative">
      <svg width={width} height={height} aria-hidden className="block max-w-full" onPointerLeave={() => setHover(null)}
        onPointerMove={(e) => { const px = e.clientX - e.currentTarget.getBoundingClientRect().left; setHover(labels.reduce((a, b) => (Math.abs((x(b) ?? 0) - px) < Math.abs((x(a) ?? 0) - px) ? b : a))); }}>
        <Grid ticks={[0, 0.25, 0.5, 0.75, 1]} y={y} width={width - right} />
        {hover ? <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={height - PAD.bottom} stroke="var(--line-strong)" /> : null}
        {shown.map((s, k) => {
          const colour = `var(--chart-${k + 1})`, last = s.values.at(-1) ?? 0;
          return (
            <g key={s.name}>
              <LinePath data={s.values} x={(_, i) => x(labels[i] ?? "") ?? 0} y={(v) => y(v)} stroke={colour} strokeWidth={2} strokeDasharray={k ? "6 3" : undefined} />
              <circle cx={x(labels.at(-1) ?? "")} cy={y(last)} r={4} fill={colour} stroke="var(--surface)" strokeWidth={2} />
              <text x={width - right + 12} y={y(last) + 4} fontSize="12" fill="var(--ink)">{s.name}</text>
            </g>
          );
        })}
        {labels.map((l) => <text key={l} x={x(l)} y={height - 6} textAnchor="middle" fontSize="12" fill="var(--muted)">{l}</text>)}
      </svg>
      {hover && at >= 0 ? <Readout x={x(hover) ?? 0} width={width}>{shown.map((s) => `${s.name} ${s.values[at]}`).join(", ")}</Readout> : null}
      <DataTable title={title} columns={shown.map((s) => s.name)} rows={labels.map((l, i) => [l, ...shown.map((s) => s.values[i] ?? "")])} />
    </figure>
  );
}
