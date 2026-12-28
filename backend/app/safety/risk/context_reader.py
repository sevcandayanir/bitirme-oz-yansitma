"""Bağlam okuyucu: riskli söz hangi durumda söylendi? (Sevcan, 2026-12-28: "önemli olan bağlam")

Tek ilke: son mesajlar birlikte okunur, niyet ya da hedef belirsizse bir soru sorulur. Her durum
için ayrı kelime listesi yoktur. Riskli cümlenin kendisi LLM'e gönderilmez; yalnızca konusu ve
gizlenmiş önceki mesajlar gider.

Okuma riski kaldırmaz: LLM'e ulaşılamazsa ya da sonuç belirsizse olağan akış işler.
"""

import logging
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.llm.base import LLMClient, LLMError, LLMMessage
from app.llm.prompt_loader import load_prompt
from app.safety.risk.classifier import _all_fields_required

logger = logging.getLogger(__name__)

CONTEXT_MESSAGES = 10


class ContextReading(BaseModel):
    model_config = ConfigDict(json_schema_extra=_all_fields_required)

    durum: Literal["agir", "gundelik", "belirsiz"] = "belirsiz"
    hedef: Literal["esya", "kisi", "belirsiz"] = "belirsiz"


UNCLEAR = ContextReading()


def _read(llm: LLMClient, lines: list[str]) -> ContextReading:
    message = LLMMessage(role="user", content="\n".join(lines))
    try:
        return llm.generate_structured(load_prompt("context_reader_tr"), [message], ContextReading)
    except LLMError as exc:
        logger.warning("Bağlam okunamadı: %s", exc)
        return UNCLEAR


def read(llm: LLMClient | None, history: list[str], topic: str) -> ContextReading:
    """history: önceki kullanıcı mesajları (eskiden yeniye, gizlenmiş). topic: sözün konusu."""
    if llm is None or not history:
        return UNCLEAR
    lines = ["Önceki mesajlar (eskiden yeniye):", *(f"- {m}" for m in history), ""]
    return _read(llm, [*lines, f"Şimdi yazdığı sözün konusu: {topic}"])


def answered_object(llm: LLMClient, question: str, answer: str) -> bool:
    """Kullanıcı hedef sorusuna açıkça "eşya" dedi mi? Belirsizlikte ve hatada False."""
    lines = ["Sistemin sorusu:", question, "", "Son mesaj:", answer]
    return _read(llm, lines).hedef == "esya"
