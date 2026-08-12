export const DEFAULT_LOCALE = "en-US";
export const AUTO_LOCALE = "auto";

const RTL_LANGUAGES = new Set([
  "ar", // Arabic
  "fa", // Persian
  "he", // Hebrew
  "ur", // Urdu
  "ps", // Pashto
  "sd", // Sindhi
  "ug", // Uyghur
  "yi", // Yiddish
]);

export function normalizeLocale(locale: string): string {
  const value = locale.trim().replace(/_/g, "-");

  if (!value || value.toLowerCase() === AUTO_LOCALE) {
    return AUTO_LOCALE;
  }

  try {
    return new Intl.Locale(value).toString();
  } catch {
    return DEFAULT_LOCALE;
  }
}

export function getDeviceLocale(): string {
  if (typeof navigator === "undefined") {
    return DEFAULT_LOCALE;
  }

  const locale =
    navigator.languages?.[0] ||
    navigator.language ||
    DEFAULT_LOCALE;

  return normalizeLocale(locale);
}

export function resolveLocale(
  userLanguage?: string | null
): string {
  if (
    !userLanguage ||
    userLanguage.toLowerCase() === AUTO_LOCALE
  ) {
    return getDeviceLocale();
  }

  return normalizeLocale(userLanguage);
}

export function getLanguageCode(locale: string): string {
  try {
    return new Intl.Locale(locale).language.toLowerCase();
  } catch {
    return "en";
  }
}

export function getDirection(
  locale: string
): "rtl" | "ltr" {
  const language = getLanguageCode(locale);

  return RTL_LANGUAGES.has(language)
    ? "rtl"
    : "ltr";
}
