"use client";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";

export type Resource<T> = { data: T | null; error: unknown; reload: () => void };
/** Loads one address and can load it again after a change. An ended session leads back to sign-in. */
export function useResource<T>(path: string): Resource<T> {
  const router = useRouter();
  const [state, setState] = useState<{ data: T | null; error: unknown }>({ data: null, error: null }), [round, setRound] = useState(0);
  useEffect(() => {
    let current = true;
    api<T>("GET", path).then(
      (data) => { if (current) setState({ data, error: null }); },
      (error: unknown) => { if (!current) return; if (error instanceof ApiError && error.status === 401) router.replace("/sign-in"); else setState((s) => ({ ...s, error })); },
    );
    return () => { current = false; };
  }, [path, round, router]);
  return { ...state, reload: useCallback(() => setRound((n) => n + 1), []) };
}
