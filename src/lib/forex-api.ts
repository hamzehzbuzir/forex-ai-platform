export type SubscriptionPlan = "STARTER" | "PRO" | "ULTIMATE";
export type UserRole = "USER" | "ADMIN";
export type UserStatus = "ACTIVE" | "SUSPENDED" | "EXPIRED";
export type TradingMode = "DEMO" | "LIVE";
export type ConnectionStatus = "CONNECTED" | "DISCONNECTED";

export type ApiUser = {
  id: string;
  full_name: string;
  email: string;
  phone: string | null;
  country: string | null;
  timezone: string;
  language: string;
  role: UserRole;
  status: UserStatus;
  plan: SubscriptionPlan;
  account_limit: number;
  is_email_verified: boolean;
  subscription_expires_at: string | null;
  last_login_at: string | null;
  created_at: string;
  updated_at: string;
};

export type TokenPair = {
  access_token: string;
  refresh_token?: string | null;
  token_type: "bearer";
  access_token_expires_in: number;
};

export type AuthResponse = { user: ApiUser; tokens: TokenPair };
export type ApiSession = { user: ApiUser; tokens: TokenPair; saved_at: string };

export type MT5Account = {
  id: string;
  account_name: string;
  broker_name: string;
  server_name: string;
  masked_account_number: string;
  trading_mode: TradingMode;
  connection_status: ConnectionStatus;
  maximum_open_trades: number;
  risk_per_trade_percent: number;
  maximum_daily_loss_percent: number;
  ai_trading_enabled: boolean;

  broker_company: string | null;
  currency: string | null;
  leverage: number | null;

  balance: number | null;
  equity: number | null;
  profit: number | null;

  margin: number | null;
  margin_free: number | null;
  margin_level: number | null;

  trade_allowed: boolean | null;
  trade_expert: boolean | null;

  positions_count: number | null;
  orders_count: number | null;

  created_at: string;
  updated_at: string;
  last_connected_at: string | null;
  last_synced_at: string | null;
};

export type MT5AccountListResponse = {
  accounts: MT5Account[];
  used: number;
  limit: number;
};

export type MessageResponse = { message: string };

export type RunnerStatus = {
  running: boolean;
  pid: number | null;
  log_file: string | null;
  account_id: string | null;
  terminal_path: string | null;
};

export const API_SESSION_STORAGE_KEY = "forex-ai-api-session";
export const API_SESSION_CHANGE_EVENT = "forex-ai-api-session-change";

// Every key this app writes to browser storage starts with this prefix.
const APP_STORAGE_PREFIX = "forex-ai-";
// The interface language is a device preference, not account data, so it is
// the one app key that survives sign-out.
export const LANGUAGE_STORAGE_KEY = "forex-ai-language";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "/api/v1";

// The API runs on a free Render instance that sleeps when idle and can take
// tens of seconds to wake. Without a limit a request hangs until the platform
// gives up. Writes get longer, because aborting one does not undo it.
const READ_TIMEOUT_MS = 15_000;
const WRITE_TIMEOUT_MS = 30_000;
// POST /auth/refresh is not safe to abandon. The server revokes the old
// refresh token and commits before it answers, and the new one arrives only
// in this response's Set-Cookie. If the browser gives up first, the proxy
// keeps waiting and the server may still rotate, so the browser is left with
// a revoked token and the next refresh signs the user out. The refresh
// therefore waits longer than the /api proxy's own upstream limit
// (UPSTREAM_TIMEOUT_MS, 25 s, in src/app/api/[...path]/route.ts), with
// margin for a cold serverless function and the network, so it always gets
// the proxy's answer. Keep this above that value. A rotation the server
// commits after the proxy has already returned 504 is still lost; closing
// that gap needs a short server-side grace period for a just-rotated token.
const REFRESH_TIMEOUT_MS = 35_000;
// Refresh tokens are single use. When two tabs refresh at once, the loser is
// rejected while the winner may still be saving its new session.
const SIBLING_REFRESH_GRACE_MS = 1_000;

/**
 * Errors the app itself produces (not backend validation text) carry a stable
 * code. Screens translate the code with t(`apiError.${code}`) through
 * apiErrorText, so an Arabic screen never shows these English messages. The
 * English message stays on the error for logs and as a last resort.
 *
 * The server_* codes come from the /api proxy (src/app/api/[...path]/route.ts),
 * which puts them in the `code` field of its own error bodies.
 */
export type ApiErrorCode =
  | "unreachable"
  | "timeout_read"
  | "timeout_write"
  | "storage_blocked"
  | "session_expired"
  | "sign_in_required"
  | "server_unreachable"
  | "server_timeout_read"
  | "server_timeout_write"
  | "server_misconfigured"
  | "request_failed";

const PROXY_ERROR_CODES = new Set<string>([
  "server_unreachable",
  "server_timeout_read",
  "server_timeout_write",
  "server_misconfigured",
]);

// The backend's AppProxyOnlyMiddleware answers 403 with this detail when the
// proxy secret is missing or wrong. That is a server set-up problem, not a
// refused account, so it must never sign anyone out.
const PROXY_SECRET_REJECTED_DETAIL = "Direct API access is not allowed.";

const CONNECT_ERROR_MESSAGE = "Cannot connect to the ForexAI backend.";
const READ_TIMEOUT_MESSAGE =
  "The server is waking up or slow to respond. Please try again in a moment.";
const WRITE_TIMEOUT_MESSAGE =
  "The server did not respond in time. Your change may still have been saved, so check before trying again.";
const STORAGE_BLOCKED_MESSAGE =
  "This browser is blocking site storage, so you cannot stay signed in. Allow cookies and site data for this site, then try again.";
const SESSION_EXPIRED_MESSAGE = "Your session has expired.";

let refreshPromise: Promise<ApiSession> | null = null;

type ValidationIssue = { msg?: string };
type ErrorBody = { detail?: string | ValidationIssue[]; code?: unknown };

export class ForexApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly code?: ApiErrorCode,
  ) {
    super(message);
    this.name = "ForexApiError";
  }
}

/**
 * The text to show for a failed request, in the current language. An error
 * with a code gets its translated message; backend validation text (no code)
 * is shown as the server wrote it; anything else gets `fallback`, the
 * screen's own localized "could not ..." line.
 */
export function apiErrorText(
  error: unknown,
  t: (key: string) => string,
  fallback: string,
): string {
  if (!(error instanceof ForexApiError)) return fallback;
  if (error.code === "request_failed") return fallback;
  if (error.code) return t(`apiError.${error.code}`);
  return error.message || fallback;
}

function dispatchSessionChange() {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(API_SESSION_CHANGE_EVENT));
  window.dispatchEvent(new Event("forex-ai-session-change"));
}

// Browsers that block site data (for example Safari with "Block all
// cookies") throw a SecurityError on the first touch of localStorage. These
// helpers turn that into "nothing stored" so the providers at the root of the
// app keep rendering instead of crashing the whole tree.
function getStorage(area: "local" | "session" = "local"): Storage | null {
  if (typeof window === "undefined") return null;
  try {
    return area === "local" ? window.localStorage : window.sessionStorage;
  } catch {
    return null;
  }
}

export function safeGet(key: string): string | null {
  try {
    return getStorage()?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

export function safeSet(key: string, value: string): boolean {
  const storage = getStorage();
  if (!storage) return false;
  try {
    storage.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}

export function safeRemove(key: string) {
  try {
    getStorage()?.removeItem(key);
  } catch {
    // Storage is unavailable, so there is nothing to remove.
  }
}

function removeAppKeys(storage: Storage | null) {
  if (!storage) return;
  try {
    const keys: string[] = [];
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index);
      if (
        key &&
        key.startsWith(APP_STORAGE_PREFIX) &&
        key !== LANGUAGE_STORAGE_KEY
      ) {
        keys.push(key);
      }
    }
    for (const key of keys) storage.removeItem(key);
  } catch {
    // Storage is unavailable, so there is nothing to remove.
  }
}

export function readApiSession(): ApiSession | null {
  const raw = safeGet(API_SESSION_STORAGE_KEY);
  if (!raw) return null;

  try {
    const session = JSON.parse(raw) as ApiSession;
    if (!session?.user?.id || !session?.tokens?.access_token) {
      throw new Error("Invalid session");
    }
    return session;
  } catch {
    safeRemove(API_SESSION_STORAGE_KEY);
    return null;
  }
}

/** Returns false when the browser refused to store the session. */
export function saveApiSession(session: ApiSession): boolean {
  if (typeof window === "undefined") return false;
  const saved = safeSet(API_SESSION_STORAGE_KEY, JSON.stringify(session));
  dispatchSessionChange();
  return saved;
}

export function saveAuthResponse(response: AuthResponse) {
  const saved = saveApiSession({
    user: response.user,
    tokens: response.tokens,
    saved_at: new Date().toISOString(),
  });
  // Without stored tokens the next page would bounce straight back to the
  // login screen with no explanation, so say why instead.
  if (!saved) {
    throw new ForexApiError(0, STORAGE_BLOCKED_MESSAGE, "storage_blocked");
  }
}

export function updateStoredApiUser(user: ApiUser) {
  const session = readApiSession();
  if (!session) return;
  saveApiSession({ ...session, user, saved_at: new Date().toISOString() });
}

/**
 * Signs this browser out: removes the session and every other per-user key
 * the app keeps (support requests, trading settings, known and unread
 * executions, the selected account, legacy demo data). Only the language
 * preference is kept.
 */
export function clearApiSession() {
  if (typeof window === "undefined") return;
  removeAppKeys(getStorage("local"));
  removeAppKeys(getStorage("session"));
  dispatchSessionChange();
}

/**
 * True only when the server refused this session (expired, revoked,
 * suspended). A proxy-secret mismatch also answers 403, but it is a server
 * configuration error and must not sign the user out.
 */
export function isAuthFailure(error: unknown): error is ForexApiError {
  return (
    error instanceof ForexApiError &&
    (error.status === 401 || error.status === 403) &&
    error.code !== "server_misconfigured"
  );
}

function formatError(body: ErrorBody): string | null {
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) {
    const messages = body.detail.map((item) => item.msg).filter(Boolean);
    if (messages.length) return messages.join(" ");
  }
  return null;
}

function errorCodeOf(
  status: number,
  body: ErrorBody,
  detail: string | null,
): ApiErrorCode | undefined {
  if (typeof body.code === "string" && PROXY_ERROR_CODES.has(body.code)) {
    return body.code as ApiErrorCode;
  }
  // The proxy normally turns this into a 502 server_misconfigured already;
  // this covers a build that talks to the backend without the proxy.
  if (status === 403 && detail === PROXY_SECRET_REJECTED_DETAIL) {
    return "server_misconfigured";
  }
  return detail === null ? "request_failed" : undefined;
}

async function parseResponse<T>(response: Response): Promise<T> {
  if (response.status === 204) return undefined as T;
  const body = (await response.json().catch(() => ({}))) as ErrorBody & T;
  if (!response.ok) {
    const detail = formatError(body);
    throw new ForexApiError(
      response.status,
      detail ?? `Request failed with status ${response.status}.`,
      errorCodeOf(response.status, body, detail),
    );
  }
  return body;
}

// "read" requests are safe to repeat; "write" requests change data, so a
// timeout must not suggest that nothing happened. "refresh" is the session
// refresh, which must outlast the proxy (see REFRESH_TIMEOUT_MS) but loses
// nothing the user did, so it shows the read message.
type RequestKind = "read" | "write" | "refresh";

const REQUEST_TIMEOUTS: Record<
  RequestKind,
  { ms: number; message: string; code: ApiErrorCode }
> = {
  read: {
    ms: READ_TIMEOUT_MS,
    message: READ_TIMEOUT_MESSAGE,
    code: "timeout_read",
  },
  write: {
    ms: WRITE_TIMEOUT_MS,
    message: WRITE_TIMEOUT_MESSAGE,
    code: "timeout_write",
  },
  refresh: {
    ms: REFRESH_TIMEOUT_MS,
    message: READ_TIMEOUT_MESSAGE,
    code: "timeout_read",
  },
};

function requestKindOf(init: RequestInit): RequestKind {
  const method = (init.method ?? "GET").toUpperCase();
  return method === "GET" || method === "HEAD" ? "read" : "write";
}

/**
 * fetch() with a time limit. A timeout or a network failure becomes
 * ForexApiError(0). A caller that aborts through its own init.signal gets its
 * AbortError back unchanged.
 */
async function fetchWithTimeout(
  url: string,
  init: RequestInit,
  kind: RequestKind = requestKindOf(init),
): Promise<Response> {
  const timeout = REQUEST_TIMEOUTS[kind];

  const controller = new AbortController();
  const callerSignal = init.signal ?? undefined;
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeout.ms);
  const forwardAbort = () => controller.abort();
  if (callerSignal?.aborted) controller.abort();
  else callerSignal?.addEventListener("abort", forwardAbort, { once: true });

  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (error) {
    if (timedOut) throw new ForexApiError(0, timeout.message, timeout.code);
    if (callerSignal?.aborted) throw error;
    throw new ForexApiError(0, CONNECT_ERROR_MESSAGE, "unreachable");
  } finally {
    clearTimeout(timer);
    callerSignal?.removeEventListener("abort", forwardAbort);
  }
}

async function publicRequest<T>(
  path: string,
  init?: RequestInit,
  kind?: RequestKind,
): Promise<T> {
  const requestInit: RequestInit = {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
    credentials: "include",
    cache: "no-store",
  };
  const response = await fetchWithTimeout(
    `${API_BASE_URL}${path}`,
    requestInit,
    kind ?? requestKindOf(requestInit),
  );
  return parseResponse<T>(response);
}

function sessionExpiredError() {
  return new ForexApiError(401, SESSION_EXPIRED_MESSAGE, "session_expired");
}

// Best effort: revokes a refresh token this browser should no longer hold,
// and the answer deletes the refresh cookie. keepalive lets it finish even
// when the page navigates away (sign-out goes straight to /login), and the
// "refresh" time limit outlasts the proxy, so the cookie-clearing answer (the
// backend's or the proxy's own) always arrives. Never rejects.
function sendLogout(refreshToken: string | null | undefined): Promise<void> {
  return publicRequest<MessageResponse>(
    "/auth/logout",
    {
      method: "POST",
      body: JSON.stringify(refreshToken ? { refresh_token: refreshToken } : {}),
      keepalive: true,
    },
    "refresh",
  ).then(
    () => undefined,
    () => undefined,
  );
}

export async function refreshApiSession(): Promise<ApiSession> {
  const session = readApiSession();
  if (!session) throw sessionExpiredError();

  // Its own, longer time limit: aborting a refresh the server still completes
  // would leave this browser with a revoked token (see REFRESH_TIMEOUT_MS).
  const response = await publicRequest<AuthResponse>(
    "/auth/refresh",
    {
      method: "POST",
      body: JSON.stringify(
        session.tokens.refresh_token
          ? { refresh_token: session.tokens.refresh_token }
          : {},
      ),
    },
    "refresh",
  );

  // On a sleeping backend the refresh can take tens of seconds. If the user
  // signed out meanwhile (in this tab or another), or another account signed
  // in, saving this session would silently undo that. Drop it instead, and
  // after a sign-out revoke the refresh token the server just issued into
  // the shared cookie.
  const stored = readApiSession();
  if (!stored || stored.user.id !== session.user.id) {
    if (!stored) void sendLogout(response.tokens.refresh_token);
    throw sessionExpiredError();
  }

  const nextSession: ApiSession = {
    user: response.user,
    tokens: response.tokens,
    saved_at: new Date().toISOString(),
  };
  saveApiSession(nextSession);
  return nextSession;
}

/** One refresh at a time per tab: concurrent callers share the same result. */
export async function getRefreshedSession() {
  if (!refreshPromise) {
    refreshPromise = refreshApiSession().finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

function readNewerSession(rejectedAccessToken: string, userId?: string) {
  const session = readApiSession();
  return session &&
    session.tokens.access_token !== rejectedAccessToken &&
    (userId === undefined || session.user.id === userId)
    ? session
    : null;
}

/**
 * Returns a session to retry with after the server rejected
 * `rejectedAccessToken` with 401.
 *
 * The stored session is cleared (signing the user out) only when the refresh
 * itself is refused with 401 or 403 and no other tab has saved a newer
 * session meanwhile. A network error, timeout, 429 or 5xx during the refresh
 * is thrown with the session left in place, so a backend hiccup never signs
 * anyone out.
 */
export async function refreshAfterUnauthorized(
  rejectedAccessToken: string,
  userId?: string,
): Promise<ApiSession> {
  // An earlier refresh, in this tab or another one, may already have saved
  // a new token; reuse it rather than spending the refresh token again.
  // Another user's session is never reused for this user's request.
  const alreadyRefreshed = readNewerSession(rejectedAccessToken, userId);
  if (alreadyRefreshed) return alreadyRefreshed;

  try {
    return await getRefreshedSession();
  } catch (error) {
    if (!isAuthFailure(error)) throw error;

    // Refresh tokens are single use and every tab shares the same cookie,
    // so this refusal can mean another tab won the race. Its new session
    // may land a moment later.
    let sibling = readNewerSession(rejectedAccessToken, userId);
    if (!sibling && error.status === 401) {
      await new Promise((resolve) =>
        setTimeout(resolve, SIBLING_REFRESH_GRACE_MS),
      );
      sibling = readNewerSession(rejectedAccessToken, userId);
    }
    if (sibling) return sibling;

    clearApiSession();
    throw error;
  }
}

function authorizedInit(
  init: RequestInit | undefined,
  accessToken: string,
): RequestInit {
  return {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${accessToken}`,
      ...init?.headers,
    },
    credentials: "include",
    cache: "no-store",
  };
}

export async function apiRequest<T>(
  path: string,
  init?: RequestInit,
  allowRefresh = true,
): Promise<T> {
  const session = readApiSession();
  if (!session) {
    throw new ForexApiError(
      401,
      "Please sign in to continue.",
      "sign_in_required",
    );
  }

  const url = `${API_BASE_URL}${path}`;
  const response = await fetchWithTimeout(
    url,
    authorizedInit(init, session.tokens.access_token),
  );

  if (response.status !== 401 || !allowRefresh) {
    return parseResponse<T>(response);
  }

  // Only the refresh step may end the session. Whatever the retried
  // request returns, data or error, goes back to the caller untouched.
  const refreshed = await refreshAfterUnauthorized(
    session.tokens.access_token,
    session.user.id,
  );
  const retry = await fetchWithTimeout(
    url,
    authorizedInit(init, refreshed.tokens.access_token),
  );
  return parseResponse<T>(retry);
}

export function registerAccount(input: {
  full_name: string;
  email: string;
  password: string;
}) {
  return publicRequest<AuthResponse>("/auth/register", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function loginAccount(input: { email: string; password: string }) {
  // Safe to repeat after a timeout, so it gets the read timeout and message.
  return publicRequest<AuthResponse>(
    "/auth/login",
    {
      method: "POST",
      body: JSON.stringify(input),
    },
    "read",
  );
}

/**
 * Signs this browser out. The local session is cleared at once, before any
 * network call, so closing the app right after tapping "Sign out" never
 * leaves the user signed in. The server-side revoke, whose answer also
 * deletes the HttpOnly refresh cookie, then runs in the background; the
 * returned promise settles when it is done and never rejects.
 */
export function logoutAccount(): Promise<void> {
  const refreshToken = readApiSession()?.tokens.refresh_token;
  clearApiSession();
  // Sent even without a stored session: the refresh cookie may still be set.
  return sendLogout(refreshToken);
}


export type MT5Position = {
  ticket: number;
  identifier: number | null;
  magic: number | null;
  reason: number | null;

  symbol: string;
  side: string;
  volume: number;

  entry_price: number;
  current_price: number;
  stop_loss: number | null;
  take_profit: number | null;

  profit: number;
  swap: number;

  comment: string | null;
  external_id: string | null;

  opened_at: string;
  broker_updated_at: string | null;
  captured_at: string;
};

export type MT5PositionListResponse = {
  account_id: string;
  connection_status: ConnectionStatus;
  last_synced_at: string | null;
  positions: MT5Position[];
  count: number;
};

export function getMt5Positions(
  accountId: string,
) {
  return apiRequest<MT5PositionListResponse>(
    `/mt5-accounts/${accountId}/positions`,
  );
}


export type MT5ClosedTrade = {
  position_id: number;
  symbol: string;
  side: string;

  volume: number;

  average_entry_price: number;
  average_exit_price: number;

  opened_at: string;
  closed_at: string;

  gross_profit: number;
  commission: number;
  swap: number;
  fee: number;
  net_profit: number;

  deal_tickets: number[];
  close_deal_tickets: number[];

  // AI learning-sample enrichment - optional, only present once the
  // runner has produced a matching learning sample for this ticket.
  strategy: string | null;
  stop_loss: number | null;
  take_profit: number | null;
  risk_percent: number | null;
  entry_reason: string | null;

  why_win: string | null;
  why_loss: string | null;
  exit_reason: string | null;
  ai_lesson: string | null;

  management_actions: Array<{
    action: string;
    at: string;
    progress_percent?: number;
    peak_progress_percent?: number;
  }> | null;
};

export type MT5ClosedTradeListResponse = {
  account_id: string;
  connection_status: ConnectionStatus;
  last_synced_at: string | null;

  trades: MT5ClosedTrade[];
  count: number;
};

export function getMt5ClosedTrades(
  accountId: string,
) {
  return apiRequest<MT5ClosedTradeListResponse>(
    `/mt5-accounts/${accountId}/history/trades`,
  );
}


export type MT5TradeAnalytics = {
  account_id: string;
  connection_status: ConnectionStatus;
  last_synced_at: string | null;

  total_trades: number;

  wins: number;
  losses: number;
  break_even: number;

  win_rate: number | null;

  net_profit: number;

  winning_profit: number;
  losing_profit: number;

  average_win: number | null;
  average_loss: number | null;

  profit_factor: number | null;

  commission: number;
  swap: number;
  fee: number;
  trading_costs: number;

  starting_balance: number | null;
  ending_balance: number | null;
  maximum_drawdown: number;
  maximum_drawdown_percent: number | null;

  balance_curve: Array<{
    timestamp: string;
    balance: number;
    net_profit: number | null;
    trade_count: number;
  }>;

  daily_performance: Array<{
    date: string;
    net_profit: number;
    trades: number;
    wins: number;
    losses: number;
    ending_balance: number | null;
  }>;
};

export function getMt5TradeAnalytics(
  accountId: string,
) {
  return apiRequest<MT5TradeAnalytics>(
    `/mt5-accounts/${accountId}/analytics/trades`,
  );
}
