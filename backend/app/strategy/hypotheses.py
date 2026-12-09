"""Konuşma boyunca hipotez takibi ve denetim kaydı.

Kurallar (Sevcan'ın kararları, 2026-12-09):
- Analiz bir mekanizma önerirse "dogrulanmamis" hipotez olarak, dayanak mesajıyla kaydedilir.
- **Doğrulama deterministiktir**: yanıt bir hipotezi adıyla doğrulatmak için soru sorduysa
  (asked_message_id) yalnızca o hipotez, yalnızca bir sonraki kullanıcı mesajında ve yalnızca
  açık bir kabulle ("evet, kıskanıyorum") doğrulanır. "Bilmem", "olabilir" gibi belirsiz kabul
  doğrulama sayılmaz. Davranışı ya da niyeti anlatmak da doğrulama değildir.
- **Ret her durumu ezer**: kullanıcının açıkça reddettiği hipotez (doğrulanmış olsa bile)
  "reddedildi" olur ve bir daha strateji kanıtı sayılmaz. Ret yalnızca o hipotezi etkiler;
  kıskançlık ile haset gibi yakın hipotezler ayrı kalır.
- Her öneri, soru, cevap ve durum değişikliği `hypothesis_events` tablosuna yazılır.

- **Ret turunda yeni tahmin yok** (E3): kullanıcı bu mesajda bir hipotezi reddettiyse analizin
  bu mesajdaki mekanizma önerileri kaydedilmez; reddedilenin yerine yeni bir tahmin konmaz.

Kanıt merdiveni (strateji seçimi için): bir hipotez yalnızca şu dayanaklardan biri varsa kanıt
sayılır: kullanıcı doğruladı > kullanıcının söylediği bir duygu onu destekliyor. Sistemin kendi
tahminini tekrar etmesi hiçbir koşulda kanıt değildir (E2, Sevcan 2026-12-09). Dayanağı olmayan
hipotez "gözlem"dir: kaydedilir, doğrulatılabilir ama strateji seçtirmez.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.analyzer import MessageAnalysis
from app.strategy.models import Hypothesis, HypothesisEvent

# Kullanıcının söylediği hangi duygu hangi mekanizmayı destekler.
SUPPORTING_EMOTIONS = {
    "kiskanclik": {"kiskanclik"},
    "haset": {"haset"},
    "sosyal_karsilastirma": {"yetersizlik"},
    "oz_deger_tehdidi": {"yetersizlik"},
    "rekabet": set(),
    "oz_suclama": {"sucluluk", "utanc"},
    "birikmis_kizginlik": {"ofke"},
}
BASIS_LABELS = {
    "dogrulandi": "kullanıcı doğruladı",
    "ifade_edilen_duygu": "kullanıcının söylediği duygu destekliyor",
}


@dataclass(frozen=True)
class Evidence:
    """Bir hipotezin bu turdaki durumu. `basis` None ise yalnızca gözlemdir (kanıt değil)."""

    mechanism: str
    status: str  # dogrulanmamis | dogrulandi
    origin: str  # bu_mesaj | onceki_tur
    basis: str | None = None


def log(
    db: Session,
    hypothesis: Hypothesis,
    event: str,
    message_id=None,
    *,
    answer: str | None = None,
    from_status: str | None = None,
    to_status: str | None = None,
    related_message_id=None,
) -> None:
    db.add(
        HypothesisEvent(
            hypothesis_id=hypothesis.id,
            event=event,
            answer=answer,
            from_status=from_status,
            to_status=to_status,
            message_id=message_id,
            related_message_id=related_message_id,
        )
    )


def set_status(db: Session, hypothesis: Hypothesis, status: str, message_id, event: str, **kw):
    old = hypothesis.status
    hypothesis.status, hypothesis.status_message_id = status, message_id
    log(db, hypothesis, event, message_id, from_status=old, to_status=status, **kw)


def all_for(db: Session, conversation_id) -> dict[str, Hypothesis]:
    rows = db.scalars(
        select(Hypothesis)
        .where(Hypothesis.conversation_id == conversation_id)
        .order_by(Hypothesis.created_at)
    ).all()
    return {h.mechanism: h for h in rows}


def active(db: Session, conversation_id, recent_message_ids: list[uuid.UUID]) -> list[Hypothesis]:
    """Reddedilmemiş ve hâlâ geçerli hipotezler (doğrulanmış ya da yakın zamanda önerilmiş)."""
    recent = set(recent_message_ids)
    return [
        h
        for h in all_for(db, conversation_id).values()
        if h.status == "dogrulandi"
        or (h.status == "dogrulanmamis" and h.source_message_id in recent)
    ]


def asked_hypothesis(db: Session, conversation_id, last_assistant_id) -> Hypothesis | None:
    """Son asistan yanıtının doğrulatmak için sorduğu hipotez."""
    if last_assistant_id is None:
        return None
    return db.scalar(
        select(Hypothesis).where(
            Hypothesis.conversation_id == conversation_id,
            Hypothesis.asked_message_id == last_assistant_id,
        )
    )


def update(
    db: Session,
    conversation_id,
    user_message_id: uuid.UUID,
    analysis: MessageAnalysis | None,
    asked: Hypothesis | None,
) -> dict:
    """Analizin sonucunu hipotez tablosuna işler; karar izi için özet döndürür."""
    existing = all_for(db, conversation_id)
    summary: dict[str, list] = {
        "new": [],
        "confirmed": [],
        "rejected": [],
        "uncertain": [],
        "ignored": [],
    }
    if analysis is None:
        return summary

    # 1. Sorulan hipoteze cevap (soru-cevap ilişkisi denetim kaydına yazılır)
    answer = analysis.sorulan_hipotez_cevabi
    if asked is not None:
        related = asked.asked_message_id
        if answer == "acik_kabul" and asked.status == "dogrulanmamis":
            set_status(
                db,
                asked,
                "dogrulandi",
                user_message_id,
                "cevap",
                answer=answer,
                related_message_id=related,
            )
            summary["confirmed"].append(asked.mechanism)
        elif answer == "ret" and asked.status != "reddedildi":
            set_status(
                db,
                asked,
                "reddedildi",
                user_message_id,
                "cevap",
                answer=answer,
                related_message_id=related,
            )
            summary["rejected"].append(asked.mechanism)
        else:
            log(db, asked, "cevap", user_message_id, answer=answer, related_message_id=related)
            if answer == "belirsiz_kabul":
                summary["uncertain"].append(asked.mechanism)
        asked.asked_message_id = None  # her soru yalnızca bir kez cevaplanır
    elif answer != "yanit_yok":
        summary["ignored"].append(f"{answer}: sorulan hipotez yokken")

    # 2. Kendiliğinden ret: her durumu ezer, yalnızca o hipotezi etkiler
    for mechanism in analysis.reddedilen_hipotezler:
        hypothesis = existing.get(mechanism)
        if hypothesis is None:
            summary["ignored"].append(f"ret: {mechanism} hiç önerilmemişti")
        elif hypothesis.status != "reddedildi":
            set_status(db, hypothesis, "reddedildi", user_message_id, "ret")
            summary["rejected"].append(mechanism)

    # 3. Yeni öneriler. Ret turunda reddedilenin yerine yeni tahmin konmaz (E3).
    if summary["rejected"]:
        for mechanism in analysis.olasi_mekanizmalar:
            hypothesis = existing.get(mechanism)
            if hypothesis is not None:
                log(db, hypothesis, "yok_sayildi", user_message_id)
            summary["ignored"].append(f"öneri: {mechanism} (ret turunda yeni tahmin kaydedilmez)")
        db.flush()
        return summary
    for mechanism in analysis.olasi_mekanizmalar:
        hypothesis = existing.get(mechanism)
        if hypothesis is None:
            hypothesis = Hypothesis(
                conversation_id=conversation_id,
                source_message_id=user_message_id,
                mechanism=mechanism,
                status="dogrulanmamis",
            )
            db.add(hypothesis)
            db.flush()
            log(db, hypothesis, "onerildi", user_message_id, to_status="dogrulanmamis")
            summary["new"].append(mechanism)
        elif hypothesis.status == "reddedildi":
            log(db, hypothesis, "yok_sayildi", user_message_id)
            summary["ignored"].append(f"öneri: {mechanism} kullanıcı tarafından reddedilmişti")
    db.flush()
    return summary


def evidence(
    db: Session,
    conversation_id,
    user_message_id: uuid.UUID,
    recent_message_ids: list[uuid.UUID],
    analysis: MessageAnalysis | None,
    rejection_turn: bool = False,
) -> list[Evidence]:
    """Bu turdaki aktif hipotezler ve kanıt dayanakları.

    rejection_turn: kullanıcı bu mesajda bir hipotezi reddetti; analizin bu mesajdaki önerileri
    hiçbir hipotezi yeniden etkinleştirmez.
    """
    stated = set(analysis.duygular) if analysis else set()
    proposed_now = set(analysis.olasi_mekanizmalar) if analysis and not rejection_turn else set()
    found = []
    current = active(db, conversation_id, [*recent_message_ids, user_message_id])
    # Pencerenin dışında kalmış ama bu mesajda yeniden önerilen hipotez de aktiftir.
    seen = {h.mechanism for h in current}
    current += [
        h
        for m, h in all_for(db, conversation_id).items()
        if m in proposed_now and m not in seen and h.status == "dogrulanmamis"
    ]
    for h in current:
        if h.status == "dogrulandi":
            basis = "dogrulandi"
        elif SUPPORTING_EMOTIONS.get(h.mechanism, set()) & stated:
            basis = "ifade_edilen_duygu"
        else:
            basis = None
        origin = "bu_mesaj" if h.source_message_id == user_message_id else "onceki_tur"
        found.append(Evidence(h.mechanism, h.status, origin, basis))
    return found


def was_asked(db: Session, hypothesis: Hypothesis | None) -> bool:
    """Bu hipotez daha önce kullanıcıya sorulmuş mu (soru olayı var mı)?"""
    if hypothesis is None:
        return False
    return (
        db.scalar(
            select(HypothesisEvent.id)
            .where(
                HypothesisEvent.hypothesis_id == hypothesis.id,
                HypothesisEvent.event == "soruldu",
            )
            .limit(1)
        )
        is not None
    )


def choose_target(db: Session, conversation_id, found: list[Evidence]) -> Evidence | None:
    """Doğrulatılacak tek hipotez: henüz sorulmamış ve doğrulanmamış; önce kanıtlı olanlar,
    sonra bu mesajda önerilenler."""
    existing = all_for(db, conversation_id)
    candidates = [
        e
        for e in found
        if e.status == "dogrulanmamis" and not was_asked(db, existing.get(e.mechanism))
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda e: (e.basis is not None, e.origin == "bu_mesaj"), reverse=True)
    return candidates[0]


def record_question(db: Session, conversation_id, mechanism: str, assistant_message_id) -> None:
    hypothesis = all_for(db, conversation_id)[mechanism]
    hypothesis.asked_message_id = assistant_message_id
    log(db, hypothesis, "soruldu", assistant_message_id)
