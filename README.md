# HEALER

**Care should be closer.**

HEALER is a healthcare access and coordination platform from NodusWithin. It helps people in Uganda find verified
health professionals and facilities nearby, book and manage appointments, keep their documents and follow-ups in one
place, and get safe, non-diagnostic help from Healer AI.

> **Status: pre-release MVP, development only.** All data is synthetic. No real verification, payment, SMS or
> clinical service is connected. Do not use with real patients until the launch blockers in
> [docs/development/PROGRESS.md](docs/development/PROGRESS.md#launch-blockers) are resolved.

## Experiences

| Experience | Where | What works today |
|---|---|---|
| Healer Patient | web `/patient`, mobile | find verified professionals/facilities by distance, book, cancel, reschedule, documents, reminders, family access, Healer AI |
| Healer Professional | web `/professional` | profile, licence evidence, verification submission, slots, accept/decline/propose, outcomes, clinical notes, referrals |
| Healer Facilities | web `/facility` | facility profile, services, staff, affiliations, verification, facility appointments |
| Healer Operations | web `/ops` | verification queue, support tickets, incidents, audit log, refunds/reconciliation, analytics, user roles |
| Healer AI | web `/patient/assistant`, mobile | emergency screen, verified-only search, booking with explicit confirmation, record explanation with consent, reminders |

## Repository layout

```
backend/                 FastAPI modular monolith (Python 3.13), Alembic migrations, pytest suite
  app/core/              config, db, security, errors, rate limiting, geo
  app/modules/           identity, patients, family, consent, professionals, facilities, verification,
                         discovery, appointments, notifications, records, payments, messaging, referrals, ops, audit
  app/ai/                Healer AI: safety screen, gateway, provider adapters, tools, prompts, service
apps/web/                Next.js 16 web app (patient, professional, facility, operations areas) + Playwright E2E
apps/mobile/             Expo (React Native) app foundation
packages/shared-types/   TypeScript types generated from the backend OpenAPI schema
infrastructure/docker/   docker-compose stack (PostGIS, Redis, API, worker, web)
docs/                    product, architecture, security, regulatory, AI, operations and progress docs
```

## Quick start

See [docs/development/DEVELOPMENT_SETUP.md](docs/development/DEVELOPMENT_SETUP.md) for details.

```bash
cp .env.example .env                      # placeholders only; generate your own secrets
docker compose -f infrastructure/docker/docker-compose.yml up -d db redis
cd backend && uv sync && uv run alembic upgrade head
HEALER_DEMO_PASSWORD='<choose one>' uv run python -m app.cli seed-demo   # synthetic demo data
uv run uvicorn app.main:app --reload       # API on http://localhost:8000 (docs at /docs)
cd .. && pnpm install && pnpm web:dev      # web on http://localhost:3000
```

Tests: `cd backend && uv run pytest` · `pnpm -r typecheck` · `pnpm --filter @healer/web e2e` (needs API + web running).

## Documentation

- Product: [vision](docs/vision/PRODUCT_VISION.md) · [requirements](docs/requirements/PRODUCT_REQUIREMENTS.md) · [user stories](docs/requirements/USER_STORIES.md)
- Architecture: [system](docs/architecture/SYSTEM_ARCHITECTURE.md) · [decisions](docs/architecture/ARCHITECTURE_DECISIONS.md) · [database](docs/architecture/DATABASE_DESIGN.md) · [API](docs/api/API_DOCUMENTATION.md)
- Security & privacy: [security architecture](docs/security/SECURITY_ARCHITECTURE.md) · [privacy & consent](docs/privacy/PRIVACY_AND_CONSENT.md) · [SECURITY.md](SECURITY.md)
- Regulatory: [Uganda research](docs/regulatory/UGANDA_REGULATORY_RESEARCH.md)
- AI: [Healer AI architecture](docs/ai/HEALER_AI_ARCHITECTURE.md) · [safety & evaluations](docs/ai/AI_SAFETY_AND_EVALUATIONS.md)
- Engineering: [setup](docs/development/DEVELOPMENT_SETUP.md) · [plan](docs/development/IMPLEMENTATION_PLAN.md) · [progress](docs/development/PROGRESS.md) · [CONTRIBUTING.md](CONTRIBUTING.md)
- Operations: [deployment](docs/operations/DEPLOYMENT_GUIDE.md) · [backup & recovery](docs/operations/BACKUP_AND_RECOVERY.md) · [incident response](docs/operations/INCIDENT_RESPONSE.md)

## Principles

Verified means verified by a person against evidence. Availability and prices come from the database, never from a
model. Distance is computed by PostGIS. Consequential actions need the user's explicit confirmation. Sandbox is
labelled sandbox. Synthetic data only.

HEALER is a NodusWithin product and is separate from Nodin.
