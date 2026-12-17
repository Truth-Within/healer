# Progress

Last updated: 2026-12-17. All results below come from commands actually run in the development container; nothing
here is projected. "Push" status is at the end.

## Summary of verification (latest run)

| Check | Command | Result |
|---|---|---|
| Backend tests | `cd backend && uv run pytest` | **95 passed** (PostgreSQL 16 + PostGIS 3.4) |
| Backend lint/format | `ruff check .` / `ruff format --check .` | clean |
| Migrations | `alembic upgrade head`, `alembic check`, downgrade to 0001 and back | no drift; up/down succeeded |
| Python dependency audit | `pip-audit` on the locked runtime requirements | no known vulnerabilities |
| JS dependency audit | `pnpm audit --prod` | no known vulnerabilities (after `minimatch` override) |
| Typecheck | `pnpm -r typecheck` (web, mobile, shared types) | clean |
| Web build | `pnpm --filter @healer/web build` | succeeds (13 routes) |
| Web E2E | Playwright, 3 journeys against real API + seeded synthetic DB | **3 passed** |
| Mobile bundle | `expo export --platform android` | bundled (621 modules, Hermes); not run on a device |
| Docker images | API and web images built | built (see note) |
| Compose stack | db, redis, api, worker, web | API ready, web pages 200, `/api` proxied, worker clean |
| CI | `.github/workflows/ci.yml` | written; **not yet run on GitHub** (repository not pushed) |

Docker note: in this sandbox, containers cannot reach the network without the sandbox's proxy CA, so images were built
from temporary copies of the Dockerfiles that add that CA (kept outside the repo). The committed Dockerfiles are
unchanged by this and are built as-is by the CI `docker` job.

## Phases

### Phase 0 — Discovery ✅
Environment audit (`ENVIRONMENT_AUDIT.md`), project state (`PROJECT_STATE.md`): empty workspace, no prior HEALER or
Nodin code; GitHub repository not creatable from this session. Commit `69808ca`.

### Phase 1 — Foundation ✅
Vision, requirements, initial architecture, ADR-001…014, implementation plan, schema design. Commit `69808ca`.

### Phase 2–3 — Core backend and accounts ✅
FastAPI app, config validation, DB/migrations, error envelope, JSON logging, health/readiness, Argon2id auth,
rotating refresh tokens with reuse detection, TOTP MFA, lockout, rate limiting, RBAC + ABAC, append-only audit,
patient/professional/facility accounts, consent, family relationships. Commits `a1ce75e`, `5c962d9`.

### Phase 4 — Verification ✅
Licence/qualification evidence (encrypted), verification cases and events, ops queue (start, request info,
approve, reject), suspend/reinstate/revoke, expiry sweep. Regulators seeded (UMDPC, UNMC, AHPC, Pharmacy Board).
Commit `5c962d9`.

### Phase 5 — Discovery and location ✅
PostGIS search for verified professionals and facilities with distance, radius and filters; home-visit radius check.
Commit `9716db9`.

### Phase 6 — Appointments ✅
Slots (single and generated), request → confirm/decline/propose, reschedule, cancel, outcomes, waitlist,
notifications, request expiry. Double booking prevented by an exclusion constraint, a partial unique index and row
locks; idempotency keys. Commit `9716db9`.

### Phase 7 — Healer AI ✅
Deterministic emergency screen, provider-agnostic gateway (Anthropic via official SDK, OpenAI-compatible, offline
rules), tools executed as the user, pending actions with explicit confirmation and re-validation, output guard,
consent-gated document explanation, curated sourced knowledge, reminders, usage/cost tracking. Commit `e1f6953`.

### Phase 8 — Care delivery ✅ (video boundary documented)
Appointment-scoped messaging, referrals, home-visit validation, follow-up reminders. Calls are not hosted; the apps
say so. Commit `fa8f0d2`, `113d1ba`.

### Phase 9 — Payments and records ✅ (sandbox)
Payment abstraction, sandbox provider with HMAC webhooks and idempotent events, refunds and reconciliation; real
providers return `integration_not_configured`. Encrypted documents, clinical notes with signing and DB-enforced
immutability, amendments, data export. Commit `fa8f0d2`.

### Phase 10 — Family, language, accessibility ✅ / 🟡
Dependants and authorised representatives with scopes and acceptance ✅. Language preference stored; reference list
marks only English as validated 🟡. Accessibility preferences stored; web uses semantic HTML, labels and focus styles
🟡 (no formal audit).

### Phase 11 — Operations ✅
Support tickets, incidents, audit search (audited), analytics overview, user/role administration, refunds and
reconciliation, AI usage. Worker for outbox, reminders and expiries. Commit `fa8f0d2`.

### Web and mobile ✅ / 🟡
Next.js app with patient, professional, facility and ops areas on the real API; Playwright E2E (`6f48ecd`; a React
effect-cleanup crash found by E2E was fixed). Expo app with login, discovery, booking, appointments and Healer AI
(`536784c`) 🟡 — not yet run on a device.

### Phase 12 — Hardening ✅
`ruff format` applied (`51f171b`); Dockerfiles, compose and CI (`600df19`); Docker fixes found by running the stack
(`1bdb786`); startup refuses wildcard CORS and production sandbox payments, with tests (`113d1ba`); dependency audits
clean.

### Phase 13 — Release preparation ✅ / blocked
All required documentation written (see README index). **Push to GitHub blocked** — see below.

## Launch blockers
These must be resolved before any real patient uses HEALER:
1. **Regulatory**: legal review of `docs/regulatory/UGANDA_REGULATORY_RESEARCH.md`; PDPO registration; DPIA; agreed
   licence-verification procedure with each council; guidance on remote consultations.
2. **Clinical**: licensed Ugandan clinician review of Healer AI knowledge, lab wording and emergency messages;
   confirm emergency numbers (912).
3. **AI**: live red-team and task evaluation with the chosen cloud model (plan in
   `docs/ai/AI_SAFETY_AND_EVALUATIONS.md`); DPA with the provider.
4. **Security**: MFA enforcement for ops/facility admins, CSP, malware scanning of uploads, key rotation, external
   penetration test, secret scanning in CI.
5. **Integrations**: real payment provider, SMS provider — contracts and credentials required.
6. **Privacy jobs**: account erasure and retention purge jobs.
7. **Languages**: validated Luganda/Swahili content and red flags.
8. **Mobile**: device testing, home-visit address/pin flow, store builds.

## Next tasks (engineering)
Run CI on GitHub once pushed; erasure/retention jobs; MFA enforcement; CSP; mobile home-visit flow; i18n framework
for web/mobile; live AI evaluation harness; staging environment.

## GitHub push status
**Not pushed.** The target repository `Truth-Within/healer` does not exist or is not accessible to this session:
creating it via the API returned HTTP 403, and attaching it returned "not found or no access". No remote is
configured. Steps for the owner: create a **private** repository `Truth-Within/healer` (empty, no README), give the
Claude GitHub App access to it, then ask for the push to be retried.
