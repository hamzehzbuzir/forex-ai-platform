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

// Ordinary API calls must not hang until the platform kills the function
// while the free Render instance wakes up. The realtime stream is meant to
// stay open, so it is exempt and ends when the browser disconnects.
// The browser waits longer than this for POST /auth/refresh
// (REFRESH_TIMEOUT_MS in src/lib/forex-api.ts) so that it always receives
// the rotated refresh-token cookie or this proxy's 504. Keep this below it.
const UPSTREAM_TIMEOUT_MS = 25_000;
const REALTIME_STREAM_PATH = "/api/v1/realtime/stream";

// POSTs that are safe to repeat: signing in, refreshing the session and
// signing out leave nothing the user would need to check after a timeout.
const REPEATABLE_POST_PATHS = new Set([
  "/api/v1/auth/login",
  "/api/v1/auth/refresh",
  "/api/v1/auth/logout",
]);

function errorResponse(status: number, detail: string) {
  return NextResponse.json(
    { detail },
    { status, headers: { "Cache-Control": "no-store" } },
  );
}

function isTimeoutError(error: unknown) {
  return (
    typeof error === "object" &&
    error !== null &&
    "name" in error &&
    error.name === "TimeoutError"
  );
}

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
  if (!PROXY_SECRET) {
    // Forwarding without the secret gets the backend's 403 "Direct API
    // access is not allowed.", which the login form shows as if the user
    // had done something wrong. Fail with the real cause instead.
    return errorResponse(503, "Proxy not configured");
  }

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
  const mayChangeData =
    hasBody && !REPEATABLE_POST_PATHS.has(targetUrl.pathname);
  const isStream = targetUrl.pathname === REALTIME_STREAM_PATH;

  let backendResponse: Response;
  try {
    backendResponse = await fetch(targetUrl, {
      method: request.method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
      signal: isStream
        ? request.signal
        : AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch (error) {
    if (isTimeoutError(error)) {
      return errorResponse(
        504,
        mayChangeData
          ? "The ForexAI server took too long to respond. Your change may still have been saved, so check before trying again."
          : "The ForexAI server took too long to respond. It may be waking up, so please try again in a moment.",
      );
    }
    return errorResponse(
      502,
      "Cannot reach the ForexAI server. Please try again in a moment.",
    );
  }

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
