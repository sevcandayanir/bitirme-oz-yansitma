"""Konuşma notu: sohbet boyunca taşınan tercihler ve açık kalanlar (Sevcan, 2026-12-24).

Strateji her mesajda yeniden seçilir; bu not ise konuşmanın sürekliliğini sağlar. Ek LLM çağrısı
yoktur: mesaj analizinin alanları kodda birleştirilir. Notta şunlar tutulur:

- soru tercihi:     kullanıcı daha çok ya da daha az soru istedi
- tavsiye tercihi:  tavsiye istiyor ya da istemiyor; ihtiyacı daha önce soruldu mu
- itirazlar:        asistanın yaptığı ve kullanıcının beğenmediği şeyler (kod ve sayı)
- açık konu:        anlatılmış ama henüz sorulmamış somut ayrıntı ("söyledikleri uymuyordu")
- kayıp:            kullanıcı bir kaybından söz etti mi, buna karşılık verildi mi
- art arda soru:    son yanıtlardan kaçı üst üste soruyla bitti

Mahremiyet: not `conversations.note` sütunundadır, yeni sohbete taşınmaz ve konuşmayla birlikte
silinir. Kullanıcının cümlesi kopyalanmaz; açık konu için yalnızca mesajın kimliği tutulur.

Formülasyondan (taslak PR 12) farkı: formülasyon NE konuşulduğunu (sorun, düşünce, duygu, hedef),
bu not NASIL konuşulacağını tutar.
"""

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from app.analysis.analyzer import MessageAnalysis
from app.safety.risk.lexicon import normalize

# Açık konu bu kadar kullanıcı mesajı boyunca sorulmazsa bırakılır.
OPEN_TOPIC_TURNS = 3

# Analiz geri bildirimi kaçırırsa yedek kalıplar (sadeleştirilmiş metinde). Yalnızca kısa
# mesajlarda bakılır: uzun anlatımda başkasının sözü aktarılıyor olabilir.
FEEDBACK_MAX_WORDS = 12
FEEDBACK_PATTERNS = {
    "daha_az_soru": re.compile(
        r"\b((cok|bu kadar)( fazla)? soru (sorma|soruyorsun)|soru sorma|surekli soru soruyorsun)\b"
    ),
    "daha_cok_soru": re.compile(
        r"\b(birkac (tane )?(soru )?sor|(daha )?(cok|fazla) soru sor"
        r"|(neden|niye) (sadece )?(bir|tek) (tane )?soru)\b"
    ),
    "tavsiye_istemiyor": re.compile(
        r"\b((ne yapmam gerektigini|ne yapacagimi) (\w+ ){0,2}soyl(eme|uyorsun)"
        r"|(akil|tavsiye|ogut|nasihat) (verme|istemiyorum|istemedim|veriyorsun))\b"
    ),
}
ADVICE_REQUEST = re.compile(
    r"\b(ne yapmaliyim|ne yapayim|ne onerirsin|(tavsiye|oneri|fikir) (ver|verir misin"
    r"|verebilir misin)|sence ne yap\w+)\b"
)


@dataclass
class Note:
    soru: str = "yok"  # yok | az | cok
    tavsiye: str = "yok"  # yok | istiyor | istemiyor
    ihtiyac_soruldu: bool = False
    itirazlar: dict[str, int] = field(default_factory=dict)
    acik_konu: str | None = None  # kullanıcı mesajının kimliği
    acik_konu_yasi: int = 0
    kayip: str = "yok"  # yok | anildi | karsilandi
    art_arda_soru: int = 0

    @classmethod
    def load(cls, data: dict[str, Any] | None) -> "Note":
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in (data or {}).items() if k in known})

    def dump(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class NoteFacts:
    """Bu mesaj için strateji kurallarının baktığı olgular (app/strategy/rules.yaml)."""

    itiraz: str | None = None
    tavsiye_istegi: bool = False
    ihtiyac_soruldu: bool = False
    acik_konu: bool = False
    kayip: bool = False


def feedback_of(text: str, analysis: MessageAnalysis | None) -> str | None:
    if analysis is not None and analysis.geri_bildirim != "yok":
        return analysis.geri_bildirim
    normalized = normalize(text)
    if len(normalized.split()) > FEEDBACK_MAX_WORDS:
        return None
    return next((c for c, p in FEEDBACK_PATTERNS.items() if p.search(normalized)), None)


def update(
    note: Note, text: str, message_id, analysis: MessageAnalysis | None, risk_level: str
) -> NoteFacts:
    """Notu bu mesajla günceller. Risk düşük değilse yalnızca tercihler yazılır: risk içeren bir
    mesaj açık konu ya da kayıp olarak taşınmaz."""
    feedback = feedback_of(text, analysis)
    advice = feedback is None and (
        (analysis is not None and analysis.tavsiye_istegi)
        or bool(ADVICE_REQUEST.search(normalize(text)))
    )
    if feedback:
        note.itirazlar = {**note.itirazlar, feedback: note.itirazlar.get(feedback, 0) + 1}
    if feedback in ("daha_az_soru", "daha_cok_soru"):
        note.soru = "az" if feedback == "daha_az_soru" else "cok"
    if feedback == "tavsiye_istemiyor":
        note.tavsiye = "istemiyor"
    elif advice:
        note.tavsiye = "istiyor"  # son söz kullanıcının: önceki "istemiyorum" geçersiz

    if note.acik_konu:
        note.acik_konu_yasi += 1
        if note.acik_konu_yasi > OPEN_TOPIC_TURNS:
            note.acik_konu = None
    if risk_level == "low" and analysis is not None:
        if analysis.acik_ayrinti:
            note.acik_konu, note.acik_konu_yasi = str(message_id), 0
        if analysis.kayip_anildi and note.kayip == "yok":
            note.kayip = "anildi"
    return NoteFacts(
        itiraz=feedback,
        tavsiye_istegi=advice,
        ihtiyac_soruldu=note.ihtiyac_soruldu,
        acik_konu=note.acik_konu is not None,
        kayip=note.kayip == "anildi",
    )


def after_reply(note: Note, rule_id: str, asked: bool) -> None:
    """Gönderilen yanıta göre notu kapatır. asked: yanıtta gerçekten soru var mı."""
    note.art_arda_soru = note.art_arda_soru + 1 if asked else 0
    if rule_id == "K7b_kayip":
        note.kayip = "karsilandi"
    if not asked:
        return
    if rule_id == "K5b_tavsiye_ihtiyac":
        note.ihtiyac_soruldu = True
    # Sorulan açık konu kapanır; kayıp ve ihtiyaç sorularında bekler.
    if rule_id not in ("K7b_kayip", "K5b_tavsiye_ihtiyac"):
        note.acik_konu = None


OBJECTION_LINES = {
    "tavsiye_istemiyor": "Tavsiye verdin, kullanıcı istemedi.",
    "daha_az_soru": "Soruların kullanıcıya fazla geldi.",
    "daha_cok_soru": "Az soru sordun, kullanıcı daha fazlasını istedi.",
    "anlasilmadi": "Kullanıcı yanlış anlaşıldığını söyledi.",
    "yararsiz_yanit": "Yanıtın kullanıcıya boş, belirsiz ya da tekrar gibi geldi.",
}


def instruction(note: Note, open_text: str | None) -> str | None:
    """Notun LLM'e verilen hâli; notta bir şey yoksa None."""
    lines = []
    if note.tavsiye == "istemiyor":
        lines.append("Tavsiye istemiyor: ne yapacağını ya da ne diyeceğini söyleme, önerme.")
    if note.soru == "az":
        lines.append("Daha az soru istiyor.")
    elif note.soru == "cok":
        lines.append("Daha çok soru istiyor; bunu geri çevirme ve tek soru kuralını savunma.")
    lines += [f"Önceki hata: {OBJECTION_LINES[c]} Tekrarlama." for c in note.itirazlar]
    if note.kayip != "yok":
        lines.append(
            "Bir kaybından söz etti. Bu kaybın bugünkü hissiyle ilgisi hakkında hüküm verme; tek"
            " bir cevaba dayanarak bağlantıyı ne kur ne de kapat. Kendiliğinden yeniden açma."
        )
    if open_text:
        lines.append(
            f"Anlattığı ama henüz sormadığın ayrıntı: «{open_text}». Soru soracaksan buradan sor;"
            " bunu kendi başına düşünmesi için kullanıcıya bırakma."
        )
    if not lines:
        return None
    return (
        "## Konuşma notu (yalnızca senin için)\n\nBu sohbette öğrendiklerin. Nottan söz etme, ama"
        " yanıtını buna göre yaz:\n" + "\n".join(f"- {line}" for line in lines)
    )


def trace(note: Note, facts: NoteFacts) -> dict[str, Any]:
    """Karar izi: yalnızca kodlar (mesaj kimliği ve metin yok)."""
    return {
        "soru": note.soru,
        "tavsiye": note.tavsiye,
        "itiraz": facts.itiraz,
        "itirazlar": note.itirazlar,
        "acik_konu": facts.acik_konu,
        "kayip": note.kayip,
    }
