import { CircleAlert, Lock, Unplug, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

function State({ icon: Icon, title, body, action, role }: { icon?: LucideIcon; title: string; body: string; action?: ReactNode; role?: "alert" | "status" }) {
  return (
    <div role={role} className="grid max-w-lg content-start justify-items-start gap-2 px-5 py-12 md:px-10 md:py-20">
      {Icon ? <Icon size={20} strokeWidth={1.5} aria-hidden className="mb-2 text-muted" /> : null}
      <h2 className="text-20">{title}</h2>
      <p className="text-muted">{body}</p>
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  );
}
type Props = { title: string; body: string; action?: ReactNode };
export const EmptyState = (p: Props) => <State {...p} role="status" />;
export const ErrorState = (p: Props) => <State {...p} icon={CircleAlert} role="alert" />;
export const NoAccessState = (p: Props) => <State {...p} icon={Lock} />;
export const NotConnectedState = (p: Props) => <State {...p} icon={Unplug} />;
/** Appears after 200 ms so fast loads do not flash. */
export function SkeletonRows({ rows = 5, label }: { rows?: number; label: string }) {
  return (
    <div role="status" aria-label={label} className="divide-y divide-line border-y border-line">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-6 py-3.5"><span className="skeleton h-3.5" style={{ width: `${46 - (i % 3) * 9}%` }} /><span className="skeleton ms-auto h-3.5 w-20" /></div>
      ))}
    </div>
  );
}
