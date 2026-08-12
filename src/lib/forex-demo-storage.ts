export type SubscriptionPlan = "STARTER" | "PRO" | "ULTIMATE";
export type UserStatus = "ACTIVE" | "SUSPENDED" | "EXPIRED";
export type TradingMode = "DEMO" | "LIVE";
export type ConnectionStatus = "CONNECTED" | "DISCONNECTED";

export type CurrentUser = {
  userId: string;
  fullName: string;
  email: string;
  plan: SubscriptionPlan;
  accountLimit: number;
  status: UserStatus;
};

export type RegisteredUser = {
  id: string;
  fullName: string;
  email: string;
  password: string;
  plan: SubscriptionPlan;
  accountLimit: number;
  status: UserStatus;
  createdAt: string;
};

export type DemoSession = CurrentUser & {
  loggedInAt: string;
  rememberMe: boolean;
};

export type SavedTradingAccount = {
  id: string;
  accountName: string;
  brokerName: string;
  serverName: string;
  accountNumber: string;
  tradingMode: TradingMode;
  status: ConnectionStatus;
  createdAt: string;
  lastConnectedAt?: string;
};

export type ProfileData = {
  phone: string;
  country: string;
  timeZone: string;
  language: "English" | "Arabic";
};

export type ProfilePreferences = {
  language: "English" | "Arabic";
  timeZone: string;
  appearance: "DARK" | "SYSTEM";
  emailNotifications: boolean;
  pushNotifications: boolean;
  tradeNotifications: boolean;
  riskNotifications: boolean;
  weeklyReport: boolean;
  twoFactorEnabled: boolean;
};

export type SupportRequest = {
  id: string;
  userId: string;
  category: string;
  subject: string;
  message: string;
  status: "OPEN";
  createdAt: string;
};

export const CURRENT_USER_STORAGE_KEY = "forex-ai-current-user";
export const REGISTERED_USERS_STORAGE_KEY = "forex-ai-demo-users";
export const SESSION_STORAGE_KEY = "forex-ai-demo-session";
export const ACCOUNTS_STORAGE_KEY = "forex-ai-trading-accounts";
export const SETTINGS_STORAGE_KEY = "forex-ai-settings";
export const PROFILE_STORAGE_KEY = "forex-ai-profile";
export const PREFERENCES_STORAGE_KEY = "forex-ai-profile-preferences";
export const SUPPORT_STORAGE_KEY = "forex-ai-support-requests";
export const CONNECTION_STORAGE_KEY = "forex-ai-connected";

export const ACCOUNT_LIMITS: Record<SubscriptionPlan, number> = {
  STARTER: 1,
  PRO: 2,
  ULTIMATE: 5,
};

export function normalizePlan(plan: unknown): SubscriptionPlan {
  if (plan === "PRO" || plan === "ULTIMATE") {
    return plan;
  }

  return "STARTER";
}

export function getPlanLabel(plan: SubscriptionPlan) {
  if (plan === "ULTIMATE") {
    return "Ultimate Trader";
  }

  if (plan === "PRO") {
    return "Pro Trader";
  }

  return "Starter";
}

export function getUserStorageKey(baseKey: string, userId: string) {
  return `${baseKey}:${userId}`;
}

export function createDemoId(prefix = "item") {
  if (
    typeof crypto !== "undefined" &&
    "randomUUID" in crypto
  ) {
    return crypto.randomUUID();
  }

  return `${prefix}-${Date.now()}-${Math.random()
    .toString(16)
    .slice(2)}`;
}

function parseJson<Value>(
  value: string | null,
  fallback: Value,
): Value {
  if (!value) {
    return fallback;
  }

  try {
    return JSON.parse(value) as Value;
  } catch {
    return fallback;
  }
}

export function getRegisteredUsers(): RegisteredUser[] {
  const parsedUsers = parseJson<RegisteredUser[]>(
    window.localStorage.getItem(
      REGISTERED_USERS_STORAGE_KEY,
    ),
    [],
  );

  return Array.isArray(parsedUsers) ? parsedUsers : [];
}

export function saveRegisteredUsers(
  users: RegisteredUser[],
) {
  window.localStorage.setItem(
    REGISTERED_USERS_STORAGE_KEY,
    JSON.stringify(users),
  );
}

export function getActiveSession(): DemoSession | null {
  const sessionValue =
    window.localStorage.getItem(SESSION_STORAGE_KEY) ??
    window.sessionStorage.getItem(SESSION_STORAGE_KEY);

  if (!sessionValue) {
    return null;
  }

  return parseJson<DemoSession | null>(sessionValue, null);
}

export function getCurrentUser(): CurrentUser | null {
  const storedCurrentUser =
    window.localStorage.getItem(
      CURRENT_USER_STORAGE_KEY,
    );

  const parsedCurrentUser = parseJson<CurrentUser | null>(
    storedCurrentUser,
    null,
  );

  const sourceUser =
    parsedCurrentUser ?? getActiveSession();

  if (!sourceUser?.userId || !sourceUser?.email) {
    return null;
  }

  const normalizedPlan = normalizePlan(sourceUser.plan);

  return {
    userId: sourceUser.userId,
    fullName: sourceUser.fullName || "ForexAI User",
    email: sourceUser.email,
    plan: normalizedPlan,
    accountLimit: ACCOUNT_LIMITS[normalizedPlan],
    status: sourceUser.status ?? "ACTIVE",
  };
}

export function updateCurrentUser(
  updatedUser: CurrentUser,
) {
  const normalizedPlan = normalizePlan(updatedUser.plan);

  const normalizedUser: CurrentUser = {
    ...updatedUser,
    plan: normalizedPlan,
    accountLimit: ACCOUNT_LIMITS[normalizedPlan],
  };

  window.localStorage.setItem(
    CURRENT_USER_STORAGE_KEY,
    JSON.stringify(normalizedUser),
  );

  const registeredUsers = getRegisteredUsers();

  const nextUsers = registeredUsers.map((user) =>
    user.id === normalizedUser.userId
      ? {
          ...user,
          fullName: normalizedUser.fullName,
          email: normalizedUser.email,
          plan: normalizedUser.plan,
          accountLimit: normalizedUser.accountLimit,
          status: normalizedUser.status,
        }
      : user,
  );

  saveRegisteredUsers(nextUsers);

  const localSession =
    window.localStorage.getItem(SESSION_STORAGE_KEY);

  const temporarySession =
    window.sessionStorage.getItem(SESSION_STORAGE_KEY);

  const sessionValue = localSession ?? temporarySession;

  if (sessionValue) {
    const parsedSession = parseJson<DemoSession | null>(
      sessionValue,
      null,
    );

    if (parsedSession) {
      const updatedSession: DemoSession = {
        ...parsedSession,
        ...normalizedUser,
      };

      if (localSession) {
        window.localStorage.setItem(
          SESSION_STORAGE_KEY,
          JSON.stringify(updatedSession),
        );
      } else {
        window.sessionStorage.setItem(
          SESSION_STORAGE_KEY,
          JSON.stringify(updatedSession),
        );
      }
    }
  }

  window.dispatchEvent(
    new Event("forex-ai-session-change"),
  );

  return normalizedUser;
}

export function getTradingAccounts(
  userId: string,
): SavedTradingAccount[] {
  const key = getUserStorageKey(
    ACCOUNTS_STORAGE_KEY,
    userId,
  );

  const accounts = parseJson<SavedTradingAccount[]>(
    window.localStorage.getItem(key),
    [],
  );

  return Array.isArray(accounts) ? accounts : [];
}

function getBrowserTimeZone() {
  try {
    return (
      Intl.DateTimeFormat().resolvedOptions().timeZone ||
      "UTC"
    );
  } catch {
    return "UTC";
  }
}

export function getProfileData(
  userId: string,
): ProfileData {
  const defaults: ProfileData = {
    phone: "",
    country: "",
    timeZone: getBrowserTimeZone(),
    language: "English",
  };

  return {
    ...defaults,
    ...parseJson<Partial<ProfileData>>(
      window.localStorage.getItem(
        getUserStorageKey(PROFILE_STORAGE_KEY, userId),
      ),
      {},
    ),
  };
}

export function saveProfileData(
  userId: string,
  profile: ProfileData,
) {
  window.localStorage.setItem(
    getUserStorageKey(PROFILE_STORAGE_KEY, userId),
    JSON.stringify(profile),
  );
}

export function getProfilePreferences(
  userId: string,
): ProfilePreferences {
  const defaults: ProfilePreferences = {
    language: "English",
    timeZone: getBrowserTimeZone(),
    appearance: "DARK",
    emailNotifications: true,
    pushNotifications: true,
    tradeNotifications: true,
    riskNotifications: true,
    weeklyReport: true,
    twoFactorEnabled: false,
  };

  return {
    ...defaults,
    ...parseJson<Partial<ProfilePreferences>>(
      window.localStorage.getItem(
        getUserStorageKey(
          PREFERENCES_STORAGE_KEY,
          userId,
        ),
      ),
      {},
    ),
  };
}

export function saveProfilePreferences(
  userId: string,
  preferences: ProfilePreferences,
) {
  window.localStorage.setItem(
    getUserStorageKey(
      PREFERENCES_STORAGE_KEY,
      userId,
    ),
    JSON.stringify(preferences),
  );
}

export function getSupportRequests(
  userId: string,
): SupportRequest[] {
  const requests = parseJson<SupportRequest[]>(
    window.localStorage.getItem(
      getUserStorageKey(SUPPORT_STORAGE_KEY, userId),
    ),
    [],
  );

  return Array.isArray(requests) ? requests : [];
}

export function saveSupportRequests(
  userId: string,
  requests: SupportRequest[],
) {
  window.localStorage.setItem(
    getUserStorageKey(SUPPORT_STORAGE_KEY, userId),
    JSON.stringify(requests),
  );
}

export function clearCurrentSession() {
  window.localStorage.removeItem(SESSION_STORAGE_KEY);
  window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
  window.localStorage.removeItem(
    CURRENT_USER_STORAGE_KEY,
  );
  window.localStorage.removeItem(CONNECTION_STORAGE_KEY);

  window.dispatchEvent(
    new Event("forex-ai-session-change"),
  );

  window.dispatchEvent(
    new Event("forex-ai-connection-change"),
  );
}
