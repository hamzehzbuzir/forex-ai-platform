"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  API_SESSION_CHANGE_EVENT,
  API_SESSION_STORAGE_KEY,
  ForexApiError,
  apiRequest,
  clearApiSession,
  isAuthFailure,
  logoutAccount,
  readApiSession,
  updateStoredApiUser,
  type ApiUser,
} from "@/lib/forex-api";
import { dispatchRealtimeResync } from "@/lib/realtime";

type AuthContextValue = {
  user: ApiUser | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  /**
   * Set while the backend cannot be reached (network error, timeout, 429 or
   * 5xx). The user stays signed in on the cached session, the provider keeps
   * retrying with a growing delay, and `retry` checks again right away.
   */
  connectionError: string | null;
  refreshUser: () => Promise<ApiUser | null>;
  retry: () => Promise<void>;
  signOut: () => Promise<void>;
};

type ConnectionIssue = {
  message: string;
  failures: number;
};

const RETRY_BASE_DELAY_MS = 2_000;
const RETRY_MAX_DELAY_MS = 30_000;

const AuthContext = createContext<AuthContextValue | null>(null);

// The backend bumps updated_at on every change to the user row, so equal id
// and updated_at mean the same user data.
function isSameUserVersion(a: ApiUser | null, b: ApiUser | null) {
  if (a === b) return true;
  if (!a || !b) return false;
  return a.id === b.id && a.updated_at === b.updated_at;
}

function connectionErrorMessage(error: unknown) {
  return error instanceof ForexApiError && error.message
    ? error.message
    : "Cannot connect to the ForexAI backend.";
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<ApiUser | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [connectionIssue, setConnectionIssue] =
    useState<ConnectionIssue | null>(null);

  const failuresRef = useRef(0);
  const requestSeqRef = useRef(0);

  // Adopt the stored session's user, but keep the current object when the
  // user has not changed, so effects keyed on `user` (account loading,
  // profile forms) do not re-run on every token refresh or storage write.
  const syncUserFromStorage = useCallback(() => {
    const storedUser = readApiSession()?.user ?? null;
    setUser((current) =>
      isSameUserVersion(current, storedUser) ? current : storedUser,
    );
    return storedUser;
  }, []);

  // Returns true when the provider was in the disconnected state.
  const clearConnectionIssue = useCallback(() => {
    const wasDisconnected = failuresRef.current > 0;
    failuresRef.current = 0;
    setConnectionIssue(null);
    return wasDisconnected;
  }, []);

  const refreshUser = useCallback(async () => {
    const session = readApiSession();
    if (!session) {
      clearConnectionIssue();
      setUser(null);
      setIsLoading(false);
      return null;
    }

    const requestSeq = ++requestSeqRef.current;

    try {
      const freshUser = await apiRequest<ApiUser>("/users/me");
      const stored = readApiSession();
      if (
        stored &&
        stored.user.id === freshUser.id &&
        !isSameUserVersion(stored.user, freshUser)
      ) {
        updateStoredApiUser(freshUser);
      }
      const storedUser = syncUserFromStorage();

      if (requestSeq === requestSeqRef.current && clearConnectionIssue()) {
        // The backend answers again: let every page reload what it missed.
        dispatchRealtimeResync();
      }
      return storedUser;
    } catch (error) {
      if (isAuthFailure(error)) {
        // The server refused this session (expired, revoked, suspended).
        clearApiSession();
        clearConnectionIssue();
        setUser(null);
        return null;
      }

      // Network error, timeout, rate limit or server error: the session may
      // well still be valid, so stay signed in on the cached user and retry.
      const cachedUser = syncUserFromStorage();
      if (requestSeq === requestSeqRef.current) {
        failuresRef.current += 1;
        setConnectionIssue({
          message: connectionErrorMessage(error),
          failures: failuresRef.current,
        });
      }
      return cachedUser;
    } finally {
      setIsLoading(false);
    }
  }, [clearConnectionIssue, syncUserFromStorage]);

  // Before the first paint: show the app at once from the cached session
  // instead of a full-screen loader on every page load, and confirm the
  // session with the server in the background.
  useLayoutEffect(() => {
    if (syncUserFromStorage()) {
      setIsLoading(false);
    }
    void refreshUser();
  }, [refreshUser, syncUserFromStorage]);

  useEffect(() => {
    const handleSessionChange = () => {
      if (!syncUserFromStorage()) {
        clearConnectionIssue();
      }
      setIsLoading(false);
    };

    const handleStorage = (event: StorageEvent) => {
      // Other tabs write plenty of unrelated keys. A null key means the
      // whole storage area was cleared.
      if (event.key !== null && event.key !== API_SESSION_STORAGE_KEY) {
        return;
      }
      handleSessionChange();
    };

    window.addEventListener(API_SESSION_CHANGE_EVENT, handleSessionChange);
    window.addEventListener("storage", handleStorage);
    return () => {
      window.removeEventListener(API_SESSION_CHANGE_EVENT, handleSessionChange);
      window.removeEventListener("storage", handleStorage);
    };
  }, [clearConnectionIssue, syncUserFromStorage]);

  // While disconnected, retry with a growing delay, and at once when the
  // network comes back or the app returns to the foreground.
  useEffect(() => {
    if (!connectionIssue) return;

    const retryNow = () => {
      void refreshUser();
    };
    const delay = Math.min(
      RETRY_MAX_DELAY_MS,
      RETRY_BASE_DELAY_MS * 2 ** (connectionIssue.failures - 1),
    );
    const timer = window.setTimeout(() => {
      // A hidden tab waits for visibilitychange instead of polling.
      if (document.visibilityState !== "hidden") retryNow();
    }, delay);
    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") retryNow();
    };

    window.addEventListener("online", retryNow);
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("online", retryNow);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [connectionIssue, refreshUser]);

  const retry = useCallback(async () => {
    await refreshUser();
  }, [refreshUser]);

  const signOut = useCallback(async () => {
    await logoutAccount();
    clearConnectionIssue();
    setUser(null);
  }, [clearConnectionIssue]);

  const connectionError = connectionIssue?.message ?? null;

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      isLoading,
      isAuthenticated: Boolean(user),
      connectionError,
      refreshUser,
      retry,
      signOut,
    }),
    [user, isLoading, connectionError, refreshUser, retry, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider.");
  return context;
}
