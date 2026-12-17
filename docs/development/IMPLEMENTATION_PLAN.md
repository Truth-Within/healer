# Implementation Plan

Phases follow the master directive, re-ordered only where dependencies require. Each phase ends with tests run,
`PROGRESS.md` updated and a commit.

| # | Phase | Key deliverables | Depends on |
|---|---|---|---|
| 0 | Discovery | environment audit, project state | — |
| 1 | Foundation | requirements, architecture, ADRs, schema design | 0 |
| 2 | Core backend | FastAPI app, config validation, DB + migrations, error model, logging, health, auth, RBAC, audit, tests | 1 |
| 3 | Accounts | patient/professional/facility registration & profiles, consent, family foundations | 2 |
| 4 | Trust | evidence uploads, verification cases, reviewer workflow, expiry sweep, suspension | 3 |
| 5 | Discovery | PostGIS search for professionals and facilities, filters | 4 |
| 6 | Appointments | slots, booking lifecycle, double-booking guards, waitlist, notifications, reminders | 5 |
| 7 | Healer AI | safety screen, gateway + adapters, tools, confirmation flow, output guard, evaluations | 6 |
| 8 | Care delivery | messaging, home-visit validation, consultation status, follow-ups; video = documented boundary | 6 |
| 9 | Payments & records | payment abstraction + sandbox, callbacks, refunds, encrypted documents, notes, export | 6 |
| 10 | Family, language, accessibility | guardians/representatives, i18n scaffold, accessibility prefs | 3 |
| 11 | Operations | ops dashboard APIs: queues, tickets, incidents, audit, reconciliation, analytics | 4–9 |
| W | Web | Next.js role-aware app on the real API; Playwright E2E | 2–11 |
| M | Mobile | Expo foundation: auth, discovery, booking, AI chat | 2–7 |
| 12 | Hardening | security checks, dependency audit, migration tests, AI evals | all |
| 13 | Release prep | Docker images, compose, CI, runbooks, release notes, GitHub publish | all |

## Explicitly out of MVP (documented boundaries, not faked)
Live payment providers, SMS gateway, video/audio sessions, speech, OCR of images, insurance, inventory, automated
regulator verification, validated non-English translations.

## Status (2026-12-17)
Phases 0–12 and W are complete; M is a working foundation not yet run on a device; 13 is complete except the GitHub
push, which is blocked on repository access. Details, test results and launch blockers: `PROGRESS.md`.
