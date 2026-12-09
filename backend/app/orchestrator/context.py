"""Kullanıcının kendi paylaştığı profil bilgisini LLM talimatına eklenecek metne çevirir.

Yalnızca kullanıcının doldurduğu alanlar eklenir. Bilgiler tanı ya da kesin yargı için değil,
yanıtı kişinin durumuna uygun kılmak içindir.
"""

from app.users.models import Profile

LABELS = {
    "age_range": "Yaş aralığı",
    "marital_status": "Medeni durum",
    "education_occupation": "Eğitim / meslek",
    "life_conditions": "Yaşam koşulları",
    "important_events": "Önemli yaşam olayları",
    "stated_concerns": "Buraya gelme nedeni",
    "goals": "Buradan beklentisi",
}

STYLE_HINTS = {
    "dinleme": "Daha çok dinlenmek istediğini söyledi: soruları azalt, yansıt ve özetle.",
    "soru": "Düşünmeye davet eden soruları sevdiğini söyledi.",
}

TRUSTED_HINTS = {
    "hayir": "Hayatında güvendiği biri olmadığını söyledi: destek önerirken bir uzmanı öne çıkar.",
    "evet": "Hayatında güvendiği biri olduğunu söyledi.",
}


def profile_context(profile: Profile | None) -> str | None:
    if profile is None:
        return None
    lines = [
        f"- {label}: {value}" for key, label in LABELS.items() if (value := getattr(profile, key))
    ]
    if hint := STYLE_HINTS.get(profile.preferred_style or ""):
        lines.append(f"- {hint}")
    if hint := TRUSTED_HINTS.get(profile.has_trusted_person or ""):
        lines.append(f"- {hint}")
    if not lines:
        return None
    return "\n".join(
        [
            "## Kullanıcının kendisi hakkında paylaştıkları",
            "Bu bilgileri yanıtını kişiye uygun kılmak için doğal biçimde dikkate al. Her yanıtta"
            " tekrar etme; bunlardan yola çıkarak tanı koyma ya da kesin yargıya varma.",
            "Hassas bilgileri (kayıp, ölüm, sağlık, ilişki ve aile olayları) kullanıcı o konuyu"
            " bu konuşmada kendisi açmadıkça gündeme getirme ve mesajını bunlara bağlama.",
            *lines,
        ]
    )
