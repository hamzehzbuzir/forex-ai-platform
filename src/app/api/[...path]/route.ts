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

const LOGOUT_PATH = "/api/v1/auth/logout";

// POSTs that are safe to repeat: signing in, refreshing the session and
// signing out leave nothing the user would need to check after a timeout.
const REPEATABLE_POST_PATHS = new Set([
  "/api/v1/auth/login",
  "/api/v1/auth/refresh",
  LOGOUT_PATH,
]);

// Backend routes the app never calls and that must not be reachable from the
// internet. POST /auth/token is the Swagger form login: it returns the
// refresh token in the JSON body (never only as the HttpOnly cookie) and has
// its own rate-limit bucket, so it would only add a second password-guessing
// endpoint.
const BLOCKED_PATHS = new Set(["/api/v1/auth/token"]);

// Matches backend/app/main.py AppProxyOnlyMiddleware: the backend answers 403
// with this detail when the proxy secret is missing or does not match.
const PROXY_SECRET_REJECTED_DETAIL = "Direct API access is not allowed.";

// Same name and path as the backend's refresh cookie
// (backend/app/api/routes/auth.py, _set_refresh_cookie).
const REFRESH_COOKIE = "forexai_refresh";
const REFRESH_COOKIE_PATH = "/api/v1/auth";

// `code` is a stable value the browser translates (ApiErrorCode in
// src/lib/forex-api.ts); `detail` is the English text for logs.
type ProxyErrorCode =
  | "server_unreachable"
  | "server_timeout_read"
  | "server_timeout_write"
  | "server_misconfigured";

function errorResponse(
  status: number,
  detail: string,
  code: ProxyErrorCode,
) {
  return NextResponse.json(
    { detail, code },
    { status, headers: { "Cache-Control": "no-store" } },
  );
}

// The path as the backend will route it: percent-decoded, without repeated
// or trailing slashes, so an encoded or padded spelling cannot slip past
// BLOCKED_PATHS.
function routedPath(pathname: string) {
  let decoded = pathname;
  try {
    decoded = decodeURIComponent(pathname);
  } catch {
    // Malformed escapes: compare the raw path.
  }
  return decoded.replace(/\/{2,}/g, "/").replace(/(.)\/+$/, "$1");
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
  const { path } = await params;
  const targetUrl = new URL(
    `/api/${path.join("/")}${request.nextUrl.search}`,
    BACKEND_ORIGIN,
  );
  const targetPath = routedPath(targetUrl.pathname);

  if (BLOCKED_PATHS.has(targetPath)) {
    return NextResponse.json(
      { detail: "Not Found" },
      { status: 404, headers: { "Cache-Control": "no-store" } },
    );
  }

  const isLogout = targetPath === LOGOUT_PATH;

  // When a sign-out never reaches the backend (asleep past the timeout, or
  // down), the backend's cookie-deleting answer never arrives either. The
  // refresh cookie would then stay valid in this browser for 30 days after
  // the app said "signed out", so this proxy deletes it itself.
  const withLogoutCookieCleared = (response: NextResponse) => {
    if (isLogout) {
      response.cookies.set(REFRESH_COOKIE, "", {
        path: REFRESH_COOKIE_PATH,
        maxAge: 0,
        httpOnly: true,
        secure: request.nextUrl.protocol === "https:",
        sameSite: "lax",
      });
    }
    return response;
  };

  if (!PROXY_SECRET) {
    // Forwarding without the secret gets the backend's 403 "Direct API
    // access is not allowed.", which the login form shows as if the user
    // had done something wrong. Fail with the real cause instead.
    return withLogoutCookieCleared(
      errorResponse(503, "Proxy not configured", "server_misconfigured"),
    );
  }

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
      return withLogoutCookieCleared(
        mayChangeData
          ? errorResponse(
              504,
              "The ForexAI server took too long to respond. Your change may still have been saved, so check before trying again.",
              "server_timeout_write",
            )
          : errorResponse(
              504,
              "The ForexAI server took too long to respond. It may be waking up, so please try again in a moment.",
              "server_timeout_read",
            ),
      );
    }
    return withLogoutCookieCleared(
      errorResponse(
        502,
        "Cannot reach the ForexAI server. Please try again in a moment.",
        "server_unreachable",
      ),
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

  if (backendResponse.status === 403) {
    // A 403 normally means the account was refused, and the app signs the
    // user out on it. The backend also answers 403 when APP_PROXY_SECRET
    // differs between this deployment and the backend (for example a
    // rotation applied on one side only). That is a server configuration
    // error, so report it as one instead of signing every user out.
    const text = await backendResponse.text();
    let detail: unknown = null;
    try {
      detail = (JSON.parse(text) as { detail?: unknown }).detail;
    } catch {
      // Not JSON: an ordinary 403, passed through below.
    }
    if (detail === PROXY_SECRET_REJECTED_DETAIL) {
      return withLogoutCookieCleared(
        errorResponse(502, "Proxy misconfigured", "server_misconfigured"),
      );
    }
    return new NextResponse(text, {
      status: backendResponse.status,
      statusText: backendResponse.statusText,
      headers: responseHeaders,
    });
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
