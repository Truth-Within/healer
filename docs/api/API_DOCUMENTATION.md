# API Documentation

- Base path: `/api/v1`. JSON over HTTPS. Interactive docs at `/docs` (Swagger UI) and `/redoc` in development.
- Machine-readable schema: `packages/shared-types/openapi.json` (118 paths), regenerated with
  `cd backend && PYTHONPATH=. uv run python scripts/export_openapi.py`.
- TypeScript types: `@healer/shared-types` (`Schemas["AppointmentOut"]`, etc.).

## Authentication
| Step | Request | Notes |
|---|---|---|
| Register | `POST /auth/register` `{account_type, full_name, email or phone, password, preferred_language, accept_terms}` | `account_type` `patient` or `professional`; facility admins register then create a facility |
| Log in | `POST /auth/login` `{identifier, password, mfa_code?}` | returns `access_token`; web gets refresh cookie, mobile (`X-Client: mobile`) gets `refresh_token` in body |
| Call | `Authorization: Bearer <access_token>` | 15-minute lifetime |
| Refresh | `POST /auth/refresh` | cookie (web) or `{refresh_token}` (mobile); rotates the refresh token |
| Log out | `POST /auth/logout` | revokes the session |
| MFA | `POST /auth/mfa/setup`, `/enable`, `/disable` | TOTP |

## Errors
Every error uses one envelope:
```json
{"error": {"code": "slot_unavailable", "message": "That time is no longer available.", "details": {}}}
```
Common codes: `unauthorized` (401), `forbidden` (403), `not_found` (404), `validation_error` (422),
`bad_request` (400), `conflict`, `slot_unavailable`, `invalid_transition`, `note_signed` (409), `action_expired` (410),
`rate_limited` (429), `integration_not_configured` (503), `invalid_credentials`/`account_locked` (401). Domain
errors use specific codes (e.g. `consultation_type_not_offered`, `messaging_closed`, `invalid_grantee`).

## Headers
- `Idempotency-Key` (8–100 chars) **required** on `POST /appointments` and `POST /payments`. Re-sending the same key
  returns the original result.
- `X-Request-ID` is returned on every response; send it with support requests.
- Webhooks: `X-Healer-Signature: <hex HMAC-SHA256 of the raw body>`.

## Endpoint groups

| Group | Paths | Who |
|---|---|---|
| Health | `GET /health`, `GET /health/ready` (checks DB and PostGIS) | public |
| Account | `GET/PATCH /me`, `POST /me/deletion-request`, `/auth/*` | signed-in user |
| Reference | `GET /reference/specialties`, `/professional-categories`, `/regulators`, `/languages` (`validated` flag) | public |
| Discovery | `GET /discovery/professionals?lat&lng&radius_km&specialty&category&consultation_type&language&max_fee&available_from&available_to&q`, `GET /discovery/facilities?…` | public; verified only; distance computed by PostGIS |
| Professionals | `GET /professionals/{id}`, `/availability`; `/professionals/me/*` (profile, licences, qualifications, slots, verification) | public / professional |
| Facilities | `/facilities`, `/facilities/{id}/(manage|services|members|affiliations|appointments|verification)` | public / facility members |
| Patients & family | `/patients`, `/patients/{id}`, `/addresses`; `/family`, `/family/dependants`, `/family/representatives`, `/family/request-access`, accept/revoke | patient / care holders |
| Consent | `GET/POST /consents`, `POST /consents/{id}/revoke` | patient |
| Appointments | `GET/POST /appointments`, `GET /appointments/{id}`, `/respond` (accept/decline), `/proposal`, `/reschedule`, `/cancel`, `/outcome`, `/messages` | participants |
| Waitlist | `GET/POST /waitlist`, `/waitlist/{id}/cancel` | patient |
| Records | `/records/documents` (upload multipart, list, download, delete), `/records/appointments/{id}/notes`, `/records/notes`, `PATCH /records/notes/{id}`, `/sign`, `GET /records/export` | patient / consented professional |
| Payments | `GET/POST /payments`, `GET /payments/{id}`, `/refunds`, `/sandbox/simulate` (non-production), `POST /payments/webhooks/{provider}` | payer / provider |
| Referrals | `GET/POST /referrals`, `/referrals/{id}/respond` | verified professionals, facilities |
| Notifications | `GET /notifications`, `POST /notifications/read`; `GET/POST /reminders`, `DELETE /reminders/{id}` | user |
| Support | `GET/POST /support/tickets` | user |
| Healer AI | `GET /ai/status`, `/ai/conversations` CRUD, `POST /ai/conversations/{id}/messages`, `POST /ai/actions/{id}/confirm|reject`, `GET /ai/ops/usage` | user / ops |
| Operations | `/ops/verification/*`, `/ops/support/tickets`, `/ops/incidents`, `/ops/audit`, `/ops/analytics/overview`, `/ops/users` (+ roles, status), `/ops/payments/*` | ops roles |

## Example: book an appointment
```http
GET /api/v1/discovery/professionals?lat=0.3136&lng=32.5811&radius_km=10&specialty=paediatrics
GET /api/v1/professionals/{id}/availability
POST /api/v1/appointments
Idempotency-Key: 6f1c2a8e-booking
{"patient_id": "...", "slot_id": "...", "consultation_type": "in_person",
 "reason": "Check-up", "confirm_fee": 50000, "acknowledged_request_not_confirmed": true}
→ 201 {"status": "requested", "status_label": "Requested — awaiting confirmation", ...}
```
The professional then calls `POST /appointments/{id}/respond {"action": "confirm"}` (or `decline`, or `propose`
with `proposed_slot_id`) → `confirmed`. A competing
request for the same slot gets `409 slot_unavailable`.

## Example: Healer AI booking with confirmation
```http
POST /api/v1/ai/conversations/{cid}/messages {"text": "Find a paediatrician near me", "location": {"lat": 0.31, "lng": 32.58}}
POST /api/v1/ai/conversations/{cid}/messages {"text": "book 1"}
→ reply.attachments.cards: [{"type": "pending_action", "action_id": "...", ...}]
POST /api/v1/ai/actions/{id}/confirm        → appointment request created (status "requested")
```

## Versioning
Breaking changes go to `/api/v2`; additive changes stay in v1. Mobile clients must tolerate unknown fields.
