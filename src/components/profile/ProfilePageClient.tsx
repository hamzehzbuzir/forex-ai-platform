"use client";

import {
  useEffect,
  useMemo,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  Check,
  ChevronRight,
  CircleUserRound,
  Download,
  FileText,
  Headphones,
  KeyRound,
  Link2,
  Mail,
  MapPin,
  Phone,
  Save,
  ShieldCheck,
  SlidersHorizontal,
  Trash2,
  UserRound,
  WalletCards,
} from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { navigateTo } from "@/lib/hard-navigation";
import { useAuth } from "@/lib/auth-context";
import { useLocalization } from "@/components/providers/localization-provider";
import {
  ForexApiError,
  apiRequest,
  type ApiUser,
  type MT5AccountListResponse,
} from "@/lib/forex-api";

function getInitials(fullName: string) {
  return fullName
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part.charAt(0).toUpperCase())
    .join("");
}

export default function ProfilePageClient() {
  const { user, refreshUser } = useAuth();
  const { t, setLanguagePreference } = useLocalization();

  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [country, setCountry] = useState("");
  const [timezone, setTimezone] = useState("UTC");
  const [language, setLanguage] = useState("auto");
  const [accounts, setAccounts] = useState<MT5AccountListResponse>({
    accounts: [],
    used: 0,
    limit: 0,
  });
  const [message, setMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [isSaving, setIsSaving] = useState(false);

  useEffect(() => {
    if (!user) return;

    setFullName(user.full_name);
    setPhone(user.phone ?? "");
    setCountry(user.country ?? "");
    setTimezone(user.timezone);
    const savedLanguage =
      user.language === "English"
        ? "en-US"
        : user.language === "Arabic"
          ? "ar-JO"
          : user.language || "auto";

    setLanguage(savedLanguage);
    setLanguagePreference(savedLanguage);

    void apiRequest<MT5AccountListResponse>("/mt5-accounts")
      .then(setAccounts)
      .catch(() => {
        setAccounts({ accounts: [], used: 0, limit: user.account_limit });
      });
  }, [user, setLanguagePreference]);

  const connectedAccounts = useMemo(
    () =>
      accounts.accounts.filter(
        (account) => account.connection_status === "CONNECTED",
      ).length,
    [accounts],
  );

  const liveAccounts = useMemo(
    () =>
      accounts.accounts.filter((account) => account.trading_mode === "LIVE")
        .length,
    [accounts],
  );

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!user) return;

    setErrorMessage("");
    setMessage("");
    setIsSaving(true);

    try {
      const updatedUser = await apiRequest<ApiUser>("/users/me", {
        method: "PATCH",
        body: JSON.stringify({
          full_name: fullName.trim(),
          phone: phone.trim() || null,
          country: country.trim() || null,
          timezone: timezone.trim(),
          language,
        }),
      });

      await refreshUser();
      setFullName(updatedUser.full_name);
      setLanguage(updatedUser.language);
      setLanguagePreference(updatedUser.language);
      setMessage(t("profile.savedSuccessfully"));
      window.setTimeout(() => setMessage(""), 2500);
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : t("profile.updateFailed"),
      );
    } finally {
      setIsSaving(false);
    }
  }

  if (!user) return null;

  // There are no paid tiers: every account is on free early access, and the
  // backend plan only sets how many MT5 accounts can be connected.
  const planLabel = t("subscription.earlyAccess");
  const accountLimitText = (
    user.account_limit === 1
      ? t("subscription.accountLimitOne")
      : t("subscription.accountLimitMany")
  ).replace("{count}", String(user.account_limit));
  const statusLabel = t(`settings.status.${user.status.toLowerCase()}`);

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title={t("profile.title")}
        subtitle={t("profile.subtitle")}
      />

      <section className="mt-5 rounded-[26px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-4">
          <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-[20px] border border-[#00d9b5]/25 bg-[#00d9b5]/10 text-xl font-extrabold text-[#00d9b5]">
            {getInitials(user.full_name) || "FA"}
          </div>
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-lg font-bold">{user.full_name}</h2>
            <p className="mt-1 truncate text-xs text-[#8294af]">{user.email}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <span className="rounded-full bg-[#00d9b5]/10 px-2.5 py-1 text-[9px] font-bold text-[#00d9b5]">
                {statusLabel}
              </span>
              <span className="rounded-full bg-[#4f8cff]/10 px-2.5 py-1 text-[9px] font-bold text-[#4f8cff]">
                {planLabel}
              </span>
              {user.role === "ADMIN" && (
                <span className="rounded-full bg-[#ffad32]/10 px-2.5 py-1 text-[9px] font-bold text-[#ffad32]">
                  {t("profile.admin")}
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="mt-5 grid grid-cols-3 gap-2">
          <Metric value={accounts.used} label={t("profile.mt5Accounts")} />
          <Metric
            value={connectedAccounts}
            label={t("profile.connected")}
            className="text-[#00d9b5]"
          />
          <Metric value={liveAccounts} label={t("profile.live")} className="text-[#ffad32]" />
        </div>
      </section>

      <form
        onSubmit={handleSave}
        className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5"
      >
        <div className="flex items-center gap-2">
          <CircleUserRound size={19} className="text-[#00d9b5]" />
          <h2 className="font-bold">{t("profile.personalInformation")}</h2>
        </div>

        <div className="mt-5 space-y-4">
          <ProfileInput
            label={t("profile.fullName")}
            icon={<UserRound size={17} />}
            value={fullName}
            onChange={setFullName}
            autoComplete="name"
          />
          <ProfileInput
            label={t("profile.emailAddress")}
            icon={<Mail size={17} />}
            value={user.email}
            readOnly
          />
          <ProfileInput
            label={t("profile.phoneNumber")}
            icon={<Phone size={17} />}
            value={phone}
            onChange={setPhone}
            placeholder="+962..."
            autoComplete="tel"
          />
          <ProfileInput
            label={t("profile.country")}
            icon={<MapPin size={17} />}
            value={country}
            onChange={setCountry}
            placeholder={t("profile.enterCountry")}
            autoComplete="country-name"
          />

          <div className="grid grid-cols-2 gap-3">
            <label className="block">
              <span className="text-xs font-semibold text-[#b7c3d4]">{t("profile.language")}</span>
              <select
                value={language}
                onChange={(event) => {
                  const value = event.target.value;
                  setLanguage(value);
                  setLanguagePreference(value);
                }}
                className="mt-2 h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-3 text-xs text-white outline-none focus:border-[#00d9b5]/60"
              >
                <option value="auto">
                  {t("settings.deviceLanguage")}
                </option>
                <option value="en-US">
                  {t("profile.english")}
                </option>
                <option value="ar-JO">
                  {t("profile.arabic")}
                </option>
              </select>
            </label>

            <label className="block">
              <span className="text-xs font-semibold text-[#b7c3d4]">{t("profile.timezone")}</span>
              <input
                value={timezone}
                onChange={(event) => setTimezone(event.target.value)}
                placeholder="Asia/Amman"
                className="mt-2 h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-3 text-xs text-white outline-none placeholder:text-[#55657d] focus:border-[#00d9b5]/60"
              />
            </label>
          </div>
        </div>

        {errorMessage && (
          <div className="mt-4 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs text-[#ff9aa5]">
            {errorMessage}
          </div>
        )}

        <button
          type="submit"
          disabled={isSaving}
          className="mt-5 flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-wait disabled:opacity-70"
        >
          {message ? (
            <>
              <Check size={18} />
              {message}
            </>
          ) : isSaving ? (
            <>
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#04120f]/30 border-t-[#04120f]" />
              {t("profile.saving")}
            </>
          ) : (
            <>
              <Save size={18} />
              {t("profile.savePersonalInformation")}
            </>
          )}
        </button>
      </form>

      <section className="mt-5 overflow-hidden rounded-[24px] border border-[#1d2c45] bg-[#0c1628]">
        <NavigationItem
          icon={<KeyRound size={18} />}
          title={t("profile.passwordSecurity")}
          subtitle={t("profile.passwordSecuritySubtitle")}
          onClick={() => navigateTo("/profile/security")}
        />
        <NavigationItem
          icon={<WalletCards size={18} />}
          title={t("profile.subscription")}
          subtitle={`${planLabel} · ${accountLimitText}.`}
          onClick={() => navigateTo("/profile/subscription")}
        />
        <NavigationItem
          icon={<Link2 size={18} />}
          title={t("profile.mt5Accounts")}
          subtitle={`${connectedAccounts} ${t("profile.connectedOf")} ${accounts.used} ${t("profile.savedAccounts")}.`}
          onClick={() => navigateTo("/profile/mt5-accounts")}
        />
        <NavigationItem
          icon={<SlidersHorizontal size={18} />}
          title={t("profile.preferences")}
          subtitle={t("profile.preferencesSubtitle")}
          onClick={() => navigateTo("/profile/preferences")}
        />
      </section>

      <section className="mt-5 overflow-hidden rounded-[24px] border border-[#1d2c45] bg-[#0c1628]">
        <NavigationItem
          icon={<Download size={18} />}
          title={t("profile.installApp")}
          subtitle={t("profile.installAppSubtitle")}
          onClick={() => navigateTo("/install")}
        />
        <NavigationItem
          icon={<Headphones size={18} />}
          title={t("profile.supportCenter")}
          subtitle={t("profile.supportSubtitle")}
          onClick={() => navigateTo("/profile/support")}
        />
        <NavigationItem
          icon={<FileText size={18} />}
          title={t("profile.legalRisk")}
          subtitle={t("profile.legalRiskSubtitle")}
          onClick={() => navigateTo("/profile/legal")}
        />
        <NavigationItem
          icon={<Trash2 size={18} />}
          title={t("profile.deleteAccount")}
          subtitle={t("profile.deleteSubtitle")}
          onClick={() => navigateTo("/profile/delete-account")}
          danger
        />
      </section>

      <div className="mt-5 flex items-start gap-3 rounded-[20px] border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4">
        <ShieldCheck
          size={19}
          className="mt-0.5 shrink-0 text-[#4f8cff]"
        />
        <p className="text-[10px] leading-5 text-[#8294af]">
          {t("profile.securityNotice")}
        </p>
      </div>
    </div>
  );
}

function Metric({
  value,
  label,
  className = "text-white",
}: {
  value: number;
  label: string;
  className?: string;
}) {
  return (
    <div className="rounded-2xl bg-[#091323] p-3 text-center">
      <p className={`text-lg font-bold ${className}`}>{value}</p>
      <p className="mt-1 text-[9px] uppercase text-[#8294af]">{label}</p>
    </div>
  );
}

function ProfileInput({
  label,
  icon,
  value,
  onChange,
  placeholder,
  autoComplete,
  readOnly = false,
}: {
  label: string;
  icon: ReactNode;
  value: string;
  onChange?: (value: string) => void;
  placeholder?: string;
  autoComplete?: string;
  readOnly?: boolean;
}) {
  return (
    <label className="block">
      <span className="text-xs font-semibold text-[#b7c3d4]">{label}</span>
      <div className="relative mt-2">
        <span className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8294af]">
          {icon}
        </span>
        <input
          value={value}
          onChange={(event) => onChange?.(event.target.value)}
          placeholder={placeholder}
          autoComplete={autoComplete}
          readOnly={readOnly}
          className={`h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] pl-11 pr-4 text-sm outline-none ${
            readOnly
              ? "cursor-not-allowed text-[#8294af]"
              : "text-white placeholder:text-[#55657d] focus:border-[#00d9b5]/60"
          }`}
        />
      </div>
    </label>
  );
}

function NavigationItem({
  icon,
  title,
  subtitle,
  onClick,
  danger = false,
}: {
  icon: ReactNode;
  title: string;
  subtitle: string;
  onClick: () => void;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex w-full items-center gap-3 border-b border-[#1d2c45] p-4 text-left transition last:border-b-0 ${
        danger ? "hover:bg-[#ff5263]/5" : "hover:bg-white/[0.02]"
      }`}
    >
      <span
        className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${
          danger
            ? "bg-[#ff5263]/10 text-[#ff5263]"
            : "bg-[#4f8cff]/10 text-[#4f8cff]"
        }`}
      >
        {icon}
      </span>
      <span className="min-w-0 flex-1">
        <span
          className={`block text-sm font-semibold ${
            danger ? "text-[#ff5263]" : "text-white"
          }`}
        >
          {title}
        </span>
        <span className="mt-0.5 block text-[10px] leading-4 text-[#8294af]">
          {subtitle}
        </span>
      </span>
      <ChevronRight size={17} className="shrink-0 text-[#8294af]" />
    </button>
  );
}
