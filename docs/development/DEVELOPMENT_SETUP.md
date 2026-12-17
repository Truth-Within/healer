# Development Setup

## Prerequisites
| Tool | Version used | Notes |
|---|---|---|
| Python | 3.13 | managed by `uv` |
| uv | 0.11.x | `pip install uv` or the official installer |
| Node.js | 22 LTS | `engines.node >= 22` |
| pnpm | 10.28.0 | `corepack enable` picks the pinned version |
| PostgreSQL + PostGIS | 16 + 3.4 | via Docker (`postgis/postgis:16-3.4`) or a local install |
| Docker | 24+ with compose v2 | optional but simplest |

## 1. Database
```bash
docker compose -f infrastructure/docker/docker-compose.yml up -d db redis
```
This creates `healer_dev` with the **development-only** password `healer_dev_only`. Tests use a separate database:
```bash
docker compose -f infrastructure/docker/docker-compose.yml exec db \
  psql -U healer -d healer_dev -c "CREATE DATABASE healer_test"
```
Migrations create the extensions (`postgis`, `citext`, `btree_gist`); the role needs permission to do so.

## 2. Backend
```bash
cp .env.example .env            # placeholders only
cd backend
uv sync
uv run alembic upgrade head
HEALER_DEMO_PASSWORD='<pick one>' uv run python -m app.cli seed-demo   # synthetic data; development only
uv run uvicorn app.main:app --reload --port 8000
uv run python -m app.worker     # second terminal: outbox, reminders, expiry jobs
```
Settings are environment variables prefixed `HEALER_` (see `backend/app/core/config.py` and `.env.example`).
The seed prints the synthetic demo accounts it created (ops verifier, patient, professionals). Seeded professionals
are marked verified with the reason "SEEDED DEMO DATA — no real verification performed".

Create an operations user without seed data:
```bash
HEALER_NEW_USER_PASSWORD='<password>' uv run python -m app.cli create-ops-user --email ops@example.com --name 'Ops Admin' --role ops_admin
```

## 3. Web
```bash
pnpm install
pnpm web:dev                    # http://localhost:3000, proxies /api to HEALER_API_ORIGIN (default http://localhost:8000)
```

## 4. Mobile
```bash
cd apps/mobile
EXPO_PUBLIC_API_URL=http://<your-LAN-IP>:8000 npx expo start
```
The Android emulator default is `http://10.0.2.2:8000`. Use HTTPS outside local development.

## 5. Tests and checks
```bash
cd backend
uv run ruff check . && uv run ruff format --check .
uv run pytest                    # needs healer_test; override with HEALER_DATABASE_URL
uv run alembic check             # models and migrations in sync
cd .. && pnpm -r typecheck
pnpm --filter @healer/web build
# E2E: start API (with seeded data) on :8000 and `pnpm --filter @healer/web start` on :3000, then
pnpm --filter @healer/web e2e    # set PW_CHROMIUM_PATH to use a preinstalled Chromium
```

## 6. After changing the API
```bash
cd backend && PYTHONPATH=. uv run python scripts/export_openapi.py && cd .. && pnpm types:generate
```

## 7. Optional: Healer AI with a cloud model
Default is the offline `rules` provider. To try Anthropic locally, set in `.env` (never commit):
```
HEALER_AI_PROVIDERS=["anthropic","rules"]
HEALER_ANTHROPIC_API_KEY=<your key>
```
Keys stay on the server. Use synthetic conversations only.

## Data rules
Synthetic data only: `@example.com` emails, "Demo" names, Kampala coordinates for fictional places. Never import
real patient data into any development or test database.
