"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { apiFetch, clearTokens, getAccessToken, setTokens } from "@/lib/api";
import { DICTIONARY, Lang, setCurrentLang, translate, tStatus } from "@/lib/i18n";

export interface BranchOption {
  id: string;
  code: string;
  name_en: string;
  name_km?: string;
}

export interface UserProfile {
  id: string;
  username: string;
  email: string;
  full_name_en: string;
  full_name_km?: string;
  phone: string;
  role_code: string;
  role_name_en: string;
  role_name_km?: string;
  branch_id?: string | null;
  preferred_lang: Lang;
  mfa_enabled?: boolean;
  mfa_setup_required?: boolean;
  mfa_required?: boolean;
  permissions: Record<string, Record<string, boolean>>;
}

interface AuthContextValue {
  user: UserProfile | null;
  loading: boolean;
  lang: Lang;
  setLang: (l: Lang) => void;
  exchangeRate: number;
  setExchangeRate: (r: number) => void;
  branches: BranchOption[];
  activeBranchId: string;
  setActiveBranchId: (id: string) => void;
  t: (typeof DICTIONARY)["en"] | (typeof DICTIONARY)["km"];
  tr: (text: string, vars?: Record<string, string | number | null | undefined>) => string;
  ts: (status: string) => string;
  can: (module: string, action?: string) => boolean;
  login: (username: string, password: string, totpCode?: string) => Promise<boolean>;
  logout: () => Promise<void>;
  refreshProfile: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState(true);
  // Saved language and branch are read after mount: reading localStorage during the first render made the client
  // differ from the server HTML (React hydration error #418 when Khmer was saved).
  const [lang, setLangState] = useState<Lang>("en");
  const [prefsLoaded, setPrefsLoaded] = useState(false);
  const [exchangeRate, setExchangeRate] = useState<number>(4050);
  const [branches, setBranches] = useState<BranchOption[]>([]);
  const [activeBranchId, setActiveBranchIdState] = useState<string>("");
  useEffect(() => {
    try {
      const saved = localStorage.getItem("app.lang");
      if (saved === "km" || saved === "en") setLangState(saved);
      setActiveBranchIdState(localStorage.getItem("app.branch") || "");
    } catch {
      // ignore
    }
    setPrefsLoaded(true);
  }, []);
  const pathname = usePathname();
  const router = useRouter();

  const setActiveBranchId = useCallback((id: string) => {
    setActiveBranchIdState(id);
    try {
      if (id) localStorage.setItem("app.branch", id);
      else localStorage.removeItem("app.branch");
    } catch {
      // ignore
    }
  }, []);

  const loadAuxContext = useCallback(async () => {
    try {
      const [settings, brList] = await Promise.all([
        apiFetch<{ exchange_rate_khr: number }>("/settings/public"),
        apiFetch<BranchOption[]>("/settings/branches").catch(() => []),
      ]);
      if (settings?.exchange_rate_khr) {
        setExchangeRate(settings.exchange_rate_khr);
      }
      if (Array.isArray(brList)) {
        setBranches(brList);
      }
    } catch {
      // ignore
    }
  }, []);

  const refreshProfile = useCallback(async () => {
    const token = getAccessToken();
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }
    try {
      const me = await apiFetch<UserProfile>("/auth/me");
      setUser(me);
      if (me.preferred_lang === "km" || me.preferred_lang === "en") {
        setLangState(me.preferred_lang);
      }
      await loadAuxContext();
    } catch {
      clearTokens();
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, [loadAuxContext]);

  useEffect(() => {
    setCurrentLang(lang);
    if (!prefsLoaded) return;
    try {
      localStorage.setItem("app.lang", lang);
    } catch {
      // ignore
    }
  }, [lang, prefsLoaded]);

  useEffect(() => {
    refreshProfile();
  }, [refreshProfile]);

  useEffect(() => {
    const isPublic = pathname === "/login" || pathname === "/reset-password" || pathname.startsWith("/p/") || pathname === "/portal" || pathname.startsWith("/portal/");
    if (!loading && !user && !isPublic) {
      router.replace("/login");
    }
  }, [loading, user, pathname, router]);

  const setLang = async (l: Lang) => {
    setLangState(l);
    setCurrentLang(l);
    if (user) {
      try {
        await apiFetch("/auth/me/language", {
          method: "PATCH",
          body: JSON.stringify({ preferred_lang: l }),
        });
      } catch {
        // non-blocking
      }
    }
  };

  const tr = useCallback(
    (text: string, vars?: Record<string, string | number | null | undefined>) => translate(text, lang, vars),
    [lang]
  );

  const ts = useCallback((status: string) => tStatus(status, lang), [lang]);

  const can = useCallback(
    (module: string, action = "view"): boolean => {
      if (!user) return false;
      if (user.role_code === "SUPER_ADMIN") return true;
      const mod = user.permissions?.[module];
      if (!mod) return false;
      if (mod.can_manage) return true;
      const key = `can_${action}`;
      return Boolean(mod[key]);
    },
    [user]
  );

  const login = async (username: string, password: string, totpCode?: string): Promise<boolean> => {
    const res = await apiFetch<{
      mfa_required?: boolean;
      access_token?: string;
      refresh_token?: string;
      user?: UserProfile;
    }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password, ...(totpCode ? { totp_code: totpCode } : {}) }),
    });
    if (res.mfa_required) {
      return true;
    }
    if (res.access_token && res.user) {
      setTokens(res.access_token);
      setUser(res.user);
      if (res.user.preferred_lang === "km" || res.user.preferred_lang === "en") {
        setLangState(res.user.preferred_lang);
      }
      await loadAuxContext();
      router.push("/");
    }
    return false;
  };

  const logout = async () => {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } catch {
      // ignore
    }
    clearTokens();
    setUser(null);
    router.push("/login");
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        lang,
        setLang,
        exchangeRate,
        setExchangeRate,
        branches,
        activeBranchId,
        setActiveBranchId,
        t: DICTIONARY[lang],
        tr,
        ts,
        can,
        login,
        logout,
        refreshProfile,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
