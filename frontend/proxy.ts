import { NextResponse, type NextRequest } from "next/server";

/** Only scripts of this server run, and only with the one-time value of this very page. Text from documents can therefore never become a program.
 *  Styles are looser: components position themselves with style attributes, which cannot run anything. */
export function proxy(request: NextRequest) {
  const nonce = btoa(crypto.randomUUID()), dev = process.env.NODE_ENV === "development";
  const policy = [
    "default-src 'self'", `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`, "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:", "font-src 'self'",
    "connect-src 'self'", "object-src 'none'", "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'",
  ].join("; ");
  const headers = new Headers(request.headers); headers.set("x-nonce", nonce); headers.set("content-security-policy", policy);
  const response = NextResponse.next({ request: { headers } }); response.headers.set("content-security-policy", policy);
  return response;
}
/** Pages only: the API and files that never change set their own headers. */
export const config = { matcher: [{ source: "/((?!api/|_next/static|_next/image|healthz|favicon.ico).*)", missing: [{ type: "header", key: "next-router-prefetch" }] }] };
