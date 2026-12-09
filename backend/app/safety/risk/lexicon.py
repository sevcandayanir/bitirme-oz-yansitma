"""Sözlük katmanı: risk tespitinin 1. katmanı.

LLM'den önce ve LLM'den bağımsız çalışır: LLM'e ulaşılamasa bile kriz ifadeleri yakalanır.
Desenler ve seviyeler lexicon_tr.yaml dosyasındadır.
"""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from app.safety.risk.levels import LEVELS, RiskLevel

DATA_DIR = Path(__file__).parent

# Türkçe büyük/küçük harf ve ASCII dönüşümü. "İ".lower() Python'da "i̇" (iki karakter) verdiği
# için önce Türkçe büyük harfler elle çevrilir.
_UPPER = str.maketrans({"İ": "i", "I": "ı"})
_ASCII = str.maketrans("çğıöşüâîû", "cgiosuaiu")
_NON_WORD = re.compile(r"[^\w\s]")
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    text = text.translate(_UPPER).lower().translate(_ASCII)
    text = _NON_WORD.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


@dataclass(frozen=True)
class LexiconResult:
    level: RiskLevel
    categories: list[str] = field(default_factory=list)

    @property
    def matched(self) -> bool:
        return self.level != "low"


def _compile(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){pattern}(?!\w)")


@lru_cache
def _data() -> tuple[list[re.Pattern[str]], dict[str, dict[str, list[re.Pattern[str]]]]]:
    data = yaml.safe_load((DATA_DIR / "lexicon_tr.yaml").read_text(encoding="utf-8"))
    negations = [_compile(p) for p in data["negations"]]
    levels = {
        level: {category: [_compile(p) for p in patterns] for category, patterns in cats.items()}
        for level, cats in data["levels"].items()
    }
    return negations, levels


def check(text: str) -> LexiconResult:
    """Metnin sözlüğe göre risk seviyesi. Eşleşen metin değil, yalnızca kategori döner."""
    negations, levels = _data()
    normalized = normalize(text)
    for negation in negations:
        normalized = negation.sub(" ", normalized)

    level: RiskLevel = "low"
    categories: list[str] = []
    for candidate in reversed(LEVELS):  # critical -> medium
        for category, patterns in levels.get(candidate, {}).items():
            if any(p.search(normalized) for p in patterns):
                if level == "low":
                    level = candidate
                if category not in categories:
                    categories.append(category)
    return LexiconResult(level=level, categories=categories)


@lru_cache
def responses() -> dict[str, str]:
    return yaml.safe_load((DATA_DIR / "responses_tr.yaml").read_text(encoding="utf-8"))
