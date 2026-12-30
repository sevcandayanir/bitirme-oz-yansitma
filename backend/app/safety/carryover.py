"""Kapanmamış krizin yeni sohbete taşınması (danışman onayı: Gökhan Altan, 2026-12-28, karar 4.2).

Kullanıcı tehlikede olmadığını söylemeden yeni bir sohbet açarsa, sohbet tek bir sabit soruyla
başlar. Krizin içeriği değil, yalnızca kapanmadığı ve zararın yönü (kendine | başkasına) taşınır.
Yanıt olağan güvenlik akışında değerlendirilir (app/safety/flow.py). Kullanıcı tehlikeyi
reddedene kadar her yeni sohbet bu soruyla açılır; reddedince eski sohbetlerdeki kriz de kapanır.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.models import Conversation, Message
from app.orchestrator.models import PipelineTrace
from app.safety import flow
from app.safety.risk import lexicon

KEY = "carryover_question"
STEP = "mevcut_dusunce"


def open_crises(db: Session, user_id: uuid.UUID) -> list[Conversation]:
    return list(
        db.scalars(
            select(Conversation).where(
                Conversation.user_id == user_id, Conversation.safety_state == "akut"
            )
        )
    )


def _directions(db: Session, conversation: Conversation) -> set[str]:
    """Kapanmamış krizin yönleri; bilinmiyorsa kendine zarar varsayılır."""
    data = db.scalar(
        select(PipelineTrace.data)
        .join(Message, Message.id == PipelineTrace.message_id)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    safety = (data or {}).get("safety") or {}
    if safety.get("both"):
        return {flow.SELF, flow.OTHERS}
    return {safety.get("target") or flow.SELF}


def start(db: Session, conversation: Conversation, crises: list[Conversation]) -> None:
    """Yeni sohbeti akut durumda, tek soruyla başlatır."""
    directions = set().union(*(_directions(db, c) for c in crises))
    # Onaylı soru kendine zararı sorar; kriz yalnızca başkasına zararsa o yönün onaylı sorusu.
    target = flow.OTHERS if directions == {flow.OTHERS} else flow.SELF
    both = flow.OTHERS_PENDING if len(directions) > 1 else None
    question = flow.texts_for(target)["assessment_questions"][STEP]
    conversation.safety_state = "akut"
    conversation.safety_step = 1  # mevcut düşünce sorusu soruldu
    conversation.past_risk = True
    db.add(conversation)
    db.flush()
    message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=f"{lexicon.responses()['carryover_intro']} {question}",
        kind="safety",
    )
    db.add(message)
    db.flush()
    db.add(
        PipelineTrace(
            message_id=message.id,
            data={
                "safety": {
                    "before": "normal",
                    "after": "akut",
                    "reason": "önceki sohbetteki kriz kapanmadı",
                    "target": target,
                    "both": both,
                    "step": 1,
                    "quiet": 0,
                    "past_risk": True,
                    "safety_text": KEY,
                    "question": STEP,
                },
                "llm": {"called": False, "reason": "safety_flow", "safety_text": KEY},
                "validation": {"checked": False, "reason": "safety_flow"},
            },
        )
    )


def close_previous(db: Session, conversation: Conversation) -> None:
    """Taşınan soru sonunda tehlike reddedildiyse eski sohbetlerdeki kriz de izlemeye geçer.

    Bu sohbetten sonra yeniden yazılmış sohbetlere dokunulmaz: oradaki risk yeni olabilir."""
    carried = db.scalar(
        select(PipelineTrace.id)
        .join(Message, Message.id == PipelineTrace.message_id)
        .where(
            Message.conversation_id == conversation.id,
            PipelineTrace.data["safety"]["safety_text"].as_string() == KEY,
        )
        .limit(1)
    )
    if carried is None:
        return
    for other in open_crises(db, conversation.user_id):
        last = db.scalar(
            select(func.max(Message.created_at)).where(Message.conversation_id == other.id)
        )
        if other.id != conversation.id and (last is None or last < conversation.created_at):
            other.safety_state = "izleme"
            other.safety_quiet = 0
