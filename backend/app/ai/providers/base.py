"""Provider-neutral interface. Adapters translate this transcript format to and from each vendor's API.

Transcript items (within one turn; prior turns are plain text):
  {"role": "user", "text": str}
  {"role": "assistant", "text": str, "tool_calls": [ToolCall], "native": Any}
  {"role": "tool", "results": [ToolResult]}
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class ProviderError(Exception):
    """Raised when a provider cannot answer; the gateway falls back to the next configured provider."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ToolResult:
    id: str
    name: str
    content: str
    is_error: bool = False


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass
class Completion:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    refused: bool = False
    native: Any = None  # provider-native assistant content to replay within the turn


@dataclass
class TurnContext:
    """Facts the deterministic provider may read. LLM providers never receive location coordinates."""

    state: dict[str, Any]
    has_location: bool
    acting_for_name: str | None = None


class Provider(Protocol):
    name: str

    def available(self) -> bool: ...

    def complete(self, system: str, transcript: list[dict[str, Any]], tools: list[ToolSpec],
                 ctx: TurnContext) -> Completion: ...
