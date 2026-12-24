import clsx from "clsx";
import { CircleCheck, CircleX, LoaderCircle } from "lucide-react";
import type { ReactNode } from "react";
import type { DocumentStatus } from "@/lib/types";

const icons = { ready: CircleCheck, processing: LoaderCircle, failed: CircleX };
const tones = { ready: "text-supported", processing: "text-accent", failed: "text-unsupported" };
/** Status is always an icon and a word, never colour alone. */
export function StatusLabel({ status, children }: { status: DocumentStatus; children: ReactNode }) {
  const Icon = icons[status];
  return <span className="inline-flex items-center gap-1.5 whitespace-nowrap"><Icon size={14} aria-hidden className={clsx("shrink-0", tones[status])} />{children}</span>;
}
export function Progress({ label, value }: { label: string; value: number }) {
  return (
    <div role="progressbar" aria-label={label} aria-valuenow={value} aria-valuemin={0} aria-valuemax={100} className="h-1.5 overflow-hidden rounded-full bg-raised">
      <div className="h-full bg-accent-fill transition-[width] duration-[180ms]" style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
    </div>
  );
}
/** A figure always states its period. Pass null when there is no data: it is never shown as zero. */
export function Figure({ label, value, period, empty }: { label: string; value: string | null; period: string; empty: string }) {
  return (
    <div className="grid grid-cols-[1fr_auto] items-baseline gap-x-6 py-4">
      <dt>{label}<span className="block text-13 text-muted">{period}</span></dt>
      <dd className={value === null ? "text-muted" : "text-28 font-semibold tabular-nums"} style={{ fontStretch: "88%" }}>{value ?? empty}</dd>
    </div>
  );
}
