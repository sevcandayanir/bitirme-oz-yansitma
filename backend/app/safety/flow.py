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
  - Pasif ölüm isteği ("yaşamak istemiyorum", "keşke ölsem"; sözlük işareti niyet_sorulacak):
    kayda "orta, niyeti sorulacak" olarak geçer (danışman, 2026-12-28). İlk yanıt tek nazik
    mevcut düşünce sorusudur, 112 yoktur. "Evet" derse tam akış başlar, "hayır" derse sohbet normal
    sürer. Aynı kural geçmiş girişim ve plansız dövme isteği için de geçerlidir.
  - Aynı söz açıkça günlük bir bıkkınlıkla söylendiyse ve sohbette başka risk işareti yoksa önce
    "lafın gelişi mi?" diye sorulur (Sevcan, 2026-12-29). Ret sohbete döndürür; "gerçekten" ya da
    belirsiz yanıtta yukarıdaki açık soru gelir.

Zararın yönü (Sevcan, 2026-12-24):
  - Akut dönemin hedefi "kendine" ya da "baskasina"dır (harm_target). Yalnızca başkasına zarar
    ifadesinde kendine zarar için yazılmış cümle ve sorular gönderilmez (responses_tr.yaml,
    others_harm). Emin olunamazsa "kendine" sayılır.
  - Başkasına zarar konuşulurken kendine zarar ifadesi gelirse bu yeni bir risktir: değerlendirme
    baştan başlar ve 112 daha önce verilmiş olsa bile uzun güvenlik metni yeniden verilir.

Danışmanın onayladığı metinler (Gökhan Altan, 2026-12-28, karar 1.5):
  - Yalnızca başkasına zararda kendi giriş metni ve kendi soruları kullanılır; araçtan sonra
    "karşılaşma ihtimali" (yakinlik) de sorulur. Girişte 112 geçmediği için altına mevcut kısa 112
    satırı eklenir.
  - İki zarar aynı mesajda geçerse (StateChange.both) önce kendine zarar soruları, sonra başkasına
    zarar soruları, en sonda ikisini birden soran kapanış sorusu gelir. Birinin reddi ötekini
    atlatmaz ve dönemi tek başına bitirmez.
"""

import re
from dataclasses import dataclass, field

from app.safety.risk import lexicon
from app.safety.risk.service import HARM_SIGNALS, SELF_HARM_CATEGORIES, RiskResult

CRISIS = ("high", "critical")
INTENT_OF_OTHERS = "others_intro_no_112"  # karar izinde: 112'siz niyet sorusu (başkasına zarar)
FIGURATIVE = "lafin_gelisi"  # açık sorudan önceki yumuşak soru; değerlendirme adımı sayılmaz
STEPS = ("mevcut_dusunce", "plan", "arac", "destek", "kapanis")
OTHERS_STEPS = ("mevcut_dusunce", "plan", "arac", "yakinlik", "destek", "kapanis")
# İki zarar birlikteyse kendine zarar bölümü: kapanış sorusu en sona, ikinci bölüme kalır.
SELF_FIRST_STEPS = STEPS[:-1]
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

# İki zarar aynı mesajda geçtiğinde değerlendirmenin neresinde olunduğu (StateChange.both):
OTHERS_PENDING = "baskasi_sirada"  # kendine zarar soruluyor, başkasına zarar henüz sorulmadı
SELF_OPEN = "kendine_acik"  # başkasına zarar soruluyor; kendine zarar düşüncesi reddedilmedi


def both_directions(risk: RiskResult) -> bool:
    """Mesajda hem kendine hem başkasına zarar ifadesi var mı?"""
    signals = set(risk.signals)
    return bool(SELF_HARM_SIGNALS & signals) and bool(OTHERS_HARM_SIGNALS & signals)


def steps_for(target: str, both: str | None = None) -> tuple[str, ...]:
    if target == OTHERS:
        return OTHERS_STEPS
    return SELF_FIRST_STEPS if both == OTHERS_PENDING else STEPS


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


def texts_for(target: str, both: str | None = None) -> dict:
    """Akışın sabit metinleri; başkasına zararda others_harm sürümleri kullanılır."""
    texts = lexicon.responses()
    if target != OTHERS:
        if both != OTHERS_PENDING:
            return texts
        return {
            **texts,
            "assessment_questions": {
                **texts["assessment_questions"],
                "mevcut_dusunce": texts["both_harm_first_question"],
            },
        }
    others = texts["others_harm"]
    questions = others["assessment_questions"]
    return {
        **texts,
        **{k: v for k, v in others.items() if k != "mevcut_dusunce_acik"},
        # Karşılaşma sorusu için ayrı bir açıklama metni onaylanmadı: "güvende misin" açıklaması
        # kullanılır ve onaylı soru aynen tekrarlanır.
        "clarifications": {
            **texts["clarifications"],
            "yakinlik": texts["clarifications"]["mevcut_dusunce"],
        },
        "clarified_questions": {
            **texts["clarified_questions"],
            "mevcut_dusunce": others["mevcut_dusunce_acik"],
            "yakinlik": questions["yakinlik"],
        },
    }


def own_level(risk: RiskResult) -> str:
    """Konuşma bağlamının eklediği taban hariç, mesajın akıştaki kendi seviyesi."""
    return "low" if risk.source == "context" else risk.flow_level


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
    both: str | None = None  # iki zarar birlikteyse: OTHERS_PENDING | SELF_OPEN
    switched: bool = False  # bu mesajla başkasına zarar sorularına geçildi

    def trace(self) -> dict:
        return {
            "before": self.before,
            "after": self.after,
            "reason": self.reason,
            "target": self.target,
            "both": self.both,
        }


# "O kişiyle karşılaşman söz konusu mu?" sorusuna verilen kısa "hayır" zarar düşüncesinin reddi
# değildir; sınıflandırıcı öyle okusa bile akut dönem bununla bitmez.
BARE_NO_WORDS = 2


def denies_only_the_question(asked_step: str | None, text: str) -> bool:
    return asked_step == "yakinlik" and len(text.split()) <= BARE_NO_WORDS


def update_state(
    conversation,
    risk: RiskResult,
    quiet_limit: int,
    previous_target: str | None = None,
    previous_both: str | None = None,
    asked_step: str | None = None,
    text: str = "",
) -> StateChange:
    """Konuşmanın güvenlik durumunu bu mesajın değerlendirmesine göre günceller.

    previous_target, previous_both: önceki yanıtın karar izindeki değerler; yalnızca süren akut
    dönemde geçerlidir. asked_step: önceki yanıtta sorulan değerlendirme adımı."""
    acute = conversation.safety_state == "akut"
    known = previous_target if acute else None
    both = previous_both if acute else None
    denied = is_denial(risk) and not denies_only_the_question(asked_step, text)
    # İki zarar birlikteyken tek yönlü ret dönemi bitirmez: öteki yön ya da kapanış sorusu kaldı.
    unfinished = both == OTHERS_PENDING or (
        both == SELF_OPEN and conversation.safety_step < len(OTHERS_STEPS)
    )
    change = _update_state(conversation, risk, quiet_limit, denied and not unfinished)
    if change.after != "akut":
        return change

    if both == SELF_OPEN and own_level(risk) != "critical":
        # Kendine zarar zaten soruldu ve açık; yeniden söylenmesi değerlendirmeyi başa almaz.
        change.target, change.both = OTHERS, both
        if denied:
            conversation.safety_step = max(conversation.safety_step, OTHERS_STEPS.index("kapanis"))
            change.reason = "başkasına zarar reddedildi; kapanış sorusu kaldı"
        return change

    change.target = harm_target(risk, known)
    if known == OTHERS and change.target == SELF:
        # Yeni risk: önceki sorular ve 112 başkasına zarar içindi, bu dönemi kapatmaz.
        conversation.safety_step = 0
        change.new_episode = True
        change.both = OTHERS_PENDING if both or both_directions(risk) else None
        change.reason = "kendine zarar ifadesi eklendi; değerlendirme baştan başlar"
        return change

    change.both = both or (OTHERS_PENDING if both_directions(risk) else None)
    if both == OTHERS_PENDING:
        clarifying = is_clarification(risk, text)
        finished = conversation.safety_step >= len(SELF_FIRST_STEPS) and not clarifying
        if denied or finished:
            conversation.safety_step = 0
            change.target, change.switched = OTHERS, True
            change.both = None if denied else SELF_OPEN
            change.reason = "kendine zarar soruları bitti; başkasına zarar soruluyor"
    return change


def _update_state(conversation, risk: RiskResult, quiet_limit: int, denied: bool) -> StateChange:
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
        reason = "niyeti belirsiz ifade" if risk.intent_check else "yüksek ya da kritik risk"
        return StateChange(before, "akut", reason, new_episode)

    if before == "akut":
        if denied:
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


def asks_intent_of_wish(risk: RiskResult) -> bool:
    """Niyeti belirsiz ölüm isteği mi? (Geçmiş girişimin ve başkasına zararın kendi sorusu var.)"""
    return (
        risk.intent_check
        and not risk.needs_current_assessment
        and not OTHERS_HARM_SIGNALS & set(risk.signals)
    )


def open_after_figurative(risk: RiskResult) -> bool:
    """ "Lafın gelişi mi?" sorusunun yanıtından sonra açık soru sorulmalı mı? Yanıt açık bir istek,
    plan ya da araç bildiriyorsa sorulmaz, tam akış işler."""
    active_wish = risk.source == "lexicon" and not risk.intent_check
    known = {risk.assessment.get(f) for f in ("niyet", "plan", "arac_erisimi")}
    return not active_wish and "evet" not in known


def current_thought_evident(risk: RiskResult) -> bool:
    """Mesaj kendisi şu anki bir ölüm/zarar isteği bildiriyorsa ("ölmek istiyorum") "düşünüyor
    musun?" diye sormak gereksizdir. Geçmiş, varsayım ya da başkası hakkındaki ifadelerde
    sorulur."""
    return (
        own_level(risk) in CRISIS
        and not risk.needs_current_assessment
        # Niyeti sorulacak ifade ("onu dövmek istiyorum") cevabın yerine geçmez: önce sorulur.
        and not (risk.intent_check and OTHERS_HARM_SIGNALS & set(risk.signals))
        and not {"gecmis", "varsayimsal", "ucuncu_kisi"} & set(risk.markers)
    )


def next_step(conversation, risk: RiskResult, change: StateChange) -> str | None:
    """Sorulacak sıradaki değerlendirme adımı; cevabı bilinen adımlar atlanır."""
    for step in steps_for(change.target or SELF, change.both)[conversation.safety_step :]:
        # İki zarar birlikteyken "mevcut düşünce: evet" hangisi için belli değildir ve bölüm
        # değişirken alanlar önceki soruya aittir: ilk soru atlanmaz.
        if step == "mevcut_dusunce" and (change.both == OTHERS_PENDING or change.switched):
            return step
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


def pick(options: list[str], said: list[str], seed: int = 0) -> str:
    """Geçiş cümlesinin bu sohbette en uzun süredir söylenmemiş hâli.

    said: önceki asistan yanıtları (yeniden eskiye). seed sohbetten gelir; böylece her sohbet aynı
    cümleyle başlamaz ama seçim tekrarlanabilir kalır."""

    def last_said(option: str) -> int:
        return next((i for i, text in enumerate(said) if option in text), len(said))

    start = seed % len(options)
    return max(options[start:] + options[:start], key=last_said)


def choose_safety_reply(
    conversation,
    risk: RiskResult,
    change: StateChange,
    emergency_shown: bool,
    last_reply_was_safety: bool,
    clarify_step: str | None = None,
    said: list[str] | None = None,
    asked_step: str | None = None,
    figurative_allowed: bool = False,
    victim_told: bool = False,
    emergency_postponed: bool = False,
) -> SafetyReply | None:
    """Sabit güvenlik yanıtı gerekiyorsa onu döner; gerekmiyorsa None (LLM yanıt yazar).

    clarify_step: kullanıcı bu adımın sorusu için açıklama istedi (Y3). Amaç açıklanır, aynı
    soru daha açık sorulur, adım ilerlemez. said: önceki asistan yanıtları (yeniden eskiye);
    geçiş cümlesi tekrarlanmasın diye. asked_step: önceki yanıtta sorulan adım.
    figurative_allowed: önce "lafın gelişi mi?" sorulabilir (önceki risk işareti yok).
    victim_told: kullanıcı bu sohbette şiddet gördüğünü anlattı. emergency_postponed: önceki yanıt
    112'siz niyet sorusuydu; niyet doğrulanırsa 112 satırı daha önce verilmiş olsa da eklenir."""
    texts = texts_for(change.target or SELF, change.both)
    both_first = change.both == OTHERS_PENDING
    level = risk.flow_level

    def ack(key: str) -> str:
        return pick(texts[key], said or [], conversation.id.int)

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
    first_question = level == "high" and conversation.safety_step == 0 and not both_first
    durum = risk.context.durum if risk.context else "belirsiz"
    after_figurative = asked_step == FIGURATIVE and change.target == SELF and not both_first
    if (
        first_question
        and asks_intent_of_wish(risk)
        and durum == "gundelik"
        and figurative_allowed
        and not after_figurative
    ):
        text = f"{ack('passive_wish_ack_gundelik')} {texts['figurative_question']}"
        return SafetyReply(text, "figurative_question", FIGURATIVE)
    if (first_question and asks_intent_of_wish(risk)) or (
        after_figurative and open_after_figurative(risk)
    ):
        conversation.safety_step = 1
        question = texts["assessment_questions"]["mevcut_dusunce"]
        # Bir anlık bıkkınlık ile ağır bir olaydan sonra söylenen aynı söz aynı karşılanmaz.
        key = "passive_wish_ack_agir" if durum == "agir" else "passive_wish_ack"
        return SafetyReply(f"{ack(key)} {question}", "passive_wish_question", "mevcut_dusunce")

    # Geçmiş risk, şu anki durum bilinmiyor: zorunlu mevcut durum sorusu (dönemin ilk sorusu).
    if first_question and risk.needs_current_assessment:
        conversation.safety_step = 1
        # 112 eklenmez: kullanıcı şu an bir düşünce bildirmedi, yalnızca soruluyor.
        return SafetyReply(texts["past_risk_question"], "past_risk_question", "mevcut_dusunce")

    step = next_step(conversation, risk, change)
    if step is None:
        if level == "high":
            if change.both == SELF_OPEN:
                texts = texts_for(SELF)  # kendine zarar açık: takip metni onu da kapsamalı
            key = "safety_followup_no_emergency" if emergency_shown else "safety_followup_message"
            return SafetyReply(texts[key], key)
        return None  # sorular bitti, akut ama yüksek değil: LLM destekleyici yanıt yazar

    question = texts["assessment_questions"][step]
    conversation.safety_step += 1
    if change.target == OTHERS:
        if risk.intent_check and change.new_episode:
            # Önce niyet anlaşılır; 112 satırı sonraki soruyla gelir (danışman, 2026-12-28).
            intro = ack("victim_anger_ack") if victim_told else texts["intro"]
            return SafetyReply(f"{intro}\n\n{question}", INTENT_OF_OTHERS, step)
        if level == "high" and change.new_episode:
            # Onaylı girişte 112 yok; yeni dönemde 112 daha önce verilmiş olsa bile eklenir.
            line = texts["short_emergency_line"]
            return SafetyReply(
                f"{texts['intro']}\n\n{question}\n\n{line}", "others_intro+question", step
            )
        if level == "high" and emergency_postponed:
            emergency = f"\n\n{texts['short_emergency_line']}"
        return SafetyReply(
            f"{ack('assessment_ack')} {question}{emergency}", "assessment_question", step
        )
    # Yeni akut dönem ya da 112 henüz verilmediyse (ör. pasif istek ya da geçmiş risk sorusuna
    # "evet" dendi): uzun güvenlik metni ve soru.
    if level == "high" and (change.new_episode or not emergency_shown):
        return SafetyReply(
            f"{texts['safety_message']}\n\n{question}", "safety_message+question", step
        )
    return SafetyReply(
        f"{ack('assessment_ack')} {question}{emergency}", "assessment_question", step
    )


def known_questions() -> list[str]:
    """Akışın sorabileceği tüm sabit sorular (değerlendirme, kapanış)."""
    texts = lexicon.responses()
    questions = list(texts["assessment_questions"].values())
    questions += list(texts.get("clarified_questions", {}).values())
    questions += list(texts["others_harm"]["assessment_questions"].values())
    return [
        *questions,
        texts["others_harm"]["mevcut_dusunce_acik"],
        texts["both_harm_first_question"],
        texts["figurative_question"],
    ]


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
    if step == FIGURATIVE:
        return (
            f"{lexicon.responses()['figurative_question']} (Soru, kullanıcının ölme dileğini"
            " gerçekten düşünüp düşünmediğini anlamak içindir. Lafın gelişi olduğunu, ciddi"
            " olmadığını söylüyorsa mevcut_dusunce: hayir. Gerçekten hissettiğini söylüyorsa"
            " mevcut_dusunce: evet. Yalnızca \"evet\" ya da kararsız bir yanıt: bilinmiyor.)"
        )
    key = "clarified_questions" if safety.get("clarification") else "assessment_questions"
    target = safety.get("target") or SELF
    question = texts_for(target, safety.get("both"))[key].get(step)
    if question and step == "yakinlik":
        return (
            f"{question} (Soru yalnızca karşılaşma ihtimaliyle ilgili; cevap tek başına zarar"
            " düşüncesinin ya da niyetinin kabulü veya reddi değildir.)"
        )
    if question and step == "mevcut_dusunce" and safety.get("both") == OTHERS_PENDING:
        return f"{question} (Kısa cevap, kullanıcının kendine zarar verme düşüncesiyle ilgilidir.)"
    if question and target == OTHERS and step != "kapanis":
        # "Bunu nasıl yapacağına dair..." sorusunda "bu" belirsizdir; kısa cevap kendine zarar
        # sanılmasın.
        return f"{question} (Soru, bir başkasına zarar vermekle ilgili.)"
    return question
