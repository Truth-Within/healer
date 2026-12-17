# Initial Architecture

## Shape: a modular monolith

```
                ┌──────────────────────────┐      ┌──────────────────────┐
  Browser ─────▶│ web/ (Next.js, TS)       │      │ mobile/ (Expo RN, TS)│
                │ Patient · Professional · │      │ Patient foundation   │
                │ Facility · Operations    │      └──────────┬───────────┘
                └────────────┬─────────────┘                 │
                  same-origin /api rewrite             HTTPS + bearer
                             ▼                               ▼
                ┌──────────────────────────────────────────────────────┐
                │ backend/ — FastAPI, one deployable, /api/v1           │
                │                                                       │
                │  identity  patients  family  consent  professionals   │
                │  facilities  verification  discovery  appointments    │
                │  notifications  records  payments  messaging          │
                │  referrals  ops  audit                                │
                │                                                       │
                │  ai/ — Healer AI: safety → gateway → provider adapters│
                │        tools call the SAME domain services, with the  │
                │        caller's identity and permissions              │
                └───────┬───────────────┬──────────────────┬────────────┘
                        ▼               ▼                  ▼
                 PostgreSQL 16     Redis (rate        Encrypted file store
                 + PostGIS 3.4     limits, optional)  (local dir / S3-compatible)
                        ▲
                 worker process (`python -m app.worker`): outbox delivery,
                 reminders, licence-expiry sweeps, hold expiry
```

### Why this shape
- One team, one product, early stage: a monolith with strict module boundaries is cheaper to build, test and
  operate than services. Each module owns its models, schemas, service functions and router.
- Modules talk to each other through **service functions**, never through each other's routers.
- Healer AI is not given database access. Its tools are thin wrappers over the same service functions used by
  the HTTP API, invoked with the end user's identity, so every authorization rule applies identically.

### Boundaries designed for later extraction
| Candidate | Seam already in place |
|---|---|
| Healer AI | `app/ai` depends only on domain service functions + its own tables; provider adapters behind `AIProvider` |
| Payments | `PaymentProvider` interface; provider callbacks stored as `payment_events` |
| Notifications | transactional outbox table + worker; channel adapters |
| File storage | `FileStore` interface (local encrypted directory now, S3-compatible later) |

## Cross-cutting
- **AuthN**: first-party. Argon2id password hashes; 15-minute JWT access tokens; rotating opaque refresh tokens
  (hashed in DB) with reuse detection; optional TOTP MFA; one-time codes for verification and recovery.
- **AuthZ**: roles (RBAC) for coarse access + policy functions (ABAC) for ownership, family authority, consent,
  facility membership and appointment participation. Enforced in services, not just routers.
- **Audit**: append-only `audit_events` (DB trigger blocks UPDATE/DELETE) for sensitive reads and all changes.
- **Errors**: one envelope `{"error": {"code","message","details"}}`.
- **Data separation**: identity, patient profile, clinical notes, documents, AI conversations, bookings, payments
  and audit live in separate tables with separate access paths.

See `SYSTEM_ARCHITECTURE.md` for the current, detailed description and `ARCHITECTURE_DECISIONS.md` for decisions.
