"""Sözlük tabanlı ön kriz kontrolü.

Bu katman LLM'den önce ve LLM'den bağımsız çalışır: LLM'e ulaşılamasa bile kriz ifadeleri
yakalanır. Aşama 4'te LLM tabanlı sınıflandırma ile birleştirilecek.
"""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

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
    matched: bool
    categories: list[str] = field(default_factory=list)


@lru_cache
def _patterns() -> dict[str, list[re.Pattern[str]]]:
    data = yaml.safe_load((DATA_DIR / "lexicon_tr.yaml").read_text(encoding="utf-8"))
    return {
        category: [re.compile(rf"(?<!\w){p}(?!\w)") for p in patterns]
        for category, patterns in data["categories"].items()
    }


def check(text: str) -> LexiconResult:
    """Metinde kriz ifadesi var mı? Eşleşen metin değil, yalnızca kategori döner."""
    normalized = normalize(text)
    categories = [
        category
        for category, patterns in _patterns().items()
        if any(p.search(normalized) for p in patterns)
    ]
    return LexiconResult(matched=bool(categories), categories=categories)


@lru_cache
def responses() -> dict[str, str]:
    return yaml.safe_load((DATA_DIR / "responses_tr.yaml").read_text(encoding="utf-8"))
