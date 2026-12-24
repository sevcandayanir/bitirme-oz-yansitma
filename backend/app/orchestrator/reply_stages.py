"""Yanıt talimatını sadeleştirme aşamaları (Sevcan, 2026-12-24). GEÇİCİ dosya.

Bot kullanıcının sözünü geri okuyordu, çünkü talimatlar bunu istiyordu. Değişiklik iki aşamada
denenir; böylece iyileşmenin hangisinden geldiği görülür:

    0  bugünkü talimatlar (varsayılan)
    1  yalnızca "yansıt / özetle" diyen talimatlar sadeleşir
    2  1. aşama + çakışan talimatlar (soru yasağı, dinleme modunun kalıp bitişi) + duygu
       denetiminin "aşığım" gibi açık bir ifadeyi kaybetmemesi (app/analysis/emotion_guard.py)

Aşama seçilince metinler asıl dosyalara işlenir ve bu dosya REPLY_STAGE ayarıyla birlikte silinir.
Güvenlik talimatları, orta risk şablonu ve risk sözlüğü hiçbir aşamada değişmez.
"""

STAGES = (0, 1, 2)

# (kaynak, eski metin, yeni metin). Boş yeni metin: satır silinir.
STAGE_1 = [
    (
        "system_tr.md",
        "bazen yalnızca duyduğunu yansıt ya da özetle, bazen bir soru sor, bazen de konuşmadan"
        " bildiklerine dayanarak bir gözlem paylaş.",
        "bazen kısa ve doğal bir karşılık yeter, bazen bir soru sor, bazen de konuşmadan"
        " bildiklerine dayanarak bir gözlem paylaş. Her yanıtta yeni bir gözlem bulman gerekmez;"
        " yalnızca kullanıcının söylediğini başka kelimelerle geri okuma.",
    ),
    (
        "pipeline.py: emotion_instruction",
        "Söylenen duygu yoksa kullanıcının sözlerini ve durumunu yansıt; ne hissettiğini merak"
        " ediyorsan",
        "Ne hissettiğini merak ediyorsan",
    ),
    (
        "pipeline.py: NO_QUESTION_INSTRUCTION",
        "Duyduğunu kullanıcının kendi sözlerine yakın biçimde yansıt ya da özetle; yeni",
        "Kısa ve doğal bir karşılık ver; yeni",
    ),
    (
        "destekleyici_dinleme.md",
        "- Kullanıcının anlattığını özetle ve duygusunu yansıt; anlaşıldığını hissetsin.",
        "- Anlattığına kısa ve doğal bir karşılık ver; anlaşıldığını hissetsin.",
    ),
    (
        "dinleme_modu.md",
        "- Yalnızca duyduğunu kısaca ve sıcak bir dille yansıt; anlaşıldığını hissetsin.",
        "- Kısa, sıcak ve dikkatli bir karşılık ver; anlaşıldığını hissetsin.",
    ),
    ("sokratik_sorgulama.md", "- Önce duyguyu kısaca yansıt.\n", ""),
    ("bdt_dusunce.md", "- Durumu kısaca yansıt.\n", ""),
    (
        "bdt_inceleme.md",
        "- Düşünceyi kullanıcının kendi sözleriyle yansıt; doğru ya da yanlış olduğunu söyleme.",
        "- Düşüncenin doğru ya da yanlış olduğunu söyleme.",
    ),
]

# 1. aşamadan sonraki metne uygulanır.
STAGE_2 = [
    (
        "pipeline.py: NO_QUESTION_INSTRUCTION",
        "Bu yanıtta soru sorma. Kısa ve doğal bir karşılık ver; yeni bir açıklama, neden ya da"
        " tahmin ekleme. Kullanıcının devam etmesine alan bırak.",
        "Önceki yanıtın soruyla bitti. Gerekmiyorsa yeni bir soru sorma; kısa ve doğal bir karşılık"
        " da yeter.",
    ),
    (
        "dinleme_modu.md",
        "- Soru sorma; istersen anlatmaya devam edebileceğini belirt.",
        "- Soru sorma.",
    ),
]


def simplify(system: str, stage: int) -> str:
    """Kurulmuş sistem talimatına aşamanın metin değişikliklerini uygular (0: aynen döner)."""
    for number, changes in ((1, STAGE_1), (2, STAGE_2)):
        if stage >= number:
            for _, old, new in changes:
                system = system.replace(old, new)
    return system
