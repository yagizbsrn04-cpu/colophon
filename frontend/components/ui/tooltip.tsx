"use client";
import { Tooltip } from "radix-ui";
import type { ReactNode } from "react";
export function Tip({ label, side = "top", children }: { label: string; side?: "top" | "right" | "bottom" | "left"; children: ReactNode }) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content side={side} sideOffset={6} className="fade-in z-50 max-w-64 rounded-control bg-ink px-2 py-1 text-12 text-bg">{label}</Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}
