import type { components } from "./api-types";
export type Schemas = components["schemas"];
export type RoleName = Schemas["OrganizationOut"]["role"];

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, readonly retryAfter: number) { super(code); }
}
/** Calls the API from the browser. Every failure, the network included, becomes an ApiError. */
export async function api<T = void>(method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api/v1${path}`, { method, headers: body === undefined ? undefined : { "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "unavailable", 0);
  }
  if (!r.ok) {
    const code = await r.json().then((j: { code?: string }) => j.code ?? "failed", () => "failed");
    throw new ApiError(r.status, code, Number(r.headers.get("retry-after")) || 0);
  }
  return (r.status === 204 ? undefined : await r.json()) as T;
}
