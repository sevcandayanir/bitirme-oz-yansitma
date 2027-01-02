"""Güvenlik kuralları ve gündelik sohbet arasındaki seçim.

Kurallar `rules.yaml` dosyasındadır, sırayla denenir ve koşulu tutan ilk kural kazanır. Yalnızca
güvenlik kuralları yarışır; kalan her mesaj tek talimatla yanıtlanır (`prompts/sohbet_tr.md`).
Seçim yalnızca bu mesaja bakar: önceki turdan taşınan bir kural, tahmin ya da adım yoktur
(Sevcan'ın kararı, 2026-12-30). Konuşmanın güvenlik durumu ayrıdır (app/safety/flow.py).
"""

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from app.analysis.analyzer import MessageAnalysis

RULES_PATH = Path(__file__).parent / "rules.yaml"
TEMPLATES_DIR = Path(__file__).parent / "templates"
CHAT = "sohbet"

StrategyName = Literal["guvenlik_akisi", "zarar_onleme", "guvenli_dogrulama", "sohbet"]


class Condition(BaseModel, extra="forbid"):
    risk: list[str] | None = None
    etki: list[str] | None = None
    # Kullanıcı kendisine yönelik şiddet anlatıyor (app/safety/victim.py).
    siddet: bool | None = None

    def evaluate(
        self, risk_level: str, analysis: MessageAnalysis | None, victim: bool
    ) -> tuple[bool, list[str]]:
        """(tuttu mu, kanıt metinleri)."""
        impact = analysis.kisilerarasi_etki if analysis else None
        checks = []
        if self.risk is not None:
            checks.append((risk_level in self.risk, f"risk: {risk_level}"))
        if self.etki is not None:
            checks.append((impact in self.etki, f"kişilerarası etki: {impact}"))
        if self.siddet is not None:
            checks.append((victim == self.siddet, "kullanıcı şiddet anlatıyor"))
        if not all(ok for ok, _ in checks):
            return False, []
        return True, [text for _, text in checks]


class Rule(BaseModel, extra="forbid"):
    id: str
    kosul: Condition
    strateji: StrategyName
    gerekce: str
    rag: list[str] = Field(default_factory=list)
    # Stratejinin varsayılan talimatı yerine kullanılacak şablon (templates/<sablon>.md).
    sablon: str | None = None


class RuleSet(BaseModel, extra="forbid"):
    kurallar: list[Rule] = Field(min_length=1)


@dataclass(frozen=True)
class StrategyDecision:
    strateji: str
    kural_id: str
    gerekce: str
    rag_filtreleri: list[str]
    kanitlar: list[str] = field(default_factory=list)
    sablon: str | None = None

    def trace(self) -> dict:
        return {
            "strategy": self.strateji,
            "rule_id": self.kural_id,
            "rationale": self.gerekce,
            "rag_filters": self.rag_filtreleri,
            "evidence": self.kanitlar,
            "template": self.sablon or self.strateji,
        }


@lru_cache
def load_rules(path: Path = RULES_PATH) -> list[Rule]:
    rules = RuleSet.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))).kurallar
    if rules[-1].kosul != Condition():
        raise ValueError("Son kural koşulsuz varsayılan kural olmalı.")
    return rules


def select(
    risk_level: str, analysis: MessageAnalysis | None, victim: bool = False
) -> StrategyDecision:
    """Koşulu tutan ilk kuralın stratejisini döndürür (son kural her zaman tutar)."""
    for rule in load_rules():
        matched, found = rule.kosul.evaluate(risk_level, analysis, victim)
        if matched:
            return StrategyDecision(
                strateji=rule.strateji,
                kural_id=rule.id,
                gerekce=rule.gerekce,
                rag_filtreleri=list(rule.rag),
                kanitlar=found,
                sablon=rule.sablon,
            )
    raise AssertionError("Varsayılan kural her zaman tutmalı.")  # pragma: no cover


@lru_cache
def instructions(strategy: str) -> str | None:
    """Güvenlik kuralının yanıt talimatı (templates/<strateji>.md). Kriz akışında şablon yoktur."""
    path = TEMPLATES_DIR / f"{strategy}.md"
    return path.read_text(encoding="utf-8").strip() if path.exists() else None
