# System Architecture

This describes HEALER as built. The original design is in `INITIAL_ARCHITECTURE.md` (diagram and rationale still
hold); decisions are in `ARCHITECTURE_DECISIONS.md` (ADR-001…014).

## Deployables

| Process | Code | Runs | Scales |
|---|---|---|---|
| API | `backend/app/main.py` (FastAPI, uvicorn) | `uvicorn app.main:app` | horizontally; needs Redis for shared rate limits |
| Worker | `backend/app/worker.py` | `python -m app.worker` (loop) or `--once` (cron) | one instance is enough; jobs use `SKIP LOCKED` so more are safe |
| Web | `apps/web` (Next.js 16, React 19) | `next start` | horizontally; stateless |
| Mobile | `apps/mobile` (Expo SDK 58, React Native 0.88) | app stores (not yet) | — |
| PostgreSQL 16 + PostGIS 3.4 | — | managed DB in production | vertical + read replicas later |
| Redis 7 (optional) | — | rate limiting | — |

The web app calls the API **same-origin** through a Next.js rewrite (`/api/*` → `HEALER_API_ORIGIN`, set at build
time), so the refresh cookie stays first-party and CORS is not needed for the browser. Mobile calls the API directly
with a bearer token.

## Backend modules (`backend/app/modules/`)

| Module | Owns | Key rules |
|---|---|---|
| identity | users, roles, sessions, one-time codes; `/auth`, `/me` | Argon2id, refresh rotation + reuse detection, TOTP, lockout |
| patients | patient profiles, saved addresses, consent endpoints; `access.py` policy | ABAC for every patient-data read |
| family | care relationships | guardian of minor / authorised representative (adult must accept) |
| consent | consent records | grantee, purpose, scopes, expiry, revocation |
| professionals | profiles, licences, qualifications, slots, reference data | only verified + active are discoverable |
| facilities | facilities, services, members, affiliations | membership-based access |
| verification | cases, events, evidence | human state machine; expiry sweep; evidence encrypted |
| discovery | PostGIS search | `ST_DWithin` + `ST_Distance` on geography; verified only |
| appointments | slots, appointments, events, waitlist | request → accept/decline/propose; DB-level double-booking guards; idempotency |
| notifications | in-app notifications, outbox, reminders | transactional outbox delivered by worker |
| records | documents, clinical notes, export | encrypted files; signed notes immutable (trigger) |
| payments | payments, events, refunds; provider interface | sandbox only; HMAC webhooks; payment ≠ confirmation |
| messaging | appointment-scoped messages | participants only; open or 14-day follow-up window |
| referrals | referrals between verified professionals/facilities | from own confirmed/completed appointment |
| ops | support tickets, incidents, audit view, analytics, user admin | ops roles; audit reads are themselves audited |
| audit | `audit_events` and `record()` helper | append-only (trigger) |

`backend/app/ai/` is Healer AI (see `docs/ai/HEALER_AI_ARCHITECTURE.md`). Its tools call the same service functions as
the HTTP API with the end user's identity.

Module rule: modules call each other's **service functions or models**, never each other's routers. Routers do HTTP
concerns (schemas, status codes); services hold rules and write audit events.

## Request lifecycle
1. `RequestContextMiddleware` assigns `X-Request-ID`, sets security headers, logs one JSON line per request.
2. `get_principal` decodes the access token, loads the user and roles from the database (no role claims in tokens).
3. Router validates input with Pydantic, calls the service.
4. Service checks policy (RBAC + ABAC), performs the change, writes `audit_events`, enqueues outbox messages — all in
   the request's transaction. Denials are audited in a separate transaction.
5. Errors map to the envelope `{"error": {"code", "message", "details"}}`.

## Concurrency and integrity
- **Double booking** is prevented in the database: a GiST exclusion constraint stops overlapping slots per
  professional; a partial unique index allows one active appointment per slot; booking locks the slot row
  (`SELECT … FOR UPDATE`) and sets it `held` → `booked`.
- **Idempotency**: booking and payment creation require `Idempotency-Key`; unique per user.
- **Webhooks**: unique `(provider, provider_event_id)`; duplicates acknowledged without re-processing.
- **Worker jobs**: `FOR UPDATE SKIP LOCKED`, bounded retries (5) for outbox delivery.

## Background jobs (`app/worker.py`)
`deliver_outbox` (email/SMS adapters; body scrubbed afterwards), `send_reminders`, `expire_stale_requests`
(unanswered appointment requests), `expire_ai_actions`, `expire_lapsed` (licence/verification expiry).

## Integrations and their real status

| Integration | Status |
|---|---|
| Email | SMTP adapter; `console` backend for development only |
| SMS | not connected (`console`/`disabled`) |
| Payments | sandbox provider only; real providers raise `integration_not_configured` (503) |
| Regulator registers | none — human verification |
| Maps/geocoding | none — the client supplies coordinates (device location or a map pin); distance by PostGIS |
| AI providers | Anthropic (official SDK) and OpenAI-compatible adapters, offline `rules` fallback; default config uses `rules` only |
| Video/audio calls | not hosted; professionals may attach an external link |

## Shared types
`backend/scripts/export_openapi.py` writes `packages/shared-types/openapi.json`; `pnpm types:generate` produces
`src/api.d.ts` used by web and mobile. Regenerate after any API schema change.
