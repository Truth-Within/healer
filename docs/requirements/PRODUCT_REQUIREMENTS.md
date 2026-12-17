# Product Requirements (MVP)

Status legend: ✅ implemented & tested · 🟡 partial / boundary only · ⛔ blocked on external dependency.
Statuses are kept current in `docs/development/PROGRESS.md`; this file states the requirements.

## R1 Identity & accounts
- R1.1 Register as patient or professional with email and/or phone + password; facility admins register a facility
  from any account.
- R1.2 Verify email/phone with one-time codes; login; logout; refresh sessions; lockout after repeated failures.
- R1.3 Password recovery via single-use, expiring code; all sessions revoked on reset.
- R1.4 Optional TOTP multifactor authentication.
- R1.5 Profile, language, accessibility and notification preferences; account deletion request; data export.
- R1.6 Operations accounts are never self-registered (CLI / ops admin only).

## R2 Authorization
- R2.1 Patients see only their own data or data of people they hold an **active** care relationship for, within scope.
- R2.2 Professionals see patient data only with active patient consent (documents/notes) or appointment participation
  (booking details), and only within verified status.
- R2.3 Facility members manage only their facilities.
- R2.4 Ops endpoints require ops roles; ops admin manages roles.
- R2.5 Every sensitive read/write and every denied attempt is audited.

## R3 Professionals & verification
- R3.1 Professional registration never grants verified status.
- R3.2 Submit licences (regulator, registration no., expiry) and qualifications with evidence files.
- R3.3 Statuses: draft, submitted, pending_review, info_required, verified, expired, suspended, rejected, revoked.
- R3.4 Reviewer checklist, decision reasons, history; reverification; suspension/reinstatement; revocation.
- R3.5 Licence expiry automatically moves a professional to `expired` and stops new bookings.

## R4 Facilities
- R4.1 Facility application (category, licence, address, location, hours, services, departments).
- R4.2 Same verification workflow as professionals; only verified facilities appear in discovery.
- R4.3 Staff membership; affiliations confirmed by both facility and professional.

## R5 Discovery & location
- R5.1 Search verified professionals by category, specialty, language, consultation type, fee ceiling, availability
  window, distance from a point.
- R5.2 Search verified facilities by category, service, distance.
- R5.3 Distances computed by PostGIS only; location shared per request, never tracked.

## R6 Appointments
- R6.1 Professionals publish slots (single or generated from weekly hours).
- R6.2 Patients (or authorised carers) request a slot with explicit confirmation of fee and type; request ≠ confirmed.
- R6.3 Professional confirms, declines, or proposes another slot; patient accepts/declines proposals.
- R6.4 Cancellation by either party; rescheduling; completion; no-show marking.
- R6.5 Double booking impossible (DB constraints); idempotent booking requests.
- R6.6 Waitlist with notification when a matching slot opens.
- R6.7 Home visits only if the professional offers them and the address is within their radius (PostGIS).
- R6.8 Notifications for every status change; reminders before confirmed appointments.

## R7 Healer AI
- R7.1 Deterministic emergency red-flag screen before any model.
- R7.2 Navigator, Medical Guide (cited sources), Booking Assistant, Records Assistant, Follow-up reminders.
- R7.3 Provider-agnostic gateway with fallback, token/cost tracking, no client-side keys.
- R7.4 Tools enforce authn/authz/validation/rate limits/audit; consequential actions need explicit confirmation.
- R7.5 Never claims to be a doctor, diagnose, prescribe, invent professionals/availability/sources, or claim
  success without backend confirmation.

## R8 Records, consent, family
- R8.1 Encrypted document upload with type/size validation; authorised download only.
- R8.2 Consent records with purpose, scope, expiry, revocation; revocation immediately blocks access.
- R8.3 Clinical notes authored/signed by professionals; signed notes immutable; separate from AI.
- R8.4 Family: dependants (minors) managed by guardians; adults must accept representatives.

## R9 Payments
- R9.1 Payment intents with idempotency keys; sandbox provider; signed, idempotent callbacks; refunds; reconciliation
  report. Sandbox clearly distinguishable from live. Payment ≠ appointment acceptance.

## R10 Operations
- R10.1 Verification queues, facility approvals, support tickets (incl. booking disputes & data requests), incidents,
  audit search, payment reconciliation, platform metrics.

## Non-functional
- Lightweight pages (no heavy UI frameworks), efficient paginated APIs, graceful offline states, no sensitive data in
  local storage, WCAG 2.1 AA target, structured logs with redaction, health checks, CI.
