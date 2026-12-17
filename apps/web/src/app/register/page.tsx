"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Shell } from "@/components/Shell";
import { Field, Notice } from "@/components/ui";
import { errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const CATEGORIES = [
  ["medical_doctor", "Medical doctor"], ["dentist", "Dentist"], ["nurse", "Nurse"], ["midwife", "Midwife"],
  ["clinical_officer", "Clinical officer"], ["laboratory_professional", "Laboratory professional"],
  ["physiotherapist", "Physiotherapist"], ["optometrist", "Optometrist"],
];

export default function RegisterPage() {
  const { register } = useAuth();
  const router = useRouter();
  const [type, setType] = useState<"patient" | "professional">("patient");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [category, setCategory] = useState("medical_doctor");
  const [terms, setTerms] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await register({
        account_type: type, full_name: name, email: email || null, phone: phone || null, password,
        accept_terms: terms, preferred_language: "en", professional_category: type === "professional" ? category : null,
      });
      router.push(type === "professional" ? "/professional" : "/patient");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Shell>
      <form className="card" onSubmit={submit} style={{ maxWidth: 520 }}>
        <h1>Create your account</h1>
        {error && <Notice kind="error">{error}</Notice>}
        <fieldset style={{ border: 0, padding: 0 }}>
          <legend className="sr-only">Account type</legend>
          <div className="row">
            <label className="check"><input type="radio" name="type" checked={type === "patient"}
              onChange={() => setType("patient")} /> I&apos;m looking for care</label>
            <label className="check"><input type="radio" name="type" checked={type === "professional"}
              onChange={() => setType("professional")} /> I&apos;m a health professional</label>
          </div>
        </fieldset>
        <Field label="Full name" name="name" value={name} onChange={setName} required autoComplete="name" />
        <Field label="Email" name="email" type="email" value={email} onChange={setEmail} autoComplete="email"
          hint="Provide an email, a phone number, or both." />
        <Field label="Phone (e.g. 0772 000000)" name="phone" type="tel" value={phone} onChange={setPhone}
          autoComplete="tel" />
        <Field label="Password" name="password" type="password" value={password} onChange={setPassword} required
          autoComplete="new-password" hint="At least 10 characters, with letters and numbers." />
        {type === "professional" && (
          <>
            <label htmlFor="cat">Profession</label>
            <select id="cat" value={category} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
            <Notice>Your profile is not shown to patients until our team has reviewed your licence evidence.</Notice>
          </>
        )}
        <label className="check"><input type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)}
          required /> I agree to the terms of use and privacy notice.</label>
        <p />
        <button className="btn" disabled={busy}>{busy ? "Creating…" : "Create account"}</button>
        <p className="muted">Already registered? <Link href="/login">Sign in</Link></p>
      </form>
    </Shell>
  );
}
