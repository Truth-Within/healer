"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { AppointmentCard } from "@/components/AppointmentCard";
import { Shell } from "@/components/Shell";
import { Loading, Notice, StatusBadge } from "@/components/ui";
import { api, errorMessage, type S } from "@/lib/api";

const REGULATORS = [["UMDPC", "Uganda Medical and Dental Practitioners Council"], ["UNMC", "Uganda Nurses and Midwives Council"],
  ["AHPC", "Allied Health Professionals Council"]];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function Practice() {
  const [prof, setProf] = useState<S["ProfessionalPrivate"] | null>(null);
  const [appts, setAppts] = useState<S["AppointmentOut"][]>([]);
  const [msg, setMsg] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const load = useCallback(() => {
    Promise.all([
      api<S["ProfessionalPrivate"]>("/professionals/me"),
      api<S["Page_AppointmentOut_"]>("/professionals/me/appointments", { query: { limit: 50 } }),
    ]).then(([p, a]) => { setProf(p); setAppts(a.items); }).catch((e) => setMsg({ kind: "error", text: errorMessage(e) }));
  }, []);
  useEffect(load, [load]);

  async function act(fn: () => Promise<unknown>, ok: string) {
    try { await fn(); setMsg({ kind: "info", text: ok }); load(); }
    catch (e) { setMsg({ kind: "error", text: errorMessage(e) }); }
  }

  if (!prof) return <Shell roles={["professional"]}>{msg ? <Notice kind="error">{msg.text}</Notice> : <Loading />}</Shell>;
  const verified = prof.verification_status === "verified";
  return (
    <Shell roles={["professional"]}>
      <div className="row spread"><h1>{prof.display_name}</h1><StatusBadge status={prof.verification_status} /></div>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      {!verified && <VerificationPanel prof={prof} act={act} />}
      {verified && (
        <div className="card row spread">
          <span>{prof.accepting_bookings ? "You are accepting booking requests." : "Bookings are paused."}</span>
          <button className="btn small secondary" onClick={() => act(() => api("/professionals/me", { method: "PATCH",
            body: { accepting_bookings: !prof.accepting_bookings } }), "Updated.")}>
            {prof.accepting_bookings ? "Pause bookings" : "Accept bookings"}</button>
        </div>
      )}
      {verified && <SlotGenerator types={prof.consultation_types} act={act} />}
      <h2>Requests and appointments</h2>
      {appts.length === 0 ? <p className="muted">No appointments yet.</p> : appts.map((a) => (
        <AppointmentCard key={a.id} a={a}>
          {a.status === "requested" && (
            <div className="row">
              <button className="btn small" onClick={() => act(() => api(`/appointments/${a.id}/respond`,
                { body: { action: "confirm" } }), "Appointment confirmed. The patient has been notified.")}>Confirm</button>
              <button className="btn small secondary" onClick={() => {
                const note = prompt("Optional note to the patient") ?? undefined;
                act(() => api(`/appointments/${a.id}/respond`, { body: { action: "decline", note } }), "Declined.");
              }}>Decline</button>
            </div>
          )}
        </AppointmentCard>
      ))}
    </Shell>
  );
}

function VerificationPanel({ prof, act }: { prof: S["ProfessionalPrivate"]; act: (f: () => Promise<unknown>, ok: string) => void }) {
  const [reg, setReg] = useState("UMDPC");
  const [number, setNumber] = useState("");
  const [expires, setExpires] = useState("");
  const [file, setFile] = useState<File | null>(null);
  function upload(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    const f = new FormData();
    f.set("regulator_code", reg); f.set("registration_number", number); f.set("expires_on", expires); f.set("evidence", file);
    act(() => api("/professionals/me/licences", { form: f }), "Licence evidence uploaded.");
  }
  return (
    <div className="card">
      <h3>Verification</h3>
      <p className="muted">Patients cannot find you until HEALER operations has reviewed your registration and
        practising licence. We never mark a profile verified without that review.</p>
      <p>Licences on file: {prof.licences.length}</p>
      <form onSubmit={upload}>
        <label htmlFor="reg">Council</label>
        <select id="reg" value={reg} onChange={(e) => setReg(e.target.value)}>
          {REGULATORS.map(([c, n]) => <option key={c} value={c}>{n}</option>)}
        </select>
        <label htmlFor="num">Registration number</label>
        <input id="num" value={number} required onChange={(e) => setNumber(e.target.value)} />
        <label htmlFor="exp">Licence expiry date</label>
        <input id="exp" type="date" value={expires} required onChange={(e) => setExpires(e.target.value)} />
        <label htmlFor="ev">Licence document (PDF or photo)</label>
        <input id="ev" type="file" accept=".pdf,.png,.jpg,.jpeg" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        <p /><div className="row">
          <button className="btn secondary">Upload licence</button>
          <button type="button" className="btn" disabled={prof.licences.length === 0} onClick={() =>
            act(() => api("/professionals/me/verification/submit", { method: "POST" }), "Submitted for review.")}>
            Submit for review</button>
        </div>
      </form>
    </div>
  );
}

function SlotGenerator({ types, act }: { types: string[]; act: (f: () => Promise<unknown>, ok: string) => void }) {
  const today = new Date().toISOString().slice(0, 10);
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [days, setDays] = useState<number[]>([0, 1, 2, 3, 4]);
  const [start, setStart] = useState("09:00");
  const [end, setEnd] = useState("12:00");
  const [mins, setMins] = useState(30);
  return (
    <form className="card" onSubmit={(e) => { e.preventDefault(); act(() => api("/professionals/me/slots/generate", {
      body: { from_date: from, to_date: to, weekdays: days, start_time: start, end_time: end, slot_minutes: mins,
        consultation_types: types.filter((t) => t !== "home_visit").length ? types : types } }), "Open times added."); }}>
      <h3>Add open times</h3>
      <div className="grid">
        <div><label htmlFor="fr">From</label><input id="fr" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
        <div><label htmlFor="to">To</label><input id="to" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></div>
        <div><label htmlFor="st">Start</label><input id="st" type="time" value={start} onChange={(e) => setStart(e.target.value)} /></div>
        <div><label htmlFor="en">End</label><input id="en" type="time" value={end} onChange={(e) => setEnd(e.target.value)} /></div>
        <div><label htmlFor="mn">Minutes each</label><input id="mn" type="number" min={10} max={240} value={mins}
          onChange={(e) => setMins(Number(e.target.value))} /></div>
      </div>
      <fieldset style={{ border: 0, padding: 0 }}><legend className="sr-only">Days</legend><div className="row">
        {DAYS.map((d, i) => <label key={d} className="check"><input type="checkbox" checked={days.includes(i)}
          onChange={(e) => setDays(e.target.checked ? [...days, i] : days.filter((x) => x !== i))} />{d}</label>)}
      </div></fieldset>
      <button className="btn" disabled={types.length === 0}>Add times</button>
      {types.length === 0 && <p className="muted">Set your consultation types in your profile first.</p>}
    </form>
  );
}
