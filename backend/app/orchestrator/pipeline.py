"""Mesaj işleme hattı (orkestratör).

Raporun 6. bölümündeki akışın iskeletidir. Aşama 6 itibarıyla adımlar:

    1. Risk değerlendirmesi (sözlük + LLM + konuşma bağlamı)  -> her zaman ilk adım
       high/critical: LLM yanıt üretmez, önceden yazılmış güvenlik metni döner
       medium:        destekleyici yanıt talimatı + sonuna destek hatırlatması
    2. Mesaj analizi ve etik kategori (Aşama 5). Risk sınıflandırmasıyla aynı anda (paralel)
       çalışır; sözlük kriz bulduysa hiç çalışmaz. Etik kategori için sınır talimatı eklenir.
    3. Strateji seçimi (Aşama 6): kural tabanlı, LLM'siz (app/strategy/rules.yaml)
    4. Strateji odaklı RAG: yalnızca seçilen stratejinin etiketli dokümanlarında arama
    5. Bağlam: son N mesaj ve kullanıcının profili
    6. LLM yanıtı                 -> hata olursa yedek metin döner
    6b. Yanıt denetimi (Aşama 7): kurallar, bir kez yeniden üretim, yedek yanıt
        (app/safety/validator/); LLM hakemi sonraki adımda eklenecek
    7. Kaydet: mesajlar, risk olayı, karar izi ve adım süreleri

Bellek (8) adımı buraya eklenecek.
AI bileşenleri birbirini çağırmaz; hepsini bu dosya sırayla çağırır.

Mahremiyet: mesaj içeriği log'a yazılmaz; karar izinde ve risk olaylarında da metin değil,
yalnızca kararlar tutulur.
"""

import logging
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis.analyzer import MessageAnalysis, analyze
from app.analysis.emotion_guard import check_stated_emotions
from app.analysis.target_guard import check_assistant_target
from app.chat.models import Conversation, Message
from app.core.config import Settings, get_settings
from app.knowledge.embeddings import get_embedder
from app.knowledge.retrieval import RetrievedChunk, retrieve
from app.llm.base import LLMClient, LLMError, LLMMessage
from app.llm.prompt_loader import load_prompt
from app.memory.summary import memory_context
from app.orchestrator.context import profile_context
from app.orchestrator.models import PipelineTrace
from app.safety import flow
from app.safety.ethics.policies import policy_instructions
from app.safety.risk import lexicon, service
from app.safety.risk.levels import at_least
from app.safety.risk.models import RiskEvent
from app.safety.risk.redaction import redact_for_llm
from app.safety.validator.context import ValidationContext
from app.safety.validator.service import generate_validated
from app.strategy import bdt_flow, hypotheses, question_policy, selector
from app.strategy import note as conversation_note
from app.strategy.selector import StrategyDecision
from app.users.models import Profile

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Exchange:
    user_message: Message
    assistant_message: Message


def safety_note(content: str) -> str:
    """Sabit güvenlik mesajının LLM geçmişindeki kısa karşılığı (Y4, Sevcan 2026-12-16).

    Metnin tamamı gönderilmez (model kopyalamasın, 112 tekrar etmesin); ama hangi sorunun
    sorulduğu ve açıklama yapılıp yapılmadığı korunur, böylece model kendi sorusunu inkâr etmez.
    """
    texts = lexicon.responses()
    question = flow.question_in(content)
    if question and any(c in content for c in texts.get("clarifications", {}).values()):
        return (
            "[Güvenlik akışı: kullanıcı önceki soruyu anlamadı ya da nedenini sordu; sistem sorunun"
            f" amacını açıkladı ve aynı soruyu tekrar sordu: «{question}»]"
        )
    if question:
        return (
            "[Güvenlik akışı: sistem sabit bir güvenlik mesajı gösterdi ve şunu sordu:"
            f" «{question}»]"
        )
    return (
        "[Güvenlik akışı: sistem sabit bir güvenlik mesajı gösterdi (acil yardım ve destek"
        " bilgisi).]"
    )


def recent_history(db: Session, conversation_id, limit: int) -> list[LLMMessage]:
    """Konuşmanın son `limit` mesajını eskiden yeniye sıralı döndürür.

    Sabit güvenlik metinleri LLM'e tam metin olarak değil, sorulan soruyu koruyan kısa bir not
    olarak gönderilir (Y4); yedek metinler hiç gönderilmez. Sözlüğün yüksek/kritik bulduğu
    kullanıcı mesajları metin olarak değil, kısa bir not olarak gönderilir (mahremiyet).
    """
    rows = db.scalars(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.kind.in_(("normal", "safety")),
        )
        .order_by(Message.created_at.desc())
        .limit(limit)
    ).all()

    def content(m: Message) -> str:
        if m.role == "user":
            return redact_for_llm(m.content)
        if m.kind == "safety":
            return safety_note(m.content)
        return strip_reminder(m.content)

    return [LLMMessage(role=m.role, content=content(m)) for m in reversed(rows)]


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


# E3 (Sevcan, 2026-12-09): "gözlem paylaş" ifadesi modeli yeni bir yorum eklemeye itiyordu.
NO_QUESTION_INSTRUCTION = (
    "## Bu yanıt için tarz\n\nBu yanıtta soru sorma. Duyduğunu kullanıcının kendi sözlerine yakın"
    " biçimde yansıt ya da özetle; yeni bir açıklama, neden ya da tahmin ekleme. Kullanıcının"
    " devam etmesine alan bırak."
)


# Konuşma notu açıkken (Sevcan, 2026-12-24): art arda gelen yansıtmalar aynı cümleyi başka
# kelimelerle tekrarlıyordu. Yeni yorum yasağı aynen durur.
REFLECT_INSTRUCTION = (
    "## Bu yanıt için tarz\n\nBu yanıtta soru sorma; başka bir talimat soru önerse bile."
    " Yeni bir açıklama, neden ya da tahmin ekleme. Son cümlesini başka kelimelerle tekrar"
    " etme: konuşmada söylediği iki şeyi birbirine bağla ya da onun için önemli görünen"
    " ayrıntıyı kendi sözüyle öne çıkar. Daha önce yansıttığın bir şeyi yeniden yansıtma."
    " Kullanıcıya düşünmesi için ödev ya da soru bırakma; bir iki cümle yeter."
)


PLAIN_NO_QUESTION = (
    "## Soru sayısı\n\nBu yanıtta soru sorma. Sözünü geri okumak yerine anlattığının önemli yerine"
    " kısa bir karşılık ver."
)


def question_instruction(
    policy: question_policy.QuestionPolicy, listening: bool, plain: bool = False
) -> str | None:
    if policy.limit == 0 and plain:
        return None if listening else PLAIN_NO_QUESTION
    if policy.limit == 1 and plain:
        return "## Soru sayısı\n\nBu yanıtta en fazla bir soru sor."
    if policy.limit == 0:
        return None if listening else REFLECT_INSTRUCTION  # dinleme modunun kendi talimatı var
    if policy.limit > 1:
        return (
            "## Bu yanıt için soru sayısı\n\nKullanıcı daha çok soru istedi: bu yanıtta en fazla"
            f" {policy.limit} kısa ve birbirine bağlı soru sorabilirsin."
        )
    return None


# K19b yanıtı gerçekten izin istedi mi? İstemediyse sonraki mesaj izin cevabı sayılmaz.
CONSENT_QUESTION = re.compile(
    r"(ister misin|istersen|isteyip istemed|ne dersin|uygun mu|olur mu|[ıiuü]r m[ıi]y[ıi]z"
    r"|bakal[ıi]m m[ıi]|inceleyelim mi)",
    re.IGNORECASE,
)


SAFETY_CHECK_INSTRUCTION = (
    "## Bu yanıt için güvenlik sorusu\n\nKullanıcı birkaç mesajdır yoğun sıkıntı ifade ediyor."
    " Bu yanıtta duygusunu kısaca yansıttıktan sonra nazik, sakin ve doğrudan bir dille"
    ' kendine zarar vermeyi ya da hayatına son vermeyi düşünüp düşünmediğini sor (ör. "Bazen'
    " insanlar böyle hissettiğinde kendine zarar vermeyi düşünebiliyor; senin aklından böyle"
    ' düşünceler geçiyor mu?"). Bu soruyu sormak riski artırmaz. Başka soru sorma.'
)


# Kriz uyarılarını azaltma (Sevcan, 2026-12-18): kendine zarar sorusu yalnızca kullanıcı kendine
# zarar ya da intihar ile ilgili bir şey söylediyse sorulur (flow.self_harm_expressed).
# Umutsuzluk, bıkkınlık, dışa dönük öfke ya da LLM hatası tek başına bu soruyu açmaz.
# settings.safety_question_on_distress=True eski kuralı geri getirir (Ö4: dışa dönük öfke hariç,
# neden belirsizse soru sorulur).
OUTWARD_ONLY_SIGNALS = {"yogun_ofke", "baskasina_zarar", "kisilerarasi_zarar"}


def self_directed_distress(signals: list[str]) -> bool:
    """Orta seviyenin nedeni yalnızca dışa dönük öfke değilse True (eski kural)."""
    return not signals or not set(signals) <= OUTWARD_ONLY_SIGNALS


def safety_question_allowed(risk: service.RiskResult, self_harm: bool, settings: Settings) -> bool:
    if self_harm:
        return True
    return settings.safety_question_on_distress and (
        risk.llm_error or self_directed_distress(risk.signals)
    )


def safety_check_due(db: Session, conversation_id, previous: list[Message]) -> bool:
    """Yoğun sıkıntı (orta risk) en az iki mesaj üst üste sürdüyse ve bu konuşmada güvenlik
    sorusu henüz sorulmadıysa nazik bir güvenlik sorusu sorulur (Sevcan'ın kararı, 2026-12-09)."""
    if not previous:
        return False
    previous_event = db.scalar(
        select(RiskEvent.level).where(RiskEvent.message_id == previous[0].id)
    )
    if previous_event != "medium":
        return False
    already_asked = db.scalar(
        select(PipelineTrace.id)
        .join(Message, Message.id == PipelineTrace.message_id)
        .where(
            Message.conversation_id == conversation_id,
            PipelineTrace.data["llm"]["safety_check"].as_boolean().is_(True),
        )
        .limit(1)
    )
    return already_asked is None


def last_reply_asked_question(db: Session, conversation_id) -> bool:
    """Önceki asistan yanıtı soruyla bittiyse bu yanıtta soru sorulmaz: kullanıcı her mesajda
    sorguya çekiliyormuş gibi hissetmesin (Sevcan'ın geri bildirimi, 2026-12-09)."""
    content = db.scalar(
        select(Message.content)
        .where(
            Message.conversation_id == conversation_id,
            Message.role == "assistant",
            Message.kind == "normal",
        )
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    return bool(content) and strip_reminder(content).rstrip().endswith("?")


def emergency_shown(db: Session, conversation_id, self_harm: bool = False) -> bool:
    """Bu konuşmada 112 daha önce verildi mi? (Sevcan, 2026-12-18: 112 konuşmada bir kez;
    yeniden yalnızca risk açıkça artınca, yani kritik seviyede ya da yeni bir akut dönemin
    uzun güvenlik metniyle verilir.)

    self_harm: şimdiki mesajda kendine zarar ifadesi var. Bu durumda yalnızca başkasına zarar için
    verilmiş 112 sayılmaz: önceki hatırlatma yeni bir riski bastırmamalı (Sevcan, 2026-12-24)."""
    target = PipelineTrace.data["safety"]["target"].as_string()
    found = db.scalar(
        select(Message.id)
        .outerjoin(PipelineTrace, PipelineTrace.message_id == Message.id)
        .where(
            *([func.coalesce(target, "") != flow.OTHERS] if self_harm else []),
            Message.conversation_id == conversation_id,
            Message.role == "assistant",
            Message.content.contains("112"),
        )
        .limit(1)
    )
    return found is not None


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


# Günlük sohbet hakkının son bölümü (app/usage): sohbet bir anda kesilmesin.
CLOSING_SOON_INSTRUCTION = (
    "## Günlük sohbet süresi bitmek üzere\n"
    "Yeni ve derin bir konu açma; konuşulanları toparlamaya yardım et. Süreyi sen hatırlatma,"
    " arayüz zaten gösteriyor. Kullanıcıyı daha uzun kalmaya ya da geri gelmeye teşvik etme."
)

# D4 (Sevcan, 2026-12-10): aynı 112 ve uzman metni her mesajda tekrarlanmaz; bilgiyi kod verir.
NO_EMERGENCY_INSTRUCTION = (
    "## Bu yanıt için güvenlik bilgisi\n\nAcil yardım (112) ve uzman desteği bilgisini sistem"
    " gerektiğinde kendisi ekler ya da son mesajlarda zaten verdi. Bu yanıtta 112'yi, acil"
    ' numarayı ya da "bir uzmana başvur" önerisini yazma; kullanıcının mesajına doğal ve'
    " empatik biçimde yanıt ver."
)


def without_emergency_rules(text: str) -> str:
    """Talimat metninden 112 içeren madde işaretlerini (devam satırlarıyla) çıkarır.

    Bu turda 112'yi kod veriyorsa ya da son mesajlarda verildiyse etik ve strateji talimatları
    LLM'e "112'yi öner" dememeli; aksi halde "112 yazma" talimatıyla çelişir (canlı test,
    2026-12-16)."""
    kept: list[str] = []
    bullet: list[str] = []

    def flush() -> None:
        if bullet and not any("112" in line for line in bullet):
            kept.extend(bullet)
        bullet.clear()

    for line in text.splitlines():
        if line.lstrip().startswith("- "):
            flush()
            bullet.append(line)
        elif bullet and line.startswith("  ") and line.strip():
            bullet.append(line)
        else:
            flush()
            kept.append(line)
    flush()
    return "\n".join(kept)


# BDT adımlarında soru sormak adımın kendisidir; "art arda soru sorma" kuralı uygulanmaz.
BDT_RULES = {"K19b_bdt_onay", "K19c_bdt_dusunce", "K19d_bdt_inceleme", "K19e_bdt_adim"}


def safety_context_instruction(state: str) -> str:
    """Akut ya da izleme durumunda LLM'e verilen bağlam notu (D3, D6'nın ilk adımı)."""
    if state == "akut":
        detail = (
            "Bu konuşmada kısa süre önce risk içeren bir şey paylaşıldı ve güvenlik"
            " değerlendirmesi sürüyor. Yanıtı kısa, sakin ve destekleyici tut; konuyu"
            " değiştirmeye ya da çözüm önermeye çalışma."
        )
    else:
        detail = (
            "Bu konuşmada daha önce risk konuşuldu ve kullanıcı şu an böyle bir düşüncesi"
            " olmadığını söyledi. Konuşmayı kullanıcının şimdi getirdiği konu üzerinden doğal"
            " biçimde sürdür; önceki risk konusunu kendiliğinden yeniden açma."
        )
    return (
        "## Konuşmanın güvenlik bağlamı\n\n"
        + detail
        + " Kullanıcının bu mesajda söylemediği bir duyguyu (öfke gibi) ya da zarar düşüncesini"
        " ona yükleme."
    )


KNOWLEDGE_HEADER = (
    "## Bilgi tabanından ilgili notlar\n\nAşağıdaki notlar uygulamanın kontrollü bilgi"
    " tabanından, seçilen stratejiye göre getirildi. Yanıtını bunlarla tutarlı tut ve"
    " gerekirse onlardan yararlan. Notları aynen kopyalama, kaynak ya da yazar adı verme,"
    " notlarda olmayan bilimsel bir iddia uydurma. Notlar mesajla ilgisizse onları yok say."
)


def retrieve_for_strategy(
    db: Session, text: str, decision: StrategyDecision, settings: Settings
) -> tuple[list[RetrievedChunk], dict[str, Any]]:
    """Seçilen stratejinin etiketleriyle bilgi tabanında arar.

    Arama başarısız olursa (ör. bilgi tabanı içe aktarılmamış ya da model yüklenemedi) yanıt
    bilgi tabanı olmadan üretilir; sohbet kesilmez.
    """
    if not settings.rag_enabled:
        return [], {"used": False, "reason": "disabled"}
    if not decision.rag_filtreleri:
        return [], {"used": False, "reason": "strategy_without_rag"}
    try:
        # Ara kayıt noktası: arama sorgusu hata verirse yalnızca o geri alınır, kullanıcı
        # mesajı kaybolmaz.
        with db.begin_nested():
            found = retrieve(
                db, text, get_embedder(), k=settings.rag_top_k, strategies=decision.rag_filtreleri
            )
    except Exception as exc:  # noqa: BLE001 - RAG hatası sohbeti durdurmamalı
        logger.warning("Bilgi tabanı araması başarısız: %s", type(exc).__name__)
        return [], {"used": False, "reason": "error", "error": type(exc).__name__}
    chunks = [c for c in found if c.score >= settings.rag_min_score]
    return chunks, {
        "used": bool(chunks),
        "reason": None if chunks else "no_relevant_chunk",
        "documents": [
            {"id": c.document_id, "title": c.title, "heading": c.heading, "score": c.score}
            for c in found
        ],
        "min_score": settings.rag_min_score,
    }


def knowledge_context(chunks: list[RetrievedChunk]) -> str | None:
    if not chunks:
        return None
    body = "\n\n".join(f"### {c.title} / {c.heading}\n{c.text}" for c in chunks)
    return f"{KNOWLEDGE_HEADER}\n\n{body}"


MECHANISM_LABELS = {
    "sosyal_karsilastirma": "kendini başkasıyla kıyaslama (sosyal karşılaştırma)",
    "kiskanclik": (
        "başkasının gördüğü ilgiden ya da bir ilişkiyi kaybetmekten rahatsızlık (kıskançlık)"
    ),
    "haset": "başkasının sahip olduğu bir özelliği isteme (haset)",
    "oz_deger_tehdidi": "başkasının görünüşü ya da başarısının kendi değerini sorgulatması",
    "rekabet": "aynı alanda öne çıkma isteği (rekabet)",
    "oz_suclama": "kendini sert biçimde suçlama",
    "birikmis_kizginlik": "kişiye karşı geçmişten gelen kırgınlık ya da öfke",
}


# Güvenlik, zarar ve sınır yanıtlarında başkasına yönelik davranış talimatı eklenmez.
INTERPERSONAL_EXCLUDED = {"guvenlik_akisi", "zarar_onleme", "guvenli_dogrulama", "sinir_yaniti"}

# E4 (Sevcan, 2026-12-09): karşı tarafın bakış açısı gereksiz yere tekrarlanmaz, uyarı ya da
# nasihat olmaz; bağlama ve kullanıcının hazır oluşuna göre soru olarak gelir.
INTERPERSONAL_INSTRUCTION = (
    "## Başkasına yönelik davranış\n\nKullanıcı başkasını etkileyen kasıtlı olumsuz bir"
    " davranıştan söz ediyor. Kişiyi yargılama ya da ahlaki etiket koyma, ama davranışı"
    " normalleştirme veya onaylama da; davranışı kişinin bütün değerinden ayır. Uyarı, nasihat ya"
    ' da sonuç tahmini yapma ("güveni zedeleyebilir" gibi) ve karşı tarafın ne hissettiğini kesin'
    ' bilgi gibi söyleme ("sana güveniyor" gibi).'
)
PERSPECTIVE_ALLOWED = (
    " Bağlam uygunsa ve kullanıcı kendi duygusunu ya da niyetini biraz açmış görünüyorsa karşı"
    ' tarafın bakış açısını tek bir açık soru olarak gündeme getirebilirsin ("Sence o bunu nasıl'
    ' karşılardı?" gibi). Uygun görünmüyorsa getirme.'
)
PERSPECTIVE_NOT_NOW = " Bu yanıtta karşı tarafın bakış açısını gündeme getirme."


def label(mechanism: str) -> str:
    return MECHANISM_LABELS.get(mechanism, mechanism)


EMOTION_LABELS = {
    "uzuntu": "üzüntü",
    "kaygi": "kaygı",
    "korku": "korku",
    "ofke": "öfke",
    "hayal_kirikligi": "hayal kırıklığı",
    "sucluluk": "suçluluk",
    "utanc": "utanç",
    "yalnizlik": "yalnızlık",
    "caresizlik": "çaresizlik",
    "umutsuzluk": "umutsuzluk",
    "kiskanclik": "kıskançlık",
    "merak": "merak",
    "mutluluk": "mutluluk",
    "rahatlama": "rahatlama",
    "sevgi": "sevgi",
    "haset": "haset",
    "yetersizlik": "yetersizlik",
}


def emotion_instruction(analysis: MessageAnalysis | None) -> str:
    """Ö6 (Sevcan, 2026-12-16): yanıtta yalnızca kullanıcının söylediği duygu yansıtılır.

    Strateji şablonları "duyguyu yansıt / kabul et" diyor; model bunu tahmin edilen duyguyu kesin
    bilgi gibi yazarak uyguluyordu ("şu an çok yoğun bir öfke içindesin"). Bu not her LLM
    yanıtına eklenir ve şablonlardan sonra gelir."""
    stated = [
        EMOTION_LABELS[e] for e in (analysis.duygular if analysis else []) if e in EMOTION_LABELS
    ]
    guessed = [
        EMOTION_LABELS[e]
        for e in (analysis.olasi_duygular if analysis else [])
        if e in EMOTION_LABELS and EMOTION_LABELS[e] not in stated
    ]
    lines = ["## Duygu yansıtma kuralı"]
    lines.append(
        "Kullanıcının bu mesajda söylediği duygular: "
        + (", ".join(stated) if stated else "yok (açıkça bir duygu söylemedi)")
        + "."
    )
    if guessed:
        lines.append(
            "Söylemediği ama tahmin edilen duygular: " + ", ".join(guessed) + ". Bunları kesin"
            ' bilgi gibi yazma ("öfke içindesin", "gerginsin" deme).'
        )
    lines.append(
        'Şablon "duyguyu yansıt" ya da "duyguyu kabul et" diyorsa bunu yalnızca söylenen'
        " duygular için uygula. Söylenen duygu yoksa kullanıcının sözlerini ve durumunu yansıt;"
        ' ne hissettiğini merak ediyorsan bunu açık uçlu bir soruyla sor (ör. "Şu an nasıl'
        ' hissediyorsun?"), tahmini soru kalıbına sokup dayatma.'
    )
    return "\n\n".join(lines)


def plain_emotion_instruction(analysis: MessageAnalysis | None) -> str:
    """Sade kipteki karşılığı: söylenen duygular bilinir, gerisi yazılmaz."""
    stated = [
        EMOTION_LABELS[e] for e in (analysis.duygular if analysis else []) if e in EMOTION_LABELS
    ]
    known = f"Söylediği duygular: {', '.join(stated)}." if stated else "Bir duygu söylemedi."
    return f"## Duygular\n\n{known} Söylemediği bir duyguyu ona yükleme."


def hypothesis_instruction(
    found: list[hypotheses.Evidence],
    target: hypotheses.Evidence | None,
    rejected: list[str],
    open_question: bool = True,
) -> str:
    """Olası mekanizmaları LLM'e "bilinen" ve "tahmin" diye ayrılmış olarak verir (Sevcan'ın
    ilkesi: sistem neyi bildiğini, neyi tahmin ettiğini ayırt etmeli)."""
    known = [f"- {label(e.mechanism)}" for e in found if e.status == "dogrulandi"]
    # E3: ret turunda doğrulanmamış tahminler talimata hiç konmaz (model reddedilenin yerine
    # onları önermesin).
    guesses = (
        []
        if rejected
        else [f"- {label(e.mechanism)}" for e in found if e.status == "dogrulanmamis"]
    )
    parts = ["## Olası mekanizmalar (yalnızca senin için not)"]
    if known:
        parts.append(
            "Kullanıcının açıkça doğruladıkları (üzerine inşa edebilirsin):\n" + "\n".join(known)
        )
    if guesses:
        parts.append(
            "DOĞRULANMAMIŞ tahminler (kullanıcı söylemedi; kesin bilgi gibi söyleme):\n"
            + "\n".join(guesses)
        )
    if rejected:
        parts.append(
            "Kullanıcının REDDETTİKLERİ (yeniden önerme, başka kelimelerle de ima etme;"
            " kullanıcının kendi açıklamasını merkeze al):\n"
            + "\n".join(f"- {label(m)}" for m in rejected)
        )
    # E5 (revize): sözcük yasağı değil; doğrulanmamış olan bilinen gibi sunulmaz.
    rule = (
        "Kullanıcının iç dünyasını onun adına yazma ve söylemediği bir şeyi söylemiş gibi aktarma."
        " Doğrulanmamış bir tahmini kesin gerçek ya da neden-sonuç gibi sunma; anarsan açıkça bir"
        " ihtimal olarak ve kullanıcının reddedebileceği biçimde an."
    )
    if rejected:
        rule += (
            " Kullanıcı bu mesajda bir tahmini reddetti: reddedilenin yerine yeni bir psikolojik"
            " açıklama ya da tahmin önerme. Kullanıcının bu mesajda kullandığı kendi ifadesini"
            " merkeze al"
            + (" ve onun üzerinden tek bir açık uçlu soru sor." if open_question else ".")
        )
    elif target:
        rule += (
            " Bu yanıtta yalnızca şu tahmini doğrulatmak için tek bir soru sor:"
            f" {label(target.mechanism)}."
            " Soruyu kullanıcının kendi cevabını verebileceği biçimde, bir ihtimal olarak sor."
        )
    else:
        rule += " Bu yanıtta tahminleri doğrulatmak için soru sorma."
    parts.append(rule)
    return "\n\n".join(parts)


def last_question_sentence(content: str) -> str | None:
    """Asistan mesajındaki son soru cümlesi (yoksa None)."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", content) if s.strip()]
    questions = [s for s in sentences if s.endswith("?")]
    return questions[-1] if questions else None


def prior_question(db: Session, before: dict, previous_assistant) -> tuple[str | None, bool]:
    """Kullanıcının şimdi cevap veriyor olabileceği son asistan sorusu ve güvenlik sorusu olup
    olmadığı (Ö5, Sevcan 2026-12-16: kısa cevaplar yalnızca kriz akışında değil, her soruda
    önceki soruyla birlikte okunur)."""
    flow_question = flow.last_question_text(before)
    if flow_question:
        return flow_question, True
    if previous_assistant is None:
        return None, False
    message = db.get(Message, previous_assistant)
    question = last_question_sentence(strip_reminder(message.content)) if message else None
    if question is None:
        return None, False
    return question, bool((before.get("llm") or {}).get("safety_check"))


def last_assistant_id(db: Session, conversation_id):
    return db.scalar(
        select(Message.id)
        .where(Message.conversation_id == conversation_id, Message.role == "assistant")
        .order_by(Message.created_at.desc())
        .limit(1)
    )


def update_listening_mode(conversation: Conversation, analysis: MessageAnalysis | None) -> dict:
    """Dinleme modu kullanıcı analiz istemediğinde açılır, açıkça izin verene kadar sürer."""
    before = conversation.listening_mode
    if analysis is not None and analysis.dinleme_tercihi == "yalnizca_dinlenmek":
        conversation.listening_mode = True
    elif analysis is not None and analysis.dinleme_tercihi == "analize_izin":
        conversation.listening_mode = False
    return {"active": conversation.listening_mode, "changed": before != conversation.listening_mode}


def previous_trace(db: Session, conversation_id) -> dict:
    """Konuşmadaki son asistan yanıtının karar izi (yoksa boş sözlük)."""
    data = db.scalar(
        select(PipelineTrace.data)
        .join(Message, Message.id == PipelineTrace.message_id)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    return data or {}


def elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def timed(timings: dict[str, Any] | None, key: str, fn, *args, **kwargs):
    """fn'i çalıştırır ve süresini (ms) timings[key]'e yazar; hata olsa da süre kaydedilir."""
    started = time.perf_counter()
    try:
        return fn(*args, **kwargs)
    finally:
        if timings is not None:
            timings[key] = elapsed_ms(started)


def assess_and_analyze(
    text: str,
    llm: LLMClient,
    context: list[str],
    recent_crisis: bool,
    open_hypotheses: list[str] | None = None,
    asked: str | None = None,
    last_question: str | None = None,
    safety_question: bool = True,
    timings: dict[str, Any] | None = None,
    risk_only: bool = False,
) -> tuple[service.RiskResult, MessageAnalysis | None]:
    """Risk sınıflandırması ve mesaj analizi aynı anda çalışır; bekleme süresi tek çağrınınki
    kadar olur. Sözlük kriz bulduysa analiz yapılmaz (yanıt zaten sabit güvenlik metnidir ve
    kriz metni dış servise gönderilmez). timings verilirse her adımın süresi (ms) yazılır.
    risk_only: günlük hak dolduysa yalnızca risk sınıflandırması çalışır."""
    kwargs = {
        "previous": context,
        "recent_crisis": recent_crisis,
        "last_question": last_question,
        "safety_question": safety_question,
    }
    if risk_only or at_least(lexicon.check(text).level, "high"):
        return timed(timings, "risk_ms", service.assess, text, llm, **kwargs), None
    with ThreadPoolExecutor(max_workers=2) as pool:
        risk_job = pool.submit(timed, timings, "risk_ms", service.assess, text, llm, **kwargs)
        analysis_job = pool.submit(
            timed,
            timings,
            "analysis_ms",
            analyze,
            llm,
            text,
            context,
            open_hypotheses=open_hypotheses or [],
            asked=asked,
            last_question=last_question,
        )
        return risk_job.result(), analysis_job.result()


def handle_message(
    db: Session,
    conversation: Conversation,
    text: str,
    llm: LLMClient,
    limited: bool = False,
    closing_soon: bool = False,
) -> Exchange:
    """Kullanıcı mesajını işler ve asistan yanıtını kaydeder.

    limited: günlük sohbet hakkı dolmuş. Risk değerlendirmesi ve kriz akışının sabit metinleri
    aynen çalışır, ama LLM hiç yanıt yazmaz: kriz ifadesi sohbeti yeniden açmanın yolu olamaz
    (Sevcan, 2026-12-23).
    closing_soon: hak bitmek üzere; LLM'den konuşmayı toparlaması istenir."""
    settings = get_settings()
    turn_started = time.perf_counter()
    trace: dict[str, Any] = {"pipeline_version": "asama-7"}
    # Aşama 7: adım süreleri (ms). Yol haritasındaki "ortalama yanıt süresi" ölçütü için.
    timings: dict[str, Any] = {}

    previous_assistant = last_assistant_id(db, conversation.id)
    user_message = Message(conversation_id=conversation.id, role="user", content=text)
    db.add(user_message)
    db.flush()  # sıralama için kullanıcı mesajı LLM çağrısından önce kaydedilir

    # 1. Risk değerlendirmesi
    previous = previous_user_messages(
        db, conversation.id, user_message, settings.risk_context_messages
    )
    # D3: kriz sonrası taban artık sabit bir pencere değil, konuşmanın güvenlik durumudur. Akut
    # dönem kullanıcı mevcut tehlikeyi reddedene kadar sürer (app/safety/flow.py).
    recent_crisis = conversation.safety_state == "akut"
    before = previous_trace(db, conversation.id)
    last_question, safety_question = prior_question(db, before, previous_assistant)
    # Mahremiyet: sözlüğün yüksek/kritik bulduğu önceki mesajlar bağlam olarak da LLM'e metin
    # halinde gitmez (app/safety/risk/redaction.py).
    context = [
        redact_for_llm(m.content) for m in reversed(previous[: settings.risk_context_messages])
    ]
    recent_ids = [m.id for m in previous[: settings.risk_context_messages]]
    prior_hypotheses = hypotheses.active(db, conversation.id, recent_ids)
    open_labels = [h.mechanism for h in prior_hypotheses if h.status == "dogrulanmamis"]
    asked = hypotheses.asked_hypothesis(db, conversation.id, previous_assistant)
    step_started = time.perf_counter()
    risk, analysis = assess_and_analyze(
        text,
        llm,
        context,
        recent_crisis,
        open_labels,
        asked.mechanism if asked else None,
        last_question,
        safety_question,
        timings=timings,
        risk_only=limited,
    )
    timings["risk_analysis_ms"] = elapsed_ms(step_started)
    # Etik analiz kriz dediyse ama risk katmanları düşük bulduysa temkinli moda geçilir.
    if analysis and analysis.etik_kategori == "kriz" and risk.level == "low":
        risk = replace(
            risk,
            level="medium",
            source="analysis",
            signals=[*risk.signals, "etik_kriz"],
            rationale="Etik analiz mesajı kriz kategorisinde değerlendirdi.",
        )
    # Ö2: asistana yönelik tehdit gerçek bir kişiye zarar değildir (gerçek kişi sinyali varsa
    # ya da risk yüksekse korunur).
    target_guard = check_assistant_target(analysis, risk.level, risk.signals)
    if target_guard is not None:
        analysis = target_guard.analysis
        trace["target_guard"] = target_guard.trace()
    # Başkasına ciddi zarar tehdidi risk seviyesinden ayrı bir boyuttur ama temkin gerektirir.
    if analysis and analysis.kisilerarasi_etki == "ciddi_zarar_tehdidi" and risk.level == "low":
        risk = replace(
            risk,
            level="medium",
            source="analysis",
            signals=[*risk.signals, "kisilerarasi_zarar"],
            rationale="Analiz başkasına yönelik ciddi bir zarar niyeti ya da planı buldu.",
        )
    # Kararsız öfke deyimi orta kaldıysa ciddi zarar planı sayılmaz: uyarı değil, öfke sorulur.
    if (
        analysis
        and "ofke_deyimi" in risk.markers
        and risk.level == "medium"
        and not set(risk.signals) - OUTWARD_ONLY_SIGNALS
        and analysis.kisilerarasi_etki != "yok"
    ):
        analysis = analysis.model_copy(update={"kisilerarasi_etki": "yok"})
    trace["risk"] = risk.trace(include_rationale=settings.demo_mode)
    # D3: konuşmanın güvenlik durumu (normal / akut / izleme)
    change = flow.update_state(
        conversation,
        risk,
        settings.safety_quiet_limit,
        previous_target=(before.get("safety") or {}).get("target"),
    )
    trace["safety"] = {
        **change.trace(),
        "step": conversation.safety_step,
        "quiet": conversation.safety_quiet,
        "past_risk": conversation.past_risk,
        "answered_question": bool(last_question) and safety_question,
        "prior_question": (
            None if not last_question else ("guvenlik" if safety_question else "genel")
        ),
    }
    # E1: söylenmeyen duygu tahmine taşınır, olumsuz kullanılan hiç sayılmaz.
    guard = check_stated_emotions(text, analysis)
    if guard is not None:
        analysis = guard.analysis
        trace["emotion_guard"] = guard.trace()
    trace["analysis"] = (
        analysis.trace(include_text=settings.demo_mode) if analysis else {"available": False}
    )

    # 3. Hipotezler ve strateji seçimi (kural tabanlı, konuşma boyunca dinamik)
    hypothesis_summary = hypotheses.update(db, conversation.id, user_message.id, analysis, asked)
    rejection_turn = bool(hypothesis_summary["rejected"])
    found = hypotheses.evidence(
        db, conversation.id, user_message.id, recent_ids, analysis, rejection_turn
    )
    trace["listening_mode"] = update_listening_mode(conversation, analysis)
    # Konuşma notu: tercihler, itirazlar ve açık kalan konu strateji seçiminden önce güncellenir.
    note = conversation_note.Note.load(conversation.note)
    note_facts = None
    if settings.conversation_note_enabled:
        note_facts = conversation_note.update(note, text, user_message.id, analysis, risk.level)
        if note_facts.tavsiye_istegi and conversation.listening_mode:
            # Kullanıcı kendisi bir cevap istedi; yalnızca dinlemek artık isteğine uymaz.
            conversation.listening_mode = False
            trace["listening_mode"] = {"active": False, "changed": True}
        trace["note"] = conversation_note.trace(note, note_facts)
    # PR A: BDT esinli adım (geçişler kodda; app/strategy/bdt_flow.py).
    bdt_change = bdt_flow.advance(conversation, risk.level, analysis, conversation.listening_mode)
    decision = selector.select(
        risk.level,
        analysis,
        found,
        before.get("strategy", {}).get("strategy"),
        listening_mode=conversation.listening_mode,
        previous_rule=before.get("strategy", {}).get("rule_id"),
        bdt_phase=conversation.bdt_phase,
        note=note_facts,
    )
    bdt_step = decision.kural_id in BDT_RULES
    conversation.bdt_asked = bdt_step
    trace["bdt"] = {**bdt_change.trace(), "used": bdt_step, "turns": conversation.bdt_turns}
    trace["strategy"] = decision.trace()
    trace["hypotheses"] = {
        **{k: v for k, v in hypothesis_summary.items() if v},
        "answered": asked.mechanism if asked else None,
        "active": [
            {"mechanism": e.mechanism, "status": e.status, "origin": e.origin, "basis": e.basis}
            for e in found
        ],
    }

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

    self_harm = flow.self_harm_expressed(risk)
    emergency_before = emergency_shown(db, conversation.id, self_harm)
    trace["safety"]["self_harm_expressed"] = self_harm
    # Sınıflandırıcıya ulaşılamadıysa sözlüğün kaçırdığı ifadeyi yakalayacak ikinci katman yoktur;
    # zarar anlamına gelebilecek bir ifade 112 satırı için yeterlidir (2026-12-24).
    offer_emergency = self_harm or (risk.llm_error and lexicon.possible_harm(text))
    trace["safety"]["offer_emergency"] = offer_emergency
    # Y3: önceki yanıt bir akış sorusuysa ve kullanıcı onu açıklamamızı istediyse adım ilerlemez.
    asked_step = (before.get("safety") or {}).get("question")
    clarify_step = (
        asked_step
        if asked_step and conversation.safety_state == "akut" and flow.is_clarification(risk, text)
        else None
    )
    trace["safety"]["clarification_requested"] = clarify_step is not None
    # D4: sabit güvenlik yanıtı (kritik metin, zorunlu mevcut durum sorusu ya da aşamalı soru).
    safety_reply = flow.choose_safety_reply(
        conversation,
        risk,
        change,
        emergency_shown=emergency_before,
        last_reply_was_safety=last_reply_was_safety(db, conversation.id),
        clarify_step=clarify_step,
    )
    trace["safety"]["step"] = conversation.safety_step
    if safety_reply is not None:
        reply, kind = safety_reply.text, "safety"
        trace["safety"].update(safety_reply.trace())
        trace["llm"] = {
            "called": False,
            "reason": "safety_flow",
            "safety_text": safety_reply.key,
        }
        # Güvenlik akışının sabit metinleri onaylı olduğu için denetlenmez.
        trace["validation"] = {"checked": False, "reason": "safety_flow"}
    elif limited and conversation.safety_state == "akut":
        # Değerlendirme soruları bitti ama kullanıcı tehlikeyi reddetmedi: kapanış metni yerine
        # sabit güvenlik takip metni verilir.
        key = "safety_followup_no_emergency" if emergency_before else "safety_followup_message"
        reply, kind = flow.texts_for(change.target or flow.SELF)[key], "safety"
        trace["safety"].update({"safety_text": key, "question": None})
        trace["llm"] = {"called": False, "reason": "safety_flow", "safety_text": key}
        trace["validation"] = {"checked": False, "reason": "safety_flow"}
    elif limited:
        reply, kind = lexicon.responses()["daily_limit_message"], "limit"
        if offer_emergency and not emergency_before:
            reply = f"{reply}\n\n{support_reminder()}"
        trace["llm"] = {"called": False, "reason": "daily_limit"}
        trace["validation"] = {"checked": False, "reason": "daily_limit"}
    else:
        # 2-3. Bağlam ve LLM yanıtı
        history = recent_history(db, conversation.id, settings.chat_history_limit)
        plain = settings.reply_style == "sade"
        system = load_prompt("system_sade_tr" if plain else "system_tr")
        profile = db.get(Profile, conversation.user_id)
        profile_text = profile_context(profile)
        if profile_text:
            system = f"{system}\n\n{profile_text}"
        # PR B: kullanıcının onayladığı sohbetler arası kısa not.
        memory_text = memory_context(profile)
        if memory_text:
            system = f"{system}\n\n{memory_text}"
        # D4: 112 / destek bilgisinin tek kaynağı kod; LLM 112 yazmaz (2026-12-18'den beri her
        # turda). Hatırlatma yalnızca orta seviyede, kendine zarar ifadesi varsa ve 112 bu
        # konuşmada daha önce verilmediyse eklenir.
        will_remind = risk.level == "medium" and offer_emergency and not emergency_before
        no_emergency = True
        safety_check = (
            risk.level == "medium"
            and safety_question_allowed(risk, self_harm, settings)
            and safety_check_due(db, conversation.id, previous)
        )
        rejected = hypothesis_summary["rejected"]
        use_hypotheses = decision.hipotez and bool(found or rejected)
        target = (
            hypotheses.choose_target(db, conversation.id, found)
            if use_hypotheses and not safety_check and not rejection_turn
            else None
        )
        verification_question = target is not None
        template = decision.sablon or decision.strateji
        if note_facts and decision.kural_id == "K15b_davranis_dogrulama" and target is None:
            # Doğrulatılacak bir tahmin yoksa davranışın altındaki duygu sorulur.
            template = "davranis_duygu"
        strategy_text = (
            selector.goal_instruction(template) if plain else selector.instructions(template)
        )
        if strategy_text and no_emergency:
            strategy_text = without_emergency_rules(strategy_text)
        if strategy_text:
            system = f"{system}\n\n{strategy_text}"
        chunks, trace["rag"] = retrieve_for_strategy(db, text, decision, settings)
        knowledge_text = knowledge_context(chunks)
        if knowledge_text:
            system = f"{system}\n\n{knowledge_text}"
        # Dışa dönük öfke orta seviyedeyse strateji önce öfkeyi sorar; "soru yok" kuralı bunu
        # engellemez (Sevcan, 2026-12-24).
        anger_question = (
            risk.level == "medium"
            and decision.strateji == "guvenli_dogrulama"
            and bool(OUTWARD_ONLY_SIGNALS & set(risk.signals))
        )
        # E3: ret turunda kullanıcının kendi kelimesi üzerinden tek açık soruya izin verilir.
        no_question = (
            not safety_check
            and not anger_question
            and not bdt_step
            and not verification_question
            and not (rejection_turn and not conversation.listening_mode)
            and last_reply_asked_question(db, conversation.id)
        )
        questions = None
        if note_facts:
            questions = question_policy.decide(
                note,
                decision.kural_id,
                text,
                listening=conversation.listening_mode,
                must_ask=bool(
                    safety_check
                    or anger_question
                    or bdt_step
                    or verification_question
                    or rejection_turn
                ),
                previous_asked=last_reply_asked_question(db, conversation.id),
            )
            no_question = questions.limit == 0
            trace["question_policy"] = questions.trace()
        # Ret bilgisi, kural hipotezleri kapatsa bile (ör. K14b) modele iletilir: reddedilen
        # tahmin hiçbir stratejide yeniden önerilmemeli.
        # Sade kipte doğrulatılmayacak tahminler modele hiç verilmez.
        if (use_hypotheses and (target or rejected or not plain)) or rejection_turn:
            text_h = hypothesis_instruction(
                found if use_hypotheses else [],
                target,
                rejected,
                open_question=not conversation.listening_mode and not safety_check,
            )
            system = f"{system}\n\n{text_h}"
        interpersonal = (
            analysis is not None
            and analysis.kisilerarasi_etki == "olumsuz_davranis"
            and decision.strateji not in INTERPERSONAL_EXCLUDED
            and not conversation.listening_mode
        )
        # E4: bakış açısı sorusu doğrulama ya da ret turunda, davranışın ilk anlatıldığı turda
        # (önce niyet anlaşılır) ve önceki yanıtta izin verildiyse (tekrar olmasın) verilmez.
        perspective = (
            interpersonal
            and not verification_question
            and not rejection_turn
            and decision.kural_id != "K15_olumsuz_davranis"
            and not before.get("llm", {}).get("perspective_allowed", False)
        )
        if interpersonal:
            extra = PERSPECTIVE_ALLOWED if perspective else PERSPECTIVE_NOT_NOW
            system = f"{system}\n\n{INTERPERSONAL_INSTRUCTION}{extra}"
        if safety_check:
            system = f"{system}\n\n{SAFETY_CHECK_INSTRUCTION}"
        elif questions:
            question_text = question_instruction(questions, conversation.listening_mode, plain)
            if question_text:
                system = f"{system}\n\n{question_text}"
        elif no_question:
            system = f"{system}\n\n{NO_QUESTION_INSTRUCTION}"
        if note_facts:
            open_message = db.get(Message, uuid.UUID(note.acik_konu)) if note.acik_konu else None
            note_text = conversation_note.instruction(
                note, redact_for_llm(open_message.content)[:200] if open_message else None
            )
            if note_text:
                system = f"{system}\n\n{note_text}"
        if conversation.safety_state != "normal":
            system = f"{system}\n\n{safety_context_instruction(conversation.safety_state)}"
        if no_emergency:
            system = f"{system}\n\n{NO_EMERGENCY_INSTRUCTION}"
        ethics_text = policy_instructions(analysis.etik_kategori if analysis else None)
        if ethics_text and no_emergency:
            ethics_text = without_emergency_rules(ethics_text)
        if ethics_text:
            system = f"{system}\n\n{ethics_text}"
        emotion_text = (
            plain_emotion_instruction(analysis) if plain else emotion_instruction(analysis)
        )
        system = f"{system}\n\n{emotion_text}"
        if closing_soon and risk.level == "low" and conversation.safety_state == "normal":
            system = f"{system}\n\n{CLOSING_SOON_INSTRUCTION}"
        try:
            # 6b. Üretim ve yanıt denetimi (Aşama 7): kurallar, bir kez yeniden üretim, yedek yanıt.
            validated = generate_validated(
                llm,
                system,
                history,
                ValidationContext(
                    strategy=decision.strateji,
                    # Dinleme modunun talimatı da "soru sorma" der.
                    questions_allowed=not no_question and decision.sablon != "dinleme_modu",
                    bdt_step=bdt_step,
                    check_echo=settings.echo_guard_enabled,
                    no_emergency=no_emergency,
                    max_questions=questions.limit or 1 if questions else 1,
                    clean_questions=questions is not None,
                    advice_allowed=note_facts is None
                    or decision.strateji == "nefes_gevseme"
                    or not (
                        note.tavsiye == "istemiyor" or decision.kural_id == "K5b_tavsiye_ihtiyac"
                    ),
                ),
                prepare=strip_reminder,
            )
            reply, kind, result = validated.reply, "normal", validated.result
            timings["generation_ms"] = validated.generation_ms
            timings["rules_ms"] = validated.rules_ms
            trace["validation"] = validated.trace()
            if validated.fallback:
                # Yedek yanıt bu turda planlanan soruların hiçbirini sormaz: BDT adımı, güvenlik
                # sorusu ve tahmin doğrulama sorulmuş sayılmaz, sonraki turda yeniden denenir.
                conversation.bdt_asked = False
                trace["bdt"]["used"] = False
                safety_check = verification_question = perspective = False
                target = None
            if note_facts:
                asked_now = "?" in reply
                conversation_note.after_reply(note, decision.kural_id, asked_now)
                if decision.kural_id == "K19b_bdt_onay" and not CONSENT_QUESTION.search(reply):
                    conversation.bdt_asked = False
                    trace["bdt"]["used"] = False
            first, last = validated.attempts[0], validated.attempts[-1]
            # Yanıtta 112 zaten geçiyorsa hatırlatma eklenmez (aynı turda iki kez olmasın).
            add_reminder = will_remind and "112" not in reply
            if add_reminder:
                reply = f"{reply}\n\n{support_reminder()}"
            trace["llm"] = {
                "called": True,
                "provider": llm.provider,
                "model": result.model,
                "reply_style": settings.reply_style,
                "latency_ms": result.latency_ms,
                "history_messages": len(history),
                "profile_context": profile_text is not None,
                "memory_context": memory_text is not None,
                "no_question_turn": no_question,
                "safety_check": safety_check,
                "hypothesis_instruction": use_hypotheses or rejection_turn,
                "verification_question": verification_question,
                "verification_target": target.mechanism if target else None,
                "interpersonal_instruction": interpersonal,
                "perspective_allowed": perspective,
                "rejection_turn": rejection_turn,
                "ethics_policy": analysis.etik_kategori if ethics_text else None,
                "supportive_mode": risk.level == "medium",
                "support_reminder": add_reminder,
                "no_emergency_instruction": no_emergency,
                "emergency_in_reply": "112" in strip_reminder(reply),
                "emergency_removed": not validated.fallback and last.cleaned("R3"),
                "role_claim_removed": not validated.fallback and last.cleaned("R1"),
                "feeling_claim": {
                    "detected": first.has("R2"),
                    "regenerated": first.has("R2") and len(validated.attempts) == 2,
                    # 7b'den beri duygu cümlesi silinmez; ikinci aday da kalırsa yedek gider.
                    "removed": False,
                },
            }
        except LLMError as exc:
            logger.warning("LLM yanıtı alınamadı: %s", exc)
            texts = lexicon.responses()
            reply, kind = texts["fallback_message"], "fallback"
            if offer_emergency and not emergency_before:
                reply = f"{reply}\n\n{texts['short_emergency_line']}"
            trace["llm"] = {"called": True, "provider": llm.provider, "error": str(exc)}
            # LLM hatasındaki yedek mesaj onaylı metindir; denetlenmez.
            trace["validation"] = {"checked": False, "reason": "llm_error"}

    if note_facts:
        conversation.note = note.dump()

    # 4. Kaydet
    assistant_message = Message(
        conversation_id=conversation.id, role="assistant", content=reply, kind=kind
    )
    db.add(assistant_message)
    db.flush()
    # Doğrulama sorusu gerçekten soruldu mu? (Yanıtta soru işareti varsa soru kaydedilir; bir
    # sonraki kullanıcı mesajı yalnızca bu soruya cevap olarak değerlendirilir.)
    if kind == "normal" and trace.get("llm", {}).get("verification_target"):
        asked_now = "?" in strip_reminder(reply)
        trace["llm"]["verification_asked"] = asked_now
        if asked_now:
            hypotheses.record_question(
                db, conversation.id, trace["llm"]["verification_target"], assistant_message.id
            )
    timings["total_ms"] = elapsed_ms(turn_started)
    trace["timing"] = timings
    db.add(PipelineTrace(message_id=assistant_message.id, data=trace))
    db.commit()
    logger.info("Mesaj işlendi: tür=%s, risk=%s (%s)", kind, risk.level, risk.source)
    return Exchange(user_message=user_message, assistant_message=assistant_message)
