"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Shell } from "@/components/Shell";
import { Notice } from "@/components/ui";
import { api, errorMessage, type S } from "@/lib/api";

type Msg = S["AIMessageOut"];
interface Card { type: string; action_id?: string; summary?: string; [k: string]: unknown }

export default function Assistant() {
  const [status, setStatus] = useState<S["StatusOut"] | null>(null);
  const [convId, setConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [shareLoc, setShareLoc] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [decided, setDecided] = useState<Record<string, string>>({});
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api<S["StatusOut"]>("/ai/status").then(setStatus).catch(() => undefined);
    api<S["ConversationOut"]>("/ai/conversations", { body: {} }).then((c) => setConvId(c.id))
      .catch((e) => setError(errorMessage(e)));
  }, []);
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  async function location(): Promise<{ lat: number; lng: number } | null> {
    if (!shareLoc || !navigator.geolocation) return null;
    return new Promise((resolve) => navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lng: p.coords.longitude }), () => resolve(null),
      { timeout: 8000, maximumAge: 300000 }));
  }

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!convId || !text.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const loc = await location();
      const out = await api<Msg[]>(`/ai/conversations/${convId}/messages`, { body: { text, location: loc } });
      setMessages((m) => [...m, ...out]);
      setText("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function decide(actionId: string, confirmIt: boolean) {
    try {
      const r = await api<S["ActionOut"]>(`/ai/actions/${actionId}/${confirmIt ? "confirm" : "reject"}`,
        { method: "POST" });
      setDecided((d) => ({ ...d, [actionId]: r.notice ?? (confirmIt ? "Done." : "Okay — nothing was sent.") }));
    } catch (err) {
      setDecided((d) => ({ ...d, [actionId]: errorMessage(err) }));
    }
  }

  return (
    <Shell roles={["patient"]}>
      <h1>Healer AI</h1>
      <Notice>
        Healer AI helps you find verified care and understand general health information. It is not a doctor, does
        not diagnose, and never books or cancels anything until you press Confirm.
        {status?.mode === "basic" && " You are using the basic assistant (rule-based, no language model)."}
      </Notice>
      <div className="card chat" aria-live="polite">
        {messages.length === 0 && <p className="muted">Try: “Find a paediatrician for a video consultation” or
          “What is a CBC?”</p>}
        {messages.map((m) => {
          const cards = ((m.attachments as { cards?: Card[] }).cards ?? []);
          const emergency = (m.safety as { emergency?: boolean }).emergency;
          return (
            <div key={m.id} className={`bubble ${m.role} ${emergency ? "emergency" : ""}`}>
              {m.content}
              {cards.filter((c) => c.type === "pending_action").map((c) => (
                <div key={c.action_id} className="notice warn" style={{ marginTop: ".5rem" }}>
                  <strong>Please review:</strong> {c.summary}
                  {decided[c.action_id!] ? <p>{decided[c.action_id!]}</p> : (
                    <div className="row" style={{ marginTop: ".4rem" }}>
                      <button className="btn small" onClick={() => decide(c.action_id!, true)}>Confirm</button>
                      <button className="btn small secondary" onClick={() => decide(c.action_id!, false)}>Cancel</button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          );
        })}
        <div ref={endRef} />
      </div>
      {error && <Notice kind="error">{error}</Notice>}
      <form onSubmit={send}>
        <label htmlFor="msg">Message</label>
        <textarea id="msg" value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} />
        <div className="row spread">
          <label className="check"><input type="checkbox" checked={shareLoc}
            onChange={(e) => setShareLoc(e.target.checked)} /> Share my location with this message</label>
          <button className="btn" disabled={busy || !convId}>{busy ? "Sending…" : "Send"}</button>
        </div>
      </form>
    </Shell>
  );
}
