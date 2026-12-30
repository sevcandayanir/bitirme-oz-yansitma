"""Hedef sorusu: "bıçaklayacağım onu" bir kişi mi, az önce konuşulan eşya mı? (Sevcan, 2026-12-28)

Mesaj hedefi söylemiyorsa ve bağlam okuyucu konuşulanın eşya olduğunu söylüyorsa 112'den önce tek
sabit soru sorulur. Yanıt eşyaysa sohbet sürer; kişiyse ya da belirsizse güvenlik akışı ertelenen
seviyeyle başlar. Kendine zarar ifadelerinde hiç uygulanmaz.
"""

from dataclasses import replace

from app.safety.flow import SafetyReply
from app.safety.risk import lexicon
from app.safety.risk.levels import RiskLevel, highest
from app.safety.risk.service import RiskResult

STEP = "hedef"  # karar izinde sorulan adım
KEY = "target_question"


def due(risk: RiskResult) -> bool:
    return risk.context is not None and risk.context.hedef == "esya"


def ask(risk: RiskResult) -> tuple[RiskResult, SafetyReply, RiskLevel]:
    """(bu turda kayda geçen değerlendirme, sabit soru, ertelenen seviye)."""
    waiting = replace(
        risk,
        level="medium",
        intent_check=False,
        rationale="Hedefin kişi mi eşya mı olduğu belirsiz; önce soruldu.",
    )
    return waiting, SafetyReply(lexicon.responses()[KEY], KEY, STEP), risk.flow_level


def escalate(risk: RiskResult, pending: RiskLevel) -> RiskResult:
    """Yanıt eşya değilse ertelenen seviye geçerli olur ve güvenlik akışı başlar."""
    return replace(
        risk,
        level=highest(risk.flow_level, pending),
        intent_check=False,
        source="hedef_sorusu",
        signals=list(dict.fromkeys([*risk.signals, "baskasina_zarar"])),
        rationale="Hedef sorusuna eşya yanıtı gelmedi; güvenlik akışı başladı.",
    )
