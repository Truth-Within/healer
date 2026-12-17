# Database Design

PostgreSQL 16 with extensions `postgis`, `citext` and `btree_gist`. UUIDs are generated in Python.
Migrations: `backend/alembic/versions/` (0001 initial schema, 0002 reminders, 0003 signed-note guard). Models are
the source of truth; `alembic check` in CI fails if models and migrations drift.

## Conventions
- UUID primary keys; `created_at`/`updated_at` as `timestamptz` (UTC). Display time zone is Africa/Kampala.
- Enumerations stored as strings with `CHECK` constraints (easy to evolve, readable in SQL).
- Geography as `geography(Point, 4326)` with GiST indexes. Coordinates never leave the backend except to the user
  who supplied them.
- Money as integer minor units plus ISO currency (`UGX` has no minor unit, so amounts are whole shillings).
- Soft deletion (`deleted_at`) for medical documents and clinical notes; other hard deletion is reserved for retention
  jobs (not yet implemented).

## Tables by module (40)

| Module | Tables |
|---|---|
| identity | `users`, `user_roles`, `auth_sessions`, `one_time_codes` |
| patients / family / consent | `patient_profiles`, `saved_addresses`, `care_relationships`, `consent_records` |
| professionals | `professional_profiles`, `professional_licences`, `professional_qualifications`, `regulators` |
| facilities | `facilities`, `facility_services`, `facility_members`, `facility_affiliations` |
| verification | `verification_cases`, `verification_events`, `stored_files` (encrypted evidence and documents) |
| appointments | `appointment_slots`, `appointments`, `appointment_events`, `waitlist_entries` |
| notifications | `notifications`, `outbound_messages` (outbox), `reminders` |
| records | `medical_documents`, `clinical_notes` |
| payments | `payments`, `payment_events`, `refunds` |
| messaging / referrals | `messages`, `referrals` |
| ops | `support_tickets`, `incidents` |
| audit | `audit_events` |
| ai | `ai_conversations`, `ai_messages`, `ai_tool_executions`, `ai_usage` |

## Key relationships
- `users 1─0..1 patient_profiles` (own profile); dependants are `patient_profiles` with `user_id NULL` and
  `created_by_user_id` = guardian, linked by `care_relationships`.
- `users 1─0..1 professional_profiles 1─* professional_licences ─* regulators`.
- `professional_profiles 1─* appointment_slots 1─* appointments *─1 patient_profiles`.
- `appointments 1─* appointment_events` (status history), `1─* messages`, `1─* clinical_notes`, `1─* payments`.
- `verification_cases` reference a subject (`professional` or `facility`) and have `verification_events`.

## Integrity rules enforced by the database

| Rule | Mechanism |
|---|---|
| No overlapping slots per professional | `ex_slots_no_overlap EXCLUDE USING gist (professional_id WITH =, tstzrange(starts_at, ends_at) WITH &&) WHERE status <> 'blocked'` |
| One active appointment per slot | partial unique index `uq_appointment_active_slot (slot_id) WHERE status IN ('requested','change_proposed','confirmed')` |
| Booking idempotency | unique `(booked_by_user_id, idempotency_key)` |
| Webhook replay | unique `(provider, provider_event_id)` on `payment_events` |
| Payment idempotency | unique `(payer_user_id, idempotency_key)` and `(provider, provider_reference)` |
| Audit log append-only | trigger `trg_audit_events_immutable` raises on UPDATE/DELETE |
| Signed clinical notes immutable | trigger `clinical_notes_signed_immutable` raises on UPDATE/DELETE of signed notes |
| Unique emails case-insensitively | `citext` column with unique index |

## State machines
- **Verification** (`professional_profiles.verification_status`, same for facilities): `draft → submitted →
  pending_review → (info_required ↺) → verified | rejected`; `verified → expired | suspended | revoked`.
  Every transition writes a `verification_events` row with actor and reason.
- **Slot**: `open → held → booked`; `held → open` on decline/expiry/cancel; `blocked` when withdrawn.
- **Appointment**: `requested → confirmed | declined | change_proposed | cancelled | expired`;
  `change_proposed → confirmed | cancelled`; `confirmed → completed | no_show | cancelled`.
  `requested` is never shown as confirmed.
- **Payment**: `initiated → pending → succeeded | failed | cancelled`; `succeeded → refunded | partially_refunded`.
  Refunds: `requested → approved → processed`, or `rejected`. Payment status never changes appointment status.

## Indexes worth knowing
GiST on `facilities.location`, `professional_profiles.base_location`, `saved_addresses.location`;
`ix_slots_prof_start`; `ix_appointments_patient`, `ix_appointments_professional`; partial `ix_reminders_due`.

## Operations
- Apply: `uv run alembic upgrade head`. Downgrade is supported to 0001 and was tested; downgrading 0001 drops
  everything — never run against an unknown environment.
- Tests truncate all tables except `alembic_version`, `regulators`, `spatial_ref_sys` after each test.
