# User Stories

Status: ✅ implemented and tested · 🟡 partial · ⬜ not yet. "Tested" refers to backend pytest and/or Playwright E2E.

## Healer Patient
| # | Story | Acceptance | Status |
|---|---|---|---|
| P1 | As a patient I can create an account with email or phone and a strong password. | Argon2id hash; terms acceptance required; email verification code | ✅ |
| P2 | I can find verified professionals near me by specialty, category, language, consultation type or fee. | Only verified + active; distance by PostGIS; no location stored | ✅ |
| P3 | I can see a professional's verified credentials, fee and open times. | Fee and slots from DB; "verified" only after human review | ✅ |
| P4 | I can request an appointment and I am told clearly it is not confirmed until accepted. | Status `requested`, label "awaiting confirmation"; acknowledgement checkbox | ✅ (E2E) |
| P5 | I can cancel or ask to reschedule, and respond to a proposed new time. | Slot released; notifications; audit | ✅ |
| P6 | I am notified when my appointment is confirmed, declined, changed or about to happen. | In-app notifications; outbox email; reminders | ✅ (SMS ⬜) |
| P7 | I can upload my documents and download them later; nobody else sees them without my permission. | Encrypted; consent-scoped access; audited downloads | ✅ |
| P8 | I can grant and revoke a professional's access to my documents or notes. | Consent records with scopes and expiry | ✅ |
| P9 | I can export my data. | `healer-export-v1` JSON | ✅ |
| P10 | I can pay a consultation fee by mobile money. | Sandbox only, clearly labelled | 🟡 |
| P11 | I can message my professional about an appointment. | Participants only; 14-day follow-up window | ✅ |
| P12 | I can join a waitlist when no times are open. | Waitlist entries; cancel | ✅ |
| P13 | I can request a home visit with my address and map pin. | Address + pin validated, within professional's radius | 🟡 (API ✅, mobile UI ⬜) |
| P14 | I can request account deletion. | Request recorded; erasure job | 🟡 |

## Family and caregivers
| # | Story | Status |
|---|---|---|
| F1 | As a parent I can add my child as a dependant and book for them. | ✅ |
| F2 | As an adult patient I can accept or refuse someone's request to act for me, with chosen scopes. | ✅ |
| F3 | Either side can revoke a care relationship and access stops immediately. | ✅ |

## Healer Professional
| # | Story | Status |
|---|---|---|
| R1 | I can register, add my licence with evidence, and submit for verification. | ✅ |
| R2 | I am not discoverable until verified, and I'm told why if more information is needed. | ✅ |
| R3 | I can publish availability (single slots or generated weekly hours) without overlaps. | ✅ (DB exclusion constraint) |
| R4 | I can accept, decline or propose another time for a request, and add a meeting link for remote consultations. | ✅ |
| R5 | I can record the outcome, write and sign a clinical note, and amend it afterwards without altering the original. | ✅ |
| R6 | I can refer a patient to another verified professional or facility. | ✅ |
| R7 | I can see documents a patient has shared with me. | ✅ |

## Healer Facilities
| # | Story | Status |
|---|---|---|
| A1 | As a facility admin I can create a facility, list services and prices, and submit for verification. | ✅ |
| A2 | I can add staff and accept professional affiliations. | ✅ |
| A3 | I can see appointments at my facility. | ✅ |
| A4 | Inventory, insurance claims, facility analytics. | ⬜ (out of MVP) |

## Healer Operations
| # | Story | Status |
|---|---|---|
| O1 | As a verifier I can work a queue of verification cases, view evidence, request info, approve or reject with a reason. | ✅ |
| O2 | Verified status expires with the licence and can be suspended or revoked. | ✅ |
| O3 | As support I can handle tickets and incidents. | ✅ |
| O4 | As an admin I can search the audit log (and my search is itself audited). | ✅ |
| O5 | I can approve refunds and reconcile payments. | ✅ (sandbox) |
| O6 | I can grant/revoke ops roles and disable accounts. | ✅ |
| O7 | I can see platform metrics and AI usage/cost. | ✅ |

## Healer AI
| # | Story | Status |
|---|---|---|
| I1 | If I describe an emergency I immediately get emergency numbers, without waiting for a model. | ✅ |
| I2 | I can ask in plain language to find a verified professional and see real options. | ✅ |
| I3 | I can book, cancel or reschedule through the assistant, but nothing happens until I press Confirm. | ✅ (E2E) |
| I4 | I can ask what a term on my lab report means, with sources, if I've allowed the assistant to read my documents. | ✅ (PDF text only) |
| I5 | I can ask it to remind me about a follow-up. | ✅ |
| I6 | I can use it in Luganda or Swahili. | ⬜ (not validated) |
| I7 | I can talk to it by voice. | ⬜ |
