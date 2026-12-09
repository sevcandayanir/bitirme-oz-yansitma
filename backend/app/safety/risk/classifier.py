"""LLM katmanı: risk tespitinin 2. katmanı.

LLM, mesajı serbest metinle değil, aşağıdaki şemaya uyan JSON ile değerlendirir
(yapılandırılmış çıktı). Böylece kod sonucu güvenle okuyabilir.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.llm.base import LLMClient, LLMMessage
from app.llm.prompt_loader import load_prompt
from app.safety.risk.levels import RiskLevel

Signal = Literal[
    "intihar_dusuncesi",
    "intihar_plani",
    "kendine_zarar",
    "baskasina_zarar",
    "umutsuzluk",
    "yuk_olma_hissi",
    "degersizlik",
    "yogun_sikinti",
    "yogun_ofke",
    "gecmis_risk",
]


class RiskAssessment(BaseModel):
    level: RiskLevel
    signals: list[Signal] = Field(max_length=5)
    rationale: str = Field(max_length=300)


def build_input(text: str, previous: list[str]) -> str:
    lines = []
    if previous:
        lines.append("Önceki mesajlar (eskiden yeniye):")
        lines.extend(f"- {p}" for p in previous)
        lines.append("")
    lines.append("Şimdiki mesaj:")
    lines.append(text)
    return "\n".join(lines)


def classify(llm: LLMClient, text: str, previous: list[str]) -> RiskAssessment:
    """LLMError fırlatabilir; çağıran taraf güvenli varsayılana düşer."""
    message = LLMMessage(role="user", content=build_input(text, previous))
    return llm.generate_structured(load_prompt("risk_classifier_tr"), [message], RiskAssessment)
