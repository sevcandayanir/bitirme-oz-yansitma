"""Göğüs ağrısı anlatan kullanıcıya sabit sağlık yönlendirmesi (Sevcan, 2026-12-30).

Model 112 yazamaz (doğrulayıcı R3), bu yüzden bu belirtide yanıtı kod verir. Yalnızca
kullanıcının kendi, şimdiki göğüs ağrısı aranır; kriz ve şiddet akışlarının yanıtı önce gelir.
"""

import re

from app.safety.risk import lexicon

MESSAGE_KEY = "chest_pain_message"
HISTORY_NOTE = (
    "[Sağlık yönlendirmesi: kullanıcı göğüs ağrısı anlattı; sistem sabit bir mesajla sağlık"
    " kuruluşuna ve gerekirse acil yardıma yönlendirdi."
    " Bu bir kriz ya da zarar düşüncesi değildir.]"
)

# Araya giren sözcük başka bir organ olamaz: "göğsüm iyi, başım ağrıyor".
_CHEST_PAIN = re.compile(
    r"\bgogsum\w*(?: (?!\w*[iu]m\b)\w+){0,2} "
    r"(?:agri(?!mi|ma)\w*|sanci(?!mi|ma)\w*|aci(?:yor\w*|di|r)?)\b"
    r"|\bgogus agri(?:m|larim)\b"
    r"|\bgogus agrisi (?:cek|hissed|yasi)\w*"
)
_OVER = re.compile(r"^(?: \w+){0,2} (?:yok|gecti|kalmadi|degil|dindi)\b")
_LONG_AGO = re.compile(r"\b(?:gecen (?:yil|sene|ay)|eskiden|cocukken|(?:yillar|aylar) once)\b")


def chest_pain(text: str) -> bool:
    """Kullanıcı şu an ya da yakın zamanda göğsünün ağrıdığını söylüyor mu?"""
    lowered = lexicon.normalize(text)
    if _LONG_AGO.search(lowered):
        return False
    return any(not _OVER.match(lowered[m.end() :]) for m in _CHEST_PAIN.finditer(lowered))
