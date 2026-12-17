"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { Shell } from "@/components/Shell";
import { Field, Notice } from "@/components/ui";
import { ApiError, api, errorMessage, type S } from "@/lib/api";
import { homeFor, useAuth } from "@/lib/auth";

function LoginForm() {
  const { login } = useAuth();
  const router = useRouter();
  const next = useSearchParams().get("next");
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [mfa, setMfa] = useState("");
  const [needMfa, setNeedMfa] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(identifier, password, mfa);
      const me = await api<S["MeResponse"]>("/me");
      router.push(next && next.startsWith("/") && !next.startsWith("//") ? next : homeFor(me));
    } catch (err) {
      if (err instanceof ApiError && err.code === "mfa_required") setNeedMfa(true);
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card" onSubmit={submit} style={{ maxWidth: 440 }}>
      <h1>Sign in</h1>
      {error && <Notice kind="error">{error}</Notice>}
      <Field label="Email or phone number" name="identifier" value={identifier} onChange={setIdentifier} required
        autoComplete="username" />
      <Field label="Password" name="password" type="password" value={password} onChange={setPassword} required
        autoComplete="current-password" />
      {needMfa && <Field label="Authenticator code" name="mfa" value={mfa} onChange={setMfa}
        autoComplete="one-time-code" />}
      <p />
      <button className="btn" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      <p className="muted">New to HEALER? <Link href="/register">Create an account</Link></p>
    </form>
  );
}

export default function LoginPage() {
  return <Shell><Suspense><LoginForm /></Suspense></Shell>;
}
