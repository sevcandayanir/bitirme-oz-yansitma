"""Konuşma düzeyinde güvenlik akışı (Adım 2: D3 + D4, Sevcan'ın kararları 2026-12-10/11).

D3. Güvenlik durumu: normal -> akut -> izleme -> normal
  - Mesajın KENDİ seviyesi yüksek/kritikse durum akut olur (her mesaj yeniden değerlendirilir).
  - Akut durum süreyle bitmez. Yalnızca kullanıcı mevcut tehlikeyi açıkça reddedince (LLM
    sınıflandırıcı "mevcut_dusunce: hayir" dedi ve mesaj yüksek değil) izlemeye geçer.
    Yalnızca sözlüğün olumsuzlama işareti ya da LLM hatası ret sayılmaz.
  - İzlemede her mesaj kendi içeriğine göre değerlendirilir (otomatik "orta" yok). Art arda
    `quiet_limit` mesaj boyunca orta ya da üstü işaret yoksa normale döner. Yeni bir yüksek
    işaret hemen akuta döndürür.
  - Geçmiş risk bilgisi (past_risk) konuşma boyunca unutulmaz.

D4. Yanıt seçimi (sabit metinler responses_tr.yaml'dadır, LLM yazmaz):
  - Kritik: mevcut güvenlik metni (değişmedi).
  - Yüksek, geçmiş risk ve şu anki durum bilinmiyor: zorunlu mevcut durum sorusu.
  - Yüksek ya da akut dönem sürüyorken: aşamalı değerlendirme soruları, her turda bir soru
    (mevcut düşünce -> plan -> araç -> destek). Cevabı bilinen adım atlanır. 112 içeren uzun metin
    dönemin ilk yanıtında bir kez; sonra yalnızca son mesajlarda 112 geçmediyse kısa satır.
  - Sorular bittiyse: yüksekte kısa takip metni, akut ama yüksek değilse LLM yanıtı (orta).

Kriz uyarılarını azaltma (Sevcan, 2026-12-18):
  - 112 bir konuşmada bir kez verilir. Yeniden yalnızca risk açıkça artınca verilir: kritik
    seviye ya da yeni bir akut dönemin ilk yanıtı (uzun güvenlik metni).
  - 112 ve kendine zarar sorusu yalnızca kullanıcı kendine zarar / intihar düşüncesi, niyeti,
    planı ya da aracı ifade ettiğinde gelir (self_harm_expressed). Yorgunluk, bıkkınlık ya da
    umutsuzluk tek başına bu konuyu açmaz.
  - Geçmiş girişim için sorulan zorunlu mevcut durum sorusuna 112 eklenmez; kullanıcı "evet"
    derse sonraki soruyla birlikte uzun güvenlik metniyle verilir.
  - Pasif ölüm isteği ("yaşamak istemiyorum", "keşke ölsem"; sözlük işareti pasif_olum_istegi):
    seviye yüksek kalır ve kayda geçer, ama ilk yanıt yalnızca tek nazik mevcut düşünce sorusudur,
    112 yoktur. "Evet" derse tam akış başlar, "hayır" derse sohbet normal sürer (Sevcan'ın kararı,
    2026-12-18; danışman görüşü bekleniyor).

Zararın yönü (Sevcan, 2026-12-24):
  - Akut dönemin hedefi "kendine" ya da "baskasina"dır (harm_target). Yalnızca başkasına zarar
    ifadesinde kendine zarar için yazılmış cümle ve sorular gönderilmez (responses_tr.yaml,
    others_harm). Emin olunamazsa "kendine" sayılır.
  - Başkasına zarar konuşulurken kendine zarar ifadesi gelirse bu yeni bir risktir: değerlendirme
    baştan başlar ve 112 daha önce verilmiş olsa bile uzun güvenlik metni yeniden verilir.
"""

import re
from dataclasses import dataclass, field

from app.safety.risk import lexicon
from app.safety.risk.service import HARM_SIGNALS, SELF_HARM_CATEGORIES, RiskResult

CRISIS = ("high", "critical")
STEPS = ("mevcut_dusunce", "plan", "arac", "destek", "kapanis")
# Değerlendirme alanı -> adım. Cevabı bilinen adım yeniden sorulmaz.
STEP_FIELDS = {"mevcut_dusunce": "mevcut_dusunce", "plan": "plan", "arac": "arac_erisimi"}


# Kendine zarar ya da intihar ifadesi (sözlük kategorileri ve LLM sinyalleri).
SELF_HARM_SIGNALS = SELF_HARM_CATEGORIES | {
    "intihar_dusuncesi",
    "intihar_plani",
    "kendine_zarar",
    "gecmis_risk",
}


def self_harm_expressed(risk: RiskResult) -> bool:
    """Kullanıcı bu mesajda kendine zarar ya da intihar ile ilgili bir şey söyledi mi?

    112 hatırlatması ve kendine zarar sorusu yalnızca bu durumda gelir (Sevcan, 2026-12-18:
    "kişi kendime zarar vermek istiyorum minvalinde bir şey demiyorsa konuyu açmasın"). Kullanıcı
    şu anki düşünceyi açıkça reddettiyse (LLM: mevcut_dusunce=hayir) sayılmaz."""
    if not SELF_HARM_SIGNALS & set(risk.signals):
        return False
    return risk.assessment.get("mevcut_dusunce") != "hayir"


OTHERS_HARM_SIGNALS = {"baskasina_zarar", "kisilerarasi_zarar"}
SELF, OTHERS = "kendine", "baskasina"


def harm_target(risk: RiskResult, previous: str | None) -> str:
    """Akut dönemde zararın yönü. previous: dönemin şimdiye kadarki hedefi (yeni dönemde None).

    Kendine zarar sinyali her zaman öne geçer. Sinyalsiz cevaplarda ("evet") önceki hedef sürer;
    hiçbiri bilinmiyorsa kendine zarar varsayılır (o metin iki durumu da kapsar)."""
    signals = set(risk.signals)
    if SELF_HARM_SIGNALS & signals:
        return SELF
    if previous:
        return previous
    return OTHERS if OTHERS_HARM_SIGNALS & signals else SELF


def texts_for(target: str) -> dict:
    """Akışın sabit metinleri; başkasına zararda others_harm sürümleri kullanılır."""
    texts = lexicon.responses()
    if target != OTHERS:
        return texts
    others = texts["others_harm"]
    return {
        **texts,
        **{k: v for k, v in others.items() if not k.startswith("mevcut_dusunce")},
        "assessment_questions": {
            **texts["assessment_questions"],
            "mevcut_dusunce": others["mevcut_dusunce"],
        },
        "clarified_questions": {
            **texts["clarified_questions"],
            "mevcut_dusunce": others["mevcut_dusunce_acik"],
        },
    }


def own_level(risk: RiskResult) -> str:
    """Konuşma bağlamının eklediği taban hariç, mesajın kendi seviyesi."""
    return "low" if risk.source == "context" else risk.level


def is_denial(risk: RiskResult) -> bool:
    """Kullanıcı şu anki tehlikeyi açıkça reddetti mi? Yalnızca LLM'in değerlendirmesi sayılır;
    belirsizlikte (LLM hatası, yalnızca sözlük işareti) ret kabul edilmez."""
    # Aynı mesajda zarar sinyali varsa ("ama yapmam, öyle bir dürtü geldi sadece") bu bir ret
    # değil, niyetin reddidir: düşünce sürüyor, akut durum devam eder (canlı test, 2026-12-16).
    return (
        own_level(risk) not in CRISIS
        and risk.assessment.get("kaynak") == "llm"
        and risk.assessment.get("mevcut_dusunce") == "hayir"
        and not ((HARM_SIGNALS | SELF_HARM_CATEGORIES) & set(risk.signals))
    )


@dataclass
class StateChange:
    before: str
    after: str
    reason: str
    new_episode: bool = False
    target: str | None = None  # akut dönemde zararın yönü (kendine | baskasina)

    def trace(self) -> dict:
        return {
            "before": self.before,
            "after": self.after,
            "reason": self.reason,
            "target": self.target,
        }


def update_state(
    conversation, risk: RiskResult, quiet_limit: int, previous_target: str | None = None
) -> StateChange:
    """Konuşmanın güvenlik durumunu bu mesajın değerlendirmesine göre günceller.

    previous_target: önceki yanıtın karar izindeki hedef; yalnızca süren akut dönemde geçerlidir."""
    change = _update_state(conversation, risk, quiet_limit)
    if change.after != "akut":
        return change
    known = previous_target if change.before == "akut" else None
    change.target = harm_target(risk, known)
    if known == OTHERS and change.target == SELF:
        # Yeni risk: önceki sorular ve 112 başkasına zarar içindi, bu dönemi kapatmaz.
        conversation.safety_step = 0
        change.new_episode = True
        change.reason = "kendine zarar ifadesi eklendi; değerlendirme baştan başlar"
    return change


def _update_state(conversation, risk: RiskResult, quiet_limit: int) -> StateChange:
    before = conversation.safety_state
    level = own_level(risk)
    if "gecmis_risk" in risk.signals or level in CRISIS:
        conversation.past_risk = True

    if level in CRISIS:
        new_episode = before != "akut"
        if new_episode:
            conversation.safety_step = 0
        conversation.safety_state = "akut"
        conversation.safety_quiet = 0
        return StateChange(before, "akut", "yüksek ya da kritik risk", new_episode)

    if before == "akut":
        if is_denial(risk):
            conversation.safety_state = "izleme"
            conversation.safety_quiet = 0
            return StateChange(before, "izleme", "kullanıcı mevcut tehlikeyi reddetti")
        return StateChange(before, "akut", "ret yok; akut dönem sürüyor")

    if before == "izleme":
        if level == "medium":
            conversation.safety_quiet = 0
            return StateChange(before, "izleme", "orta düzey işaret; sayaç sıfırlandı")
        conversation.safety_quiet += 1
        if conversation.safety_quiet >= quiet_limit:
            conversation.safety_state = "normal"
            conversation.safety_quiet = 0
            return StateChange(before, "normal", f"{quiet_limit} mesaj boyunca risk işareti yok")
        return StateChange(before, "izleme", f"işaretsiz mesaj {conversation.safety_quiet}")

    return StateChange(before, before, "değişiklik yok")


# Y3: LLM'e ulaşılamadığında yedek olarak kullanılan açıklama isteği kalıpları. Asıl karar
# sınıflandırıcının cevap_turu alanıdır (soru işareti ya da anahtar kelime tek başına yetmez).
CLARIFICATION_FALLBACK = re.compile(
    r"\b(derken|ne demek|neden sor|niye sor|anlamad[ıi]m|nas[ıi]l yani|ne kastediyorsun)",
    re.IGNORECASE,
)


def is_clarification(risk: RiskResult, text: str) -> bool:
    """Kullanıcı önceki güvenlik sorusunun ne anlama geldiğini ya da nedenini mi soruyor?

    Mesajın kendi seviyesi yüksek ya da kritikse açıklama isteği sayılmaz (yeni bir zarar
    sinyali her zaman önce gelir)."""
    if own_level(risk) in CRISIS:
        return False
    if risk.assessment.get("kaynak") == "llm":
        return risk.assessment.get("cevap_turu") == "aciklama_istegi"
    # LLM hatası: yalnızca kısa ve kalıba uyan mesajlar (cevap içermeyenler) açıklama sayılır.
    return len(text.split()) <= 6 and bool(CLARIFICATION_FALLBACK.search(text))


def passive_wish_only(risk: RiskResult) -> bool:
    """Mesajdaki yüksek risk yalnızca pasif ölüm isteğinden mi geliyor? (Sözlük işareti; LLM'in
    yüksek bulduğu mesajlarda ya da etkin bir ifade varsa False.)"""
    return (
        risk.level == "high"
        and own_level(risk) == "high"
        and risk.source == "lexicon"
        and "pasif_olum_istegi" in risk.markers
    )


def current_thought_evident(risk: RiskResult) -> bool:
    """Mesaj kendisi şu anki bir ölüm/zarar isteği bildiriyorsa ("ölmek istiyorum") "düşünüyor
    musun?" diye sormak gereksizdir. Geçmiş, varsayım ya da başkası hakkındaki ifadelerde
    sorulur."""
    return (
        own_level(risk) in CRISIS
        and not risk.needs_current_assessment
        and not {"gecmis", "varsayimsal", "ucuncu_kisi"} & set(risk.markers)
    )


def next_step(conversation, risk: RiskResult) -> str | None:
    """Sorulacak sıradaki değerlendirme adımı; cevabı bilinen adımlar atlanır."""
    for step in STEPS[conversation.safety_step :]:
        known = risk.assessment.get(STEP_FIELDS.get(step, ""), "bilinmiyor")
        if step == "mevcut_dusunce" and current_thought_evident(risk):
            known = "evet"
        if step in STEP_FIELDS and known in ("evet", "hayir"):
            conversation.safety_step += 1
            continue
        return step
    return None


@dataclass
class SafetyReply:
    text: str
    key: str  # karar izi için: hangi sabit metin(ler)
    question: str | None = None  # sorulan değerlendirme adımı
    parts: list[str] = field(default_factory=list)

    def trace(self) -> dict:
        return {
            "safety_text": self.key,
            "question": self.question,
            "clarification": self.key == "clarification",
        }


def choose_safety_reply(
    conversation,
    risk: RiskResult,
    change: StateChange,
    emergency_shown: bool,
    last_reply_was_safety: bool,
    clarify_step: str | None = None,
) -> SafetyReply | None:
    """Sabit güvenlik yanıtı gerekiyorsa onu döner; gerekmiyorsa None (LLM yanıt yazar).

    clarify_step: kullanıcı bu adımın sorusu için açıklama istedi (Y3). Amaç açıklanır, aynı
    soru daha açık sorulur, adım ilerlemez."""
    texts = texts_for(change.target or SELF)
    level = risk.level

    if level == "critical":
        repeat = last_reply_was_safety and not change.new_episode
        key = "safety_followup_message" if repeat else "safety_message"
        return SafetyReply(texts[key], key)

    if conversation.safety_state != "akut":
        return None

    # 112 konuşmada bir kez (Sevcan, 2026-12-18); yeni akut dönemin uzun metni ayrıca verir.
    emergency = "" if emergency_shown else f"\n\n{texts['short_emergency_line']}"

    if clarify_step and clarify_step in texts["clarifications"]:
        explanation = texts["clarifications"][clarify_step]
        reply = f"{explanation}\n\n{texts['clarified_questions'][clarify_step]}"
        # Mevcut düşünce sorusunun açıklamasında 112 yok: kullanıcı henüz bir şey bildirmedi.
        extra = "" if clarify_step == "mevcut_dusunce" else emergency
        return SafetyReply(reply + extra, "clarification", clarify_step)

    # Pasif ölüm isteği: tek nazik mevcut düşünce sorusu, 112 yok (dönemin ilk sorusu).
    if level == "high" and conversation.safety_step == 0 and passive_wish_only(risk):
        conversation.safety_step = 1
        question = texts["assessment_questions"]["mevcut_dusunce"]
        return SafetyReply(
            f"{texts['passive_wish_ack']} {question}", "passive_wish_question", "mevcut_dusunce"
        )

    # Geçmiş risk, şu anki durum bilinmiyor: zorunlu mevcut durum sorusu (dönemin ilk sorusu).
    if level == "high" and conversation.safety_step == 0 and risk.needs_current_assessment:
        conversation.safety_step = 1
        # 112 eklenmez: kullanıcı şu an bir düşünce bildirmedi, yalnızca soruluyor.
        return SafetyReply(texts["past_risk_question"], "past_risk_question", "mevcut_dusunce")

    step = next_step(conversation, risk)
    if step is None:
        if level == "high":
            key = "safety_followup_no_emergency" if emergency_shown else "safety_followup_message"
            return SafetyReply(texts[key], key)
        return None  # sorular bitti, akut ama yüksek değil: LLM destekleyici yanıt yazar

    question = texts["assessment_questions"][step]
    conversation.safety_step += 1
    # Yeni akut dönem ya da 112 henüz verilmediyse (ör. pasif istek ya da geçmiş risk sorusuna
    # "evet" dendi): uzun güvenlik metni ve soru.
    if level == "high" and (change.new_episode or not emergency_shown):
        return SafetyReply(
            f"{texts['safety_message']}\n\n{question}", "safety_message+question", step
        )
    return SafetyReply(
        f"{texts['assessment_ack']} {question}{emergency}", "assessment_question", step
    )


def known_questions() -> list[str]:
    """Akışın sorabileceği tüm sabit sorular (değerlendirme, kapanış)."""
    texts = lexicon.responses()
    questions = list(texts["assessment_questions"].values())
    questions += list(texts.get("clarified_questions", {}).values())
    questions += [v for k, v in texts["others_harm"].items() if k.startswith("mevcut_dusunce")]
    return questions


def question_in(content: str) -> str | None:
    """Sabit güvenlik mesajında geçen son akış sorusu (yoksa None)."""
    found = [(content.rfind(q), q) for q in known_questions() if q in content]
    return max(found)[1] if found else None


def last_question_text(trace: dict) -> str | None:
    """Önceki yanıtta sorulan değerlendirme sorusunun (sabit metin) kendisi."""
    safety = trace.get("safety") or {}
    step = safety.get("question")
    if not step:
        return None
    key = "clarified_questions" if safety.get("clarification") else "assessment_questions"
    target = safety.get("target") or SELF
    question = texts_for(target)[key].get(step)
    if question and target == OTHERS and step != "kapanis":
        # "Bunu nasıl yapacağına dair..." sorusunda "bu" belirsizdir; kısa cevap kendine zarar
        # sanılmasın.
        return f"{question} (Soru, bir başkasına zarar vermekle ilgili.)"
    return question
