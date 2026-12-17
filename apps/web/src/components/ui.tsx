"use client";

import type { ReactNode } from "react";

export function Notice({ kind = "info", children }: { kind?: "info" | "warn" | "error"; children: ReactNode }) {
  return (
    <div className={`notice ${kind}`} role={kind === "error" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export function Field(props: {
  label: string; name: string; type?: string; value: string; onChange(v: string): void; required?: boolean;
  autoComplete?: string; hint?: string; min?: string;
}) {
  const id = `f-${props.name}`;
  return (
    <div>
      <label htmlFor={id}>{props.label}</label>
      <input id={id} name={props.name} type={props.type ?? "text"} value={props.value} required={props.required}
        autoComplete={props.autoComplete} min={props.min} aria-describedby={props.hint ? `${id}-hint` : undefined}
        onChange={(e) => props.onChange(e.target.value)} />
      {props.hint && <p id={`${id}-hint`} className="muted">{props.hint}</p>}
    </div>
  );
}

const STATUS_KIND: Record<string, string> = {
  confirmed: "verified", verified: "verified", succeeded: "verified", completed: "verified",
  requested: "warn", change_proposed: "warn", pending: "warn", pending_review: "warn", submitted: "warn",
  info_required: "warn", declined: "danger", cancelled: "danger", rejected: "danger", suspended: "danger",
  revoked: "danger", expired: "danger", failed: "danger", no_show: "danger",
};

export function StatusBadge({ status, text }: { status: string; text?: string }) {
  return <span className={`badge ${STATUS_KIND[status] ?? ""}`}>{text ?? status.replace(/_/g, " ")}</span>;
}

export function VerifiedBadge() {
  return <span className="badge verified" title="Licence evidence reviewed by HEALER operations">✓ Verified</span>;
}

export function Loading() {
  return <p className="muted" role="status">Loading…</p>;
}
