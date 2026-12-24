"use client";
import clsx from "clsx";
import { Check, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { Dialog as RDialog, DropdownMenu } from "radix-ui";
import type { ReactNode } from "react";
import { buttonClass } from "./button-class";
import { useReturnFocus } from "./return-focus";

const scrim = "fade-in fixed inset-0 z-40 bg-scrim";
type OverlayProps = { open: boolean; onOpenChange: (v: boolean) => void; title: string; children: ReactNode };

/** Has no tooltip: a tooltip would take the first Escape and leave the dialog open. */
const CloseButton = ({ label, className }: { label: string; className?: string }) => (
  <RDialog.Close aria-label={label} className={buttonClass("quiet", clsx("w-8 px-0! pointer-coarse:w-11", className))}><X size={16} /></RDialog.Close>
);

export function Dialog({ open, onOpenChange, title, description, children }: OverlayProps & { description?: string }) {
  const t = useTranslations("common"), focus = useReturnFocus({ focusPanel: true });
  return (
    <RDialog.Root open={open} onOpenChange={onOpenChange}>
      <RDialog.Portal>
        <RDialog.Overlay className={scrim} />
        <RDialog.Content {...focus} {...(description ? {} : { "aria-describedby": undefined })} className="fade-in outline-none fixed inset-x-4 top-[15vh] z-50 mx-auto max-h-[70vh] max-w-md overflow-y-auto rounded-float border border-line bg-surface p-6 shadow-float">
          <div className="flex items-start justify-between gap-4">
            <RDialog.Title className="text-20 wrap-anywhere">{title}</RDialog.Title>
            <CloseButton label={t("close")} className="-me-2 -mt-1" />
          </div>
          {description ? <RDialog.Description className="mt-2 text-muted">{description}</RDialog.Description> : null}
          <div className="mt-6">{children}</div>
        </RDialog.Content>
      </RDialog.Portal>
    </RDialog.Root>
  );
}
/** Slides from the side on tablets and from the bottom on phones. */
export function Sheet({ open, onOpenChange, title, side = "end", children }: OverlayProps & { side?: "start" | "end" }) {
  const t = useTranslations("common"), focus = useReturnFocus({ focusPanel: true });
  return (
    <RDialog.Root open={open} onOpenChange={onOpenChange}>
      <RDialog.Portal>
        <RDialog.Overlay className={scrim} />
        <RDialog.Content {...focus} aria-describedby={undefined} className={clsx("fixed z-50 overflow-y-auto outline-none border-line bg-surface shadow-float",
          side === "end" ? "slide-up md:slide-in inset-x-0 bottom-0 max-h-[80vh] rounded-t-float border-t md:inset-y-0 md:start-auto md:end-0 md:max-h-none md:w-96 md:rounded-none md:border-s md:border-t-0"
            : "slide-in inset-y-0 start-0 w-72 border-e")}>
          <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface py-2 ps-5 pe-3">
            <RDialog.Title className="text-14 font-semibold">{title}</RDialog.Title>
            <CloseButton label={t("close")} />
          </div>
          {children}
        </RDialog.Content>
      </RDialog.Portal>
    </RDialog.Root>
  );
}
const item = "flex min-h-8 cursor-pointer items-center gap-2 rounded-control px-2 text-14 outline-none data-highlighted:bg-raised pointer-coarse:min-h-11";
export function Menu({ trigger, align = "end", children }: { trigger: ReactNode; align?: "start" | "end"; children: ReactNode }) {
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>{trigger}</DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align={align} sideOffset={4} collisionPadding={8} className="fade-in z-50 max-h-(--radix-dropdown-menu-content-available-height) min-w-48 overflow-y-auto rounded-float border border-line bg-surface p-1 shadow-float">{children}</DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
export function MenuItem({ onSelect, danger, children }: { onSelect: () => void; danger?: boolean; children: ReactNode }) {
  return <DropdownMenu.Item onSelect={onSelect} className={clsx(item, danger && "text-unsupported")}>{children}</DropdownMenu.Item>;
}
export function MenuChoice({ value, onChange, options }: { value: string; onChange: (v: string) => void; options: { value: string; label: string; lang?: string }[] }) {
  return (
    <DropdownMenu.RadioGroup value={value} onValueChange={onChange}>
      {options.map((o) => (
        <DropdownMenu.RadioItem key={o.value} value={o.value} lang={o.lang} className={item}>
          <span className="w-4 text-accent"><DropdownMenu.ItemIndicator><Check size={14} /></DropdownMenu.ItemIndicator></span>{o.label}
        </DropdownMenu.RadioItem>
      ))}
    </DropdownMenu.RadioGroup>
  );
}
export const MenuLine = () => <DropdownMenu.Separator className="my-1 h-px bg-line" />;
