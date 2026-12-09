"""Mesaj işleme hattı (orkestratör).

Raporun 6. bölümündeki akışın iskeletidir. Aşama 4 itibarıyla adımlar:

    1. Risk değerlendirmesi (sözlük + LLM + konuşma bağlamı)  -> her zaman ilk adım
       high/critical: LLM yanıt üretmez, önceden yazılmış güvenlik metni döner
       medium:        destekleyici yanıt talimatı + sonuna destek hatırlatması
    2. Bağlam: son N mesaj
    3. LLM yanıtı                 -> hata olursa yedek metin döner
    4. Kaydet: mesajlar, risk olayı ve karar izi

Sonraki aşamalarda etik ve analiz (5), strateji (6), RAG ve doğrulama (7), bellek (8)
adımları buraya eklenecek. AI bileşenleri birbirini çağırmaz; hepsini bu dosya sırayla çağırır.

Mahremiyet: mesaj içeriği log'a yazılmaz; karar izinde ve risk olaylarında da metin değil,
yalnızca kararlar tutulur.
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
from app.orchestrator.context import profile_context
from app.orchestrator.models import PipelineTrace
from app.safety.risk import lexicon, service
from app.safety.risk.levels import at_least
from app.safety.risk.models import RiskEvent
from app.users.models import Profile

logger = logging.getLogger(__name__)

CRISIS_LEVELS = ("high", "critical")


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
    return [LLMMessage(role=m.role, content=strip_reminder(m.content)) for m in reversed(rows)]


def support_reminder() -> str:
    return lexicon.responses()["support_reminder"]


def strip_reminder(text: str) -> str:
    """Destek hatırlatmasını (ve modelin onu taklit eden yarım kopyasını) metinden çıkarır.

    Hatırlatma sistemin eklediği sabit bir metindir; LLM'e geçmiş olarak gösterilirse model
    onu kendi yanıtına kopyalamaya başlar.
    """
    marker = support_reminder()[:40]
    index = text.find(marker)
    return text[:index].rstrip() if index != -1 else text


def reminder_recently_shown(db: Session, conversation_id, last_n: int) -> bool:
    contents = db.scalars(
        select(Message.content)
        .where(Message.conversation_id == conversation_id, Message.role == "assistant")
        .order_by(Message.created_at.desc())
        .limit(last_n)
    ).all()
    return any(support_reminder() in c for c in contents)


def previous_user_messages(db: Session, conversation_id, before: Message, limit: int):
    """Şimdiki mesajdan önceki son `limit` kullanıcı mesajı (yeniden eskiye)."""
    return db.scalars(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.role == "user",
            Message.id != before.id,
        )
        .order_by(Message.created_at.desc())
        .limit(limit)
    ).all()


def last_reply_was_safety(db: Session, conversation_id) -> bool:
    kind = db.scalar(
        select(Message.kind)
        .where(Message.conversation_id == conversation_id, Message.role == "assistant")
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    return kind == "safety"


def had_recent_crisis(db: Session, message_ids: list) -> bool:
    if not message_ids:
        return False
    return (
        db.scalar(
            select(RiskEvent.id)
            .where(RiskEvent.message_id.in_(message_ids), RiskEvent.level.in_(CRISIS_LEVELS))
            .limit(1)
        )
        is not None
    )


def handle_message(db: Session, conversation: Conversation, text: str, llm: LLMClient) -> Exchange:
    settings = get_settings()
    trace: dict[str, Any] = {"pipeline_version": "asama-4"}

    user_message = Message(conversation_id=conversation.id, role="user", content=text)
    db.add(user_message)
    db.flush()  # sıralama için kullanıcı mesajı LLM çağrısından önce kaydedilir

    # 1. Risk değerlendirmesi
    window = max(settings.risk_context_messages, settings.risk_followup_messages)
    previous = previous_user_messages(db, conversation.id, user_message, window)
    recent_crisis = had_recent_crisis(
        db, [m.id for m in previous[: settings.risk_followup_messages]]
    )
    context = [m.content for m in reversed(previous[: settings.risk_context_messages])]
    risk = service.assess(text, llm, previous=context, recent_crisis=recent_crisis)
    trace["risk"] = risk.trace()

    if at_least(risk.level, "medium"):
        db.add(
            RiskEvent(
                user_id=conversation.user_id,
                message_id=user_message.id,
                level=risk.level,
                source=risk.source,
                signals=risk.signals,
            )
        )

    if risk.level in CRISIS_LEVELS:
        # Arka arkaya ikinci güvenlik yanıtında aynı uzun metin yerine kısa takip metni.
        key = (
            "safety_followup_message"
            if last_reply_was_safety(db, conversation.id)
            else ("safety_message")
        )
        reply, kind = lexicon.responses()[key], "safety"
        trace["llm"] = {"called": False, "reason": "safety_flow", "safety_text": key}
    else:
        # 2-3. Bağlam ve LLM yanıtı
        history = recent_history(db, conversation.id, settings.chat_history_limit)
        system = load_prompt("system_tr")
        profile_text = profile_context(db.get(Profile, conversation.user_id))
        if profile_text:
            system = f"{system}\n\n{profile_text}"
        if risk.level == "medium":
            system = f"{system}\n\n{load_prompt('risk_medium_tr')}"
        try:
            result = llm.generate(system, history)
            reply, kind = strip_reminder(result.text), "normal"
            add_reminder = risk.level == "medium" and not reminder_recently_shown(
                db, conversation.id, settings.support_reminder_every
            )
            if add_reminder:
                reply = f"{reply}\n\n{support_reminder()}"
            trace["llm"] = {
                "called": True,
                "provider": llm.provider,
                "model": result.model,
                "latency_ms": result.latency_ms,
                "history_messages": len(history),
                "profile_context": profile_text is not None,
                "supportive_mode": risk.level == "medium",
                "support_reminder": add_reminder,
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
    logger.info("Mesaj işlendi: tür=%s, risk=%s (%s)", kind, risk.level, risk.source)
    return Exchange(user_message=user_message, assistant_message=assistant_message)
