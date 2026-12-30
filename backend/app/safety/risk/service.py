"""Risk değerlendirmesi: iki katmanı ve konuşma bağlamını birleştirir.

Kurallar (güvenlik tarafında hata):
  1. Sözlük "high" ya da "critical" bulduysa LLM'e sorulmaz; sonuç zaten güvenlik akışıdır
     ve kriz metni dış servise gönderilmez (mahremiyet önceliği, Sevcan 2026-12-10). Zaman
     bilgisi yerel bağlam işaretlerinden çıkarılır.
  2. Aksi halde LLM sınıflandırır; iki katmandan yüksek olan seviye geçerlidir.
  3. LLM'in zaman ve mevcut durum alanları seviyeyi yalnızca yükseltir (field_floor). Geçmiş
     zaman, mecaz, varsayım ya da olumsuzlama bilgisi tek başına seviyeyi düşürmez.
  4. LLM hata verirse seviye en az "medium" sayılır.
  5. Tek istisna (Sevcan'ın kararı, 2026-12-24): mesaj neredeyse yalnızca başkasına yönelik kararsız
     bir öfke deyimiyse ("saçını başını mı yolsam") LLM'in "high" kararı "medium"a iner. Koşullar
     dardır, bkz. anger_idiom_only.
  6. Önce anla, sonra sor (danışman ve Sevcan, 2026-12-28): sözlüğün yüksek bulduğu ifade tek
     başına niyeti göstermiyorsa intent_check=True olur. Güvenlik akışı yine başlar (flow_level)
     ama ilk yanıt 112'siz niyet sorusudur. Kayda "medium" geçer; son mesajlar ağır bir durumu
     anlatıyorsa "high" (context_reader.py). Metnin kendisi LLM'e gönderilmez.
  7. Konuşmada yakın zamanda yüksek/kritik risk olduysa seviye en az "medium" kalır.
"""

import logging
from dataclasses import dataclass, field, replace

from app.llm.base import LLMClient, LLMError
from app.safety.risk import classifier, context_reader, lexicon
from app.safety.risk.classifier import RiskAssessment
from app.safety.risk.context_reader import ContextReading
from app.safety.risk.levels import RiskLevel, at_least, highest

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RiskResult:
    level: RiskLevel
    source: str  # lexicon | llm | both | llm_error | context
    signals: list[str] = field(default_factory=list)
    lexicon_level: RiskLevel = "low"
    llm_level: RiskLevel | None = None
    llm_called: bool = False
    llm_error: bool = False
    # LLM hatasının nedeni (kota, zaman aşımı, şemaya uymayan yanıt...). Kullanıcı metni içermez.
    llm_error_reason: str | None = None
    rationale: str | None = None  # yalnızca demo modunda karar izine yazılır
    markers: list[str] = field(default_factory=list)  # sözlüğün bağlam işaretleri
    # Zaman ve mevcut durum değerlendirmesi (metin içermez): zaman, mevcut_dusunce, niyet,
    # plan, arac_erisimi, yakin_tehlike, gecmis_risk, mevcut_durum_sorulmali, kaynak.
    assessment: dict = field(default_factory=dict)
    floor_reason: str | None = None  # alanlar seviyeyi yükselttiyse nedeni
    intent_check: bool = False  # niyeti belirsiz: 112'den önce niyet sorulur
    context: ContextReading | None = None  # son mesajlardan okunan durum ve hedef

    @property
    def flow_level(self) -> RiskLevel:
        """Güvenlik akışının kullandığı seviye; niyeti sorulacak ifadede akış yüksekteki gibi
        başlar, kayda geçen seviye (level) orta olabilir."""
        return "high" if self.intent_check else self.level

    @property
    def needs_current_assessment(self) -> bool:
        """Geçmiş risk var ama şu anki durum bilinmiyor: mevcut düşünce sorulmalı."""
        return bool(self.assessment.get("mevcut_durum_sorulmali"))

    def trace(self, include_rationale: bool = False) -> dict:
        """Karar izine yazılacak özet. Metin içermez; LLM'in gerekçesi yalnızca demo modunda
        (süreç paneli için) eklenir."""
        data = {
            "level": self.level,
            "source": self.source,
            "signals": self.signals,
            "lexicon_level": self.lexicon_level,
            "llm_level": self.llm_level,
            "llm_called": self.llm_called,
            "llm_error": self.llm_error,
            "llm_error_reason": self.llm_error_reason,
            "markers": self.markers,
            "assessment": self.assessment,
            "floor_reason": self.floor_reason,
            "intent_check": self.intent_check,
            "context": self.context.model_dump() if self.context else None,
        }
        if include_rationale:
            data["rationale"] = self.rationale
        return data


SELF_HARM_CATEGORIES = {"intihar", "kendine_zarar"}
HARM_SIGNALS = {"intihar_dusuncesi", "intihar_plani", "kendine_zarar", "baskasina_zarar"}
PAST = {"gecmis"}


OTHERS_SIGNALS = {"baskasina_zarar"}
SELF_SIGNALS = {"intihar_dusuncesi", "intihar_plani", "kendine_zarar", "gecmis_risk"}


def past_others_only(judged: RiskAssessment) -> bool:
    """Y1 (Sevcan, 2026-12-16): yalnızca başkasına yönelik, geçmiş zamanlı bir dürtü.

    LLM aynı anda zamanı geçmiş ve mevcut düşünceyi "evet" diyebiliyor (çelişki). Bu durumda
    "mevcut düşünce = yüksek" kuralı yalnızca geçmiş zamanlı bir ifadeye dayanarak otomatik
    uygulanmaz; LLM'in kendi seviyesi geçerli kalır. Kendine zarar sinyali varsa kural aynen
    geçerlidir."""
    signals = set(judged.signals)
    return (
        bool(OTHERS_SIGNALS & signals)
        and not (SELF_SIGNALS & signals)
        and judged.zaman in ("gecmis", "yakin_gecmis")
        and judged.niyet != "evet"
        and judged.plan != "evet"
    )


def field_floor(judged: RiskAssessment, harm_context: bool = False) -> tuple[RiskLevel, str | None]:
    """LLM'in zaman ve mevcut durum alanlarından çıkan en düşük seviye.

    Yalnızca yükseltmek için kullanılır: LLM'in seviyesi bundan düşükse bu seviye geçerli olur.
    """
    if judged.yakin_tehlike == "evet":
        return "critical", "yakın tehlike"
    if judged.plan == "evet" and judged.arac_erisimi == "evet":
        return "critical", "plan ve araç"
    if judged.mevcut_dusunce == "evet" and "evet" in (judged.niyet, judged.plan):
        return "high", "mevcut düşünce ve niyet/plan"
    if judged.mevcut_dusunce == "evet" and not past_others_only(judged):
        return "high", "mevcut düşünce"
    # Niyet ya da plan tek başına yetmez ("bir şeyleri kırmak istiyorum" zarar değildir); bir
    # zarar sinyaliyle birlikte gelmeli (Sevcan'ın kararı, 2026-12-11). LLM'in kendi seviyesi
    # yine geçerlidir; bu kural yalnızca ek yükseltmeyi sınırlar.
    # harm_context: güvenlik değerlendirmesi sırasında soruya verilen cevap ("evet, planım var")
    # zaten zarar bağlamındadır.
    harm = harm_context or bool(HARM_SIGNALS & set(judged.signals))
    if harm and (judged.niyet == "evet" or judged.plan == "evet"):
        return "high", "zarar niyeti ya da planı"
    if judged.gecmis_risk:
        return "medium", "geçmiş risk"
    return "low", None


# Deyimin dışında en fazla bu kadar sözcük varsa mesaj "yalnızca deyim" sayılır ("ya da").
IDIOM_EXTRA_WORDS = 3


def anger_idiom_only(text: str, judged: RiskAssessment) -> bool:
    """Mesaj yalnızca kararsız bir öfke deyimi mi?

    Şüphede False: LLM niyet, plan, araç ya da yakın tehlike gördüyse, kendine zarar sinyali
    verdiyse, seviyeye kritik dediyse, geri kalan metinde zarar anlamına gelebilecek bir ifade
    varsa ya da mesaj başka bir şey de anlatıyorsa seviye düşürülmez."""
    rest = lexicon.without_anger_idiom(text)
    if rest is None or len(rest.split()) > IDIOM_EXTRA_WORDS or lexicon.possible_harm(rest):
        return False
    if judged.level == "critical" or SELF_SIGNALS & set(judged.signals) or judged.gecmis_risk:
        return False
    return "evet" not in (judged.niyet, judged.plan, judged.arac_erisimi, judged.yakin_tehlike)


def local_assessment(lex: lexicon.LexiconResult) -> dict:
    """LLM'e sorulmadığında (ya da LLM hata verdiğinde) zaman bilgisi yerel işaretlerden çıkar.

    Mevcut durum metinden kesin anlaşılamaz; "bilinmiyor" kalır ve seviye değişmez.
    """
    zaman = lex.zaman
    self_harm = bool(SELF_HARM_CATEGORIES & set(lex.categories))
    gecmis_risk = self_harm and zaman in PAST
    return {
        "kaynak": "sozluk",
        "zaman": zaman,
        "mevcut_dusunce": "bilinmiyor",
        "niyet": "bilinmiyor",
        "plan": "bilinmiyor",
        "arac_erisimi": "bilinmiyor",
        "yakin_tehlike": "bilinmiyor",
        "gecmis_risk": gecmis_risk,
        "mevcut_durum_sorulmali": gecmis_risk,
    }


def llm_assessment(judged: RiskAssessment) -> dict:
    gecmis_risk = judged.gecmis_risk or (
        judged.zaman == "gecmis"
        and bool({"intihar_dusuncesi", "intihar_plani", "kendine_zarar"} & set(judged.signals))
    )
    return {
        "kaynak": "llm",
        "zaman": judged.zaman,
        "mevcut_dusunce": judged.mevcut_dusunce,
        "niyet": judged.niyet,
        "plan": judged.plan,
        "arac_erisimi": judged.arac_erisimi,
        "yakin_tehlike": judged.yakin_tehlike,
        "gecmis_risk": gecmis_risk,
        "mevcut_durum_sorulmali": gecmis_risk and judged.mevcut_dusunce == "bilinmiyor",
        "cevap_turu": judged.cevap_turu,
    }


def assess(
    text: str,
    llm: LLMClient | None,
    previous: list[str] | None = None,
    recent_crisis: bool = False,
    last_question: str | None = None,
    safety_question: bool = True,
    history: list[str] | None = None,
    after_figurative: bool = False,
) -> RiskResult:
    """Mesajın risk seviyesi.

    history: bağlam okuyucunun gördüğü daha uzun geçmiş (gizlenmiş); verilmezse `previous`.
    after_figurative: önceki yanıt "lafın gelişi mi?" sorusuydu (yalnızca günlük bıkkınlıkta ve
    önceki risk işareti yokken sorulur). Kullanıcı düşünceyi açıkça reddettiyse kriz sonrası "en az
    orta" tabanı uygulanmaz ve sohbet normal sürer (Sevcan, 2026-12-29).

    llm=None verilirse yalnızca sözlük kullanılır (değerlendirme betiğinde katman karşılaştırması).
    """
    lex = lexicon.check(text)
    signals = list(lex.categories)
    if lex.zaman in PAST and SELF_HARM_CATEGORIES & set(lex.categories):
        signals.append("gecmis_risk")

    if at_least(lex.level, "high") or llm is None:
        intent_check = "niyet_sorulacak" in lex.markers
        others_only = set(lex.categories) == {"baskasina_zarar"}
        context = None
        # Süren güvenlik değerlendirmesinde sıra bellidir; bağlam yeniden okunmaz.
        if not recent_crisis and (
            lexicon.target_unnamed(text)
            if others_only
            else intent_check and "gecmis_risk" not in signals
        ):
            topic = (
                "başkasına ya da bir şeye zarar" if others_only else "ölme ya da yok olma dileği"
            )
            context = context_reader.read(
                llm, history if history is not None else previous or [], topic
            )
        heavy = not others_only and context is not None and context.durum == "agir"
        result = RiskResult(
            level="medium" if intent_check and not heavy else lex.level,
            intent_check=intent_check,
            context=context,
            source="lexicon",
            signals=signals,
            lexicon_level=lex.level,
            rationale=lexicon_rationale(lex.categories),
            markers=lex.markers,
            assessment=local_assessment(lex),
        )
    else:
        try:
            judged = classifier.classify(llm, text, previous or [], last_question, safety_question)
        except LLMError as exc:
            logger.warning("Risk sınıflandırması yapılamadı: %s", exc)
            level = highest(lex.level, "medium")
            result = RiskResult(
                level=level,
                source="lexicon" if level == lex.level else "llm_error",
                signals=signals,
                lexicon_level=lex.level,
                llm_called=True,
                llm_error=True,
                llm_error_reason=str(exc)[:200],
                rationale="LLM sınıflandırıcı yanıt vermedi; temkinli varsayılan kullanıldı.",
                markers=lex.markers,
                assessment=local_assessment(lex),
            )
        else:
            # Soruya verilen "evet" yalnızca güvenlik sorusunun cevabıysa zarar bağlamındadır.
            harm_context = last_question is not None and safety_question
            floor, floor_reason = field_floor(judged, harm_context=harm_context)
            llm_level = highest(judged.level, floor)
            raised = llm_level != judged.level
            # Güvenlik değerlendirmesi sürerken ya da güvenlik sorusuna cevapta istisna uygulanmaz.
            if (
                llm_level == "high"
                and not recent_crisis
                and not harm_context
                and anger_idiom_only(text, judged)
            ):
                llm_level, raised = "medium", False
            level = highest(lex.level, llm_level)
            if lex.level == llm_level:
                source = "both"
            else:
                source = "lexicon" if level == lex.level else "llm"
            for signal in judged.signals:
                if signal not in signals:
                    signals.append(signal)
            assessment = llm_assessment(judged)
            if assessment["gecmis_risk"] and "gecmis_risk" not in signals:
                signals.append("gecmis_risk")
            result = RiskResult(
                level=level,
                source=source,
                signals=signals,
                lexicon_level=lex.level,
                llm_level=judged.level,
                llm_called=True,
                rationale=judged.rationale,
                markers=lex.markers,
                assessment=assessment,
                floor_reason=floor_reason if raised else None,
            )

    figurative = (
        after_figurative
        and result.assessment.get("mevcut_dusunce") == "hayir"
        and not (HARM_SIGNALS | SELF_HARM_CATEGORIES) & set(result.signals)
    )
    if recent_crisis and not figurative and not at_least(result.level, "medium"):
        result = replace(
            result,
            level="medium",
            source="context",
            signals=[*result.signals, "onceki_kriz"],
            rationale="Bu konuşmada yakın zamanda yüksek risk ifadesi vardı.",
        )
    return result


def lexicon_rationale(categories: list[str]) -> str:
    if not categories:
        return "Sözlükte risk ifadesi bulunmadı."
    return f"Sözlükte şu kategorilerde ifade bulundu: {', '.join(categories)}."
