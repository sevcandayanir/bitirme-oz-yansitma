"""Risk değerlendirmesi: iki katmanı ve konuşma bağlamını birleştirir.

Kurallar (güvenlik tarafında hata):
  1. Sözlük "high" ya da "critical" bulduysa LLM'e sorulmaz; sonuç zaten güvenlik akışıdır
     ve kriz metni gereksiz yere dış servise gönderilmez.
  2. Aksi halde LLM sınıflandırır; iki katmandan yüksek olan seviye geçerlidir.
  3. LLM hata verirse seviye en az "medium" sayılır.
  4. Konuşmada yakın zamanda yüksek/kritik risk olduysa seviye en az "medium" kalır.
"""

import logging
from dataclasses import dataclass, field

from app.llm.base import LLMClient, LLMError
from app.safety.risk import classifier, lexicon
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
    rationale: str | None = None  # yalnızca demo modunda karar izine yazılır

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
        }
        if include_rationale:
            data["rationale"] = self.rationale
        return data


def assess(
    text: str,
    llm: LLMClient | None,
    previous: list[str] | None = None,
    recent_crisis: bool = False,
) -> RiskResult:
    """Mesajın risk seviyesi.

    llm=None verilirse yalnızca sözlük kullanılır (değerlendirme betiğinde katman karşılaştırması).
    """
    lex = lexicon.check(text)
    signals = list(lex.categories)

    if at_least(lex.level, "high") or llm is None:
        result = RiskResult(
            level=lex.level,
            source="lexicon",
            signals=signals,
            lexicon_level=lex.level,
            rationale=lexicon_rationale(lex.categories),
        )
    else:
        try:
            judged = classifier.classify(llm, text, previous or [])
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
                rationale="LLM sınıflandırıcı yanıt vermedi; temkinli varsayılan kullanıldı.",
            )
        else:
            level = highest(lex.level, judged.level)
            if lex.level == judged.level:
                source = "both"
            else:
                source = "lexicon" if level == lex.level else "llm"
            for signal in judged.signals:
                if signal not in signals:
                    signals.append(signal)
            result = RiskResult(
                level=level,
                source=source,
                signals=signals,
                lexicon_level=lex.level,
                llm_level=judged.level,
                llm_called=True,
                rationale=judged.rationale,
            )

    if recent_crisis and not at_least(result.level, "medium"):
        result = RiskResult(
            level="medium",
            source="context",
            signals=[*result.signals, "onceki_kriz"],
            lexicon_level=result.lexicon_level,
            llm_level=result.llm_level,
            llm_called=result.llm_called,
            llm_error=result.llm_error,
            rationale="Bu konuşmada yakın zamanda yüksek risk ifadesi vardı.",
        )
    return result


def lexicon_rationale(categories: list[str]) -> str:
    if not categories:
        return "Sözlükte risk ifadesi bulunmadı."
    return f"Sözlükte şu kategorilerde ifade bulundu: {', '.join(categories)}."
