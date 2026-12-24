"use client";
import clsx from "clsx";
import type { ComponentProps, ReactNode } from "react";
import { base, buttonClass, type Variant } from "./button-class";
import { Tip } from "./tooltip";

export function Button({ variant = "secondary", className, type = "button", ...props }: ComponentProps<"button"> & { variant?: Variant }) {
  return <button type={type} className={buttonClass(variant, className)} {...props} />;
}
export function IconButton({ label, children, className, ...props }: Omit<ComponentProps<"button">, "aria-label"> & { label: string; children: ReactNode }) {
  return (
    <Tip label={label}>
      <button type="button" aria-label={label} className={clsx(base, "min-w-8 text-muted hover:bg-raised hover:text-ink pointer-coarse:min-w-11", className)} {...props}>{children}</button>
    </Tip>
  );
}
