# Incident Response

Applies to security incidents, personal-data breaches, safety incidents (e.g. Healer AI gave unsafe guidance, a
professional shown as verified should not have been) and service outages.

## Severity
| Sev | Examples | Response |
|---|---|---|
| 1 | confirmed exposure of health data; unverified professional shown as verified and seen by patients; unsafe AI advice reaching a user in an emergency; full outage | immediate; incident lead + engineering + DPO; updates hourly |
| 2 | suspected breach; partial outage of booking; payment reconciliation mismatch; repeated AI guard violations | within 1 hour |
| 3 | minor bug with no data or safety impact | next business day |

## Roles
Incident lead (coordinates, decides), technical lead (investigates, fixes), communications (users, partners), data
protection officer (breach assessment and regulator notification), clinical lead (safety incidents).

## Procedure
1. **Detect & declare** — from monitoring, a support ticket, a professional or a patient. Record it in Operations →
   Incidents (`POST /api/v1/ops/incidents`) with severity, summary and time detected.
2. **Contain** — options built into the product:
   - suspend or revoke a professional/facility verification (`/ops/verification/{type}/{id}/suspend|revoke`);
   - disable a user account and revoke sessions (`/ops/users/{id}/status`);
   - rotate `HEALER_JWT_SECRET` to invalidate every access token at once (refresh tokens are separate: disabling an
     account revokes its sessions; revoking all sessions platform-wide needs a SQL update on `auth_sessions`);
   - set `HEALER_AI_PROVIDERS=["rules"]` to cut off cloud AI immediately, or remove the assistant route at the proxy;
   - disable payments by setting `HEALER_PAYMENT_PROVIDERS=[]`.
3. **Investigate** — use `audit_events` (ops_admin: `/ops/audit`), request ids from logs, `ai_tool_executions` and
   `ai_messages` for AI incidents. Preserve evidence: snapshot the DB and logs before changes where possible.
4. **Eradicate & recover** — fix, deploy, restore from backup if needed (`BACKUP_AND_RECOVERY.md`).
5. **Notify** —
   - *Personal data breach*: the DPO assesses without delay. Uganda's DPPA 2019 (s.23) requires the data controller to
     notify the Personal Data Protection Office of a breach immediately and to notify affected data subjects; confirm
     the current procedure with counsel. Keep a record of every breach, notified or not.
   - *Safety incident*: inform affected users and, where a professional is involved, consider reporting to the
     relevant council (UMDPC, UNMC, AHPC, Pharmacy Board).
6. **Review** — blameless post-incident review within 5 working days: timeline, root cause, actions with owners;
   update this runbook and the AI evaluation set if relevant.

## AI-specific triggers
Any of: an emergency message not escalated; a diagnosis or dosage given; a booking claimed without confirmation; one
user's data shown to another. Treat as Sev 1–2, add the conversation (de-identified) to the red-team set, and do not
re-enable the provider until the regression passes.

## Contacts
Maintain an on-call rota and contact list outside this repository (no personal phone numbers in git).
