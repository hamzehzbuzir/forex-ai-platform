"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  API_SESSION_CHANGE_EVENT,
  apiRequest,
  clearApiSession,
  logoutAccount,
  readApiSession,
  updateStoredApiUser,
  type ApiUser,
} from "@/lib/forex-api";

type AuthContextValue = {
  user: ApiUser | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  refreshUser: () => Promise<ApiUser | null>;
  signOut: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<ApiUser | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const refreshUser = useCallback(async () => {
    const session = readApiSession();
    if (!session) {
      setUser(null);
      setIsLoading(false);
      return null;
    }

    try {
      const freshUser = await apiRequest<ApiUser>("/users/me");
      updateStoredApiUser(freshUser);
      setUser(freshUser);
      return freshUser;
    } catch {
      clearApiSession();
      setUser(null);
      return null;
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshUser();

    const handleSessionChange = () => {
      const session = readApiSession();
      setUser(session?.user ?? null);
      setIsLoading(false);
    };

    window.addEventListener(API_SESSION_CHANGE_EVENT, handleSessionChange);
    window.addEventListener("storage", handleSessionChange);
    return () => {
      window.removeEventListener(API_SESSION_CHANGE_EVENT, handleSessionChange);
      window.removeEventListener("storage", handleSessionChange);
    };
  }, [refreshUser]);

  const signOut = useCallback(async () => {
    await logoutAccount();
    setUser(null);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      isLoading,
      isAuthenticated: Boolean(user),
      refreshUser,
      signOut,
    }),
    [user, isLoading, refreshUser, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider.");
  return context;
}
