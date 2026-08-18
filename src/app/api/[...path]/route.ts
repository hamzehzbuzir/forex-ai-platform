import { NextRequest, NextResponse } from "next/server";

// Same-origin /api/* proxy to the real backend (Render). The backend's
// AppProxyOnlyMiddleware (backend/app/main.py) rejects every request that
// doesn't carry X-ForexAI-Proxy-Secret, so it can never be called directly
// from a browser - only from here, server-side, where the secret never
// reaches client JS. This replaces the Cloudflare Worker described in
// next.config.ts's DEV_BACKEND_ORIGIN comment, which isn't wired up in
// front of this Vercel deployment.

const BACKEND_ORIGIN =
  process.env.BACKEND_ORIGIN ?? "https://forex-ai-api-l9pr.onrender.com";

const PROXY_SECRET = process.env.APP_PROXY_SECRET ?? "";

// Hop-by-hop / connection-specific headers that must not be forwarded
// in either direction (fetch and Next's Response both reject some of
// these if set explicitly).
const STRIP_REQUEST_HEADERS = new Set([
  "host",
  "connection",
  "content-length",
]);

const STRIP_RESPONSE_HEADERS = new Set([
  "content-encoding",
  "content-length",
  "transfer-encoding",
  "connection",
]);

async function proxy(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  const targetUrl = new URL(
    `/api/${path.join("/")}${request.nextUrl.search}`,
    BACKEND_ORIGIN,
  );

  const headers = new Headers();
  request.headers.forEach((value, key) => {
    if (!STRIP_REQUEST_HEADERS.has(key.toLowerCase())) {
      headers.set(key, value);
    }
  });
  headers.set("X-ForexAI-Proxy-Secret", PROXY_SECRET);

  const hasBody = !["GET", "HEAD"].includes(request.method);

  const backendResponse = await fetch(targetUrl, {
    method: request.method,
    headers,
    body: hasBody ? await request.arrayBuffer() : undefined,
    redirect: "manual",
    cache: "no-store",
  });

  const responseHeaders = new Headers();
  backendResponse.headers.forEach((value, key) => {
    // Set-Cookie is handled separately below: undici's forEach/entries
    // coalesces multiple Set-Cookie response headers into one
    // comma-joined string, which corrupts cookie attributes (Expires
    // dates contain commas). getSetCookie() returns them un-mangled.
    if (
      !STRIP_RESPONSE_HEADERS.has(key.toLowerCase()) &&
      key.toLowerCase() !== "set-cookie"
    ) {
      responseHeaders.append(key, value);
    }
  });
  for (const cookie of backendResponse.headers.getSetCookie()) {
    responseHeaders.append("set-cookie", cookie);
  }

  return new NextResponse(backendResponse.body, {
    status: backendResponse.status,
    statusText: backendResponse.statusText,
    headers: responseHeaders,
  });
}

export {
  proxy as GET,
  proxy as POST,
  proxy as PUT,
  proxy as PATCH,
  proxy as DELETE,
  proxy as OPTIONS,
};
