# Deployment Guide

> **No production deployment exists and none is authorised.** HEALER must not serve real patients until the launch
> blockers in `docs/development/PROGRESS.md` are closed (regulatory, clinical review, PDPO registration, security
> review). This guide describes how a staging or future production environment should be built.

## Topology
```
Internet ─▶ TLS load balancer / reverse proxy (HSTS, request size limit, WAF optional)
              ├─▶ web  (Next.js, 2+ instances)   ── /api rewrite ─┐
              └─▶ api  (uvicorn, 2+ instances)  ◀────────────────┘
                    ├─▶ PostgreSQL 16 + PostGIS (managed, private network, encrypted at rest, PITR)
                    ├─▶ Redis (rate limits; private network)
                    └─▶ file storage volume or object store (encrypted at rest; app also encrypts each file)
              worker (1 instance) ─▶ same DB / Redis / files / SMTP
```
Hosting region must satisfy the cross-border assessment (DPPA s.19); keep DB, files and backups in the same
approved region.

## Images
```bash
docker build -t healer-api:<git-sha> backend
docker build -f apps/web/Dockerfile --build-arg HEALER_API_ORIGIN=http://api.internal:8000 -t healer-web:<git-sha> .
```
- `HEALER_API_ORIGIN` is compiled into the web build, so build one web image per environment.
- Images run as uid 10001, contain no secrets, and expose 8000 (API) and 3000 (web). Tag by commit SHA; never deploy
  `latest`.
- The API image's healthcheck calls `/api/v1/health`; use `/api/v1/health/ready` (DB + PostGIS) for readiness.

## Required configuration (staging/production)
| Variable | Notes |
|---|---|
| `HEALER_ENVIRONMENT` | `staging` or `production` — enables startup security validation |
| `HEALER_DATABASE_URL` | dedicated role with least privilege at runtime; a separate migration role may own the schema |
| `HEALER_JWT_SECRET` | ≥ 32 random chars, from a secret manager |
| `HEALER_FILE_ENCRYPTION_KEY` | base64 of 32 random bytes; **losing it makes all stored files unreadable** — back it up in the secret manager |
| `HEALER_COOKIE_SECURE` | `true` |
| `HEALER_CORS_ORIGINS` | exact origins (mobile does not need CORS) |
| `HEALER_REDIS_URL` | required with more than one API instance |
| `HEALER_EMAIL_BACKEND` + `HEALER_SMTP_*` | `smtp`; `console` is refused |
| `HEALER_SMS_BACKEND` | `disabled` until an SMS provider is integrated |
| `HEALER_PAYMENT_PROVIDERS` | `["sandbox"]` allowed in staging only; `[]` in production until a real provider is integrated |
| `HEALER_SANDBOX_WEBHOOK_SECRET` | random, staging only |
| `HEALER_AI_PROVIDERS` | `["rules"]` until a DPA and live evaluation exist; then e.g. `["anthropic","rules"]` + `HEALER_ANTHROPIC_API_KEY` |
| `HEALER_EMERGENCY_CONTACTS` | confirmed local emergency numbers |
| `FORWARDED_ALLOW_IPS` | the reverse proxy's address(es), so client IPs for rate limiting are trustworthy |

The app refuses to start with development defaults (see `SECURITY_ARCHITECTURE.md`).

## Release procedure
1. CI green on the commit (lint, tests, migration check, audits, image builds).
2. Back up the database (or confirm the latest PITR point).
3. Run migrations once, from a one-off task: `alembic upgrade head`. Migrations are written to be backward-compatible
   with the previous app version (expand → migrate → contract) so they can run before the new code.
4. Roll out API, then worker, then web, with health/readiness gates.
5. Smoke test: `/health/ready`, login, discovery search, one sandbox booking in staging.
6. Roll back by redeploying the previous image tag. Do **not** run `alembic downgrade` in production without a
   reviewed plan; restore from backup if a migration must be undone.

## Never
- Run `seed-demo` outside development (the command refuses), or point development tools at production data.
- Expose PostgreSQL or Redis publicly.
- Put provider keys in web or mobile builds.
- Enable a real payment or SMS provider without a signed contract, credentials in the secret manager and a test plan.
