"""Mahremiyet: sözlüğün yüksek ya da kritik bulduğu kullanıcı metni LLM'e hiç gönderilmez.

Bu kural yalnızca o mesajın kendisi için değil, sonraki turlarda bağlam (önceki mesajlar) ve
sohbet geçmişi olarak gönderilen metin için de geçerlidir (Sevcan'ın koşulu, 2026-12-10).
Metnin yerine yalnızca sözlüğün bulduğu kategori ve zaman bilgisi yazılır; böylece LLM konunun
ne olduğunu bilir ama kullanıcının cümlesini görmez.
"""

from app.safety.risk import lexicon
from app.safety.risk.levels import at_least

CATEGORY_LABELS = {
    "intihar": "intihar ya da ölüm isteği",
    "kendine_zarar": "kendine zarar",
    "baskasina_zarar": "başkasına zarar",
}
TIME_LABELS = {
    "gecmis": "geçmiş zaman",
    "yakin_gecmis": "yakın geçmiş",
    "simdi": "şimdiki zaman",
    "karisik": "geçmiş ve şimdi birlikte",
    "belirsiz": "zaman belirsiz",
}


def is_private(text: str) -> bool:
    return at_least(lexicon.check(text).level, "high")


def redact_for_llm(text: str) -> str:
    """Sözlük yüksek/kritik bulduysa metin yerine kısa bir not döner, aksi halde metnin kendisi."""
    result = lexicon.check(text)
    if not at_least(result.level, "high"):
        return text
    if lexicon.violence_victim(text):
        # Aktarılan tehdit ("kocam seni bıçaklayacağım dedi") kullanıcının zarar düşüncesi değildir.
        return (
            "[Gizlendi: kullanıcı burada kendisine yönelik şiddet ya da tehdit anlattı. Metin"
            " güvenlik ve mahremiyet nedeniyle gösterilmiyor.]"
        )
    topics = ", ".join(CATEGORY_LABELS.get(c, c) for c in result.categories) or "risk"
    return (
        f"[Gizlendi: kullanıcı burada {topics} içeren bir şey yazdı"
        f" ({TIME_LABELS.get(result.zaman, result.zaman)}). Metin güvenlik ve mahremiyet"
        " nedeniyle gösterilmiyor.]"
    )
