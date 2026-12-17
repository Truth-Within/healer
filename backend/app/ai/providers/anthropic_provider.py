"""Anthropic adapter using the official `anthropic` SDK.

Server-side refusal fallbacks are enabled (`fallbacks="default"`), so a request declined by a safety classifier is
retried by Anthropic on a suitable model; `response.model` records which model actually answered.
"""

from __future__ import annotations

from typing import Any

import anthropic
import httpx2

from app.ai.providers.base import Completion, ProviderError, ToolCall, ToolSpec, TurnContext
from app.core.config import get_settings

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, http_client: httpx2.Client | None = None) -> None:
        self._http_client = http_client
        self._client: anthropic.Anthropic | None = None

    def available(self) -> bool:
        return bool(get_settings().anthropic_api_key)

    def _get_client(self) -> anthropic.Anthropic:
        if self._client is None:
            s = get_settings()
            self._client = anthropic.Anthropic(
                api_key=s.anthropic_api_key,
                base_url=s.anthropic_base_url,
                timeout=60.0,
                max_retries=2,
                http_client=self._http_client,
            )
        return self._client

    @staticmethod
    def _messages(transcript: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for item in transcript:
            if item["role"] == "user":
                out.append({"role": "user", "content": item["text"]})
            elif item["role"] == "assistant":
                # Replay the full native content (including thinking blocks) within a turn; plain text otherwise.
                out.append({"role": "assistant", "content": item.get("native") or item["text"]})
            else:
                out.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "tool_result", "tool_use_id": r.id, "content": r.content, "is_error": r.is_error}
                            for r in item["results"]
                        ],
                    }
                )
        return out

    def complete(
        self, system: str, transcript: list[dict[str, Any]], tools: list[ToolSpec], ctx: TurnContext
    ) -> Completion:
        s = get_settings()
        try:
            resp = self._get_client().beta.messages.create(
                model=s.anthropic_model,
                max_tokens=s.anthropic_max_tokens,
                system=system,
                messages=self._messages(transcript),
                tools=[{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools],
                output_config={"effort": s.anthropic_effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.APIStatusError as exc:
            raise ProviderError(f"anthropic status {exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError("anthropic connection error") from exc

        usage = resp.usage
        base = {"model": resp.model, "input_tokens": usage.input_tokens or 0, "output_tokens": usage.output_tokens or 0}
        if resp.stop_reason == "refusal":
            return Completion(text="", refused=True, **base)
        if resp.stop_reason == "max_tokens":
            raise ProviderError("anthropic response truncated (max_tokens)")
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        calls = [ToolCall(b.id, b.name, dict(b.input or {})) for b in resp.content if b.type == "tool_use"]
        return Completion(text=text, tool_calls=calls, native=resp.content, **base)
