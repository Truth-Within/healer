# Privacy and Consent

HEALER handles health information, which Uganda's Data Protection and Privacy Act 2019 treats as *special personal
data* (s.9). This document describes how the implementation collects, uses, shares and retains personal data. It is
an engineering document, **not legal advice**; a Ugandan data-protection lawyer must review it before launch (see
`docs/regulatory/UGANDA_REGULATORY_RESEARCH.md`).

## Principles applied in the code
1. **Minimum collection.** No national ID numbers, no continuous location. Precise location is used only for a search
   the user starts, and is not stored with the search. Saved addresses are explicit and deletable.
2. **Patient control.** Access by anyone other than the patient needs a recorded basis: a care relationship, a
   consent record, or participation in a specific appointment.
3. **Purpose limitation.** Consent records name a grantee, a purpose, scopes and a duration.
4. **Accountability.** Every access to records, every denial and every consequential action is audit-logged.
5. **No real patient data in development.** Seed data, tests and demos use synthetic people (`@example.com`,
   names prefixed "Demo").

## Data categories

| Category | Examples | Where | Who can read |
|---|---|---|---|
| Account | name, email/phone, password hash, language, accessibility preferences | `users` | the user; ops support (limited fields) |
| Patient profile | date of birth, sex (optional), emergency contact, language, accessibility needs | `patient_profiles` | patient, care-relationship holders, consented professionals (`profile`) |
| Appointments | time, professional, reason (free text), status history | `appointments`, `appointment_events` | patient, the professional, facility staff of that facility |
| Documents | lab reports, prescriptions uploaded as files | `medical_documents`, encrypted files | patient, care holders with `documents`, consented professionals (`documents`), Healer AI only with `ai_assistant` consent |
| Clinical notes | professional notes per appointment | `clinical_notes` | author; patient sees signed notes; other professionals with `clinical_notes` consent |
| Messages | appointment-scoped messages | `messages` | the appointment's participants |
| Payments | amount, status, provider reference | `payments`, `refunds` | payer; ops finance (ops_admin) |
| AI conversations | messages, tool calls, usage | `ai_*` | the user; ops sees usage totals, not content |
| Audit | who did what, when | `audit_events` | ops_admin |

## Consent model (implemented)
- `ConsentRecord`: patient → grantee (`professional`, `facility`, `ai_assistant`), purpose (free text), scopes from
  `documents`, `clinical_notes`, `profile`, `appointment_history`, optional expiry, revocable at any time.
  Revocation is immediate because access checks read the table on every request.
- Grantees must be verified professionals or facilities; unverified grantees are refused (`invalid_grantee`).
- `CareRelationship` (family): `guardian_of_minor` (created by the guardian for a dependant) or
  `authorized_representative` (requested by the representative and **accepted by the adult patient**), with scopes
  `appointments`, `documents`, `reminders`, `messaging`. Either side can revoke.
- Appointment participation grants the professional access to what the booking contains, not to the patient's
  document history.
- **Healer AI** reads documents only when the patient has given `ai_assistant` consent with `documents` scope, and
  only for the patient the conversation is about. The model provider receives the extracted text of that document
  for that turn.

## Sharing with third parties
- **AI model providers**: when a cloud model is configured (`HEALER_AI_PROVIDERS`), conversation text and tool
  results for that turn are sent to the provider. No coordinates, contact details or other users' data are sent.
  Default configuration uses the offline `rules` provider and sends nothing. Before enabling a cloud provider in
  production: a data-processing agreement, a cross-border transfer assessment under DPPA s.19, and a privacy-notice
  update are required.
- **Payment providers**: none connected; the sandbox keeps everything local.
- **Email/SMS**: SMTP when configured; SMS not connected. Message bodies are scrubbed from the outbox after sending.

## Retention (proposed — requires legal confirmation)

| Data | Proposed retention | Status |
|---|---|---|
| Audit events | 7 years | append-only in DB; deletion job not implemented |
| Signed clinical notes | per medical-records rules (to be confirmed with UMDPC guidance) | immutable in DB |
| Payments/refunds | 7 years (tax) | kept |
| AI conversations | 12 months, deletable by the user at any time | user delete implemented; age-based purge not implemented |
| Outbox message bodies | until delivered | scrubbed by the worker |
| Accounts after deletion request | personal fields erased within 30 days except records with retention duties | request recorded (`deletion_requested`); erasure job **not implemented** |

## Data subject rights (implemented endpoints)
- Access/portability: `GET /api/v1/records/export` returns the patient's data as JSON (`healer-export-v1`).
- Correction: `PATCH /api/v1/me`, `PATCH /api/v1/patients/{id}`.
- Deletion: `POST /api/v1/me/deletion-request` marks the account and audits the request; operations complete it.
- Consent withdrawal: `POST /api/v1/consents/{id}/revoke`, `POST /api/v1/family/{id}/revoke`.

## Before launch
1. Register with the Personal Data Protection Office (Data Protection and Privacy Regulations 2021, reg. 13).
2. Data Protection Impact Assessment covering AI processing and cross-border hosting.
3. Patient-facing privacy notice and consent wording in English and validated local languages.
4. Implement the erasure and retention jobs above.
5. Appoint a data protection officer and breach-notification procedure (see `INCIDENT_RESPONSE.md`).
