"""Sohbetler arası onaylı kısa özet (PR B, Sevcan'ın kararı 2026-12-18).

Gizlilik ve veri minimizasyonu:
- Özet yalnızca kullanıcı profilde açıkça onay verdiyse çıkarılır (varsayılan kapalı).
- Özetleyiciye güvenlik metinleri hiç gönderilmez. Sözlüğün ya da LLM sınıflandırıcının orta
  ya da üstü risk bulduğu kullanıcı mesajları ve onlara verilen yanıtlar da gönderilmez.
- LLM'in yazdığı özet kodda süzülür: risk içeren, yasak konudan söz eden ya da kişi adı geçen
  cümle çıkarılır. Ad tespiti sezgiseldir; kullanıcı notu görüp düzeltebilir.
- Kullanıcı özeti görür, düzeltir, siler. Onayı kapatınca özet silinir. Özete katılmış bir
  konuşma silinirse özet de silinir (hangi cümlenin o konuşmadan geldiği ayrılamaz).
"""

import logging
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.models import Conversation, Message
from app.llm.base import LLMClient, LLMError, LLMMessage
from app.llm.prompt_loader import load_prompt
from app.safety.risk import lexicon
from app.safety.risk.models import RiskEvent
from app.users.models import Profile

logger = logging.getLogger(__name__)

MAX_SUMMARY_CHARS = 800
MAX_MESSAGES = 30
MIN_USER_MESSAGES = 2
MAX_TOPIC_CHARS = 60

# Kod düzeyinde son süzgeç: bu konulardan söz eden cümle özete girmez.
FORBIDDEN = re.compile(
    r"(intihar|[öo]l[üu]m|[öo]lmek|[öo]ls|zarar|[şs]iddet|kriz|112|travma|istismar|taciz|tecav[üu]z"
    r"|yas\b|kay[ıi]p|cenaze|te[şs]his|tan[ıi]s[ıi]|ila[çc]|depresyon|anksiyete|bozuklu[ğg]"
    r"|hasta|sa[ğg]l[ıi][kğg]|panik|vefat|[öo]ld[üu]|[öo]len|ameliyat|kanser|doktor|tedavi|terapi"
    r"|psikiyatr|hamile|cinsel|kesti|jilet|bi[çc]ak|silah|hap)",
    re.IGNORECASE,
)


# Cümle içinde büyük harfle yazılsa da kişi adı olmayan yaygın sözcükler.
NOT_NAMES = frozenset(
    """pazartesi salı çarşamba perşembe cuma cumartesi pazar ocak şubat mart nisan mayıs haziran
    temmuz ağustos eylül ekim kasım aralık türkçe ingilizce almanca fransızca matematik fizik kimya
    biyoloji tarih erasmus""".split()
)

# Cümle başında her sözcük büyük harflidir; ad ancak bilinen bir adsa ayırt edilir. "Deniz",
# "Umut", "Barış" gibi günlük sözcük de olan adlar bilinçli olarak yok.
COMMON_NAMES = (
    "ahmet|ali|aslı|ayşe|ayşegül|berk|berkay|betül|buse|büşra|burak|cansu|cem|cemre|derya|ebru|"
    "ece|efe|elif|emine|emir|emre|enes|eren|esra|fatih|fatma|furkan|gamze|gizem|gökhan|hakan|"
    "halil|hasan|hatice|hüseyin|ibrahim|irem|ismail|kaan|kemal|kübra|mehmet|melike|merve|mert|"
    "murat|mustafa|nur|oğuz|onur|osman|ömer|özge|pınar|ramazan|rabia|selin|serkan|sevcan|sibel|"
    "sinem|sude|süleyman|şeyma|tolga|tuğba|tuğçe|yasemin|yasin|yunus|yusuf|zehra|zeynep"
)
_NAME = re.compile(
    rf"(?<!\w)(?:{COMMON_NAMES})(?:y?l[ae]|n?[ıiuü]n|y?[ıiuü]|y?[ae]|[dt][ae]n?)?(?!\w)"
)
_TITLE = re.compile(r"(?<!\w)(?:adlı|isimli|adında|isminde) ", re.IGNORECASE)
_WORD = re.compile(r"\w+(?:['’]\w+)?")


def _mentions_name(sentence: str) -> bool:
    """Cümlede kişi adı olabilecek bir sözcük var mı? Kuşkuda cümle çıkarılır."""
    if _TITLE.search(sentence) or _NAME.search(lexicon.turkish_lower(sentence)):
        return True
    for i, word in enumerate(_WORD.findall(sentence)):
        stem, _, suffix = word.replace("’", "'").partition("'")
        if not stem[0].isupper() or (len(stem) > 1 and stem.isupper()):
            continue  # küçük harfli sözcük ya da kısaltma (KPSS, YKS)
        if lexicon.turkish_lower(stem) in NOT_NAMES:
            continue
        if i > 0 or suffix:
            return True
    return False


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def clean_summary(text: str) -> str:
    """Risk içeren, yasak konudan söz eden ya da kişi adı geçen cümleleri çıkarır."""
    if text.strip().upper().startswith("YOK"):
        return ""
    kept = [
        s
        for s in _sentences(text)
        if not FORBIDDEN.search(s) and not _mentions_name(s) and lexicon.check(s).level == "low"
    ]
    return " ".join(kept[:3])


_TOPIC_LINE = re.compile(r"^\W*KONU\s*:(.*)$", re.MULTILINE)


def split_topic(text: str) -> tuple[str, str | None]:
    """LLM çıktısını nota ve karşılamada anılacak konu adına ayırır; uygunsuz konu atılır."""
    found = _TOPIC_LINE.search(text)
    note = _TOPIC_LINE.sub("", text).strip()
    if found is None:
        return note, None
    topic = found.group(1).strip(" \t\r\"'“”.*")
    if not topic or len(topic) > MAX_TOPIC_CHARS or re.search(r"[.!?:;{}]", topic):
        return note, None
    # Konu adı cümle içine girer; ilk sözcüğü büyük harfliyse ad olabilir diye öyle denetlenir.
    return note, topic if clean_summary(f"konu {topic}") else None


def last_real_conversation(db: Session, user_id, exclude_id=None) -> Conversation | None:
    """En az MIN_USER_MESSAGES mesaj yazılmış son sohbet (boş ve tek selamlıklar atlanır)."""
    return db.scalar(
        select(Conversation)
        .join(Message, Message.conversation_id == Conversation.id)
        .where(
            Conversation.user_id == user_id,
            Conversation.id != exclude_id,
            Message.role == "user",
        )
        .group_by(Conversation.id)
        .having(func.count(Message.id) >= MIN_USER_MESSAGES)
        .order_by(func.max(Message.created_at).desc())
        .limit(1)
    )


def merge(old: str | None, new: str) -> str:
    """Yeni notu eskisinin sonuna ekler; sınır aşılırsa en eski cümleler düşer."""
    sentences = _sentences(f"{old or ''} {new}")
    while sentences and len(" ".join(sentences)) > MAX_SUMMARY_CHARS:
        sentences.pop(0)
    return " ".join(sentences)


def transcript(db: Session, conversation: Conversation) -> tuple[str, int]:
    """Özetleyiciye gidecek döküm ve içindeki kullanıcı mesajı sayısı."""
    rows = db.execute(
        select(Message, RiskEvent.source)
        .outerjoin(RiskEvent, RiskEvent.message_id == Message.id)
        .where(Message.conversation_id == conversation.id, Message.kind == "normal")
        .order_by(Message.created_at.desc())
        .limit(MAX_MESSAGES)
    ).all()
    lines: list[str] = []
    users = 0
    risky = False
    for m, risk_source in reversed(rows):
        if m.role == "user":
            # Kayıt yalnızca orta ve üstü mesajlarda vardır. "context" kaynağı, mesajın kendisi
            # düşükken önceki kriz yüzünden yükseltildiğini gösterir; içeriği riskli değildir.
            # Sözlüğe yine bakılır: sonradan eklenen ifadeler eski mesajlarda da yakalanır.
            flagged = risk_source is not None and risk_source != "context"
            risky = flagged or lexicon.check(m.content).level != "low"
            if risky:
                continue  # risk içeriği özetleyiciye hiç gitmez
            users += 1
            lines.append(f"Kullanıcı: {m.content}")
        elif not risky:  # riskli mesaja verilen yanıt o içeriği tekrar edebilir
            lines.append(f"Asistan: {m.content}")
    return "\n".join(lines), users


def summarize_previous(db: Session, user_id, llm: LLMClient, exclude_id=None) -> bool:
    """Onay varsa ve henüz özetlenmediyse son konuşmayı özete ekler. Hata sohbeti durdurmaz."""
    profile = db.get(Profile, user_id)
    if profile is None or not profile.memory_opt_in:
        return False
    conversation = last_real_conversation(db, user_id, exclude_id)
    if conversation is None or conversation.summarized:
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
    text, topic = split_topic(result.text)
    note = clean_summary(text)
    if note:
        conversation.topic = topic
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
