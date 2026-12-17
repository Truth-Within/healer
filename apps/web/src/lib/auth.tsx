"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, setAccessToken, tryRestoreSession, type S } from "./api";

type Me = S["MeResponse"];

interface AuthState {
  me: Me | null;
  loading: boolean;
  login(identifier: string, password: string, mfaCode?: string): Promise<void>;
  register(body: S["RegisterRequest"]): Promise<void>;
  logout(): Promise<void>;
  reload(): Promise<void>;
  hasRole(...roles: string[]): boolean;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    try {
      setMe(await api<Me>("/me"));
    } catch {
      setMe(null);
    }
  }, []);

  useEffect(() => {
    (async () => {
      if (await tryRestoreSession()) await reload();
      setLoading(false);
    })();
  }, [reload]);

  const login = async (identifier: string, password: string, mfaCode?: string) => {
    const t = await api<S["TokenResponse"]>("/auth/login", {
      body: { identifier, password, mfa_code: mfaCode || null },
    });
    setAccessToken(t.access_token);
    await reload();
  };

  const register = async (body: S["RegisterRequest"]) => {
    const t = await api<S["TokenResponse"]>("/auth/register", { body });
    setAccessToken(t.access_token);
    await reload();
  };

  const logout = async () => {
    try {
      await api("/auth/logout", { method: "POST" });
    } finally {
      setAccessToken(null);
      setMe(null);
    }
  };

  const hasRole = (...roles: string[]) => !!me && me.roles.some((r) => roles.includes(r));

  return <Ctx.Provider value={{ me, loading, login, register, logout, reload, hasRole }}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used inside AuthProvider");
  return v;
}

export const OPS_ROLES = ["ops_verifier", "ops_support", "ops_admin"];

export function homeFor(me: Me | null): string {
  if (!me) return "/login";
  if (me.roles.some((r) => OPS_ROLES.includes(r))) return "/ops";
  if (me.roles.includes("professional")) return "/professional";
  if (me.roles.includes("facility_admin") || me.roles.includes("facility_staff")) return "/facility";
  return "/patient";
}
