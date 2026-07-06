"""Returns the configured LLM provider (spec §5). Add a new provider = one new file + a
branch here + an env var. Nothing else in the app imports a model SDK."""

from functools import lru_cache

from app.config import settings
from app.llm.base import LLMProvider


@lru_cache
def get_provider() -> LLMProvider:
    if settings.llm_provider == "gemini":
        from app.llm.gemini import GeminiProvider

        return GeminiProvider()
    raise ValueError(f"Unknown LLM_PROVIDER: {settings.llm_provider!r}")
