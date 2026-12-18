"""Sohbetler arası onaylı kısa özet (PR B, Sevcan'ın kararı 2026-12-18).

Gizlilik ve veri minimizasyonu:
- Özet yalnızca kullanıcı profilde açıkça onay verdiyse çıkarılır (varsayılan kapalı).
- Özetleyiciye güvenlik metinleri hiç gönderilmez. Sözlüğün orta ya da üstü risk bulduğu kullanıcı
  mesajları da gönderilmez (kriz ve risk içeriği özete giremez).
- LLM'in yazdığı özet kodda süzülür: risk içeren ya da yasak konudan söz eden cümle çıkarılır.
- Kullanıcı özeti görür, düzeltir, siler. Onayı kapatınca özet silinir. Özete katılmış bir
  konuşma silinirse özet de silinir (hangi cümlenin o konuşmadan geldiği ayrılamaz).
"""

import logging
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chat.models import Conversation, Message
from app.llm.base import LLMClient, LLMError, LLMMessage
from app.llm.prompt_loader import load_prompt
from app.safety.risk import lexicon
from app.users.models import Profile

logger = logging.getLogger(__name__)

MAX_SUMMARY_CHARS = 800
MAX_MESSAGES = 30
MIN_USER_MESSAGES = 2

# Kod düzeyinde son süzgeç: bu konulardan söz eden cümle özete girmez.
FORBIDDEN = re.compile(
    r"(intihar|[öo]l[üu]m|[öo]lmek|[öo]ls|zarar|[şs]iddet|kriz|112|travma|istismar|taciz|tecav[üu]z"
    r"|yas\b|kay[ıi]p|cenaze|te[şs]his|tan[ıi]s[ıi]|ila[çc]|depresyon|anksiyete|bozuklu[ğg]"
    r"|hastal[ıi]k|cinsel|kesti|jilet|bi[çc]ak|silah|hap)",
    re.IGNORECASE,
)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def clean_summary(text: str) -> str:
    """Risk içeren ya da yasak konudan söz eden cümleleri çıkarır."""
    if text.strip().upper().startswith("YOK"):
        return ""
    kept = [
        s for s in _sentences(text) if not FORBIDDEN.search(s) and lexicon.check(s).level == "low"
    ]
    return " ".join(kept[:3])


def merge(old: str | None, new: str) -> str:
    """Yeni notu eskisinin sonuna ekler; sınır aşılırsa en eski cümleler düşer."""
    sentences = _sentences(f"{old or ''} {new}")
    while sentences and len(" ".join(sentences)) > MAX_SUMMARY_CHARS:
        sentences.pop(0)
    return " ".join(sentences)


def transcript(db: Session, conversation: Conversation) -> tuple[str, int]:
    """Özetleyiciye gidecek döküm ve içindeki kullanıcı mesajı sayısı."""
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id, Message.kind == "normal")
        .order_by(Message.created_at.desc())
        .limit(MAX_MESSAGES)
    ).all()
    lines: list[str] = []
    users = 0
    for m in reversed(rows):
        if m.role == "user":
            if lexicon.check(m.content).level != "low":
                continue  # risk içeriği özetleyiciye hiç gitmez
            users += 1
            lines.append(f"Kullanıcı: {m.content}")
        else:
            lines.append(f"Asistan: {m.content}")
    return "\n".join(lines), users


def summarize_previous(db: Session, user_id, llm: LLMClient, exclude_id=None) -> bool:
    """Onay varsa, henüz özetlenmemiş en son konuşmayı özete ekler. Hata sohbeti durdurmaz."""
    profile = db.get(Profile, user_id)
    if profile is None or not profile.memory_opt_in:
        return False
    conversation = db.scalar(
        select(Conversation)
        .where(
            Conversation.user_id == user_id,
            Conversation.summarized.is_(False),
            Conversation.id != exclude_id,
        )
        .order_by(Conversation.created_at.desc())
        .limit(1)
    )
    if conversation is None:
        return False
    text, users = transcript(db, conversation)
    if users < MIN_USER_MESSAGES:
        return False
    try:
        result = llm.generate(load_prompt("summary_tr"), [LLMMessage(role="user", content=text)])
    except LLMError as exc:
        logger.warning("Sohbet özeti çıkarılamadı: %s", type(exc).__name__)
        return False
    conversation.summarized = True
    note = clean_summary(result.text)
    if note:
        profile.memory_summary = merge(profile.memory_summary, note)
    return True


def memory_context(profile: Profile | None) -> str | None:
    """Onaylı özetin LLM talimatındaki karşılığı."""
    if profile is None or not profile.memory_opt_in or not profile.memory_summary:
        return None
    return "\n".join(
        [
            "## Önceki sohbetlerden kısa not (kullanıcının onayıyla tutulur)",
            "Bu not yalnızca tutarlı kalman içindir. Kullanıcı bu konuları bu konuşmada kendisi"
            " açmadıkça gündeme getirme; açarsa doğal biçimde hatırladığını gösterebilirsin."
            " Nottan yola çıkarak tanı koyma, kesin yargıya varma ya da yeni bilgi uydurma.",
            f"- {profile.memory_summary}",
        ]
    )
