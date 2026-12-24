"use client";
import { useState, type FormEvent, type ReactNode } from "react";
import { useProblem } from "@/lib/use-problem";
import { Button } from "./button";

export type Check = (data: Record<string, string>) => Record<string, string>;
/** A form that checks its fields, sends once at a time, shows what failed and moves focus to it. */
export function Form({ submit, check, onSubmit, children, className = "grid gap-5", wide }: { submit: string; check?: Check; onSubmit: (data: Record<string, string>) => Promise<void>; children: (errors: Record<string, string>) => ReactNode; className?: string; wide?: boolean }) {
  const [errors, setErrors] = useState<Record<string, string>>({}), [failure, setFailure] = useState<string | null>(null), [busy, setBusy] = useState(false);
  const explain = useProblem();
  const send = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget, data = Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, String(v)])), found = check?.(data) ?? {}, first = Object.keys(found)[0];
    setErrors(found); setFailure(null);
    if (first) { (form.elements.namedItem(first) as HTMLElement | null)?.focus(); return; }
    setBusy(true);
    try { await onSubmit(data); form.reset(); } catch (error) { setFailure(explain(error)); } finally { setBusy(false); }
  };
  return (
    <form noValidate className={className} onSubmit={send}>
      {children(errors)}
      <div className={wide ? "grid" : undefined}><Button type="submit" variant="primary" disabled={busy} aria-busy={busy} className={wide ? "min-h-10" : "min-h-9"}>{submit}</Button></div>
      {failure ? <p role="alert" className="border-s-2 border-unsupported ps-3">{failure}</p> : null}
    </form>
  );
}
