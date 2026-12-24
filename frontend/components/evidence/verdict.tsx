import type { Verdict } from "@/lib/types";
/** A short stroke in the same style as the underline of a claim, next to the verdict in words. */
export function VerdictLabel({ verdict, children }: { verdict: Verdict; children: string }) {
  return (
    <span className="inline-flex items-center gap-2 font-medium">
      <svg width="20" height="6" aria-hidden className="shrink-0">
        {verdict === "unsupported"
          ? <path d="M0 3q2.5 -4 5 0t5 0t5 0t5 0" fill="none" stroke="var(--unsupported)" strokeWidth="1.75" />
          : <line x1="0" x2="20" y1="3" y2="3" strokeWidth="2.5" stroke={verdict === "supported" ? "var(--supported)" : verdict === "partial" ? "var(--partial)" : "var(--line-strong)"} strokeDasharray={verdict === "partial" ? "5 2.5" : verdict === "unchecked" ? "2.5 2.5" : undefined} />}
      </svg>
      {children}
    </span>
  );
}
