"""Ayarlara göre doğru LLM istemcisini oluşturur."""

from functools import lru_cache

from app.core.config import get_settings
from app.llm.base import LLMClient
from app.llm.fake import FakeLLM
from app.llm.split import SplitLLM


def build_client(model: str) -> LLMClient:
    """Ayarlardaki sağlayıcı ve anahtarla, verilen model için istemci."""
    settings = get_settings()
    if settings.llm_provider == "gemini":
        from app.llm.gemini import GeminiClient

        return GeminiClient(
            api_key=settings.llm_api_key,
            model=model,
            temperature=settings.llm_temperature,
            timeout_seconds=settings.llm_timeout_seconds,
            thinking_level=settings.llm_thinking_level or None,
        )
    if settings.llm_provider == "openai":
        from app.llm.openai_client import OpenAIClient

        return OpenAIClient(
            api_key=settings.llm_api_key,
            model=model,
            temperature=settings.llm_temperature,
            timeout_seconds=settings.llm_timeout_seconds,
            reasoning_effort=settings.llm_thinking_level or None,
        )
    if settings.llm_provider == "fake":
        return FakeLLM()
    raise ValueError(f"Bilinmeyen LLM sağlayıcısı: {settings.llm_provider}")


@lru_cache
def get_llm_client() -> LLMClient:
    settings = get_settings()
    client = build_client(settings.llm_model)
    if settings.llm_reply_model and settings.llm_reply_model != settings.llm_model:
        return SplitLLM(client, build_client(settings.llm_reply_model))
    return client


def get_llm() -> LLMClient:
    """FastAPI bağımlılığı. Testlerde FakeLLM ile değiştirilir."""
    return get_llm_client()
