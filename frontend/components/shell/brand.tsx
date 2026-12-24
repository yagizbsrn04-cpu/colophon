import { PRODUCT_NAME } from "@/lib/product";
/** Lines of text with one mark in the margin. */
export function Brand({ compact }: { compact?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden className="shrink-0 rtl:-scale-x-100"><path d="M2 4h10M2 10h10M2 16h6" stroke="currentColor" strokeWidth="2" /><path d="M17 3v9" stroke="var(--accent)" strokeWidth="3" /></svg>
      <span className={compact ? "text-16 font-semibold md:sr-only xl:not-sr-only" : "text-16 font-semibold"} style={{ fontStretch: "88%" }}>{PRODUCT_NAME}</span>
    </span>
  );
}
