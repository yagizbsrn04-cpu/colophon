"use client";
import { useCallback, useSyncExternalStore } from "react";
export function useMedia(query: string): boolean {
  const subscribe = useCallback((notify: () => void) => {
    const m = window.matchMedia(query);
    m.addEventListener("change", notify);
    return () => m.removeEventListener("change", notify);
  }, [query]);
  return useSyncExternalStore(subscribe, () => window.matchMedia(query).matches, () => false);
}
