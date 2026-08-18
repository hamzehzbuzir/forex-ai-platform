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

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "/api/v1";

let refreshPromise: Promise<ApiSession> | null = null;

type ValidationIssue = { msg?: string };
type ErrorBody = { detail?: string | ValidationIssue[] };

export class ForexApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
    this.name = "ForexApiError";
  }
}

function dispatchSessionChange() {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(API_SESSION_CHANGE_EVENT));
  window.dispatchEvent(new Event("forex-ai-session-change"));
}

export function readApiSession(): ApiSession | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(API_SESSION_STORAGE_KEY);
  if (!raw) return null;

  try {
    const session = JSON.parse(raw) as ApiSession;
    if (!session?.user?.id || !session?.tokens?.access_token) {
      throw new Error("Invalid session");
    }
    return session;
  } catch {
    window.localStorage.removeItem(API_SESSION_STORAGE_KEY);
    return null;
  }
}

export function saveApiSession(session: ApiSession) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(API_SESSION_STORAGE_KEY, JSON.stringify(session));
  dispatchSessionChange();
}

export function saveAuthResponse(response: AuthResponse) {
  saveApiSession({
    user: response.user,
    tokens: response.tokens,
    saved_at: new Date().toISOString(),
  });
}

export function updateStoredApiUser(user: ApiUser) {
  const session = readApiSession();
  if (!session) return;
  saveApiSession({ ...session, user, saved_at: new Date().toISOString() });
}

export function clearApiSession() {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(API_SESSION_STORAGE_KEY);
  window.localStorage.removeItem("forex-ai-demo-session");
  window.sessionStorage.removeItem("forex-ai-demo-session");
  window.localStorage.removeItem("forex-ai-current-user");
  dispatchSessionChange();
}

function formatError(body: ErrorBody, fallback: string) {
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) {
    const messages = body.detail.map((item) => item.msg).filter(Boolean);
    if (messages.length) return messages.join(" ");
  }
  return fallback;
}

async function parseResponse<T>(response: Response): Promise<T> {
  if (response.status === 204) return undefined as T;
  const body = (await response.json().catch(() => ({}))) as ErrorBody & T;
  if (!response.ok) {
    throw new ForexApiError(
      response.status,
      formatError(body, `Request failed with status ${response.status}.`),
    );
  }
  return body;
}

async function publicRequest<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
      credentials: "include",
      cache: "no-store",
    });
  } catch {
    throw new ForexApiError(
      0,
      "Cannot connect to the ForexAI backend.",
    );
  }
  return parseResponse<T>(response);
}

export async function refreshApiSession(): Promise<ApiSession> {
  const session = readApiSession();
  if (!session) throw new ForexApiError(401, "Your session has expired.");

  const response = await publicRequest<AuthResponse>("/auth/refresh", {
    method: "POST",
    body: JSON.stringify(
      session.tokens.refresh_token
        ? { refresh_token: session.tokens.refresh_token }
        : {},
    ),
  });

  const nextSession: ApiSession = {
    user: response.user,
    tokens: response.tokens,
    saved_at: new Date().toISOString(),
  };
  saveApiSession(nextSession);
  return nextSession;
}

async function getRefreshedSession() {
  if (!refreshPromise) {
    refreshPromise = refreshApiSession().finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

export async function apiRequest<T>(
  path: string,
  init?: RequestInit,
  allowRefresh = true,
): Promise<T> {
  const session = readApiSession();
  if (!session) throw new ForexApiError(401, "Please sign in to continue.");

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${session.tokens.access_token}`,
        ...init?.headers,
      },
      credentials: "include",
      cache: "no-store",
    });
  } catch {
    throw new ForexApiError(0, "Cannot connect to the ForexAI backend.");
  }

  if (response.status === 401 && allowRefresh) {
    try {
      const refreshed = await getRefreshedSession();
      const retry = await fetch(`${API_BASE_URL}${path}`, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${refreshed.tokens.access_token}`,
          ...init?.headers,
        },
        credentials: "include",
        cache: "no-store",
      });
      return parseResponse<T>(retry);
    } catch (error) {
      clearApiSession();
      throw error;
    }
  }

  return parseResponse<T>(response);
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
  return publicRequest<AuthResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function logoutAccount() {
  const session = readApiSession();
  if (session) {
    try {
      await publicRequest<MessageResponse>("/auth/logout", {
        method: "POST",
        body: JSON.stringify(
          session.tokens.refresh_token
            ? { refresh_token: session.tokens.refresh_token }
            : {},
        ),
      });
    } catch {
      // Local sign-out still succeeds if the API is temporarily unavailable.
    }
  }
  clearApiSession();
}

export function getPlanLabel(plan: SubscriptionPlan) {
  if (plan === "ULTIMATE") return "Ultimate Trader";
  if (plan === "PRO") return "Pro Trader";
  return "Starter";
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
