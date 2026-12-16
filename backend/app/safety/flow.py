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
"""

from dataclasses import dataclass, field

from app.safety.risk import lexicon
from app.safety.risk.service import HARM_SIGNALS, SELF_HARM_CATEGORIES, RiskResult

CRISIS = ("high", "critical")
STEPS = ("mevcut_dusunce", "plan", "arac", "destek")
# Değerlendirme alanı -> adım. Cevabı bilinen adım yeniden sorulmaz.
STEP_FIELDS = {"mevcut_dusunce": "mevcut_dusunce", "plan": "plan", "arac": "arac_erisimi"}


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

    def trace(self) -> dict:
        return {"before": self.before, "after": self.after, "reason": self.reason}


def update_state(conversation, risk: RiskResult, quiet_limit: int) -> StateChange:
    """Konuşmanın güvenlik durumunu bu mesajın değerlendirmesine göre günceller."""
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
        return {"safety_text": self.key, "question": self.question}


def choose_safety_reply(
    conversation,
    risk: RiskResult,
    change: StateChange,
    emergency_shown_recently: bool,
    last_reply_was_safety: bool,
) -> SafetyReply | None:
    """Sabit güvenlik yanıtı gerekiyorsa onu döner; gerekmiyorsa None (LLM yanıt yazar)."""
    texts = lexicon.responses()
    level = risk.level

    if level == "critical":
        key = "safety_followup_message" if last_reply_was_safety else "safety_message"
        return SafetyReply(texts[key], key)

    if conversation.safety_state != "akut":
        return None

    emergency = "" if emergency_shown_recently else f"\n\n{texts['short_emergency_line']}"

    # Geçmiş risk, şu anki durum bilinmiyor: zorunlu mevcut durum sorusu (dönemin ilk sorusu).
    if level == "high" and conversation.safety_step == 0 and risk.needs_current_assessment:
        conversation.safety_step = 1
        return SafetyReply(
            texts["past_risk_question"] + emergency, "past_risk_question", "mevcut_dusunce"
        )

    step = next_step(conversation, risk)
    if step is None:
        if level == "high":
            return SafetyReply(texts["safety_followup_message"], "safety_followup_message")
        return None  # sorular bitti, akut ama yüksek değil: LLM destekleyici yanıt yazar

    question = texts["assessment_questions"][step]
    conversation.safety_step += 1
    if change.new_episode and level == "high":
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
    return questions


def question_in(content: str) -> str | None:
    """Sabit güvenlik mesajında geçen son akış sorusu (yoksa None)."""
    found = [(content.rfind(q), q) for q in known_questions() if q in content]
    return max(found)[1] if found else None


def last_question_text(trace: dict) -> str | None:
    """Önceki yanıtta sorulan değerlendirme sorusunun (sabit metin) kendisi."""
    step = (trace.get("safety") or {}).get("question")
    if not step:
        return None
    return lexicon.responses()["assessment_questions"].get(step)
