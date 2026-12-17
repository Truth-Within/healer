"use client";

import { useEffect, useState } from "react";
import { Shell } from "@/components/Shell";
import { Loading, Notice, StatusBadge } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";

interface FacilityRow { id: string; name: string; category: string; verification_status: string; district?: string | null }

export default function FacilityHome() {
  const [rows, setRows] = useState<FacilityRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api<FacilityRow[]>("/facilities/mine").then(setRows).catch((e) => setError(errorMessage(e))); }, []);
  return (
    <Shell roles={["facility_admin", "facility_staff"]}>
      <h1>Healer Facilities</h1>
      {error && <Notice kind="error">{error}</Notice>}
      <Notice>Facilities are listed to patients only after HEALER has reviewed their licence evidence.</Notice>
      {!rows ? <Loading /> : rows.map((f) => (
        <div className="card" key={f.id}>
          <div className="row spread"><h3>{f.name}</h3><StatusBadge status={f.verification_status} /></div>
          <p className="muted">{f.category.replace(/_/g, " ")}{f.district ? ` · ${f.district}` : ""}</p>
        </div>
      ))}
    </Shell>
  );
}
