import { cookies } from "next/headers";
import type { NextRequest } from "next/server";
import { backendUrl, sessionCookies } from "@/lib/session";

/** Passes API calls to the backend, so the browser talks to one address and the session cookie never leaves it. */
const FORWARDED = ["accept", "authorization", "content-type", "origin", "user-agent", "x-file-name"];
const problem = (status: number, code: string) => Response.json({ status, code }, { status, headers: { "content-type": "application/problem+json", "cache-control": "no-store" } });

async function handle(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const base = backendUrl(), { path } = await params;
  if (!base) return problem(503, "unavailable");
  if (path.some((p) => p === "." || p === "..")) return problem(404, "not_found");
  const headers = new Headers(), cookie = sessionCookies((await cookies()).getAll());
  for (const name of FORWARDED) { const v = request.headers.get(name); if (v) headers.set(name, v); }
  if (cookie) headers.set("cookie", cookie);
  const from = request.headers.get("x-forwarded-for")?.split(",").at(-1)?.trim();
  if (from) headers.set("x-forwarded-for", from);
  const body = request.method === "GET" || request.method === "HEAD" ? undefined : request.body; // passed on as it arrives, so a large file never sits in memory
  try {
    const r = await fetch(`${base}/api/v1/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`, { method: request.method, headers, body, duplex: "half", redirect: "manual", cache: "no-store", signal: request.signal } as RequestInit);
    const out = new Headers();
    for (const name of ["content-type", "cache-control", "retry-after", "x-request-id", "content-disposition", "content-length", "content-security-policy", "location", "referrer-policy"]) { const v = r.headers.get(name); if (v) out.set(name, v); }
    for (const c of r.headers.getSetCookie()) out.append("set-cookie", c);
    return new Response(r.body, { status: r.status, headers: out });
  } catch {
    return problem(503, "unavailable");
  }
}
export { handle as GET, handle as POST, handle as PUT, handle as PATCH, handle as DELETE };
