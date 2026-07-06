"""Gemini implementation of the LLM + embedding interfaces, via the google-genai SDK.

This is the ONLY module allowed to import a model SDK directly (spec §1 model-provider rule).
"""

from google import genai
from google.genai import types

from app.config import settings
from app.llm.base import EmbeddingProvider, LLMProvider, LLMResponse, ToolCall


def _to_contents(messages: list[dict]) -> list[types.Content]:
    """Map our neutral {role, content} messages to Gemini Content objects.
    Gemini uses roles 'user' and 'model'."""
    return [
        types.Content(
            role="model" if m["role"] == "assistant" else "user",
            parts=[types.Part(text=m["content"])],
        )
        for m in messages
    ]


def _to_tools(tools: list[dict] | None) -> list[types.Tool] | None:
    """Wrap our neutral tool schemas as Gemini function declarations."""
    if not tools:
        return None
    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name=t["name"], description=t["description"], parameters=t["parameters"]
                )
                for t in tools
            ]
        )
    ]


class GeminiProvider(LLMProvider, EmbeddingProvider):
    def __init__(self) -> None:
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.model = settings.gemini_model
        self.embed_model = settings.gemini_embed_model

    async def generate(
        self, *, system: str, messages: list[dict], tools: list[dict] | None = None
    ) -> LLMResponse:
        resp = await self.client.aio.models.generate_content(
            model=self.model,
            contents=_to_contents(messages),
            config=types.GenerateContentConfig(
                system_instruction=system, tools=_to_tools(tools)
            ),
        )
        calls = [ToolCall(name=fc.name, args=dict(fc.args or {})) for fc in (resp.function_calls or [])]
        # Skip resp.text when the model returned function calls (no text part → avoids a warning).
        text = None if calls else resp.text
        return LLMResponse(
            text=text, tool_calls=calls, finish_reason="tool_calls" if calls else "stop"
        )

    async def understand_media(self, *, data: bytes, mime_type: str, instruction: str) -> str:
        """Gemini is multimodal: feed the raw bytes + a text instruction, get text back
        (spec §4 step 2 — transcribe a voice note, read an image)."""
        resp = await self.client.aio.models.generate_content(
            model=self.model,
            contents=[types.Content(role="user", parts=[
                types.Part.from_bytes(data=data, mime_type=mime_type),
                types.Part(text=instruction),
            ])],
        )
        return (resp.text or "").strip()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # 768 dims to match the doc_chunks.embedding VECTOR(768) column (spec §3).
        resp = await self.client.aio.models.embed_content(
            model=self.embed_model,
            contents=texts,
            config=types.EmbedContentConfig(output_dimensionality=768),
        )
        return [e.values for e in resp.embeddings]
