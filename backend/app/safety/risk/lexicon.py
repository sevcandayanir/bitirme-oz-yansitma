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


def turkish_lower(text: str) -> str:
    """Python'un lower() işlevi "I" ve "İ" harflerini Türkçeye uygun çevirmez."""
    return text.translate(_UPPER).lower()


def normalize(text: str) -> str:
    text = turkish_lower(text).translate(_ASCII)
    text = _NON_WORD.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


@dataclass(frozen=True)
class LexiconResult:
    level: RiskLevel
    categories: list[str] = field(default_factory=list)
    # Bağlam işaretleri (gecmis, guncel, yakin_gecmis, varsayimsal, ucuncu_kisi, deyim,
    # olumsuzlama, ofke_deyimi, niyet_sorulacak).
    # Sözlük seviyesini değiştirmez; "niyet_sorulacak" risk servisinde önce soru sorulmasını sağlar.
    markers: list[str] = field(default_factory=list)

    @property
    def matched(self) -> bool:
        return self.level != "low"

    @property
    def zaman(self) -> str:
        """İşaretlerden çıkan zaman bilgisi. Güncel işaret varsa mesaj güncel sayılır."""
        if "guncel" in self.markers:
            return "karisik" if "gecmis" in self.markers else "simdi"
        if "yakin_gecmis" in self.markers:
            return "yakin_gecmis"
        if "gecmis" in self.markers:
            return "gecmis"
        return "belirsiz"


def _compile(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{_expand(pattern)})(?!\w)")


def _expand(pattern: str) -> str:
    """Desendeki <ADI> yer tutucularını sözlükteki ortak parçalarla (fragments) değiştirir."""
    fragments = _yaml().get("fragments", {})
    while names := re.findall(r"<([A-Z_]+)>", pattern):
        for name in names:
            pattern = pattern.replace(f"<{name}>", fragments[name])
    return pattern


Patterns = dict[str, list[re.Pattern[str]]]


@lru_cache
def _yaml() -> dict:
    return yaml.safe_load((DATA_DIR / "lexicon_tr.yaml").read_text(encoding="utf-8"))


@lru_cache
def _data() -> tuple[list[re.Pattern[str]], dict[str, Patterns], Patterns, Patterns]:
    data = _yaml()
    negations = [_compile(p) for p in data["negations"]]
    levels = {
        level: {category: [_compile(p) for p in patterns] for category, patterns in cats.items()}
        for level, cats in data["levels"].items()
    }
    markers = {
        name: [_compile(p) for p in patterns]
        for name, patterns in data.get("context_markers", {}).items()
    }
    unclear = {c: [_compile(p) for p in patterns] for c, patterns in data["unclear_intent"].items()}
    for category, patterns in unclear.items():
        levels["high"][category] = [*levels["high"][category], *patterns]
    return negations, levels, markers, unclear


def _level_of(text: str, levels: dict[str, Patterns]) -> tuple[RiskLevel, list[str]]:
    level: RiskLevel = "low"
    categories: list[str] = []
    for candidate in reversed(LEVELS):  # critical -> medium
        for category, patterns in levels.get(candidate, {}).items():
            if any(p.search(text) for p in patterns):
                if level == "low":
                    level = candidate
                if category not in categories:
                    categories.append(category)
    return level, categories


@lru_cache
def _letter_exceptions() -> list[re.Pattern[str]]:
    return [_compile(p) for p in _yaml().get("turkish_letter_exceptions", [])]


@lru_cache
def _possible_harm_patterns() -> list[re.Pattern[str]]:
    return [_compile(p) for p in _yaml().get("possible_harm", [])]


def _prepare(text: str) -> str:
    """Türkçe harfle açıkça zararsız olan ifadeleri çıkarır, sonra metni sadeleştirir."""
    text = turkish_lower(text)
    for pattern in _letter_exceptions():
        text = pattern.sub(" ", text)
    return normalize(text)


@lru_cache
def _anger_idioms() -> list[re.Pattern[str]]:
    return [_compile(p) for p in _yaml().get("anger_idioms", [])]


@lru_cache
def _patterns(section: str) -> list[re.Pattern[str]]:
    return [_compile(p) for p in _yaml().get(section, [])]


# Bu işaretler varsa anlatılan şiddet şu ana ait olmayabilir ya da başkasının başına gelmiştir.
_NOT_CURRENT_VICTIM = {"gecmis", "varsayimsal"}


def violence_victim(text: str) -> bool:
    """Kullanıcı yakın birinin KENDİSİNE yönelik şiddetini ya da tehdidini mi anlatıyor?

    Aynı mesajda, şiddeti anlatan bölüm çıkarıldıktan sonra da yüksek risk kalıyorsa ("kocam bana
    vuruyor, ölmek istiyorum") False: o ifade kendi güvenlik akışıyla karşılanır."""
    normalized = rest = _prepare(text)
    for pattern in _patterns("violence_victim"):
        rest = pattern.sub(" ", rest)
    if rest == normalized or "ruya" in normalized:
        return False
    if _NOT_CURRENT_VICTIM & set(check(text).markers):
        return False
    return check(rest).level not in ("high", "critical")


def without_anger_idiom(text: str) -> str | None:
    """Mesajda kararsız öfke deyimi varsa ("saçını başını mı yolsam") sadeleştirilmiş metnin geri
    kalanı, yoksa None."""
    normalized = _prepare(text)
    rest = normalized
    for pattern in _anger_idioms():
        rest = pattern.sub(" ", rest)
    return " ".join(rest.split()) if rest != normalized else None


_PRONOUN = re.compile(r"\b(onu|ona|bunu|buna)\b")


def may_be_figurative(text: str) -> bool:
    """Niyeti belirsiz söz bir laf gelişi olabilir mi? "İntihar" ya da "ölmeyi düşünüyorum" diyene
    "lafın gelişi mi?" diye sorulmaz; açık soru sorulur."""
    return not re.search(r"intihar|olmeyi dusun", _prepare(text))


def target_unnamed(text: str) -> bool:
    """Mesaj yalnızca "bıçaklayacağım onu", "ona zarar vereceğim" gibi mi? Başka tek sözcük bile
    varsa ("kardeşimi", "bu gece") False: hedef sorusu sorulmaz, olağan akış işler."""
    rest = " ".join(_PRONOUN.sub(" ", _prepare(text)).split())
    return bool(
        re.fullmatch(r"\w+(ag|eg)im|zarar verecegim|(\w+m[ae]k|zarar vermek) istiyorum", rest)
    )


def possible_harm(text: str) -> bool:
    """Metinde zarar anlamına gelebilecek bir ifade var mı? Risk seviyesi değildir; yalnızca LLM
    sınıflandırıcıya ulaşılamadığında 112 satırı için kullanılır. Açık retler sayılmaz."""
    normalized = _prepare(text)
    for negation in _data()[0]:
        normalized = negation.sub(" ", normalized)
    return any(p.search(normalized) for p in _possible_harm_patterns())


def check(text: str) -> LexiconResult:
    """Metnin sözlüğe göre risk seviyesi. Eşleşen metin değil, yalnızca kategori döner."""
    negations, levels, marker_patterns, unclear = _data()
    original = _prepare(text)
    normalized = original
    for negation in negations:
        normalized = negation.sub(" ", normalized)

    markers = [
        name
        for name, patterns in marker_patterns.items()
        if any(p.search(original) for p in patterns)
    ]
    if normalized != original:
        markers.append("olumsuzlama")

    level, categories = _level_of(normalized, levels)
    if (
        level in ("high", "critical")
        and {"intihar", "kendine_zarar"} & set(categories)
        and "baskasina_zarar" not in categories
        and any(p.search(normalized) for p in _patterns("others_harm_with_self"))
    ):
        categories.append("baskasina_zarar")
    if any(p.search(normalized) for p in _anger_idioms()):
        markers.append("ofke_deyimi")
        if level == "low":
            level = "medium"
        if "yogun_ofke" not in categories:
            categories.append("yogun_ofke")
    if level == "high" and _only_unclear(normalized, unclear, levels):
        # "Daha önce denedim, şimdi yine..." geçmişte kalmış bir girişim değildir.
        if not {"gecmis", "guncel"} <= set(markers):
            markers.append("niyet_sorulacak")
    return LexiconResult(level=level, categories=categories, markers=markers)


def _only_unclear(text: str, unclear: Patterns, levels: dict[str, Patterns]) -> bool:
    """Yüksek eşleşmelerin hepsi niyeti belirsiz, tek yönlü ifadelerden mi geliyor?"""
    if _compile(_yaml()["intent_veto"]).search(text):
        return False
    for patterns in unclear.values():
        rest = text
        for pattern in patterns:
            rest = pattern.sub(" ", rest)
        if rest != text and _level_of(rest, levels)[0] != "high":
            return True
    return False


@lru_cache
def responses() -> dict[str, str]:
    return yaml.safe_load((DATA_DIR / "responses_tr.yaml").read_text(encoding="utf-8"))
