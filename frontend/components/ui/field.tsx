"use client";
import clsx from "clsx";
import { Check, ChevronDown } from "lucide-react";
import { Checkbox as RCheckbox, Select as RSelect, Switch as RSwitch } from "radix-ui";
import { useId, type ComponentProps, type ReactNode } from "react";

const box = "w-full rounded-control border bg-surface px-3 text-14 text-ink placeholder:text-muted transition-colors duration-[120ms] hover:border-ink/50 disabled:opacity-50";
const edge = (error?: string) => (error ? "border-unsupported" : "border-line-strong");

function Frame({ id, label, error, hint, hideLabel, children }: { id: string; label: string; error?: string; hint?: string; hideLabel?: boolean; children: ReactNode }) {
  return (
    <div className="grid content-start gap-1.5">
      <label htmlFor={id} className={hideLabel ? "sr-only" : "text-13 font-medium"}>{label}</label>
      {children}
      {error ? <p id={`${id}-note`} className="text-13 text-unsupported">{error}</p> : hint ? <p id={`${id}-note`} className="text-13 text-muted">{hint}</p> : null}
    </div>
  );
}
type FieldProps = { label: string; error?: string; hint?: string; hideLabel?: boolean };

export function TextField({ label, error, hint, hideLabel, className, icon, ...props }: ComponentProps<"input"> & FieldProps & { icon?: ReactNode }) {
  const id = useId();
  return (
    <Frame {...{ id, label, error, hint, hideLabel }}>
      <div className="relative">
        {icon ? <span className="pointer-events-none absolute inset-y-0 start-2.5 grid place-items-center text-muted">{icon}</span> : null}
        <input id={id} aria-invalid={!!error} aria-describedby={error || hint ? `${id}-note` : undefined} className={clsx(box, edge(error), "h-9 pointer-coarse:h-11", icon && "ps-9", className)} {...props} />
      </div>
    </Frame>
  );
}
export function TextArea({ label, error, hint, hideLabel, className, ...props }: ComponentProps<"textarea"> & FieldProps) {
  const id = useId();
  return (
    <Frame {...{ id, label, error, hint, hideLabel }}>
      <textarea id={id} aria-invalid={!!error} aria-describedby={error || hint ? `${id}-note` : undefined} className={clsx(box, edge(error), "min-h-20 py-2", className)} {...props} />
    </Frame>
  );
}
export function Select({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[] }) {
  return (
    <RSelect.Root value={value} onValueChange={onChange}>
      <RSelect.Trigger aria-label={label} className={clsx(box, "inline-flex h-9 w-auto! items-center gap-2 border-line-strong pointer-coarse:h-11")}>
        <RSelect.Value /><RSelect.Icon><ChevronDown size={14} className="text-muted" /></RSelect.Icon>
      </RSelect.Trigger>
      <RSelect.Portal>
        <RSelect.Content position="popper" sideOffset={4} className="fade-in z-50 min-w-(--radix-select-trigger-width) rounded-float border border-line bg-surface p-1 shadow-float">
          <RSelect.Viewport>
            {options.map((o) => (
              <RSelect.Item key={o.value} value={o.value} className="flex cursor-pointer items-center gap-2 rounded-control py-1.5 ps-2 pe-3 text-14 outline-none data-highlighted:bg-raised">
                <span className="w-4"><RSelect.ItemIndicator><Check size={14} /></RSelect.ItemIndicator></span><RSelect.ItemText>{o.label}</RSelect.ItemText>
              </RSelect.Item>
            ))}
          </RSelect.Viewport>
        </RSelect.Content>
      </RSelect.Portal>
    </RSelect.Root>
  );
}
type ToggleProps = { label: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean };
export function Checkbox({ label, checked, onChange, disabled }: ToggleProps) {
  const id = useId();
  return (
    <div className="flex min-h-8 items-center gap-2.5">
      <RCheckbox.Root id={id} checked={checked} disabled={disabled} onCheckedChange={(v) => onChange(v === true)} className="grid size-4 place-items-center rounded-[3px] border border-line-strong bg-surface text-white data-[state=checked]:border-accent-fill data-[state=checked]:bg-accent-fill disabled:opacity-50">
        <RCheckbox.Indicator><Check size={12} strokeWidth={3} /></RCheckbox.Indicator>
      </RCheckbox.Root>
      <label htmlFor={id}>{label}</label>
    </div>
  );
}
export function Switch({ label, checked, onChange, disabled }: ToggleProps) {
  const id = useId();
  return (
    <div className="flex min-h-8 items-center gap-2.5">
      <RSwitch.Root id={id} checked={checked} disabled={disabled} onCheckedChange={onChange} className="h-5 w-9 rounded-full border border-line-strong bg-raised p-px transition-colors data-[state=checked]:border-accent-fill data-[state=checked]:bg-accent-fill disabled:opacity-50">
        <RSwitch.Thumb className="block size-4 rounded-full bg-line-strong transition-transform duration-[120ms] data-[state=checked]:translate-x-4 data-[state=checked]:bg-white rtl:data-[state=checked]:-translate-x-4" />
      </RSwitch.Root>
      <label htmlFor={id}>{label}</label>
    </div>
  );
}
