"use client";
import clsx from "clsx";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { RadioGroup } from "radix-ui";
import { useId, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { ACCENTS, CORNERS, DEFAULT_LOOK, savePreference, THEMES, type Look } from "@/lib/preferences";

/** Previews of each accent as light-dark() pairs, matching the tokens in globals.css. */
const SWATCH = { violet: "light-dark(#5b4bd6, #6d5ce0)", blue: "light-dark(#1f5fbf, #2f6fd0)", magenta: "light-dark(#a1307a, #b5408b)", slate: "light-dark(#44516d, #56658a)" };
const CORNER = { sharp: "0px", soft: "5px", round: "11px" };

function Choice<T extends string>({ label, value, options, name, sample, onChange }: { label: string; value: T; options: readonly T[]; name: (o: T) => string; sample?: (o: T) => ReactNode; onChange: (v: string) => void }) {
  const id = useId();
  return (
    <div className="grid gap-2">
      <h3 id={id} className="text-13">{label}</h3>
      <RadioGroup.Root aria-labelledby={id} value={value} onValueChange={onChange} className="flex flex-wrap gap-2">
        {options.map((o) => (
          <RadioGroup.Item key={o} value={o} className={clsx("inline-flex min-h-10 items-center gap-2.5 rounded-control border px-3.5 transition-colors duration-[120ms] pointer-coarse:min-h-11", o === value ? "border-accent bg-accent-wash font-medium" : "border-line-strong bg-surface hover:bg-raised")}>
            {sample?.(o)}{name(o)}
          </RadioGroup.Item>
        ))}
      </RadioGroup.Root>
    </div>
  );
}
export function AppearanceEditor({ look }: { look: Look }) {
  const t = useTranslations(), router = useRouter();
  const set = (name: keyof Look) => (value: string) => { savePreference(name, value); router.refresh(); };
  const reset = () => { for (const name of ["theme", "accent", "corners"] as const) savePreference(name, DEFAULT_LOOK[name]); router.refresh(); };
  return (
    <div className="grid gap-6">
      <p className="text-muted">{t("look.note")}</p>
      <Choice label={t("look.accent")} value={look.accent} options={ACCENTS} name={(o) => t(`look.${o}`)} onChange={set("accent")} sample={(o) => <span aria-hidden className="size-4 rounded-full" style={{ background: SWATCH[o] }} />} />
      <Choice label={t("look.corners")} value={look.corners} options={CORNERS} name={(o) => t(`look.${o}`)} onChange={set("corners")} sample={(o) => <span aria-hidden className="size-4 border-s-2 border-t-2 border-current" style={{ borderStartStartRadius: CORNER[o] }} />} />
      <Choice label={t("prefs.theme")} value={look.theme} options={THEMES} name={(o) => t(`prefs.${o}`)} onChange={set("theme")} />
      <div><Button variant="quiet" className="-ms-2.5" onClick={reset}>{t("look.reset")}</Button></div>
    </div>
  );
}
