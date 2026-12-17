"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Shell } from "@/components/Shell";
import { Notice, VerifiedBadge } from "@/components/ui";
import { api, errorMessage, type S } from "@/lib/api";
import { km, label, money, when } from "@/lib/format";

const SPECIALTIES = ["", "general_practice", "paediatrics", "obstetrics_gynaecology", "dermatology", "dentistry",
  "psychiatry", "cardiology", "ophthalmology", "ent", "orthopaedics", "physiotherapy", "nursing_care", "nutrition"];

export default function FindCare() {
  const [specialty, setSpecialty] = useState("");
  const [ctype, setCtype] = useState("");
  const [q, setQ] = useState("");
  const [loc, setLoc] = useState<{ lat: number; lng: number } | null>(null);
  const [locMsg, setLocMsg] = useState<string | null>(null);
  const [results, setResults] = useState<S["Page_ProfessionalPublic_"] | null>(null);
  const [error, setError] = useState<string | null>(null);

  function useMyLocation() {
    if (!navigator.geolocation) return setLocMsg("Location is not available on this device.");
    setLocMsg("Getting your location…");
    // One-time reading, used only for this search. HEALER does not track location continuously.
    navigator.geolocation.getCurrentPosition(
      (p) => { setLoc({ lat: p.coords.latitude, lng: p.coords.longitude }); setLocMsg("Using your location."); },
      () => setLocMsg("Location permission was not granted. You can still search by name or district."),
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 },
    );
  }

  async function search(e?: FormEvent) {
    e?.preventDefault();
    setError(null);
    try {
      setResults(await api<S["Page_ProfessionalPublic_"]>("/discovery/professionals", { query: {
        specialty, consultation_type: ctype, q, lat: loc?.lat, lng: loc?.lng, radius_km: loc ? 50 : undefined,
      } }));
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <Shell roles={["patient"]}>
      <h1>Find care</h1>
      <form className="card" onSubmit={search}>
        <div className="grid">
          <div><label htmlFor="sp">Specialty</label>
            <select id="sp" value={specialty} onChange={(e) => setSpecialty(e.target.value)}>
              {SPECIALTIES.map((s) => <option key={s} value={s}>{s ? label(s) : "Any"}</option>)}
            </select></div>
          <div><label htmlFor="ct">Consultation</label>
            <select id="ct" value={ctype} onChange={(e) => setCtype(e.target.value)}>
              <option value="">Any</option><option value="in_person">In person</option>
              <option value="video">Video</option><option value="audio">Phone call</option>
              <option value="home_visit">Home visit</option>
            </select></div>
          <div><label htmlFor="q">Name or district</label>
            <input id="q" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        </div>
        <div className="row" style={{ marginTop: ".8rem" }}>
          <button className="btn">Search</button>
          <button type="button" className="btn secondary" onClick={useMyLocation}>Use my location</button>
          {locMsg && <span className="muted" role="status">{locMsg}</span>}
        </div>
      </form>
      {error && <Notice kind="error">{error}</Notice>}
      {results && (
        <>
          <p className="muted">{results.total} verified professional{results.total === 1 ? "" : "s"} accepting
            bookings</p>
          <div className="grid">
            {results.items.map((p) => (
              <div className="card" key={p.id}>
                <div className="row spread"><h3>{p.display_name}</h3><VerifiedBadge /></div>
                <p className="muted">{p.category_label}{p.specialties.length ? ` · ${p.specialties.map(label).join(", ")}` : ""}</p>
                <p>{money(p.fee_amount, p.fee_currency)}{km(p.distance_km) ? ` · ${km(p.distance_km)} away` : ""}</p>
                <p className="muted">Next opening: {p.next_available ? when(p.next_available) : "none listed"}</p>
                <Link className="btn small" href={`/patient/professionals/${p.id}`}>View and request</Link>
              </div>
            ))}
          </div>
        </>
      )}
    </Shell>
  );
}
