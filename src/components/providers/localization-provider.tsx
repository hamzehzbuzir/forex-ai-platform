"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import {
  AUTO_LOCALE,
  getDirection,
  resolveLocale,
} from "@/lib/localization";

import {
  LANGUAGE_STORAGE_KEY,
  safeGet,
  safeSet,
} from "@/lib/forex-api";
import { translate } from "@/lib/translations";

type Direction = "rtl" | "ltr";

type LocalizationContextValue = {
  languagePreference: string;
  locale: string;
  direction: Direction;

  setLanguagePreference: (language: string) => void;

  t: (key: string) => string;
};

const LocalizationContext =
  createContext<LocalizationContextValue | null>(null);

export function LocalizationProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const [languagePreference, setLanguagePreferenceState] =
    useState<string>(AUTO_LOCALE);

  const [locale, setLocale] = useState("en-US");

  useEffect(() => {
    const savedLanguage =
      safeGet(LANGUAGE_STORAGE_KEY) ||
      AUTO_LOCALE;

    setLanguagePreferenceState(savedLanguage);

    const resolved = resolveLocale(savedLanguage);
    setLocale(resolved);
  }, []);

  useEffect(() => {
    const applyLocale = () => {
      const resolved = resolveLocale(languagePreference);

      setLocale(resolved);
      document.documentElement.lang = resolved;
      document.documentElement.dir = getDirection(resolved);
    };

    applyLocale();

    if (languagePreference.toLowerCase() !== AUTO_LOCALE) {
      return;
    }

    const handleDeviceLanguageChange = () => applyLocale();
    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") {
        applyLocale();
      }
    };

    window.addEventListener("languagechange", handleDeviceLanguageChange);
    window.addEventListener("focus", handleDeviceLanguageChange);
    document.addEventListener("visibilitychange", handleVisibilityChange);

    return () => {
      window.removeEventListener("languagechange", handleDeviceLanguageChange);
      window.removeEventListener("focus", handleDeviceLanguageChange);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [languagePreference]);

  const setLanguagePreference = useCallback(
    (language: string) => {
      const value =
        language || AUTO_LOCALE;

      safeSet(
        LANGUAGE_STORAGE_KEY,
        value
      );

      setLanguagePreferenceState(value);
    },
    []
  );

  const direction = useMemo(
    () => getDirection(locale),
    [locale]
  );

  const t = useCallback(
    (key: string) => translate(locale, key),
    [locale]
  );

  const value = useMemo(
    () => ({
      languagePreference,
      locale,
      direction,
      setLanguagePreference,
      t,
    }),
    [
      languagePreference,
      locale,
      direction,
      setLanguagePreference,
      t,
    ]
  );

  return (
    <LocalizationContext.Provider value={value}>
      {children}
    </LocalizationContext.Provider>
  );
}

export function useLocalization() {
  const context =
    useContext(LocalizationContext);

  if (!context) {
    throw new Error(
      "useLocalization must be used inside LocalizationProvider"
    );
  }

  return context;
}
