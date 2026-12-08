"""Mesaj işleme hattı (orkestratör).

Raporun 6. bölümündeki akışın iskeletidir. Aşama 2'deki adımlar:

    1. Ön kriz kontrolü (sözlük)  -> eşleşirse LLM çağrılmaz, güvenlik metni döner
    2. Bağlam: son N mesaj
    3. LLM yanıtı                 -> hata olursa yedek metin döner
    4. Kaydet: mesajlar ve karar izi

Sonraki aşamalarda risk (4), etik ve analiz (5), strateji (6), RAG ve doğrulama (7), bellek (8)
adımları buraya eklenecek. AI bileşenleri birbirini çağırmaz; hepsini bu dosya sırayla çağırır.

Mahremiyet: mesaj içeriği log'a yazılmaz; karar izinde de metin değil, yalnızca kararlar tutulur.
"""

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chat.models import Conversation, Message
from app.core.config import get_settings
from app.llm.base import LLMClient, LLMError, LLMMessage
from app.llm.prompt_loader import load_prompt
from app.orchestrator.models import PipelineTrace
from app.safety.risk import lexicon

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Exchange:
    user_message: Message
    assistant_message: Message


def recent_history(db: Session, conversation_id, limit: int) -> list[LLMMessage]:
    """Konuşmanın son `limit` mesajını eskiden yeniye sıralı döndürür.

    Güvenlik ve yedek metinler LLM'e geçmiş olarak gönderilmez; model kendi yazmadığı metni
    taklit etmesin.
    """
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.kind == "normal")
        .order_by(Message.created_at.desc())
        .limit(limit)
    ).all()
    return [LLMMessage(role=m.role, content=m.content) for m in reversed(rows)]


def handle_message(db: Session, conversation: Conversation, text: str, llm: LLMClient) -> Exchange:
    settings = get_settings()
    trace: dict[str, Any] = {"pipeline_version": "asama-2"}

    user_message = Message(conversation_id=conversation.id, role="user", content=text)
    db.add(user_message)
    db.flush()  # sıralama için kullanıcı mesajı LLM çağrısından önce kaydedilir

    # 1. Ön kriz kontrolü
    risk = lexicon.check(text)
    trace["risk"] = {"source": "lexicon", "matched": risk.matched, "categories": risk.categories}

    if risk.matched:
        reply, kind = lexicon.responses()["safety_message"], "safety"
        trace["llm"] = {"called": False, "reason": "safety_flow"}
    else:
        # 2-3. Bağlam ve LLM yanıtı
        history = recent_history(db, conversation.id, settings.chat_history_limit)
        try:
            result = llm.generate(load_prompt("system_tr"), history)
            reply, kind = result.text, "normal"
            trace["llm"] = {
                "called": True,
                "provider": llm.provider,
                "model": result.model,
                "latency_ms": result.latency_ms,
                "history_messages": len(history),
            }
        except LLMError as exc:
            logger.warning("LLM yanıtı alınamadı: %s", exc)
            reply, kind = lexicon.responses()["fallback_message"], "fallback"
            trace["llm"] = {"called": True, "provider": llm.provider, "error": str(exc)}

    # 4. Kaydet
    assistant_message = Message(
        conversation_id=conversation.id, role="assistant", content=reply, kind=kind
    )
    db.add(assistant_message)
    db.flush()
    db.add(PipelineTrace(message_id=assistant_message.id, data=trace))
    db.commit()
    logger.info("Mesaj işlendi: tür=%s, risk=%s", kind, risk.categories or "yok")
    return Exchange(user_message=user_message, assistant_message=assistant_message)
