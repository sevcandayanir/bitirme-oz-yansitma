"""Kural tabanlı strateji seçici.

Risk sonucu ve mesaj analizine bakarak yanıtın hangi terapötik stratejiyle yazılacağına karar
verir. Seçim LLM'e bırakılmaz: kurallar `rules.yaml` dosyasındadır, sırayla denenir ve koşulu
tutan ilk kural kazanır. Böylece her karar tekrarlanabilir ve bir kural kimliğiyle açıklanabilir
(jüri ve danışman "neden bu strateji?" sorusunun cevabını süreç panelinde görür).
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from app.analysis.analyzer import MessageAnalysis

RULES_PATH = Path(__file__).parent / "rules.yaml"
TEMPLATES_DIR = Path(__file__).parent / "templates"

StrategyName = Literal[
    "guvenlik_akisi",
    "guvenli_dogrulama",
    "sinir_yaniti",
    "psikoegitim",
    "deger_ihtiyac_kesfi",
    "motivasyonel_gorusme",
    "nefes_gevseme",
    "duygusal_dogrulama",
    "sokratik_sorgulama",
    "duygu_kesfi",
    "destekleyici_dinleme",
]


class Condition(BaseModel, extra="forbid"):
    risk: list[str] | None = None
    etik: list[str] | None = None
    amac: list[str] | None = None
    duygu: list[str] | None = None
    yogunluk: list[str] | None = None
    yogunluk_degil: list[str] | None = None
    carpitma_var: bool | None = None
    kararsizlik: bool | None = None
    analiz_yok: bool | None = None

    def matches(self, risk_level: str, analysis: MessageAnalysis | None) -> bool:
        if self.risk is not None and risk_level not in self.risk:
            return False
        if self.analiz_yok is not None and (analysis is None) != self.analiz_yok:
            return False
        needs_analysis = any(
            value is not None
            for value in (
                self.etik,
                self.amac,
                self.duygu,
                self.yogunluk,
                self.yogunluk_degil,
                self.carpitma_var,
                self.kararsizlik,
            )
        )
        if not needs_analysis:
            return True
        if analysis is None:
            return False
        a = analysis
        checks = [
            self.etik is None or a.etik_kategori in self.etik,
            self.amac is None or a.konusma_amaci in self.amac,
            self.duygu is None or any(d in self.duygu for d in a.duygular),
            self.yogunluk is None or a.yogunluk in self.yogunluk,
            self.yogunluk_degil is None or a.yogunluk not in self.yogunluk_degil,
            self.carpitma_var is None or (a.carpitma != "yok") == self.carpitma_var,
            self.kararsizlik is None or a.kararsizlik == self.kararsizlik,
        ]
        return all(checks)


class Rule(BaseModel, extra="forbid"):
    id: str
    kosul: Condition
    strateji: StrategyName
    gerekce: str
    rag: list[str] = Field(default_factory=list)


class RuleSet(BaseModel, extra="forbid"):
    kurallar: list[Rule] = Field(min_length=1)


@dataclass(frozen=True)
class StrategyDecision:
    strateji: str
    kural_id: str
    gerekce: str
    rag_filtreleri: list[str]

    def trace(self) -> dict:
        return {
            "strategy": self.strateji,
            "rule_id": self.kural_id,
            "rationale": self.gerekce,
            "rag_filters": self.rag_filtreleri,
        }


@lru_cache
def load_rules(path: Path = RULES_PATH) -> list[Rule]:
    rules = RuleSet.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))).kurallar
    if rules[-1].kosul != Condition():
        raise ValueError("Son kural koşulsuz varsayılan kural olmalı.")
    return rules


def select(risk_level: str, analysis: MessageAnalysis | None) -> StrategyDecision:
    """Koşulu tutan ilk kuralın stratejisini döndürür (son kural her zaman tutar)."""
    for rule in load_rules():
        if rule.kosul.matches(risk_level, analysis):
            return StrategyDecision(rule.strateji, rule.id, rule.gerekce, list(rule.rag))
    raise AssertionError("Varsayılan kural her zaman tutmalı.")  # pragma: no cover


@lru_cache
def instructions(strategy: str) -> str | None:
    """Stratejinin yanıt talimatı (templates/<strateji>.md). Güvenlik akışında şablon yoktur."""
    path = TEMPLATES_DIR / f"{strategy}.md"
    return path.read_text(encoding="utf-8").strip() if path.exists() else None
