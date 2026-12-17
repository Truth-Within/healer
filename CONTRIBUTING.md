# Contributing to HEALER

## Ground rules
1. **Synthetic data only.** No real patient, professional or facility data in code, tests, fixtures, screenshots,
   issues or demos.
2. **No secrets in git.** Configuration comes from environment variables; `.env.example` holds placeholders only.
3. **Truthful product behaviour.** Never show unverified professionals or facilities as verified, invent availability
   or prices, present sandbox payments as real, or claim an integration exists before it does.
4. **Safety-critical changes need review**: authorisation/consent (`patients/access.py`, `consent`, `family`),
   verification, booking concurrency, payments, records, and everything in `backend/app/ai/`.

## Workflow
- Branch from `main` (`feature/<topic>`, `fix/<topic>`); open a pull request; CI must pass.
- Conventional commit messages (`feat:`, `fix:`, `docs:`, `test:`, `build:`, `refactor:`, `style:`).
- Never force-push to `main` or rewrite shared history.

## Before you open a PR
```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest && uv run alembic check
cd .. && pnpm -r typecheck && pnpm --filter @healer/web build
```
- Add or update tests for every behaviour change; authorisation changes need a negative test (access denied).
- Schema change → Alembic migration (`uv run alembic revision --autogenerate -m "..."`, then review it by hand).
- API change → regenerate shared types (see `docs/development/DEVELOPMENT_SETUP.md` §6).
- Healer AI change → update `docs/ai/` and the evaluation tests; never let a consequential tool skip confirmation.
- Update `docs/development/PROGRESS.md` when a phase or major feature lands.

## Code conventions
- Backend: modules own their models, services and routers; modules call each other's services, not routers. Rules
  and audit events live in services. Errors use `AppError` subclasses with a stable `code`.
- Web/mobile: use generated types from `@healer/shared-types`; never call model providers from a client.
- Plain, kind language in user-facing text; say clearly when something is a request, a sandbox or not available.
