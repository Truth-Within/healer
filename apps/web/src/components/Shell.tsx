"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { OPS_ROLES, useAuth } from "@/lib/auth";
import { Loading } from "./ui";

const LINKS: { href: string; label: string; roles: string[] }[] = [
  { href: "/patient", label: "Home", roles: ["patient"] },
  { href: "/patient/find", label: "Find care", roles: ["patient"] },
  { href: "/patient/appointments", label: "Appointments", roles: ["patient"] },
  { href: "/patient/assistant", label: "Healer AI", roles: ["patient"] },
  { href: "/patient/records", label: "Records", roles: ["patient"] },
  { href: "/professional", label: "Practice", roles: ["professional"] },
  { href: "/facility", label: "Facility", roles: ["facility_admin", "facility_staff"] },
  { href: "/ops", label: "Operations", roles: OPS_ROLES },
];

export function Shell({ children, roles }: { children: ReactNode; roles?: string[] }) {
  const { me, loading, logout, hasRole } = useAuth();
  const path = usePathname();
  const router = useRouter();

  useEffect(() => {
    if (!loading && roles && !me) router.replace(`/login?next=${encodeURIComponent(path)}`);
  }, [loading, me, roles, path, router]);

  const allowed = !roles || hasRole(...roles);
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className="topbar">
        <div className="topbar-inner">
          <Link className="brand" href="/">HEALER<small>Care should be closer.</small></Link>
          <nav className="nav" aria-label="Main">
            {me && LINKS.filter((l) => hasRole(...l.roles)).map((l) => (
              <Link key={l.href} href={l.href} aria-current={path === l.href ? "page" : undefined}>{l.label}</Link>
            ))}
            {me ? (
              <button type="button" onClick={async () => { await logout(); router.push("/"); }}>Sign out</button>
            ) : (
              <>
                <Link href="/login">Sign in</Link>
                <Link href="/register">Create account</Link>
              </>
            )}
          </nav>
        </div>
      </header>
      <div className="emergency" role="note">
        <div>Emergency? Call <strong>112</strong> or go to the nearest emergency department. HEALER does not dispatch
          ambulances.</div>
      </div>
      <main id="main">
        {roles && (loading || !me) ? <Loading /> : allowed ? children : (
          <p role="alert">You don&apos;t have access to this area.</p>
        )}
      </main>
    </>
  );
}
