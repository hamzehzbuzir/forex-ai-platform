"use client";

import { useEffect, useState, type ReactNode } from "react";
import {
  Bell,
  Check,
  Globe2,
  Languages,
  Mail,
  Monitor,
  Moon,
  Save,
  ShieldAlert,
  Smartphone,
} from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useLocalization } from "@/components/providers/localization-provider";
import { useAuth } from "@/lib/auth-context";
import { ForexApiError, apiRequest, type ApiUser } from "@/lib/forex-api";

type LocalPreferences = {
  appearance: "DARK" | "SYSTEM";
  emailNotifications: boolean;
  pushNotifications: boolean;
  tradeNotifications: boolean;
  riskNotifications: boolean;
  weeklyReport: boolean;
};

const defaults: LocalPreferences = {
  appearance: "DARK",
  emailNotifications: true,
  pushNotifications: true,
  tradeNotifications: true,
  riskNotifications: true,
  weeklyReport: true,
};

export default function PreferencesPageClient() {
  const { user, refreshUser } = useAuth();
  const { locale, direction, setLanguagePreference, t } = useLocalization();
  const isArabic = locale.toLowerCase().startsWith("ar");
  const [language, setLanguage] = useState("auto");
  const [timezone, setTimezone] = useState("UTC");
  const [preferences, setPreferences] = useState<LocalPreferences>(defaults);
  const [message, setMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [isSaving, setIsSaving] = useState(false);

  useEffect(() => {
    if (!user) return;
    const savedLanguage =
      user.language === "English"
        ? "en-US"
        : user.language === "Arabic"
          ? "ar-JO"
          : user.language || "auto";
    setLanguage(savedLanguage);
    setTimezone(user.timezone);

    const key = `forex-ai-preferences:${user.id}`;
    const stored = window.localStorage.getItem(key);
    if (stored) {
      try {
        setPreferences({
          ...defaults,
          ...(JSON.parse(stored) as Partial<LocalPreferences>),
        });
      } catch {
        window.localStorage.removeItem(key);
      }
    }
  }, [user]);

  function updatePreference<Key extends keyof LocalPreferences>(
    key: Key,
    value: LocalPreferences[Key],
  ) {
    setPreferences((current) => ({ ...current, [key]: value }));
  }

  async function handleSave() {
    if (!user) return;
    setErrorMessage("");
    setMessage("");
    setIsSaving(true);

    try {
      await apiRequest<ApiUser>("/users/me", {
        method: "PATCH",
        body: JSON.stringify({ language, timezone }),
      });
      window.localStorage.setItem(
        `forex-ai-preferences:${user.id}`,
        JSON.stringify(preferences),
      );
      await refreshUser();
      setLanguagePreference(language);
      setMessage(isArabic ? "تم حفظ التفضيلات بنجاح" : "Preferences saved successfully");
      window.setTimeout(() => setMessage(""), 2500);
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : isArabic
            ? "تعذر حفظ التفضيلات."
            : "Could not save preferences.",
      );
    } finally {
      setIsSaving(false);
    }
  }

  if (!user) return null;

  return (
    <div dir={direction} className="pb-10">
      <ProfilePageHeader
        title={isArabic ? "التفضيلات" : "Preferences"}
        subtitle={
          isArabic
            ? "احفظ اللغة والمنطقة الزمنية وتفضيلات واجهة التطبيق."
            : "Save regional preferences to the backend and interface preferences locally."
        }
      />

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-2">
          <Globe2 size={19} className="text-[#00d9b5]" />
          <h2 className="font-bold">
            {isArabic ? "التفضيلات الإقليمية" : "Regional Preferences"}
          </h2>
        </div>
        <div className="mt-5 space-y-4">
          <label className="block">
            <span className="text-xs font-semibold text-[#b7c3d4]">
              {isArabic ? "اللغة" : "Language"}
            </span>
            <div className="relative mt-2">
              <Languages
                size={17}
                className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
              />
              <select
                value={language}
                onChange={(event) => {
                  const value = event.target.value;
                  setLanguage(value);
                  setLanguagePreference(value);
                }}
                className="h-12 w-full appearance-none rounded-xl border border-[#1d2c45] bg-[#091323] pl-11 pr-4 text-sm text-white outline-none focus:border-[#00d9b5]/60"
              >
                <option value="auto">{t("settings.deviceLanguage")}</option>
                <option value="en-US">English</option>
                <option value="ar-JO">العربية</option>
              </select>
            </div>
          </label>
          <label className="block">
            <span className="text-xs font-semibold text-[#b7c3d4]">
              {isArabic ? "المنطقة الزمنية" : "Time zone"}
            </span>
            <input
              value={timezone}
              onChange={(event) => setTimezone(event.target.value)}
              placeholder="Asia/Amman"
              className="mt-2 h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-4 text-sm text-white outline-none placeholder:text-[#55657d] focus:border-[#00d9b5]/60"
            />
          </label>
        </div>
      </section>

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-2">
          <Moon size={19} className="text-[#4f8cff]" />
          <h2 className="font-bold">{isArabic ? "المظهر" : "Appearance"}</h2>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-3">
          <AppearanceOption
            icon={<Moon size={20} />}
            label={isArabic ? "داكن" : "Dark"}
            selected={preferences.appearance === "DARK"}
            onClick={() => updatePreference("appearance", "DARK")}
          />
          <AppearanceOption
            icon={<Monitor size={20} />}
            label={isArabic ? "حسب الجهاز" : "System"}
            selected={preferences.appearance === "SYSTEM"}
            onClick={() => updatePreference("appearance", "SYSTEM")}
          />
        </div>
      </section>

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-2">
          <Bell size={19} className="text-[#ffad32]" />
          <h2 className="font-bold">{isArabic ? "الإشعارات" : "Notifications"}</h2>
        </div>
        <div className="mt-4 space-y-3">
          <PreferenceToggle
            icon={<Mail size={17} />}
            title={isArabic ? "إشعارات البريد الإلكتروني" : "Email notifications"}
            subtitle={isArabic ? "رسائل المنصة والحساب المهمة." : "Important platform and account messages."}
            enabled={preferences.emailNotifications}
            onToggle={() =>
              updatePreference("emailNotifications", !preferences.emailNotifications)
            }
          />
          <PreferenceToggle
            icon={<Smartphone size={17} />}
            title={isArabic ? "إشعارات الهاتف" : "Push notifications"}
            subtitle={isArabic ? "تنبيهات تصل إلى الأجهزة المدعومة." : "Alerts delivered to supported devices."}
            enabled={preferences.pushNotifications}
            onToggle={() =>
              updatePreference("pushNotifications", !preferences.pushNotifications)
            }
          />
          <PreferenceToggle
            icon={<Bell size={17} />}
            title={isArabic ? "إشعارات الصفقات" : "Trade notifications"}
            subtitle={isArabic ? "الإشارات والصفقات المفتوحة والمغلقة." : "Signals, opened trades, and closed trades."}
            enabled={preferences.tradeNotifications}
            onToggle={() =>
              updatePreference("tradeNotifications", !preferences.tradeNotifications)
            }
          />
          <PreferenceToggle
            icon={<ShieldAlert size={17} />}
            title={isArabic ? "إشعارات المخاطر" : "Risk notifications"}
            subtitle={isArabic ? "تنبيهات الخسارة اليومية والتعرض والأمان." : "Daily-loss, exposure, and safety alerts."}
            enabled={preferences.riskNotifications}
            onToggle={() =>
              updatePreference("riskNotifications", !preferences.riskNotifications)
            }
          />
          <PreferenceToggle
            icon={<Mail size={17} />}
            title={isArabic ? "تقرير الأداء الأسبوعي" : "Weekly performance report"}
            subtitle={isArabic ? "ملخص أسبوعي لأداء التداول." : "A weekly summary of trading performance."}
            enabled={preferences.weeklyReport}
            onToggle={() => updatePreference("weeklyReport", !preferences.weeklyReport)}
          />
        </div>
      </section>

      {errorMessage && (
        <div className="mt-5 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs text-[#ff9aa5]">
          {errorMessage}
        </div>
      )}

      <button
        type="button"
        onClick={handleSave}
        disabled={isSaving}
        className="mt-5 flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-wait disabled:opacity-70"
      >
        {message ? (
          <>
            <Check size={18} /> {message}
          </>
        ) : isSaving ? (
          <>
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#04120f]/30 border-t-[#04120f]" />
            {isArabic ? "جارٍ الحفظ..." : "Saving..."}
          </>
        ) : (
          <>
            <Save size={18} /> {isArabic ? "حفظ التفضيلات" : "Save Preferences"}
          </>
        )}
      </button>
    </div>
  );
}

function AppearanceOption({
  icon,
  label,
  selected,
  onClick,
}: {
  icon: ReactNode;
  label: string;
  selected: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-2xl border p-4 text-left transition ${
        selected
          ? "border-[#00d9b5] bg-[#00d9b5]/10"
          : "border-[#1d2c45] bg-[#091323]"
      }`}
    >
      <span className="text-[#4f8cff]">{icon}</span>
      <p className="mt-3 text-sm font-semibold">{label}</p>
    </button>
  );
}

function PreferenceToggle({
  icon,
  title,
  subtitle,
  enabled,
  onToggle,
}: {
  icon: ReactNode;
  title: string;
  subtitle: string;
  enabled: boolean;
  onToggle: () => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4 rounded-2xl bg-[#091323] p-4">
      <div className="flex min-w-0 items-center gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#4f8cff]/10 text-[#4f8cff]">
          {icon}
        </span>
        <div className="min-w-0">
          <p className="text-sm font-semibold">{title}</p>
          <p className="mt-0.5 text-[10px] leading-4 text-[#8294af]">{subtitle}</p>
        </div>
      </div>
      <button
        type="button"
        aria-pressed={enabled}
        onClick={onToggle}
        className={`relative h-7 w-12 shrink-0 rounded-full transition ${
          enabled ? "bg-[#00d9b5]" : "bg-[#263650]"
        }`}
      >
        <span
          className={`absolute top-1 h-5 w-5 rounded-full bg-white transition-all ${
            enabled ? "left-6" : "left-1"
          }`}
        />
      </button>
    </div>
  );
}
