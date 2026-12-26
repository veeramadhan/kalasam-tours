import type { NextRequest } from "next/server";
import { apiUpstream } from "@/lib/api-upstream";

const SESSION_NAMES = ["__Host-tradepilot_session", "tradepilot_session"];
const requestHeaders = ["accept", "content-type", "origin", "x-csrf-token"];
const responseHeaders = ["content-type", "x-request-id", "retry-after"];

async function proxy(request: NextRequest) {
  try {
    const upstream = apiUpstream();
    const url = new URL(upstream.origin);
    url.pathname = request.nextUrl.pathname;
    url.search = request.nextUrl.search;

    const headers = new Headers(upstream.headers);
    for (const name of requestHeaders) {
      const value = request.headers.get(name);
      if (value !== null) headers.set(name, value);
    }
    const cookies = SESSION_NAMES.flatMap((name) => {
      const cookie = request.cookies.get(name);
      return cookie ? [`${name}=${encodeURIComponent(cookie.value)}`] : [];
    });
    if (cookies.length) headers.set("cookie", cookies.join("; "));

    const body = request.body ? await request.arrayBuffer() : undefined;
    const response = await fetch(url, {
      method: request.method, headers, body, cache: "no-store",
      redirect: "manual", signal: request.signal,
    });
    if (response.status >= 300 && response.status < 400) throw new Error("Unexpected API redirect.");

    const outgoing = new Headers({ "cache-control": "no-store" });
    for (const name of responseHeaders) {
      const value = response.headers.get(name);
      if (value !== null) outgoing.set(name, value);
    }
    for (const cookie of response.headers.getSetCookie()) {
      if (SESSION_NAMES.some((name) => cookie.startsWith(`${name}=`))) {
        outgoing.append("set-cookie", cookie);
      }
    }
    return new Response(response.body, { status: response.status, headers: outgoing });
  } catch {
    return Response.json(
      { error: { code: "backend_unavailable", message: "The API is unavailable. Try again shortly." } },
      { status: 503, headers: { "cache-control": "no-store" } },
    );
  }
}

export { proxy as GET, proxy as HEAD, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };
