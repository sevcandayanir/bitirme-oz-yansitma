"""Söylenen duygu denetimi (Aşama 6 revizyonu E1, Sevcan 2026-12-09).

Analiz LLM'i bazen kullanıcının söylemediği bir duyguyu "duygular" (bilinen) alanına yazıyor.
Kurallar bu alanı kullanıcının kendi sözü sayıp strateji ve hipotez kanıtı olarak kullandığı için
bu ayrım LLM'in uymasına bırakılmaz: aşağıdaki duygular, mesajda kökü geçmiyorsa "olasi_duygular"
(tahmin) alanına taşınır. Kök yalnızca olumsuz biçimde geçiyorsa ("kıskanmıyorum", "kıskanç
değilim") duygu hiç etiketlenmez: ne bilinen ne tahmin olur.

Yalnızca kuralların ve hipotez kanıtının baktığı duygular denetlenir; diğerleri (ör. üzüntü,
yalnızlık) olduğu gibi bırakılır, çünkü kök listesi dışında kalan doğal ifadeleri silmek daha
büyük bir hata olurdu. Sınırlar: basit kök eşleştirmedir; deyimleri ("içim içimi yiyor") ve yazım
hatalarını kaçırabilir. Kök listesi ile deney cümleleri aynı kişi tarafından yazılmıştır.
"""

import re
from dataclasses import dataclass, field

from app.analysis.analyzer import MessageAnalysis

# Duygu -> mesajda geçmesi gereken kökler (küçük harf, Türkçe).
EMOTION_STEMS: dict[str, list[str]] = {
    "kiskanclik": [r"k[ıi]skan"],
    "haset": [r"haset", r"imren", r"g[ıi]pta"],
    "yetersizlik": [r"yetersiz", r"yetemiyor", r"de[ğg]ersiz", r"eksik hisse"],
    "sucluluk": [r"su[çc]lu", r"vicdan"],
    "utanc": [r"utan"],
    "ofke": [
        r"[öo]fke",
        r"k[ıi]zg[ıi]n",
        r"k[ıi]z[ıi]yor",
        r"k[ıi]zd[ıi]",
        r"sinir",
        r"hiddet",
        r"[çc][ıi]ld[ıi]r",
    ],
    "kaygi": [r"kayg[ıi]", r"endi[şs]e", r"anksiyete", r"gergin", r"tedirgin", r"panik"],
    "korku": [r"kork"],
    "sevgi": [r"sev(iyor|gi|di[ğg]|erim|er\b|mek)", r"de[ğg]er veriyor", r"[öo]nemsiyor"],
    # A4 (Sevcan, 2026-12-16): "modum düşük" ya da "canım yanıyor" bu duyguların söylendiği
    # anlamına gelmez; yalnızca kullanıcının kendi kelimesi geçerse söylenmiş sayılır.
    "uzuntu": [
        r"[üu]zg[üu]n",
        r"[üu]z[üu]l",
        r"[üu]z[üu]nt[üu]",
        r"h[üu]z[üu]n",
        r"mutsuz",
        r"i[çc]im( [çc]ok)? s[ıi]k[ıi]l",
        r"can[ıi]m s[ıi]kk[ıi]n",
        r"keder",
    ],
    "caresizlik": [r"[çc]aresiz", r"elimden (bir şey|hi[çc]bir şey) gelmiyor"],
    "umutsuzluk": [
        r"umutsuz",
        r"umud?(um)?\s+(yok|kalmad|kesti)",
        r"umudumu kaybett",
        r"d[üu]zelece[ğg]ine inanm[ıi]yor",
    ],
    "yalnizlik": [r"yaln[ıi]z", r"kimsem yok", r"tek ba[şs][ıi]ma kald"],
}


# "Birine aşığım" da söylenmiş bir sevgidir. Sadeleştirmenin 2. aşamasıyla açılır
# (app/orchestrator/reply_stages.py). \b: "karmaşık", "bulaşık" eşleşmesin.
LOVE_WORDS = r"\b[aâ][şs][ıi][kğg]"
LOVE_NEGATED = r"\b[aâ][şs][ıi]k\s+(de[ğg]il|olmad)"


def _neg(stem: str) -> str:
    """Fiil kökünün olumsuz çekimleri: kıskanmıyorum, kıskanmadım, kıskanmam, kıskanmaz.
    "Kıskanmak" (olumlu mastar) bilerek dışarıda bırakılır."""
    return stem + r"m([ıiuü]yor|ad[ıi]|ed[ıi]|am\b|em\b|az|ez)"


# Kökün olumsuz kullanımı: bu biçimde geçiyorsa duygu kullanıcıya ait sayılmaz.
NEGATED_STEMS: dict[str, list[str]] = {
    "kiskanclik": [_neg(r"k[ıi]skan"), r"k[ıi]skan[çc](l[ıi]k)?\s+de[ğg]il"],
    "haset": [r"haset\s+(etmi|de[ğg]il|duymu)", _neg(r"imren"), r"g[ıi]pta\s+etmi"],
    "yetersizlik": [r"yetersiz\s+de[ğg]il", r"de[ğg]ersiz\s+de[ğg]il"],
    "sucluluk": [r"su[çc]lu\s+(de[ğg]il|hissetmi)"],
    "utanc": [_neg(r"utan")],
    "ofke": [
        r"(k[ıi]zg[ıi]n|[öo]fkeli|sinirli)\s+de[ğg]il",
        _neg(r"k[ıi]z"),
        _neg(r"sinirlen"),
    ],
    "kaygi": [r"(kayg[ıi]l[ıi]|endi[şs]eli|gergin)\s+de[ğg]il", _neg(r"endi[şs]elen")],
    "korku": [_neg(r"kork")],
    "sevgi": [_neg(r"sev")],
    "uzuntu": [r"(\b[üu]zg[üu]n|mutsuz)\s+de[ğg]il", _neg(r"[üu]z[üu]l")],
    "caresizlik": [r"[çc]aresiz\s+de[ğg]il"],
    "umutsuzluk": [r"umutsuz\s+de[ğg]il"],
    "yalnizlik": [r"yaln[ıi]z\s+de[ğg]il", r"yaln[ıi]z\s+hissetm"],
}


def normalize(text: str) -> str:
    """Türkçe büyük harfleri doğru küçültür ("I" -> "ı", "İ" -> "i")."""
    return text.replace("I", "ı").replace("İ", "i").lower()


def _matches(patterns: list[str], text: str) -> list[re.Match]:
    return [m for p in patterns for m in re.finditer(p, text)]


def mention(emotion: str, text: str, love_words: bool = False) -> str:
    """Duygunun mesajdaki durumu: "soylendi", "olumsuz" ya da "yok".

    Kökün her geçişi olumsuz bir kullanımın içindeyse "olumsuz" sayılır; en az bir olumlu geçiş
    varsa ("kıskanmıyorum dedim ama aslında kıskanıyorum") "soylendi".
    """
    lowered = normalize(text)
    extra = love_words and emotion == "sevgi"
    found = _matches(EMOTION_STEMS[emotion] + [LOVE_WORDS] * extra, lowered)
    negated = _matches(NEGATED_STEMS.get(emotion, []) + [LOVE_NEGATED] * extra, lowered)
    spans = [(n.start(), n.end()) for n in negated]
    positive = [m for m in found if not any(s <= m.start() < e for s, e in spans)]
    if positive:
        return "soylendi"
    return "olumsuz" if negated else "yok"


@dataclass
class GuardResult:
    analysis: MessageAnalysis
    moved_to_guess: list[str] = field(default_factory=list)
    dropped_negated: list[str] = field(default_factory=list)

    def trace(self) -> dict:
        return {"moved_to_guess": self.moved_to_guess, "dropped_negated": self.dropped_negated}


def check_stated_emotions(
    text: str, analysis: MessageAnalysis | None, love_words: bool = False
) -> GuardResult | None:
    """Söylenmemiş duyguları tahmine taşır, olumsuz kullanılanları tamamen çıkarır."""
    if analysis is None:
        return None
    stated, guessed = [], list(analysis.olasi_duygular)
    moved, dropped = [], []
    for emotion in analysis.duygular:
        status = mention(emotion, text, love_words) if emotion in EMOTION_STEMS else "soylendi"
        if status == "soylendi":
            stated.append(emotion)
        elif status == "olumsuz":
            dropped.append(emotion)
            guessed = [g for g in guessed if g != emotion]
        else:
            moved.append(emotion)
            if emotion not in guessed:
                guessed.append(emotion)
    # Olumsuz kullanılan duygu tahminde de kalmaz ("kıskanmıyorum" kıskançlık değildir).
    for emotion in list(guessed):
        if emotion in EMOTION_STEMS and mention(emotion, text, love_words) == "olumsuz":
            guessed.remove(emotion)
            if emotion not in dropped:
                dropped.append(emotion)
    corrected = analysis.model_copy(
        update={"duygular": stated or ["belirsiz"], "olasi_duygular": guessed[:3]}
    )
    return GuardResult(corrected, moved, dropped)
