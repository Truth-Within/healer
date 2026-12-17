"""Provider-agnostic AI gateway: routing, fallback, the tool loop, and usage/cost accounting.

Providers are tried in the order configured in HEALER_AI_PROVIDERS, skipping any without credentials. The
deterministic rules provider is always the last resort so the assistant degrades instead of failing. Each
attempt runs in a savepoint: if a provider fails mid-turn, everything its tools prepared (pending actions,
reminders, conversation state) is rolled back before the next provider starts.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app.ai import tools
from app.ai.models import AIUsage
from app.ai.providers.anthropic_provider import AnthropicProvider
from app.ai.providers.base import Provider, ProviderError, ToolResult, TurnContext
from app.ai.providers.openai_compat import OpenAICompatibleProvider
from app.ai.providers.rules import RulesProvider
from app.core.config import get_settings

log = logging.getLogger("healer.ai")

REFUSAL_TEXT = (
    "I can't help with that request. I can help you find verified care, manage appointments or read "
    "general health information."
)
LOOP_LIMIT_TEXT = "I wasn't able to finish that. Please try rephrasing, or use the search and booking screens directly."

_REGISTRY: dict[str, Provider] = {}


def register(provider: Provider) -> None:
    _REGISTRY[provider.name] = provider


def reset_registry() -> None:
    _REGISTRY.clear()
    for p in (AnthropicProvider(), OpenAICompatibleProvider(), RulesProvider()):
        register(p)


reset_registry()


def provider_chain() -> list[Provider]:
    chain = [_REGISTRY[n] for n in get_settings().ai_providers if n in _REGISTRY and _REGISTRY[n].available()]
    if not chain or chain[-1].name != "rules":
        chain.append(_REGISTRY["rules"])
    return chain


def cost_micros(model: str, input_tokens: int, output_tokens: int) -> int | None:
    """USD micros from operator-configured prices ('in_per_mtok:out_per_mtok'); None when not configured."""
    price = get_settings().ai_model_prices.get(model)
    if not price:
        return None
    try:
        pin, pout = (float(x) for x in price.split(":"))
    except ValueError:
        return None
    return round(input_tokens * pin + output_tokens * pout)


@dataclass
class TurnOutcome:
    text: str
    provider: str
    model: str
    tool_calls: int = 0
    refused: bool = False
    attempts: list[dict[str, Any]] = field(default_factory=list)


def _attempt(
    provider: Provider,
    env: tools.ToolEnv,
    system: str,
    transcript: list[dict[str, Any]],
    ctx: TurnContext,
    usage: list[AIUsage],
) -> TurnOutcome:
    specs = tools.specs()
    calls = 0
    for _ in range(get_settings().ai_max_tool_iterations):
        t0 = time.monotonic()
        try:
            comp = provider.complete(system, transcript, specs, ctx)
        except ProviderError as exc:
            usage.append(
                AIUsage(
                    conversation_id=env.conversation.id,
                    user_id=env.user.id,
                    provider=provider.name,
                    model="",
                    latency_ms=int((time.monotonic() - t0) * 1000),
                    outcome="error",
                    error=str(exc)[:300],
                )
            )
            raise
        usage.append(
            AIUsage(
                conversation_id=env.conversation.id,
                user_id=env.user.id,
                provider=provider.name,
                model=comp.model or provider.name,
                input_tokens=comp.input_tokens,
                output_tokens=comp.output_tokens,
                cost_usd_micros=cost_micros(comp.model, comp.input_tokens, comp.output_tokens),
                latency_ms=int((time.monotonic() - t0) * 1000),
                outcome="refusal" if comp.refused else "ok",
            )
        )
        if comp.refused:
            return TurnOutcome(REFUSAL_TEXT, provider.name, comp.model, calls, refused=True)
        if not comp.tool_calls:
            return TurnOutcome(comp.text, provider.name, comp.model, calls)
        transcript.append(
            {"role": "assistant", "text": comp.text, "tool_calls": comp.tool_calls, "native": comp.native}
        )
        results = []
        for call in comp.tool_calls:
            content, is_error, _status = tools.run(env, call.name, call.arguments)
            results.append(ToolResult(call.id, call.name, content, is_error))
            calls += 1
        transcript.append({"role": "tool", "results": results})
    return TurnOutcome(LOOP_LIMIT_TEXT, provider.name, provider.name, calls)


def run_turn(
    env: tools.ToolEnv, system: str, history: list[dict[str, Any]], user_text: str, ctx: TurnContext
) -> TurnOutcome:
    usage: list[AIUsage] = []
    attempts: list[dict[str, Any]] = []
    outcome: TurnOutcome | None = None
    for provider in provider_chain():
        transcript = [*history, {"role": "user", "text": user_text}]
        env.cards.clear()
        env.pending_ids.clear()
        env.known_names.clear()
        env.backend_confirmed_status = False
        sp = env.db.begin_nested()
        try:
            outcome = _attempt(provider, env, system, transcript, ctx, usage)
            sp.commit()
            attempts.append({"provider": provider.name, "ok": True})
            break
        except ProviderError as exc:
            sp.rollback()
            log.warning("ai provider failed, falling back", extra={"provider": provider.name, "error": str(exc)})
            attempts.append({"provider": provider.name, "ok": False})
            ctx.state = dict(env.conversation.state or {})
    for u in usage:
        env.db.add(u)
    if outcome is None:  # pragma: no cover - the rules provider does not raise
        outcome = TurnOutcome(LOOP_LIMIT_TEXT, "none", "none")
    outcome.attempts = attempts
    return outcome
