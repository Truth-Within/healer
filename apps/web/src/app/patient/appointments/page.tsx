"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { AppointmentCard } from "@/components/AppointmentCard";
import { Shell } from "@/components/Shell";
import { Loading, Notice } from "@/components/ui";
import { api, errorMessage, newIdempotencyKey, type S } from "@/lib/api";

function Appointments() {
  const requested = useSearchParams().get("requested");
  const [scope, setScope] = useState<"upcoming" | "past">("upcoming");
  const [items, setItems] = useState<S["AppointmentOut"][] | null>(null);
  const [msg, setMsg] = useState<{ kind: "info" | "error"; text: string } | null>(
    requested ? { kind: "info", text: "Request sent. It is not confirmed until the professional accepts." } : null);

  const load = useCallback(() => {
    api<S["Page_AppointmentOut_"]>("/appointments", { query: { scope, limit: 50 } })
      .then((p) => setItems(p.items)).catch((e) => setMsg({ kind: "error", text: errorMessage(e) }));
  }, [scope]);
  useEffect(load, [load]);

  async function act(fn: () => Promise<unknown>, ok: string) {
    try { await fn(); setMsg({ kind: "info", text: ok }); load(); }
    catch (e) { setMsg({ kind: "error", text: errorMessage(e) }); }
  }

  return (
    <Shell roles={["patient"]}>
      <h1>Appointments</h1>
      <div className="row" role="tablist">
        {(["upcoming", "past"] as const).map((s) => (
          <button key={s} role="tab" aria-selected={scope === s} className={`btn small ${scope === s ? "" : "secondary"}`}
            onClick={() => setScope(s)}>{s === "upcoming" ? "Upcoming" : "Past"}</button>
        ))}
      </div>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      {!items ? <Loading /> : items.length === 0 ? <p className="muted">Nothing here yet.</p> : items.map((a) => (
        <AppointmentCard key={a.id} a={a}>
          <div className="row">
            {a.status === "change_proposed" && (
              <>
                <button className="btn small" onClick={() => act(() => api(`/appointments/${a.id}/proposal`,
                  { body: { accept: true } }), "New time accepted.")}>Accept new time</button>
                <button className="btn small secondary" onClick={() => act(() => api(`/appointments/${a.id}/proposal`,
                  { body: { accept: false } }), "Proposal declined.")}>Decline</button>
              </>
            )}
            {["requested", "confirmed", "change_proposed"].includes(a.status) && (
              <button className="btn small danger" onClick={() => {
                if (confirm("Cancel this appointment?")) {
                  act(() => api(`/appointments/${a.id}/cancel`, { body: { reason: null } }), "Appointment cancelled.");
                }
              }}>Cancel</button>
            )}
            {a.fee_amount && !a.payment_status && ["requested", "confirmed"].includes(a.status) && (
              <button className="btn small secondary" onClick={() => act(() => api("/payments", {
                headers: { "Idempotency-Key": newIdempotencyKey() }, body: { appointment_id: a.id, method: "sandbox" },
              }), "Sandbox payment started. No real money moves in sandbox mode.")}>Pay (sandbox test)</button>
            )}
          </div>
        </AppointmentCard>
      ))}
    </Shell>
  );
}

export default function Page() {
  return <Suspense><Appointments /></Suspense>;
}
