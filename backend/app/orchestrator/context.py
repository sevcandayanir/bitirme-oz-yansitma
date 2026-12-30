"""Kullanıcının kendi paylaştığı profil bilgisini LLM talimatına eklenecek metne çevirir.

Yalnızca kullanıcının doldurduğu alanlar eklenir. Bilgiler tanı ya da kesin yargı için değil,
yanıtı kişinin durumuna uygun kılmak içindir.
"""

from app.core.db import utc_now
from app.users.models import Profile

LABELS = {
    "age_range": "Yaş aralığı",
    "marital_status": "Medeni durum",
    "education_occupation": "Eğitim / meslek",
    "life_conditions": "Yaşam koşulları",
    "stated_concerns": "Buraya gelme nedeni",
    "goals": "Buradan beklentisi",
}

STYLE_HINTS = {
    "dinleme": "Daha çok dinlenmek istediğini söyledi: soruları azalt, yansıt ve özetle.",
    "soru": "Düşünmeye davet eden soruları sevdiğini söyledi.",
}

TRUSTED_HINTS = {
    "hayir": (
        "Kayıt formunda hayatında güvendiği biri olmadığını işaretledi: destek önerirken bir"
        " uzmanı öne çıkar."
    ),
    # A2 (Sevcan, 2026-12-16): model formdaki bilgiyi konuşmada söylenmiş gibi kullanıp
    # "güvendiğin o kişi" dedi ve kullanıcı bunu eski sevgilisi sandı.
    "evet": (
        "Kayıt formunda hayatında güvendiği biri olduğunu işaretledi; kim olduğu bilinmiyor."
        ' "Güvendiğin o kişi" gibi belirli birini kastetme; gerekirse "hayatında güvendiğin'
        ' biri var mı?" diye genel sor.'
    ),
}


# Seçmeli tanışma soruları. Modele yalnızca seçilen şık gider; puan, tip ya da yorum üretilmez ve
# şıklar talimata çevrilmez (yeni sohbet kuralı eklememek için).
TEST_ANSWERS = {
    "test_hard_day": (
        "Zor bir günün sonunda ilk istediği",
        {
            "yalniz": "biraz yalnız kalmak",
            "konusmak": "biriyle konuşmak",
            "oyalanmak": "kafasını dağıtacak bir şey yapmak",
            "hareket": "dışarı çıkmak, hareket etmek",
        },
    ),
    "test_stuck": (
        "Aklına bir şey takıldığında",
        {
            "dusunmek": "uzun uzun düşünür",
            "cozmek": "hemen çözmeye çalışır",
            "ara_vermek": "bir süre kenara koyar",
            "danismak": "birine danışır",
        },
    ),
    "test_deciding": (
        "Karar verirken en çok güvendiği",
        {
            "mantik": "artıları ve eksileri tartmak",
            "ic_ses": "içinden gelen ses",
            "yakinlar": "yakınlarının fikri",
            "zaman": "zamana bırakmak",
        },
    ),
    "test_sharing": (
        "Duygularını anlatmak",
        {
            "kolay": "ona kolay geliyor",
            "konuya_gore": "konuya göre değişiyor",
            "zor": "ona zor geliyor",
            "yazarak": "yazınca daha kolay geliyor",
        },
    ),
    "test_explaining": (
        "Bir şey anlatılırken sevdiği",
        {"kisa": "kısa ve net", "ornekli": "örneklerle", "ayrintili": "ayrıntılı"},
    ),
}


def event_line(profile: Profile) -> str | None:
    """Yakın dönem olayı eskir: ne kadar önce yazıldığı modele de söylenir."""
    if not profile.important_events:
        return None
    if profile.important_events_at is None:
        age = "ne zaman yazdığı bilinmiyor"
    else:
        days = (utc_now() - profile.important_events_at).days
        age = f"{days} gün önce yazdı" if days else "bugün yazdı"
    return (
        f"- Yakın dönemde yaşadığı bir olay ({age}; hâlâ sürdüğünü varsayma):"
        f" {profile.important_events}"
    )


def short_test_lines(profile: Profile) -> list[str]:
    lines = [
        f"- {label}: {answers[value]}"
        for key, (label, answers) in TEST_ANSWERS.items()
        if (value := getattr(profile, key)) in answers
    ]
    if lines:
        lines.append(
            "- Yukarıdaki seçmeli yanıtlar genel tercihlerdir; kişilik tipi gibi yorumlama."
            " Bu konuşmada söylediği farklıysa söylediğini esas al."
        )
    return lines


def profile_context(profile: Profile | None) -> str | None:
    if profile is None:
        return None
    lines = [
        f"- {label}: {value}" for key, label in LABELS.items() if (value := getattr(profile, key))
    ]
    if event := event_line(profile):
        lines.append(event)
    lines += short_test_lines(profile)
    if hint := STYLE_HINTS.get(profile.preferred_style or ""):
        lines.append(f"- {hint}")
    if hint := TRUSTED_HINTS.get(profile.has_trusted_person or ""):
        lines.append(f"- {hint}")
    if not lines:
        return None
    return "\n".join(
        [
            "## Kullanıcının kayıt formunda paylaştıkları",
            "Bu bilgileri yanıtını kişiye uygun kılmak için doğal biçimde dikkate al. Her yanıtta"
            " tekrar etme; bunlardan yola çıkarak tanı koyma ya da kesin yargıya varma.",
            "Hassas bilgileri (kayıp, ölüm, sağlık, ilişki ve aile olayları) kullanıcı o konuyu"
            " bu konuşmada kendisi açmadıkça gündeme getirme ve mesajını bunlara bağlama.",
            "Bu bilgiler kayıt sırasında doldurulan formdan gelir; kullanıcı bunları bu konuşmada"
            ' söylemedi. "Bahsettin", "söylemiştin" deme ve formdaki bilgiyi konuşmada anlatılan'
            " birine ya da olaya (ör. sevgili, aile) bağlama.",
            *lines,
        ]
    )
