import clsx from "clsx";

export type Variant = "primary" | "secondary" | "quiet" | "danger";
export const base = "inline-flex min-h-8 items-center justify-center gap-2 rounded-control text-14 font-medium whitespace-nowrap transition-colors duration-[120ms] disabled:cursor-not-allowed disabled:opacity-50 pointer-coarse:min-h-11";
const variants: Record<Variant, string> = {
  primary: "bg-accent-fill px-3.5 text-white hover:bg-accent-fill-hover",
  secondary: "border border-line-strong/60 bg-surface px-3.5 text-ink hover:bg-raised",
  quiet: "px-2.5 text-muted hover:bg-raised hover:text-ink",
  danger: "border border-unsupported px-3.5 text-unsupported hover:bg-raised",
};
export const buttonClass = (variant: Variant = "secondary", className?: string) => clsx(base, variants[variant], className);
