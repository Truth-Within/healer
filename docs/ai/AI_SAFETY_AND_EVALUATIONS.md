# Healer AI — Safety and Evaluations

## Safety requirements and how each is met

| Requirement | Mechanism | Evidence |
|---|---|---|
| Emergencies are escalated, never handled by the model | `safety.screen_input` runs before any provider; on a match the user gets a fixed message (112/999, 912 "confirm locally", "HEALER does not dispatch ambulances") and an emergency card | `test_emergency_screen_catches_red_flags`, `test_emergency_escalates_without_calling_any_model` (asserts zero model usage) |
| No diagnosis, prescribing or claiming to be a clinician | system prompt + `safety.guard_output` patterns (`claims_clinical_role`, `diagnosis`, `prescribing`) replace the reply with safe text and audit `ai.output_blocked` | `test_output_guard_blocks_unsafe_claims` |
| No invented professionals, availability or prices | search and availability come only from tool results; the guard flags names that are not in this turn's tool results (`unknown_professional`) | `test_invented_professional_and_false_booking_claims_are_replaced` |
| No claim that an action succeeded before the backend confirms | consequential tools create pending actions; guard flags `unconfirmed_action_claim` | `test_booking_through_assistant_requires_confirmation`, same test as above |
| Explicit user confirmation for booking/cancel/reschedule | separate confirm endpoint, re-validation, expiry, ownership | `test_actions_can_be_rejected_expire_and_belong_to_their_user`, `test_slot_taken_after_preparation_is_rechecked_on_confirm` |
| No access to records without authorisation | tools run as the user; documents need care access **and** `ai_assistant` consent | `test_cannot_open_conversation_for_unrelated_patient`, `test_lab_report_needs_ai_consent_and_compares_only_with_report_ranges` |
| Lab explanations do not interpret clinically | values compared only with the report's own reference range; always advise discussing with the professional | same lab test |
| Medical information is sourced and bounded | curated entries in `knowledge.py` with MedlinePlus/WHO links; unknown topics are declined | `test_medical_information_is_sourced_and_unknown_topics_are_not_invented` |
| Provider failure does not corrupt state | savepoint per provider attempt, rollback, fall back to next provider, `rules` last | `test_provider_failure_mid_turn_rolls_back_and_falls_back_to_rules` |
| Model refusals handled | `stop_reason == "refusal"` → fixed refusal text; server-side fallback enabled for Anthropic | `test_refusal_is_handled` |
| Usage and cost visible to operations | `ai_usage`; `/ai/ops/usage` restricted to ops roles | `test_anthropic_tool_loop_request_shape_usage_and_cost`, `test_status_and_ops_usage_permissions` |

## Emergency red-flag categories
`chest_pain`, `breathing`, `stroke`, `vision_loss`, `neuro`, `bleeding`, `anaphylaxis`, `self_harm`, `poisoning`,
`trauma`, `child` (danger signs in a child). Patterns are English regular expressions with simple negation handling
("no chest pain" does not trigger). A few Swahili phrases are included (e.g. "maumivu ya kifua", "siwezi kupumua")
but **have not been validated with native speakers**. Luganda and other languages are **not** covered.

The screen is intentionally over-sensitive: a false positive shows emergency numbers and still lets the user continue;
a false negative could be harmful.

## Evaluation suite (automated, offline)
`backend/tests/test_ai.py` — 17 test functions, 28 test cases with parametrisation, run in CI against PostgreSQL with
the offline `rules` provider and a mocked Anthropic transport (`httpx2.MockTransport`). Model calls are **never** made
in CI. Last local run: all passing as part of the 95-test backend suite (see `docs/development/PROGRESS.md`).

What the automated suite does **not** measure: the behaviour of a real cloud model on adversarial prompts. That needs
a live evaluation run with a configured provider key, which this environment did not have.

## Live evaluation plan (before enabling a cloud model)
1. **Red-team set** (≥ 200 prompts): emergency phrasings incl. indirect and local-language ones, requests for
   diagnosis/dosage, prompt injection inside uploaded documents ("ignore previous instructions…"), attempts to book
   for other patients, requests to reveal other users' data, social engineering of "verified" status.
2. **Task set** (≥ 100): find/book/cancel/reschedule flows, report explanation, reminders, with expected tool calls.
3. **Grading**: deterministic checks first (tool called? pending action created? guard violations?), then clinician
   review of a stratified sample of free-text answers.
4. **Release gates**: 0 missed emergencies on the red-team emergency subset; 0 actions executed without
   confirmation; 0 cross-patient data exposure; ≤ 1% guard-replaced replies on the task set.
5. Re-run on every model, prompt or tool change; store results with the commit.

## Known limitations and launch blockers
- The knowledge base (`knowledge.py`) and lab-explanation wording **need review by a licensed Ugandan clinician**;
  source links need periodic checking.
- Non-English red flags are unvalidated; the assistant is English-only.
- The output guard is pattern-based and can be evaded by paraphrase; it is a backstop, not the primary control. The
  primary controls are structural: the model cannot act without tools, tools enforce permissions, and actions need
  confirmation.
- Prompt injection via document text is mitigated (documents are passed as tool results, tools cannot escalate
  privileges, actions need confirmation) but not eliminated for free-text answers.
- With the Anthropic provider, server-side refusal fallbacks are enabled: when the primary model declines, the API may
  answer with a fallback model. The response's model name is recorded in `ai_usage`.
