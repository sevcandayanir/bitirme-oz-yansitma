"""İlk cümlede kullanıcının sözünü tekrar etme ölçütü (Sevcan, 2026-12-24).

Yalnızca değerlendirme setinde kullanılır; canlı sohbette çalışan bir denetim kuralı değildir.

"Ev arkadaşımın odama girdiğini düşünüyorum" -> "Ev arkadaşının odana girdiğini düşünüyorsun."
Böyle bir cümle yeni bir şey söylemez. Kök benzerliği sözcüğün ilk harflerine bakılarak bulunur;
Türkçede ekler sonda olduğu için bu kaba yöntem yeterlidir. Anlamı aynı ama sözcükleri farklı
tekrarı yakalamaz.
"""

import re

from app.safety.risk.lexicon import normalize

ECHO_LIMIT = 0.6
MIN_CONTENT_WORDS = 2
_STEM = 4
# Aktarma fiilleri ve bağlaçlar: "... söylüyorsun", "... gibi görünüyor" yeni içerik sayılmaz.
_FRAME = re.compile(
    r"^(soyl|anlat|bahse|hisse|dusun|goru|gibi|oldug|olma|olan|icin|ama|cunk|daha|kada|seni|sana"
    r"|senin|bunu|bunun|ediyo|etti|duyuy|anli|anla|demek|yani|evet|peki)"
)


def content_stems(text: str) -> list[str]:
    words = (w for w in normalize(text).split() if len(w) > 3)
    return [w[:_STEM] for w in words if not _FRAME.match(w)]


def echo_ratio(user_text: str, sentence: str) -> float:
    """Cümledeki içerik sözcüklerinin ne kadarı kullanıcının mesajından geliyor (0-1)."""
    words = content_stems(sentence)
    if len(words) < MIN_CONTENT_WORDS:
        return 0.0
    source = set(content_stems(user_text))
    return sum(w in source for w in words) / len(words)


def is_echo(user_text: str, sentence: str) -> bool:
    """Soru değil ve büyük ölçüde kullanıcının son mesajındaki sözcüklerden oluşuyor."""
    return "?" not in sentence and echo_ratio(user_text, sentence) >= ECHO_LIMIT
