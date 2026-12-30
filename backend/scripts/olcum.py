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
# Kaynaklar: developers.openai.com/api/docs/pricing (2026-12-24) ve ai.google.dev/gemini-api/docs/
# pricing (standart katman). Gemini'nin ücretsiz katmanında gerçek ödeme sıfırdır; tutar, aynı
# kullanımın ücretli katmandaki karşılığıdır.
PRICES = {
    "gemini-3.1-flash-lite": (0.25, 0.025, 1.50),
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


def client_for(provider: str | None = None) -> LLMClient:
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
    elif provider:
        settings.llm_model = MODELS[provider]
        get_llm_client.cache_clear()
    return get_llm_client()


def pause(llm: LLMClient, started: float, calls: int = 4) -> None:
    """Gemini'nin ücretsiz kotasında dakikadaki istek sayısı sınırlı. Bekleme turlar arasındadır;
    ölçülen yanıt süresine girmez."""
    if llm.provider == "gemini":
        time.sleep(max(0.0, calls * 4.5 - (time.monotonic() - started)))


def cost(client: LLMClient) -> float | None:
    """İstemcinin şimdiye kadarki maliyeti; fiyatı ya da token sayısı bilinmiyorsa None."""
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


def finding_codes(trace: dict) -> list[str]:
    """Yanıt denetiminin bulguları: "1. deneme R2 (engelleyici)" gibi."""
    findings = (trace.get("validation") or {}).get("findings") or []
    return [f"{f['attempt']}. deneme {f['code']} ({f['action']})" for f in findings]
