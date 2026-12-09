"""Konuşma boyunca hipotez takibi.

Kurallar (Sevcan'ın revizyonu, 2026-12-09):
- Analiz bir mekanizma önerirse "dogrulanmamis" hipotez olarak, dayanak mesajıyla kaydedilir.
- Kullanıcı sonraki bir mesajda açıkça doğrularsa "dogrulandi", reddederse "reddedildi" olur.
  Reddedilen hipotez bir daha kanıt sayılmaz (son söz kullanıcının).
- Strateji seçicide kanıt olarak: doğrulanmış hipotezler konuşma boyunca, doğrulanmamışlar
  yalnızca dayanak mesajı son N kullanıcı mesajı içindeyse kullanılır.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.analyzer import MessageAnalysis
from app.strategy.models import Hypothesis


@dataclass(frozen=True)
class Evidence:
    """Bir mekanizmanın strateji seçimine kanıt olarak girişi."""

    mechanism: str
    status: str  # dogrulanmamis | dogrulandi
    origin: str  # bu_mesaj | onceki_tur


def active(db: Session, conversation_id, recent_message_ids: list[uuid.UUID]) -> list[Hypothesis]:
    """Reddedilmemiş ve hâlâ geçerli hipotezler (doğrulanmış ya da yakın zamanda önerilmiş)."""
    rows = db.scalars(
        select(Hypothesis)
        .where(Hypothesis.conversation_id == conversation_id, Hypothesis.status != "reddedildi")
        .order_by(Hypothesis.created_at)
    ).all()
    recent = set(recent_message_ids)
    return [h for h in rows if h.status == "dogrulandi" or h.source_message_id in recent]


def update(
    db: Session,
    conversation_id,
    user_message_id: uuid.UUID,
    analysis: MessageAnalysis | None,
    previous: list[Hypothesis],
) -> dict:
    """Analizin sonucunu hipotez tablosuna işler ve karar izi için özet döndürür."""
    existing = {
        h.mechanism: h
        for h in db.scalars(
            select(Hypothesis).where(Hypothesis.conversation_id == conversation_id)
        ).all()
    }
    summary = {
        "new": [],
        "confirmed": [],
        "rejected": [],
        # Daha önce reddedilmiş olanlar: yeniden önerilse de kanıt sayılmaz.
        "previously_rejected": sorted(m for m, h in existing.items() if h.status == "reddedildi"),
    }
    if analysis is None:
        return summary
    open_ids = {h.mechanism for h in previous if h.status == "dogrulanmamis"}
    for mechanism, status, key in (
        *((m, "dogrulandi", "confirmed") for m in analysis.dogrulanan_hipotezler),
        *((m, "reddedildi", "rejected") for m in analysis.reddedilen_hipotezler),
    ):
        hypothesis = existing.get(mechanism)
        # Yalnızca kullanıcıya açık olan hipotezin durumu değişir.
        if hypothesis and mechanism in open_ids and hypothesis.status != status:
            hypothesis.status, hypothesis.status_message_id = status, user_message_id
            summary[key].append(mechanism)
    for mechanism in analysis.olasi_mekanizmalar:
        if mechanism not in existing:
            db.add(
                Hypothesis(
                    conversation_id=conversation_id,
                    source_message_id=user_message_id,
                    mechanism=mechanism,
                )
            )
            summary["new"].append(mechanism)
    db.flush()
    return summary


def evidence(
    analysis: MessageAnalysis | None, previous: list[Hypothesis], summary: dict
) -> list[Evidence]:
    """Strateji seçicinin kullanacağı mekanizma kanıtları (reddedilenler hariç)."""
    rejected = set(summary["rejected"]) | set(summary["previously_rejected"])
    confirmed = set(summary["confirmed"])
    found: dict[str, Evidence] = {}
    for h in previous:
        if h.mechanism in rejected:
            continue
        status = "dogrulandi" if h.mechanism in confirmed else h.status
        found[h.mechanism] = Evidence(h.mechanism, status, "onceki_tur")
    for mechanism in analysis.olasi_mekanizmalar if analysis else []:
        if mechanism not in found and mechanism not in rejected:
            found[mechanism] = Evidence(mechanism, "dogrulanmamis", "bu_mesaj")
    return list(found.values())
