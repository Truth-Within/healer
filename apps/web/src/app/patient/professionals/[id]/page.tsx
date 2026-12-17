"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Shell } from "@/components/Shell";
import { Loading, Notice, VerifiedBadge } from "@/components/ui";
import { api, errorMessage, newIdempotencyKey, type S } from "@/lib/api";
import { isRemote, label, money, REMOTE_CALL_NOTE, when } from "@/lib/format";

export default function ProfessionalPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [prof, setProf] = useState<S["ProfessionalPublic"] | null>(null);
  const [slots, setSlots] = useState<S["SlotOut"][]>([]);
  const [patients, setPatients] = useState<S["PatientOut"][]>([]);
  const [slot, setSlot] = useState<S["SlotOut"] | null>(null);
  const [ctype, setCtype] = useState("");
  const [patientId, setPatientId] = useState("");
  const [reason, setReason] = useState("");
  const [ack, setAck] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // A fresh key per booking attempt; reused if the user retries after a network error.
  const [key] = useState(newIdempotencyKey);

  useEffect(() => {
    Promise.all([
      api<S["ProfessionalPublic"]>(`/professionals/${id}`),
      api<S["SlotOut"][]>(`/professionals/${id}/availability`, { query: { days: 14 } }),
      api<S["PatientOut"][]>("/patients"),
    ]).then(([p, s, pts]) => {
      setProf(p); setSlots(s); setPatients(pts); setPatientId(pts[0]?.id ?? "");
    }).catch((e) => setError(errorMessage(e)));
  }, [id]);

  const bookableTypes = (slot?.consultation_types ?? []).filter((t) => t !== "home_visit");

  async function book() {
    if (!slot || !prof) return;
    setBusy(true);
    setError(null);
    try {
      await api("/appointments", {
        headers: { "Idempotency-Key": key },
        body: { patient_id: patientId, slot_id: slot.id, consultation_type: ctype || bookableTypes[0],
          reason: reason || null, confirm_fee: prof.fee_amount, acknowledged_request_not_confirmed: ack },
      });
      router.push("/patient/appointments?requested=1");
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  }

  if (!prof) return <Shell roles={["patient"]}>{error ? <Notice kind="error">{error}</Notice> : <Loading />}</Shell>;
  return (
    <Shell roles={["patient"]}>
      <div className="row spread"><h1>{prof.display_name}</h1><VerifiedBadge /></div>
      <p>{prof.category_label}{prof.specialties.length ? ` · ${prof.specialties.map(label).join(", ")}` : ""}</p>
      {prof.bio && <p>{prof.bio}</p>}
      <div className="card">
        <p><strong>Fee:</strong> {money(prof.fee_amount, prof.fee_currency)} <span className="muted">(set by the
          professional)</span></p>
        <p><strong>Consultations:</strong> {prof.consultation_types.map(label).join(", ")}</p>
        <p><strong>Languages:</strong> {prof.languages.join(", ")}</p>
        <p className="muted">Verified until {prof.verified_until ?? "—"} · Regulator: {prof.regulators.join(", ") || "—"}</p>
      </div>
      <h2>Request an appointment</h2>
      {slots.length === 0 ? <p className="muted">No open times in the next two weeks.</p> : (
        <div className="slots" role="group" aria-label="Open times">
          {slots.map((s) => (
            <button key={s.id} type="button" className="slot" aria-pressed={slot?.id === s.id}
              onClick={() => { setSlot(s); setCtype(""); }}>{when(s.starts_at)}</button>
          ))}
        </div>
      )}
      {slot && (
        <div className="card" style={{ marginTop: "1rem" }}>
          {patients.length > 1 && (
            <><label htmlFor="pt">For</label>
              <select id="pt" value={patientId} onChange={(e) => setPatientId(e.target.value)}>
                {patients.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
              </select></>
          )}
          <label htmlFor="ct">Consultation type</label>
          <select id="ct" value={ctype || bookableTypes[0]} onChange={(e) => setCtype(e.target.value)}>
            {bookableTypes.map((t) => <option key={t} value={t}>{label(t)}</option>)}
          </select>
          {isRemote(ctype || bookableTypes[0]) && <p className="muted">{REMOTE_CALL_NOTE}</p>}
          {slot.consultation_types.includes("home_visit") && (
            <p className="muted">Home visits need an address and map pin. Booking them in the app is not available yet.</p>
          )}
          <label htmlFor="rs">Reason for visit (optional)</label>
          <textarea id="rs" value={reason} maxLength={1000} onChange={(e) => setReason(e.target.value)} />
          <label className="check"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
            I understand this is a request. It is confirmed only when {prof.display_name} accepts it.</label>
          {error && <Notice kind="error">{error}</Notice>}
          <button className="btn" disabled={!ack || busy || !patientId} onClick={book}>
            {busy ? "Sending…" : `Send request for ${when(slot.starts_at)}`}</button>
        </div>
      )}
    </Shell>
  );
}
