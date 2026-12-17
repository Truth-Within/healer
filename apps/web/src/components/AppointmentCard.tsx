"use client";

import type { S } from "@/lib/api";
import { isRemote, label, money, REMOTE_CALL_NOTE, when } from "@/lib/format";
import { StatusBadge } from "./ui";

export function AppointmentCard({ a, children }: { a: S["AppointmentOut"]; children?: React.ReactNode }) {
  const who = a.viewer_side === "professional" ? a.patient_name : a.professional_name;
  return (
    <div className="card">
      <div className="row spread">
        <h3>{who}</h3>
        <StatusBadge status={a.status} text={a.status_label} />
      </div>
      <p>{when(a.starts_at)} · {label(a.consultation_type)}{a.facility_name ? ` · ${a.facility_name}` : ""}</p>
      {a.status === "requested" && a.viewer_side === "patient" && (
        <p className="muted">Waiting for the professional to accept. This is not confirmed yet.</p>
      )}
      {a.status === "change_proposed" && <p className="muted">New time proposed: {when(a.proposed_starts_at)}</p>}
      {isRemote(a.consultation_type) && !a.meeting_link && <p className="muted">{REMOTE_CALL_NOTE}</p>}
      {a.meeting_link && a.status === "confirmed" && (
        <p><a href={a.meeting_link} rel="noopener noreferrer" target="_blank">Join link from the professional</a></p>
      )}
      <p className="muted">{money(a.fee_amount, a.fee_currency)}{a.payment_status ? ` · payment ${a.payment_status}` : ""}
        {a.created_via === "ai_assistant" ? " · requested via Healer AI" : ""}</p>
      {children}
    </div>
  );
}
