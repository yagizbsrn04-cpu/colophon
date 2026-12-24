import { cookies } from "next/headers";
import { cache } from "react";
import type { Schemas } from "./api";
import { isDesignPreview } from "./product";

export type Organization = Schemas["OrganizationOut"];
export type Viewer =
  | { kind: "preview" } // sample content, no server
  | { kind: "unconnected" } // no server configured
  | { kind: "signed-out" }
  | { kind: "unavailable" }
  | { kind: "signed-in"; me: Schemas["Me"]; org: Organization | null };

export const backendUrl = () => process.env.BACKEND_URL?.replace(/\/$/, "");
/** Only session cookies go to the API; display preferences stay here. */
export const sessionCookies = (all: { name: string; value: string }[]) => all.filter((c) => c.name === "session" || c.name === "__Host-session").map((c) => `${c.name}=${c.value}`).join("; ");

/** Who is looking at the page. Asked once per request. */
export const getViewer = cache(async (): Promise<Viewer> => {
  if (isDesignPreview()) return { kind: "preview" };
  const base = backendUrl();
  if (!base) return { kind: "unconnected" };
  const jar = await cookies(), cookie = sessionCookies(jar.getAll());
  if (!cookie) return { kind: "signed-out" };
  try {
    const r = await fetch(`${base}/api/v1/me`, { headers: { cookie }, cache: "no-store", signal: AbortSignal.timeout(8000) });
    if (r.status === 401) return { kind: "signed-out" };
    if (!r.ok) return { kind: "unavailable" };
    const me = (await r.json()) as Schemas["Me"], wanted = jar.get("org")?.value;
    // The cookie only remembers a choice. The API decides which organizations a person can open.
    return { kind: "signed-in", me, org: me.organizations.find((o) => o.id === wanted) ?? me.organizations[0] ?? null };
  } catch {
    return { kind: "unavailable" };
  }
});
