"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppointmentCard } from "@/components/AppointmentCard";
import { Shell } from "@/components/Shell";
import { Loading, Notice } from "@/components/ui";
import { api, errorMessage, type S } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function PatientHome() {
  const { me } = useAuth();
  const [appts, setAppts] = useState<S["AppointmentOut"][] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!me) return;
    api<S["Page_AppointmentOut_"]>("/appointments", { query: { scope: "upcoming", limit: 5 } })
      .then((p) => setAppts(p.items)).catch((e) => setError(errorMessage(e)));
  }, [me]);

  return (
    <Shell roles={["patient"]}>
      <h1>Hello{me ? `, ${me.full_name.split(" ")[0]}` : ""}</h1>
      {me && !me.email_verified && !me.phone_verified && (
        <Notice kind="warn">Please verify your email or phone so we can send booking updates.</Notice>
      )}
      <div className="row">
        <Link className="btn" href="/patient/find">Find care</Link>
        <Link className="btn secondary" href="/patient/assistant">Ask Healer AI</Link>
      </div>
      <h2>Upcoming</h2>
      {error && <Notice kind="error">{error}</Notice>}
      {!appts ? <Loading /> : appts.length === 0 ? <p className="muted">No upcoming appointments.</p> :
        appts.map((a) => <AppointmentCard key={a.id} a={a} />)}
    </Shell>
  );
}
