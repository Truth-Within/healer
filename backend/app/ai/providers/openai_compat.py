"""Adapter for any OpenAI-compatible chat-completions endpoint (operator-configured base URL and model)."""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.ai.providers.base import Completion, ProviderError, ToolCall, ToolSpec, TurnContext
from app.core.config import get_settings


class OpenAICompatibleProvider:
    name = "openai_compatible"

    def __init__(self, http_client: httpx.Client | None = None) -> None:
        self._http = http_client

    def available(self) -> bool:
        s = get_settings()
        return bool(s.openai_api_key and s.openai_model)

    @staticmethod
    def _messages(system: str, transcript: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for item in transcript:
            if item["role"] == "user":
                out.append({"role": "user", "content": item["text"]})
            elif item["role"] == "assistant":
                msg: dict[str, Any] = {"role": "assistant", "content": item["text"] or None}
                if item.get("tool_calls"):
                    msg["tool_calls"] = [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                        }
                        for c in item["tool_calls"]
                    ]
                out.append(msg)
            else:
                out.extend({"role": "tool", "tool_call_id": r.id, "content": r.content} for r in item["results"])
        return out

    def complete(
        self, system: str, transcript: list[dict[str, Any]], tools: list[ToolSpec], ctx: TurnContext
    ) -> Completion:
        s = get_settings()
        body = {
            "model": s.openai_model,
            "messages": self._messages(system, transcript),
            "tools": [
                {
                    "type": "function",
                    "function": {"name": t.name, "description": t.description, "parameters": t.parameters},
                }
                for t in tools
            ],
        }
        client = self._http or httpx.Client(timeout=60.0)
        try:
            r = client.post(
                f"{s.openai_base_url.rstrip('/')}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {s.openai_api_key}"},
            )
        except httpx.HTTPError as exc:
            raise ProviderError("openai_compatible connection error") from exc
        finally:
            if self._http is None:
                client.close()
        if r.status_code != 200:
            raise ProviderError(f"openai_compatible status {r.status_code}")
        try:
            data = r.json()
            msg = data["choices"][0]["message"]
            calls = [
                ToolCall(c["id"], c["function"]["name"], json.loads(c["function"].get("arguments") or "{}"))
                for c in msg.get("tool_calls") or []
            ]
        except (KeyError, IndexError, ValueError) as exc:
            raise ProviderError("openai_compatible malformed response") from exc
        usage = data.get("usage") or {}
        return Completion(
            text=(msg.get("content") or "").strip(),
            tool_calls=calls,
            model=data.get("model", s.openai_model or ""),
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
        )
