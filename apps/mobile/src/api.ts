// Mobile API client. The refresh token is kept in the device keychain/keystore (expo-secure-store), never in
// plain storage. Requests identify as mobile so the backend returns the refresh token in the body.
import type { ApiErrorBody, Schemas } from "@healer/shared-types";
import * as SecureStore from "expo-secure-store";

export type S = Schemas;
const BASE = (process.env.EXPO_PUBLIC_API_URL ?? "http://10.0.2.2:8000").replace(/\/$/, "");
const REFRESH_KEY = "healer.refresh";

let accessToken: string | null = null;

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

async function storeTokens(t: S["TokenResponse"]) {
  accessToken = t.access_token;
  if (t.refresh_token) await SecureStore.setItemAsync(REFRESH_KEY, t.refresh_token);
}

export async function restoreSession(): Promise<boolean> {
  const rt = await SecureStore.getItemAsync(REFRESH_KEY);
  if (!rt) return false;
  const r = await fetch(`${BASE}/api/v1/auth/refresh`, {
    method: "POST", headers: { "Content-Type": "application/json", "X-Client": "mobile" },
    body: JSON.stringify({ refresh_token: rt }),
  });
  if (!r.ok) {
    await SecureStore.deleteItemAsync(REFRESH_KEY);
    return false;
  }
  await storeTokens(await r.json());
  return true;
}

export async function api<T>(path: string, opts: { method?: string; body?: unknown; headers?: Record<string, string> } = {},
  retry = true): Promise<T> {
  const headers: Record<string, string> = { "X-Client": "mobile", ...(opts.headers ?? {}) };
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(`${BASE}/api/v1${path}`, {
    method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"), headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401 && retry && !path.startsWith("/auth/") && (await restoreSession())) {
    return api<T>(path, opts, false);
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const e = (data as ApiErrorBody | null)?.error;
    throw new ApiError(res.status, e?.code ?? "error", e?.message ?? "Something went wrong.");
  }
  return data as T;
}

export async function login(identifier: string, password: string) {
  await storeTokens(await api<S["TokenResponse"]>("/auth/login", { body: { identifier, password } }));
}

export async function logout() {
  try { await api("/auth/logout", { method: "POST" }); } finally {
    accessToken = null;
    await SecureStore.deleteItemAsync(REFRESH_KEY);
  }
}

export function newKey(): string {
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 14)}`;
}
