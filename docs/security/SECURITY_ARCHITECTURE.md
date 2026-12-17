# Security Architecture

Scope: the HEALER backend API, worker, web app and mobile app as implemented in this repository. Status markers:
**Implemented** (code + tests), **Partial**, **Not yet** (required before launch).

## Threat model (summary)

| Asset | Main threats | Primary controls |
|---|---|---|
| Patient records, documents, notes | unauthorised access, insider browsing, exfiltration | ABAC on every read, consent records, audit log, encrypted files, no public URLs |
| Accounts and sessions | credential stuffing, token theft, session fixation | Argon2id, lockout, rate limits, short access tokens, rotating refresh tokens with reuse detection, HttpOnly cookie, MFA |
| Trust signals (verified badge) | fake professionals, forged evidence | human verification workflow, evidence stored encrypted, state machine with audit, expiry sweep |
| Bookings | double booking, race conditions, replay | DB exclusion constraint, row locks, idempotency keys |
| Payments | forged callbacks, replay, amount tampering | HMAC-verified webhooks, unique provider event ids, server-side amounts, sandbox label |
| Healer AI | prompt injection, data leakage, unsafe advice, unauthorised actions | tools run as the user, confirmation for consequential actions, deterministic emergency screen, output guard, no coordinates to the model |
| Infrastructure secrets | leakage via repo, logs, clients | env-only secrets, startup validation, log scrubbing, no provider keys in clients |

## Authentication — Implemented
- Passwords hashed with **Argon2id** (`argon2-cffi`), minimum 10 characters. **Not yet**: breached-password checks.
- Login lockout after `login_max_failures` (5) failures for `login_lockout_minutes` (15). Login, registration,
  password reset, messaging, booking, payments and AI messages are rate limited (`app/core/ratelimit.py`; Redis when
  `HEALER_REDIS_URL` is set, otherwise in-process — single instance only).
- **Access tokens**: HS256 JWT, 15 minutes, carry only the user id and session id. Roles are re-read from the database
  on every request, so revocation is immediate.
- **Refresh tokens**: random, stored hashed, rotated on every use; reuse of a rotated token revokes the whole session
  family. Web receives it in an `HttpOnly; Secure; SameSite=Strict` cookie scoped to `/api/v1/auth`; mobile
  (`X-Client: mobile`) receives it in the body and stores it in the OS keystore via `expo-secure-store`.
- **MFA**: TOTP (RFC 6238) enrolment, verification and disable with password re-entry. Not yet mandatory for
  operations roles — **Not yet**: enforce MFA for `ops_*` and `facility_admin` before launch.
- Email verification and password reset use single-use hashed codes with expiry.

## Authorisation — Implemented
- **RBAC** roles: `patient`, `professional`, `facility_admin`, `facility_staff`, `ops_verifier`, `ops_support`,
  `ops_admin`. Ops roles can only be granted by `ops_admin`; self-demotion is blocked; role changes revoke sessions.
- **ABAC** on patient data (`app/modules/patients/access.py`): the patient themself, an active `CareRelationship`
  with the needed scope (guardian of a minor or authorised representative), a professional with an active
  `ConsentRecord` for the scope, or a participant in the specific appointment. Every denial is written to the audit
  log in a separate transaction so it survives the request's rollback.
- Facility data requires facility membership; professional data edits require ownership.
- Verified status is never self-assigned; only ops verifiers move the verification state machine.

## Data protection — Implemented
- **Files** (verification evidence, medical documents) are type-checked by content (magic bytes), size-limited
  (10 MB), encrypted with **AES-256-GCM** (file id as associated data), stored under opaque keys, and only served
  through authorised, audited download endpoints with `Cache-Control: no-store`.
- **Clinical notes** become immutable once signed — enforced in the API and by a PostgreSQL trigger
  (`clinical_notes_signed_immutable`). Corrections are amendments that reference the signed note.
- **Audit log** (`audit_events`) is append-only, enforced by a trigger that rejects UPDATE/DELETE.
- **Outbound messages**: notification bodies are replaced with `[delivered]`/`[not delivered]` after the worker
  processes them; message notifications never contain the message text.
- Logs are JSON, carry a request id, and do not log request bodies, tokens or passwords.
- **Not yet**: database-level encryption at rest and backups encryption are deployment responsibilities (see
  `DEPLOYMENT_GUIDE.md`); field-level encryption of selected columns (e.g. national ID) is not implemented — the
  schema does not collect national ID numbers.

## Transport and web — Implemented / Partial
- API responses set `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and (unless an endpoint sets its own)
  `Cache-Control: no-store`. The web app sets `nosniff`, `Referrer-Policy: strict-origin-when-cross-origin` and
  `Permissions-Policy: camera=(), microphone=(), geolocation=(self)`.
- CORS is an explicit allow-list (`HEALER_CORS_ORIGINS`). The web app calls the API same-origin through a rewrite.
- **Partial**: a Content-Security-Policy for the web app is not yet set; TLS termination and HSTS are configured at
  the reverse proxy in deployment, not in the app.
- Uvicorn trusts `X-Forwarded-For` only from `FORWARDED_ALLOW_IPS` (default `127.0.0.1`).

## Configuration safety — Implemented
`Settings._validate_security` (tested in `tests/test_config.py`) refuses to start with a JWT secret shorter than 32
characters or a file key that is not 32 bytes, and in `staging`/`production` also with: the development JWT secret,
file key, sandbox webhook secret or database password, `cookie_secure=false`, console email/SMS backends, or a
wildcard CORS origin. In `production` the `sandbox` payment provider is refused. Secrets are
read only from the environment; `.env.example` contains placeholders only.

## Healer AI — Implemented
See `docs/ai/HEALER_AI_ARCHITECTURE.md`. Key controls: the model never receives raw database access, coordinates
or other users' data; every tool executes with the requesting user's permissions; booking, cancellation and
rescheduling become *pending actions* that the user confirms through a separate endpoint, which re-validates
everything; provider keys exist only on the server.

## Supply chain — Implemented
- Dependencies locked (`uv.lock`, `pnpm-lock.yaml`); CI runs `pip-audit` and `pnpm audit --prod`.
- At the last run both audits reported no known vulnerabilities (one transitive `minimatch` advisory was resolved
  with a pnpm override).
- Container images run as a non-root user (uid 10001) and contain no secrets.

## Known gaps before launch
1. Enforce MFA for operations and facility-admin roles.
2. Content-Security-Policy for the web app.
3. External penetration test and a dependency/secret-scanning step in CI (e.g. gitleaks) — not configured.
4. Malware scanning of uploaded files (content-type validation only today).
5. Key management: file-encryption key rotation is not implemented (single key from the environment).
6. Distributed rate limiting requires Redis in every multi-instance deployment.
7. Data Protection Impact Assessment and PDPO registration (see `UGANDA_REGULATORY_RESEARCH.md`).
