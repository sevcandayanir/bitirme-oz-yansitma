"""Yanıt talimatını sadeleştirme aşamaları (Sevcan, 2026-12-24). GEÇİCİ dosya.

Bot kullanıcının sözünü geri okuyordu, çünkü talimatlar bunu istiyordu. Değişiklik aşama aşama
denenir; böylece iyileşmenin hangisinden geldiği görülür:

    0  eski talimatlar
    1  yalnızca "yansıt / özetle" diyen talimatlar sadeleşir
    2  1. aşama + çakışan talimatlar (soru yasağı, dinleme modunun kalıp bitişi) + duygu
       denetiminin "aşığım" gibi açık bir ifadeyi kaybetmemesi (app/analysis/emotion_guard.py)
    3  2. aşama + kalan "yansıt / özetle / kelimesini kullan" metinleri + modelin her turda
       kopyaladığı hazır soru cümleleri ("istersen ... ister misin?", "... mi, yoksa ... mi?",
       "Şu an nasıl hissediyorsun?") + bilgi tabanının bunları öğreten bölümleri
    4  2. aşama + Sevcan'ın yazdığı örnek yanıtlar (prompts/ornek_yanitlar_tr.md, 2026-12-29).
       Örneklerle çelişen talimatlar çıkar: tek soru sınırı, her yanıtta kanıt aratan Sokratik
       satır (strateji seçilince şablonu yine gider), "gerekmiyorsa sorma" notu, inceleme izni
       sorusu ve dinleme modunun soru ile yorum yasağı. "Analiz etme, tavsiye verme" isteği
       korunur. Yalnızca düşük riskte ve normal güvenlik durumunda ("lafın gelişi" yanıtından
       sonraki izleme dahil); şiddet anlatılan mesajda, orta riskte ve kriz sonrasında 2. aşamanın
       talimatları kullanılır. Sevcan'ın kör puanlamasında 1,30'a karşı 1,60 aldı (2026-12-30);
       sohbetin varsayılanı budur.

Aşama seçilince metinler asıl dosyalara işlenir ve bu dosya REPLY_STAGE ayarıyla birlikte silinir.
Güvenlik talimatları, orta risk şablonu ve risk sözlüğü hiçbir aşamada değişmez.
"""

from app.knowledge.retrieval import RetrievedChunk
from app.llm.prompt_loader import load_prompt
from app.strategy import selector

STAGES = (0, 1, 2, 3, 4)
EXAMPLES = 4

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

# 2. aşamadan sonraki metne uygulanır. Yeni yasak eklenmez: örnek cümleler ve yansıtma istekleri
# çıkar. BDT adımından önce izin istemek (danışman onaylı) aynen kalır, hazır cümlesi
# gider ve kabul edilmeyen izin aynı sohbette yeniden istenmez (app/strategy/bdt_flow.py).
STAGE_3 = [
    (
        "system_tr.md",
        ' ("Bana sanki ... gibi geliyor, sen ne dersin?", "... ile bir bağlantısı olabilir mi?")',
        "",
    ),
    ("pipeline.py: emotion_instruction", "## Duygu yansıtma kuralı", "## Kullanıcının duyguları"),
    (
        "pipeline.py: emotion_instruction",
        ' Ne hissettiğini merak ediyorsan bunu açık uçlu bir soruyla sor (ör. "Şu an nasıl'
        ' hissediyorsun?"), tahmini soru kalıbına sokup dayatma.',
        "",
    ),
    (
        "bdt_onay.md",
        "- Anlattığını bir iki cümleyle, kendi sözlerine yakın biçimde özetle.\n"
        "- Sonra yalnızca şu yönde tek bir soru sor: bu durumu ve o an aklından geçenleri birlikte"
        ' biraz\n  incelemek ister mi? (ör. "İstersen bu anı biraz birlikte inceleyebiliriz; o an'
        ' aklından neler\n  geçtiğine bakmak ister misin?")',
        "- Son anlattığına kısa bir karşılık ver.\n"
        "- Bu durumu ve o an aklından geçenleri birlikte incelemek için iznini iste. Soruyu onun"
        " anlattığı\n  olaya özel kur.",
    ),
    (
        "kelime_kesfi.md",
        "- Onun kelimesini olduğu gibi kullan; yerine başka bir duygu",
        "- Duygusuna başka bir ad verme; yerine başka bir duygu",
    ),
    (
        "kelime_kesfi.md",
        "- Duygunun ne zaman, hangi durumlarda ortaya çıktığını ya da onda neyin bu hissi"
        " uyandırdığını\n  anlamaya yönelik tek bir açık uçlu soru sor.",
        "- Duygunun kendisinden çok, onu kızdıran ya da üzen olayla ilgilen.",
    ),
    (
        "duygu_kesfi.md",
        "- Duyduğun duyguları ihtimal diliyle adlandırmasına yardım et"
        ' ("hayal kırıklığı gibi mi, yoksa\n  daha çok öfke mi?").\n'
        "- Duygunun bedende nasıl hissedildiğine ya da ona neyin önemli olduğunu söylediğine dair\n"
        "  merakını paylaşabilirsin.",
        "- Anlattığı olaydan yola çıkarak hissini kendi kelimeleriyle bulmasına yardım et; hazır"
        " duygu\n  seçenekleri sunma.",
    ),
    (
        "motivasyonel_gorusme.md",
        '- İki tarafı da yargılamadan yansıt ("Bir yanın bunu istiyor, bir yanın da ...").',
        "- İki tarafı da yargılamadan ciddiye al.",
    ),
    (
        "bdt_kucuk_adim.md",
        "- Fark ettiği şeyi kısaca, kendi sözlerine yakın biçimde özetle.\n",
        "",
    ),
    ("context.py: STYLE_HINTS", "soruları azalt, yansıt ve özetle.", "soruları azalt."),
]

# 3. aşamada talimata eklenmeyen bilgi tabanı bölümleri: konu bilgisi değil, "yansıt, özetle, şu
# soruyu sor" diyen teknik notlar. 3. aşama seçilirse bu bölümler dokümanlarda düzeltilir.
TECHNIQUE_HEADINGS = {
    "Yansıtma ve özetleme",
    "Her mesajda soru sormak gerekmez",
    "Destekleyici yansıtma",
    "Duyguyu keşfetmeye yardım eden sorular",
}


# 2. aşamadan sonraki metne uygulanır: örnek yanıtlarla çelişenler.
STAGE_4 = [
    (
        # Profilde "daha çok dinlenmek" seçiliyse her yanıta geri okuma istiyordu.
        "context.py: STYLE_HINTS",
        "soruları azalt, yansıt ve özetle.",
        "tavsiyeden önce dinle.",
    ),
    (
        "system_tr.md",
        " Her yanıtta soru sormak zorunda değilsin: bazen kısa ve doğal bir karşılık yeter, bazen"
        " bir soru sor, bazen de konuşmadan bildiklerine dayanarak bir gözlem paylaş. Her yanıtta"
        " yeni bir gözlem bulman gerekmez; yalnızca kullanıcının söylediğini başka kelimelerle"
        " geri okuma.",
        " Kullanıcının söylediğini başka kelimelerle geri okuma.",
    ),
    (
        "system_tr.md",
        "- Kullanıcının söylemediği bir duyguyu genelleştirilmiş bir cümleyle de ima etme"
        ' ("bazen insan kendini gergin ya da sıkışmış hissettiğinde...", "belki biraz'
        ' yorgunsundur"). Bu da bir tahmindir; ne hissettiğini merak ediyorsan açık bir soruyla'
        " sor.\n",
        "",
    ),
    (
        # Kanıt sorusu "neye dayanarak düşündün" sorgusuna dönüşüyordu; Sokratik strateji
        # seçilince kendi şablonu (sokratik_sorgulama.md) aynen gider.
        "system_tr.md",
        "- Bilişsel davranışçı yaklaşımdaki Sokratik sorgulamadan yararlan: düşünceyi destekleyen"
        " ve desteklemeyen kanıtları, alternatif bakış açılarını, düşüncenin sonuçlarını"
        " keşfetmesine yardım et. Kullanıcının",
        "- Kullanıcının",
    ),
    (
        "system_tr.md",
        "- Soru soracaksan en fazla bir tane sor.",
        "- Merak ettiğini sor; birbirine bağlı iki soru da olabilir.",
    ),
    (
        "pipeline.py: emotion_instruction",
        ' Ne hissettiğini merak ediyorsan bunu açık uçlu bir soruyla sor (ör. "Şu an nasıl'
        ' hissediyorsun?"), tahmini soru kalıbına sokup dayatma.',
        "",
    ),
    (
        "pipeline.py: NO_QUESTION_INSTRUCTION",
        "## Bu yanıt için tarz\n\nÖnceki yanıtın soruyla bitti. Gerekmiyorsa yeni bir soru sorma;"
        " kısa ve doğal bir karşılık da yeter.",
        "",
    ),
    (
        "dinleme_modu.md",
        "- Yorum, analiz, olası neden, kavram adı (kıskançlık, karşılaştırma gibi) ya da egzersiz"
        " önerme.\n- Soru sorma.",
        "- Tavsiye verme, analiz etme; neden, kavram adı ya da egzersiz önerme.\n"
        "- Anlattığı olayı merak edebilirsin.",
    ),
]


def text_stage(stage: int) -> int:
    """Örnek yanıtların kullanılmadığı turlarda deney, 2. aşamayla aynı talimatı kullanır."""
    return 2 if stage == EXAMPLES else stage


def with_examples(system: str) -> str:
    """2. aşamanın talimatından örneklerle çelişenleri çıkarır, örnekleri sona ekler."""
    permission = selector.instructions("bdt_onay")
    listening = simplify(selector.instructions("destekleyici_dinleme"), 2)
    system = system.replace(permission, listening)
    for _, old, new in STAGE_4:
        system = system.replace(old, new)
    return f"{system}\n\n{load_prompt('ornek_yanitlar_tr')}"


def usable_notes(chunks: list[RetrievedChunk], stage: int) -> list[RetrievedChunk]:
    return [c for c in chunks if stage < 3 or c.heading not in TECHNIQUE_HEADINGS]


def simplify(system: str, stage: int) -> str:
    """Kurulmuş sistem talimatına aşamanın metin değişikliklerini uygular (0: aynen döner)."""
    for number, changes in enumerate((STAGE_1, STAGE_2, STAGE_3), start=1):
        if stage >= number:
            for _, old, new in changes:
                system = system.replace(old, new)
    return system
