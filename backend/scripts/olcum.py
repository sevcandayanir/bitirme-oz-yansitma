"""Ölçüm betiklerinin ortak parçaları: model seçimi, maliyet, geçici kullanıcı, tek tur.

`app` paketinden yalnızca eski sürümde de bulunan parçalar kullanılır; form_yanit.py bugünkü
betikle c444918 sürümünün kodunu da çalıştırır.
"""

import os
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import select

from app.chat.models import Conversation
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.knowledge.embeddings import get_embedder
from app.llm.base import LLMClient
from app.llm.factory import get_llm_client
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import handle_message
from app.users.models import User

# 1 milyon token için ABD doları: girdi, önbellekten girdi, çıktı.
# Kaynak: developers.openai.com/api/docs/pricing (2026-12-24).
PRICES = {
    "gpt-6-luna": (0.10, 0.01, 0.50),
    "gpt-6.1-terra": (1.00, 0.05, 5.00),
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
}
# .env dosyasında etkin sağlayıcı LLM_API_KEY'i, diğeri kendi adını kullanır.
KEYS = {
    "gemini": ("GEMINI_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openai": ("OPENAI_KEY", "OPENAI_API_KEY"),
}
MODELS = {"gemini": "gemini-3.1-flash-lite", "openai": "gpt-6-luna"}


class Paced(LLMClient):
    """Ücretsiz kotada dakikadaki istek sayısı sınırlı; çağrılar arasında en az `gap` saniye."""

    def __init__(self, inner: LLMClient, gap: float) -> None:
        self.inner, self.gap = inner, gap
        self.provider, self.model = inner.provider, inner.model
        self._next = 0.0
        self._lock = threading.Lock()

    def _wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + self.gap
        time.sleep(start - now)

    def generate(self, system, messages):
        self._wait()
        return self.inner.generate(system, messages)

    def generate_structured(self, system, messages, schema):
        self._wait()
        return self.inner.generate_structured(system, messages, schema)


def client_for(provider: str | None = None, gap: float | None = None) -> LLMClient:
    """provider verilmezse .env dosyasındaki etkin model."""
    settings = get_settings()
    if provider and provider != settings.llm_provider:
        key = next((os.environ[name] for name in KEYS[provider] if os.environ.get(name)), "")
        if not key:
            raise SystemExit(
                f"{provider} anahtarı bulunamadı. .env dosyasına şu satırı ekleyip"
                f" `docker compose up -d` çalıştırın: {KEYS[provider][0]}=..."
            )
        # Ayarlar önbellektedir; istemci kurulurken değişen alanlar okunur.
        settings.llm_provider, settings.llm_api_key = provider, key
        settings.llm_model = MODELS[provider]
        get_llm_client.cache_clear()
    client = get_llm_client()
    if gap is None:
        gap = 4.5 if client.provider == "gemini" else 0
    return Paced(client, gap) if gap else client


def cost(client: LLMClient) -> float | None:
    """İstemcinin şimdiye kadarki maliyeti; fiyatı ya da token sayısı bilinmiyorsa None."""
    client = getattr(client, "inner", client)
    usage, price = getattr(client, "usage", None), PRICES.get(client.model)
    if usage is None or price is None:
        return None
    fresh = usage["input"] - usage["cached"]
    parts = zip((fresh, usage["cached"], usage["output"]), price, strict=True)
    return sum(tokens * rate for tokens, rate in parts) / 1_000_000


def cost_text(client: LLMClient) -> str:
    total = cost(client)
    return "bilinmiyor" if total is None else f"{total:.3f} dolar"


def serialize_embedder() -> None:
    """Yerel embedding modeli aynı anda birkaç iş parçacığından çağrılmasın."""
    embedder, lock = get_embedder(), threading.Lock()
    original = embedder.embed_documents

    def locked(texts: list[str]) -> list[list[float]]:
        with lock:
            return original(texts)

    embedder.embed_documents = locked


@contextmanager
def temporary_conversation() -> Iterator[tuple]:
    """(db, konuşma). Geçici kullanıcı ve bütün kayıtları sonda silinir."""
    with get_session_factory()() as db:
        user = User(nickname=f"olcum_{uuid.uuid4().hex[:8]}", password_hash="-")
        db.add(user)
        db.commit()
        try:
            conversation = Conversation(user_id=user.id)
            db.add(conversation)
            db.commit()
            yield db, conversation
        finally:
            db.rollback()
            db.delete(user)
            db.commit()


def turn(db, conversation, text: str, llm: LLMClient, fixed: str | None = None) -> dict:
    """Bir mesajı canlı hattan geçirir. fixed: botun bu turdaki yanıtı bununla değiştirilir;
    böylece bütün sürümler aynı konuşmanın devamını yazar, ama durumları canlıdaki gibi ilerler."""
    message = handle_message(db, conversation, text, llm).assistant_message
    trace = db.scalar(select(PipelineTrace.data).where(PipelineTrace.message_id == message.id))
    found = {"yanit": message.content, "tur": message.kind, "iz": trace}
    if fixed is not None:
        message.content, message.kind = fixed, "normal"
        db.commit()
    return found
