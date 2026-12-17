"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Shell } from "@/components/Shell";
import { Loading, Notice } from "@/components/ui";
import { api, apiBlob, errorMessage, saveBlob, type S } from "@/lib/api";
import { label, when } from "@/lib/format";
import { useAuth } from "@/lib/auth";

export default function Records() {
  const { me } = useAuth();
  const pid = me?.patient_profile_id ?? "";
  const [docs, setDocs] = useState<S["DocumentOut"][] | null>(null);
  const [notes, setNotes] = useState<S["NoteOut"][]>([]);
  const [consents, setConsents] = useState<S["ConsentOut"][]>([]);
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("lab_report");
  const [file, setFile] = useState<File | null>(null);
  const [msg, setMsg] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const load = useCallback(() => {
    if (!pid) return;
    Promise.all([
      api<S["DocumentOut"][]>("/records/documents", { query: { patient_id: pid } }),
      api<S["NoteOut"][]>("/records/notes", { query: { patient_id: pid } }),
      api<S["ConsentOut"][]>("/consents", { query: { patient_id: pid } }),
    ]).then(([d, n, c]) => { setDocs(d); setNotes(n); setConsents(c); })
      .catch((e) => setMsg({ kind: "error", text: errorMessage(e) }));
  }, [pid]);
  useEffect(load, [load]);

  async function upload(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    const form = new FormData();
    form.set("patient_id", pid); form.set("category", category); form.set("title", title); form.set("file", file);
    try {
      await api("/records/documents", { form });
      setMsg({ kind: "info", text: "Document uploaded and stored encrypted." });
      setTitle(""); setFile(null); load();
    } catch (err) { setMsg({ kind: "error", text: errorMessage(err) }); }
  }

  async function download(d: S["DocumentOut"]) {
    try { saveBlob(await apiBlob(`/records/documents/${d.id}/download`), d.title); }
    catch (err) { setMsg({ kind: "error", text: errorMessage(err) }); }
  }

  const aiConsent = consents.find((c) => c.grantee_type === "ai_assistant" && !c.revoked_at);
  async function toggleAi() {
    try {
      if (aiConsent) await api(`/consents/${aiConsent.id}/revoke`, { method: "POST" });
      else await api("/consents", { body: { patient_id: pid, grantee_type: "ai_assistant", scopes: ["documents"],
        purpose: "Let Healer AI read my documents to explain lab values", duration_days: 30 } });
      load();
    } catch (err) { setMsg({ kind: "error", text: errorMessage(err) }); }
  }

  return (
    <Shell roles={["patient"]}>
      <h1>My records</h1>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      <div className="card">
        <h3>Healer AI access to documents</h3>
        <p className="muted">Off by default. When on, Healer AI may read your documents to compare lab values with
          the report&apos;s ranges. Document text may be processed by the configured AI provider.</p>
        <button className="btn small secondary" onClick={toggleAi}>{aiConsent ? "Turn off" : "Allow for 30 days"}</button>
      </div>
      <form className="card" onSubmit={upload}>
        <h3>Upload a document</h3>
        <label htmlFor="t">Title</label>
        <input id="t" value={title} required minLength={2} onChange={(e) => setTitle(e.target.value)} />
        <label htmlFor="c">Type</label>
        <select id="c" value={category} onChange={(e) => setCategory(e.target.value)}>
          {["lab_report", "medical_report", "prescription", "referral_letter", "discharge_summary", "other"]
            .map((c) => <option key={c} value={c}>{label(c)}</option>)}
        </select>
        <label htmlFor="file">File (PDF, JPEG, PNG or text)</label>
        <input id="file" type="file" accept=".pdf,.png,.jpg,.jpeg,.txt" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        <p /><button className="btn" disabled={!file}>Upload</button>
      </form>
      <h2>Documents</h2>
      {!docs ? <Loading /> : docs.length === 0 ? <p className="muted">No documents yet.</p> : (
        <table><thead><tr><th>Title</th><th>Type</th><th>Added</th><th /></tr></thead><tbody>
          {docs.map((d) => <tr key={d.id}><td>{d.title}</td><td>{label(d.category)}</td><td>{when(d.created_at)}</td>
            <td><button className="btn small secondary" onClick={() => download(d)}>Download</button></td></tr>)}
        </tbody></table>
      )}
      <h2>Visit notes from professionals</h2>
      {notes.length === 0 ? <p className="muted">No signed notes yet.</p> : notes.map((n) => (
        <div className="card" key={n.id}><p className="muted">Signed {when(n.signed_at)}{n.amends_note_id ?
          " · amendment" : ""}</p><p style={{ whiteSpace: "pre-wrap" }}>{n.body}</p></div>
      ))}
      <button className="btn secondary" onClick={async () => {
        try {
          const data = await api<object>("/records/export", { query: { patient_id: pid } });
          saveBlob(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }), "healer-export.json");
        } catch (err) { setMsg({ kind: "error", text: errorMessage(err) }); }
      }}>Download all my data (JSON)</button>
    </Shell>
  );
}
