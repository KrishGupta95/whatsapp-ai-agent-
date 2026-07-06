"""Provider-neutral LLM/embedding interfaces (spec §5). Only app/llm/* implements these,
so swapping Gemini for another model later means adding one file — nothing else changes.

Internal message format is ``{"role": "user" | "assistant", "content": str}``; each
provider translates it to its own SDK's shape.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class ToolCall:
    name: str
    args: dict


@dataclass
class LLMResponse:
    text: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = "stop"


class LLMProvider(ABC):
    @abstractmethod
    async def generate(
        self, *, system: str, messages: list[dict], tools: list[dict] | None = None
    ) -> LLMResponse:
        ...

    @abstractmethod
    async def understand_media(self, *, data: bytes, mime_type: str, instruction: str) -> str:
        """Transcribe/describe inbound media (audio, image) to text (spec §4 step 2)."""
        ...


class EmbeddingProvider(ABC):
    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]:
        ...
