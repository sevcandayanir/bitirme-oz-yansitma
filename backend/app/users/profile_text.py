"""Kişinin kendi yanıtlarından kurulan, kendisine gösterilen okunur profil.

Metin kodla kurulur, model üretmez: yanıtlarda olmayan hiçbir şey eklenemez, kişilik tipi, puan ya
da tanı çıkmaz. Serbest yazılar tırnak içinde, değiştirilmeden gösterilir.
"""

from datetime import datetime, timedelta, timezone

from app.users.models import Profile
from app.users.schemas import ProfileSection

TURKEY = timezone(timedelta(hours=3))
MONTHS = ("Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık").split()

# Seçmeli yanıtların kişiye dönük cümleleri. Modele giden karşılıkları: orchestrator/context.py
SENTENCES = {
    "test_hard_day": {
        "yalniz": "Zor bir günün sonunda önce biraz yalnız kalmak istersin.",
        "konusmak": "Zor bir günün sonunda önce biriyle konuşmak istersin.",
        "oyalanmak": "Zor bir günün sonunda önce kafanı dağıtacak bir şey yapmak istersin.",
        "hareket": "Zor bir günün sonunda önce dışarı çıkıp hareket etmek istersin.",
    },
    "test_stuck": {
        "dusunmek": "Aklına bir şey takıldığında uzun uzun düşünürsün.",
        "cozmek": "Aklına bir şey takıldığında hemen çözmeye çalışırsın.",
        "ara_vermek": "Aklına bir şey takıldığında onu bir süre kenara koyarsın.",
        "danismak": "Aklına bir şey takıldığında birine danışırsın.",
    },
    "test_deciding": {
        "mantik": "Karar verirken en çok artıları ve eksileri tartmaya güvenirsin.",
        "ic_ses": "Karar verirken en çok içinden gelen sese güvenirsin.",
        "yakinlar": "Karar verirken en çok yakınlarının fikrine güvenirsin.",
        "zaman": "Karar verirken en çok zamana bırakmaya güvenirsin.",
    },
    "test_sharing": {
        "kolay": "Duygularını anlatmak sana kolay geliyor.",
        "konuya_gore": "Duygularını anlatmanın kolaylığı konuya göre değişiyor.",
        "zor": "Duygularını anlatmak sana zor geliyor.",
        "yazarak": "Duygularını yazınca daha kolay anlatıyorsun.",
    },
    "test_explaining": {
        "kisa": "Bir şey anlatılırken kısa ve net olmasını seversin.",
        "ornekli": "Bir şey anlatılırken örnek verilmesini seversin.",
        "ayrintili": "Bir şey anlatılırken ayrıntıya girilmesini seversin.",
    },
    "preferred_style": {
        "soru": "Konuşurken düşündüren sorular sana iyi geliyor.",
        "karisik": "Konuşurken soru sorulup sorulmaması senin için fark etmiyor.",
    },
    "has_trusted_person": {
        "evet": "Zor anlarda güvendiğin biri var.",
        "hayir": "Zor anlarda güvendiğin biri olmadığını söyledin.",
        "emin_degilim": "Zor anlarda güvendiğin biri olup olmadığından emin değilsin.",
    },
}


def _date(value: datetime) -> str:
    local = value.astimezone(TURKEY)
    return f"{local.day} {MONTHS[local.month - 1]} {local.year}"


def _quoted(label: str, value: str | None) -> str | None:
    return f"{label}: “{value}”" if value else None


def _sentences(profile: Profile, *fields: str) -> list[str | None]:
    return [SENTENCES[field].get(getattr(profile, field) or "") for field in fields]


def profile_sections(profile: Profile | None) -> list[ProfileSection]:
    if profile is None:
        return []
    event = "Yakın dönemde yaşadığın bir olay"
    if profile.important_events_at:
        event += f" ({_date(profile.important_events_at)} tarihinde yazdın)"
    age = f"{profile.age_range} yaş aralığındasın." if profile.age_range else None
    sections = [
        (
            "gelis",
            [
                _quoted("Seni buraya getiren", profile.stated_concerns),
                _quoted("Buradan beklentin", profile.goals),
            ],
        ),
        (
            "simdi",
            [
                _quoted(event, profile.important_events),
                _quoted("Yaşam koşulların", profile.life_conditions),
            ],
        ),
        (
            "temel",
            [
                age,
                _quoted("Medeni durumun", profile.marital_status),
                _quoted("Eğitimin ya da mesleğin", profile.education_occupation),
            ],
        ),
        (
            "gunluk",
            _sentences(profile, "test_hard_day", "test_stuck", "test_deciding", "test_sharing"),
        ),
        (
            "konusma",
            _sentences(profile, "test_explaining", "preferred_style", "has_trusted_person"),
        ),
    ]
    return [
        ProfileSection(key=key, lines=filled)
        for key, lines in sections
        if (filled := [line for line in lines if line])
    ]
