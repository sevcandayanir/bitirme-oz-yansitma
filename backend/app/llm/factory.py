"""Ayarlara göre doğru LLM istemcisini oluşturur."""

from functools import lru_cache

from app.core.config import get_settings
from app.llm.base import LLMClient
from app.llm.fake import FakeLLM


@lru_cache
def get_llm_client(model: str | None = None) -> LLMClient:
    """model verilirse aynı sağlayıcı ve anahtarla o model kullanılır (hakem için)."""
    settings = get_settings()
    model = model or settings.llm_model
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


def get_llm() -> LLMClient:
    """FastAPI bağımlılığı. Testlerde FakeLLM ile değiştirilir."""
    return get_llm_client()


def get_judge_llm(default: LLMClient) -> LLMClient | None:
    """Yanıtı denetleyen hakemin istemcisi (Aşama 7c); hakem kapalıysa None.

    VALIDATOR_MODEL boşsa yanıtı yazan istemci (default) kullanılır."""
    settings = get_settings()
    if not settings.validator_llm_enabled:
        return None
    return get_llm_client(settings.validator_model) if settings.validator_model else default
