# Healer AI Architecture

Healer AI is a navigation and education assistant inside HEALER. It helps people find verified care, book and
manage appointments, understand their own documents in plain language, and set reminders. It is **not** a
clinician: it does not diagnose, prescribe or triage beyond recognising emergencies.

Code: `backend/app/ai/`. API: `/api/v1/ai/*`. Clients: web `/patient/assistant`, mobile Assistant tab.

## Request flow

```
client ──POST /ai/conversations/{id}/messages──▶ service.send_message
   1. auth, conversation ownership, rate limit (HEALER_AI_MESSAGES_PER_HOUR), 2000-char limit
   2. safety.screen_input  ── emergency? ──▶ fixed emergency message, audit "ai.emergency_escalation", no model call
   3. gateway.run_turn(provider chain)
        for provider in chain (configured + available, "rules" always last):
            SAVEPOINT
            loop ≤ HEALER_AI_MAX_TOOL_ITERATIONS:
                provider.complete(system prompt, history, tools) → text and/or tool calls
                tools.run(call) as the requesting user → result (cards, pending actions)
            on ProviderError: ROLLBACK TO SAVEPOINT, try next provider
        record AIUsage (tokens, cost from operator-supplied prices)
   4. safety.guard_output(text, known professional names, backend-confirmed status)
        violation ──▶ replace with safe text, audit "ai.output_blocked"
   5. store assistant message with cards and pending action ids
client ──POST /ai/actions/{id}/confirm──▶ re-validate slot/ownership/status, perform action, system notice
```

## Provider abstraction (ADR-007)
`app/ai/providers/base.py` defines a small `Provider` protocol: `available()`, `complete(system, transcript, tools,
context) -> Completion`. Transcript items are provider-neutral (`user`, `assistant` with tool calls and the
provider's `native` content for in-turn replay, `tool` results).

| Provider | Module | Notes |
|---|---|---|
| `anthropic` | `anthropic_provider.py` | Official `anthropic` Python SDK. Default model `claude-opus-5-5`, `output_config.effort` from `HEALER_ANTHROPIC_EFFORT` (default `medium`), `max_tokens` 8000. Server-side refusal fallback enabled (`server-side-fallback-2026-07-01` beta, `fallbacks="default"`). `stop_reason == "refusal"` → safe refusal text; `max_tokens` → `ProviderError` (next provider). |
| `openai_compatible` | `openai_compat.py` | Any OpenAI-compatible Chat Completions endpoint via `httpx` (`HEALER_OPENAI_BASE_URL`, `HEALER_OPENAI_MODEL`). |
| `rules` | `rules.py` | Offline, deterministic intent matcher. Needs no network or key; always the final fallback so the assistant never goes dark. |

Configure with `HEALER_AI_PROVIDERS` (ordered list). Keys live only in server environment variables; clients never
see them. Adding a provider = one class + registry entry; no other code changes.

## Tools (`app/ai/tools.py`)
Every tool runs inside a savepoint with the **requesting user's permissions** and is recorded in
`ai_tool_executions`.

| Tool | Kind | Guard |
|---|---|---|
| `search_verified_professionals` | read | only verified, active professionals; distance from PostGIS using the client's location, which the model never sees |
| `get_professional_availability` | read | open slots from the database only |
| `find_nearby_facilities`, `get_facility_services` | read | verified facilities only |
| `get_booking_status` | read | user's own or care-relationship appointments |
| `create_appointment_request` | **consequential** | creates a *pending action*; home visits refused (address flow lives in the app) |
| `cancel_appointment`, `reschedule_appointment` | **consequential** | pending action |
| `get_patient_authorized_records`, `explain_lab_report` | read, sensitive | care access to `documents` **and** `ai_assistant` consent with `documents` scope; PDFs only (no OCR) |
| `create_follow_up_reminder` | low-risk write | the user's own reminder, marked `created_via=ai_assistant` |
| `get_medical_information` | read | curated entries with sources (`knowledge.py`); unknown topics return "not in my reference list" |

## Confirmation of consequential actions
Pending actions (rows in `ai_tool_executions` with status `pending_confirmation`) expire after `HEALER_AI_ACTION_TTL_MINUTES` (10). Confirmation is a separate,
authenticated endpoint called by a user gesture in the UI. On confirm the backend re-checks ownership, slot
availability, appointment state and expiry; bookings use idempotency key `ai-{action_id}` and are marked
`created_via=ai_assistant`. Only after the backend succeeds does a system notice say so. The output guard blocks any
model text that claims a booking/cancellation happened when the backend has not confirmed it.

## What the model receives
System prompt (`prompts.py`), the last 10 messages of the conversation, tool schemas, tool results (names, specialties,
distances in km, slot times, fees from the database), and a context block (whether a location was shared — not the
coordinates; whether acting for a family member; today's date). It never receives database credentials, SQL access,
other users' data, or contact details.

## Cost and usage
`ai_usage` stores provider, model, input/output tokens and cost in micro-USD per turn, computed from
`HEALER_AI_MODEL_PRICES` (operator-supplied; no prices are hard-coded). Ops view: `GET /api/v1/ai/ops/usage`.

## Limits (current)
English only. No speech, no image/OCR, no streaming responses. The rules provider understands a fixed set of phrasings.
