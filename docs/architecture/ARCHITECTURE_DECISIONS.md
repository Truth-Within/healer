# Architecture Decision Records

Format: context → decision → consequences. Status is `Accepted` unless noted.

## ADR-001 Modular monolith
**Context** Early product, single team, many tightly related workflows (booking ↔ verification ↔ payments).
**Decision** One FastAPI deployable with domain modules under `backend/app/modules/*` and `backend/app/ai`.
**Consequences** Simple deploys and transactions; must keep import discipline (services only). Seams for extraction
are listed in `INITIAL_ARCHITECTURE.md`.

## ADR-002 Python 3.13 + FastAPI + SQLAlchemy 2 (sync) + Alembic
**Context** Directive proposed FastAPI. Team needs typed validation and OpenAPI out of the box.
**Decision** FastAPI with synchronous SQLAlchemy 2 sessions (psycopg 3). Sync endpoints run in FastAPI's thread pool.
**Consequences** Simpler, well-understood transaction semantics; adequate throughput for MVP. Async can be adopted
per-endpoint later (e.g. websockets) without changing the data layer.

## ADR-003 PostgreSQL 16 + PostGIS for all geography
**Decision** `geography(Point,4326)` columns; `ST_DWithin`/`ST_Distance` for "near me", service radius and home-visit
eligibility. No LLM ever computes distance or proximity.
**Consequences** Deterministic, indexable (GiST) search. Requires PostGIS in every environment (provided in Docker image).

## ADR-004 Double-booking prevention in the database
**Decision** Two constraints: (1) exclusion constraint on `appointment_slots` forbidding overlapping non-blocked slots
per professional (`btree_gist`); (2) partial unique index allowing only one *active* appointment per slot. Services
also lock the slot row (`SELECT … FOR UPDATE`).
**Consequences** Concurrency safety does not depend on application code paths; races surface as 409 Conflict.

## ADR-005 First-party authentication
**Context** No identity provider account available; requirements include phone/email, MFA, recovery, roles.
**Decision** Argon2id, short-lived HS256 access JWT (15 min), rotating refresh tokens stored as SHA-256 hashes with
family-wide revocation on reuse, TOTP MFA (secret encrypted at rest), lockout after repeated failures.
Web keeps the refresh token in an `HttpOnly; SameSite=Strict` cookie scoped to `/api/v1/auth`; mobile receives it in
the body for secure storage.
**Consequences** Full control; we own its security. Migration to an external IdP (e.g. Keycloak) is possible because
authorization reads only `user_id` + roles.

## ADR-006 Verification is a human workflow with an auditable state machine
**Context** No public API for the Uganda eHealth licensing portal or council registers was found.
**Decision** Manual review: evidence upload → ops reviewer checklist → decision with reason; every transition is a
`verification_events` row + audit event. Professional status is derived only from decisions. Licence expiry is swept
by the worker and moves status to `expired`.
**Consequences** Honest "verified" badge; scaling needs reviewer capacity until an official integration exists.

## ADR-007 Healer AI: provider-agnostic gateway, deterministic safety first, tool confirmation
**Decision**
1. A deterministic clinical-safety screen runs **before** any model call; red flags stop navigation and return
   emergency guidance.
2. `AIGateway` routes to adapters (`anthropic`, `openai_compatible`, `rules`) in configured order with fallback.
   API keys live only on the server.
3. Tools are thin wrappers over domain services executed as the end user. Consequential tools (book, cancel,
   reschedule, reminder) never execute directly: they create a **pending action** the user confirms in the UI;
   confirmation re-validates everything server-side.
4. Output guard: replies claiming success without a confirmed tool result, naming professionals absent from tool
   results, or self-identifying as a doctor are replaced.
5. `rules` is a deterministic offline provider so the product and its tests work without any external model; it is
   labelled as such in the UI.
**Consequences** Safety does not depend on model behaviour; switching providers is configuration.

## ADR-008 Payments behind a provider interface; sandbox first
**Decision** `PaymentProvider` interface; `sandbox` provider (clearly labelled, environment=`sandbox`) whose outcomes
arrive only through HMAC-signed webhooks; MTN MoMo / Airtel Money adapters raise `integration_not_configured` until
credentials and approvals exist. Callbacks are idempotent (unique provider event id). Payment state never changes
appointment acceptance.

## ADR-009 Files encrypted at rest by the application
**Decision** AES-256-GCM per file with the file id as associated data, key from environment; `FileStore` interface
with a local-directory implementation. Magic-byte type validation, size limits, no public URLs.
**Consequences** Protection even if the bucket/volume leaks. Key rotation requires re-encryption job (documented gap).

## ADR-010 Transactional outbox + single worker instead of Celery
**Decision** Email/SMS and reminders are written to `outbound_messages` in the same transaction as the business
change; `python -m app.worker` delivers them and runs periodic sweeps.
**Consequences** No message is lost on rollback; no broker to run. Revisit (Celery/Arq/Redis Streams) if throughput
requires parallel workers — the worker already uses `FOR UPDATE SKIP LOCKED` so multiple instances are safe.

## ADR-011 One Next.js web app with role-aware areas
**Context** Directive suggested four separate portals.
**Decision** One Next.js app with `/patient`, `/professional`, `/facility`, `/ops` areas sharing a design system, each
guarded by role. Separation of *permissions* is enforced by the backend, not by deploying separate apps.
**Consequences** One build, consistent UX; the areas can be split into separate deployables later if needed.

## ADR-012 Expo (React Native) for mobile
**Decision** Expo-managed React Native with TypeScript, sharing generated API types with the web.
**Consequences** Fast iteration; native builds require EAS or local SDKs (not available in the build container).

## ADR-013 Shared API types generated from OpenAPI
**Decision** `packages/shared-types` is generated by `openapi-typescript` from the backend's OpenAPI schema; CI fails
if it is stale.

## ADR-014 Synthetic data only
**Decision** `python -m app.seed` creates clearly synthetic people (names prefixed "Demo"), facilities and coordinates
in Kampala. No real patient data in any non-production environment.
