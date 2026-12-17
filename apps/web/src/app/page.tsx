"use client";

import Link from "next/link";
import { Shell } from "@/components/Shell";
import { homeFor, useAuth } from "@/lib/auth";

export default function Home() {
  const { me } = useAuth();
  return (
    <Shell>
      <section className="hero">
        <h1>Care should be closer.</h1>
        <p>Find verified health professionals and facilities in Uganda, request appointments, and keep your care
          organised for you and your family.</p>
        <div className="row">
          {me ? <Link className="btn" href={homeFor(me)}>Go to my HEALER</Link> : (
            <>
              <Link className="btn" href="/register">Create a free account</Link>
              <Link className="btn secondary" href="/login">Sign in</Link>
            </>
          )}
        </div>
      </section>
      <div className="grid">
        <div className="card"><h3>Verified professionals</h3>
          <p className="muted">Profiles marked verified have licence evidence reviewed by HEALER operations against
            the relevant council&apos;s requirements.</p></div>
        <div className="card"><h3>Honest booking</h3>
          <p className="muted">A booking is a request until the professional accepts it. You see exactly where it
            stands.</p></div>
        <div className="card"><h3>Healer AI</h3>
          <p className="muted">Help finding care and understanding general health information. It is not a doctor
            and never books anything without your confirmation.</p></div>
      </div>
    </Shell>
  );
}
