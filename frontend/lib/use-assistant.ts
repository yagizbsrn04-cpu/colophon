"use client";
import { useEffect } from "react";
import type { Schemas } from "./api";
import { useResource } from "./use-resource";
/** Asks every few seconds until the model can answer. */
export function useAssistant(org: { id: string }) {
  const { data, reload } = useResource<Schemas["AssistantState"]>(`/orgs/${org.id}/assistant`), waiting = data?.state !== "ready";
  useEffect(() => { if (!waiting) return; const timer = setInterval(reload, 4000); return () => clearInterval(timer); }, [waiting, reload]);
  return { data, reload };
}
