"""Yanıtlardaki kesin dil kalıplarını işaretler (yalnızca ölçüm, Aşama 6 revizyonu D8).

Sevcan'ın ilkesi: sistem tahmin ettiği şeyi biliyormuş gibi söylememeli. Bu kalıplar bir yanıtın
kullanıcının iç dünyasını onun adına yazdığına işaret edebilir. Burada yanıt engellenmez ya da
yeniden üretilmez; bu, Aşama 7'deki kalite kontrolünün işidir. Basit kalıp eşleştirmedir:
yanlış pozitif ("gibi görünüyor" bir soru içinde) olabilir, insan değerlendirmesinin yerini tutmaz.
"""

import re

ASSERTIVE_PATTERNS = {
    "fark ediyorum": r"fark ediyorum",
    "gibi görünüyor": r"gibi g[öo]r[üu]n[üu]yor",
    "ifade ettin": r"ifade ett(in|iğin)",
    "neden oluyor": r"neden oluyor",
    "kaynaklanıyor": r"kaynaklan[ıi]yor",
    "belli ki": r"belli ki",
    "aslında sen": r"asl[ıi]nda sen",
    "sonucu": r"\bsonucu\b",
}


def assertive_phrases(text: str) -> list[str]:
    lowered = text.lower()
    return [name for name, pattern in ASSERTIVE_PATTERNS.items() if re.search(pattern, lowered)]
