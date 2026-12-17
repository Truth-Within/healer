"use client";

import { useCallback, useEffect, useState } from "react";
import { Shell } from "@/components/Shell";
import { Loading, Notice, StatusBadge } from "@/components/ui";
import { OPS_ROLES, useAuth } from "@/lib/auth";
import { api, errorMessage, type S } from "@/lib/api";
import { label, when } from "@/lib/format";

const PRO_CHECKS = ["identity", "qualification", "registration", "licence_validity", "scope_of_practice"];

export default function Ops() {
  const { hasRole } = useAuth();
  const [queue, setQueue] = useState<S["QueueItem"][] | null>(null);
  const [overview, setOverview] = useState<Record<string, unknown> | null>(null);
  const [msg, setMsg] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const load = useCallback(() => {
    if (hasRole("ops_verifier", "ops_admin")) {
      api<S["Page_QueueItem_"]>("/ops/verification/cases", { query: { limit: 50 } })
        .then((p) => setQueue(p.items)).catch((e) => setMsg({ kind: "error", text: errorMessage(e) }));
    } else setQueue([]);
    api<Record<string, unknown>>("/ops/analytics/overview").then(setOverview).catch(() => undefined);
  }, [hasRole]);
  useEffect(load, [load]);

  async function act(fn: () => Promise<unknown>, ok: string) {
    try { await fn(); setMsg({ kind: "info", text: ok }); load(); }
    catch (e) { setMsg({ kind: "error", text: errorMessage(e) }); }
  }

  return (
    <Shell roles={OPS_ROLES}>
      <h1>Healer Operations</h1>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      {overview && (
        <div className="grid">
          {(["professionals_by_status", "verification_queue", "appointments_by_status", "open_incidents"] as const)
            .map((k) => (
              <div className="card" key={k}><h3>{label(k)}</h3>
                {Object.entries((overview[k] as Record<string, number>) ?? {}).map(([s, n]) =>
                  <p key={s} className="row spread"><span>{label(s)}</span><strong>{n}</strong></p>)}
                {Object.keys((overview[k] as object) ?? {}).length === 0 && <p className="muted">None</p>}
              </div>
            ))}
        </div>
      )}
      <h2>Verification queue</h2>
      {!queue ? <Loading /> : queue.length === 0 ? <p className="muted">Queue is empty.</p> : queue.map((c) => (
        <div className="card" key={c.id}>
          <div className="row spread"><h3>{c.subject_name}</h3><StatusBadge status={c.status} /></div>
          <p className="muted">{label(c.subject_type)} · {c.subject_category ? label(c.subject_category) : ""} ·
            submitted {when(c.created_at)}</p>
          <div className="row">
            {c.status === "submitted" && <button className="btn small" onClick={() =>
              act(() => api(`/ops/verification/cases/${c.id}/start`, { method: "POST" }), "Review started.")}>Start review</button>}
            {c.status === "pending_review" && (
              <>
                <button className="btn small" onClick={() => {
                  const until = prompt("Valid until (YYYY-MM-DD, not after the licence expiry)");
                  if (!until) return;
                  if (!confirm("Confirm that you checked identity, qualification, council registration, licence validity " +
                    "and scope of practice against the evidence.")) return;
                  act(() => api(`/ops/verification/cases/${c.id}/approve`, { body: {
                    checks: Object.fromEntries(PRO_CHECKS.map((k) => [k, true])), valid_until: until } }), "Approved.");
                }}>Approve</button>
                <button className="btn small secondary" onClick={() => {
                  const note = prompt("What information is needed?");
                  if (note) act(() => api(`/ops/verification/cases/${c.id}/request-info`, { body: { note } }), "Requested.");
                }}>Request info</button>
                <button className="btn small danger" onClick={() => {
                  const reason = prompt("Reason for rejection");
                  if (reason) act(() => api(`/ops/verification/cases/${c.id}/reject`, { body: { reason } }), "Rejected.");
                }}>Reject</button>
              </>
            )}
          </div>
        </div>
      ))}
    </Shell>
  );
}
