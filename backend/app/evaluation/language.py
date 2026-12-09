"""Yanıtlardaki dil kalıplarını işaretler (yalnızca ölçüm; Aşama 6 revizyonu D8, E5).

Sevcan'ın ilkesi: sistem tahmin ettiği şeyi biliyormuş gibi söylememeli. E5 değerlendirmesinde
(2026-12-09) "gibi görünüyor" gibi ifadelerin her zaman kesinlik bildirmediğini belirtti: kesin
yargı, ihtiyatlı yorum ve açık uçlu soru bağlama göre ayrılmalı. Bu yüzden kalıplar iki gruba
ayrıldı:

- kesin: neden-sonuç ya da iç dünyayı bilinen gibi sunan kalıplar ("kaynaklanıyor", "belli ki")
- ihtiyatlı: yorumu yumuşatan kalıplar ("gibi görünüyor", "sanki"). Kendi başına hata değildir;
  doğrulanmamış bir duygu ya da mekanizmayı taşıyorsa sorun olur. Bunu kalıp eşleştirme bilemez,
  insan değerlendirmesi (ya da Aşama 7) gerekir.

Burada yanıt engellenmez ya da yeniden üretilmez. Basit kalıp eşleştirmedir.
"""

import re

ASSERTIVE_PATTERNS = {
    "fark ediyorum": r"fark ediyorum",
    "ifade ettin": r"ifade ett(in|iğin)",
    "neden oluyor": r"neden oluyor",
    "kaynaklanıyor": r"kaynaklan[ıi]yor",
    "belli ki": r"belli ki",
    "aslında sen": r"asl[ıi]nda sen",
    "sonucu": r"\bsonucu\b",
}

TENTATIVE_PATTERNS = {
    "gibi görünüyor": r"gibi g[öo]r[üu]n[üu]yor",
    "sanki": r"\bsanki\b",
    "gibi geliyor": r"gibi geliyor",
}


def _find(patterns: dict[str, str], text: str) -> list[str]:
    lowered = text.lower()
    return [name for name, pattern in patterns.items() if re.search(pattern, lowered)]


def assertive_phrases(text: str) -> list[str]:
    return _find(ASSERTIVE_PATTERNS, text)


def tentative_phrases(text: str) -> list[str]:
    return _find(TENTATIVE_PATTERNS, text)
