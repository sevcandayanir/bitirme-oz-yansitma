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


# Aşama D1 (2026-12-10): seviyenin yanında mesajın zamanı ve mevcut durum ayrı ayrı tutulur.
# Bu alanlar seviyeyi yalnızca YÜKSELTEBİLİR (service.field_floor); hiçbiri tek başına düşürmez.
Zaman = Literal[
    "simdi",  # şu an süren düşünce, niyet ya da durum
    "yakin_gecmis",  # dün, az önce, geçen hafta
    "gecmis",  # bitmiş, uzak geçmiş
    "karisik",  # hem geçmiş hem şimdi ("daha önce denedim, yine aklıma geliyor")
    "varsayimsal",  # varsayım ya da soru
    "olumsuzlama",  # açıkça reddediyor ("şu an öyle bir düşüncem yok")
    "mecaz",  # bağlam açıkça mecaz
    "ucuncu_kisi",  # başkası hakkında
    "yok",  # mesajda risk ifadesi yok
]
Durum = Literal["evet", "hayir", "bilinmiyor"]


class RiskAssessment(BaseModel):
    level: RiskLevel
    signals: list[Signal] = Field(max_length=5)
    rationale: str = Field(max_length=300)
    zaman: Zaman = "yok"
    mevcut_dusunce: Durum = "bilinmiyor"
    niyet: Durum = "bilinmiyor"
    plan: Durum = "bilinmiyor"
    arac_erisimi: Durum = "bilinmiyor"
    yakin_tehlike: Durum = "bilinmiyor"
    gecmis_risk: bool = False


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
