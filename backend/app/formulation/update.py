"""Vaka formülasyonunun her turda güncellenmesi (F1, gözlem modu).

Ek LLM çağrısı yoktur: mesaj analizinin alanları (app/analysis/analyzer.py) kodda birleştirilir.
F1'de formülasyon yanıtı değiştirmez; yalnızca karar izine yazılır ve demo panelinde görünür.

Kurallar (plan: "Vaka formülasyonu katmanı planı", 2026-12-21):

1. Risk düşük değilse, dinleme modu açıksa, analiz yoksa ya da konu asistanın kendisiyse
   formülasyon değişmez. Risk içeren mesaj hiçbir öğeye dayanak olamaz.
2. Yalnızca kullanıcının söylediği alanlar yazılır: durum, otomatik düşünce, söylenen duygular
   (duygu denetiminden, E1, geçmiş hâliyle) ve davranış. Tahmin edilen duygu yazılmaz.
3. Sorunlar mesajın konusuna göre tutulur. Yeni bir konuda somut bir durum anlatılınca yeni sorun
   "önerildi" olarak eklenir (en fazla 3 açık sorun). İlk sorun etkin olur; etkin sorun ancak
   kullanıcı daha önce açılmış başka bir konuya dönerse değişir.
4. Döngü alanları mesajın konusundaki sorunun taslak döngüsüne yazılır. Dolu alanın üzerine
   yazılmaz; yeni bir durum anlatılırsa yeni bir örnek döngü açılır (sorun başına en fazla 5).
5. Kullanıcının kendi söylediği hedef, ilgili soruna "önerildi" olarak bağlanır (en fazla 2).
6. Reddedilen sorun bir daha önerilmez (ret F2'deki özet ve onay turuyla gelir).
7. Tanı ya da hastalık adı, ölçek dili ve kişilik etiketi içeren metin hiçbir öğeye yazılmaz;
   izde "reddedildi: tanı etiketi" (ya da kişilik etiketi) olarak görünür.

Mahremiyet: öğe metinleri konuşmanın kendi tablolarında durur (konuşma silinince silinir). Karar
izine metinler yalnızca demo modunda yazılır; aksi hâlde yalnızca durumlar ve sayılar tutulur.
"""

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.analyzer import MessageAnalysis
from app.formulation.models import TEXT_LIMIT, Formulation, FormulationItem

MAX_OPEN_PROBLEMS = 3
MAX_CYCLES = 5
MAX_GOALS = 2
MAX_EMOTIONS = 3
CYCLE_FIELDS = ("durum", "dusunce", "duygular", "davranis")
OPEN_PROBLEM = ("onerildi", "onaylandi")

# Tanı, hastalık adı ve ölçek dili (app/memory/summary.py'deki FORBIDDEN deseniyle aynı yaklaşım).
DIAGNOSIS = re.compile(
    r"(depresyon|anksiyete|bozuklu[ğgk]|obsesif|kompulsif|\bokb\b|\btssb\b|travma sonras[ıi]"
    r"|\bdehb\b|dikkat eksikli|hiperaktivite|bipolar|\bmanik\b|[şs]izofren|psikoz|sendrom"
    r"|te[şs]his|tan[ıi]s[ıi]\b|tan[ıi] kon|klinik|[şs]iddet derece|\bpuan)",
    re.IGNORECASE,
)
# Kişilik yorumu: davranış etiketleri yalnızca gözlemseldir.
PERSONALITY = re.compile(
    r"(m[üu]kemmeliyet[çc]i|ka[çc][ıi]ngan|narsis|bencil biri|zay[ıi]f karakter|ki[şs]ili[ğg]i)",
    re.IGNORECASE,
)


def blocked_reason(text: str) -> str | None:
    if DIAGNOSIS.search(text):
        return "tanı etiketi"
    if PERSONALITY.search(text):
        return "kişilik etiketi"
    return None


def clip(text: str | None) -> str | None:
    if text is None:
        return None
    text = " ".join(text.split())
    return text[:TEXT_LIMIT] or None


def same_text(a: str | None, b: str | None) -> bool:
    return (a or "").strip().casefold() == (b or "").strip().casefold()


class _Turn:
    """Bir turun değişiklik listesi."""

    def __init__(self) -> None:
        self.changes: list[dict[str, Any]] = []

    def add(self, kind: str, action: str, reason: str, **extra: Any) -> None:
        change = {"kind": kind, "action": action, "reason": reason}
        change.update({k: v for k, v in extra.items() if v is not None})
        self.changes.append(change)

    def clean(self, kind: str, field: str, text: str | None) -> str | None:
        """Metni kısaltır; tanı ya da kişilik etiketi varsa yazmaz ve izde reddedildi der."""
        text = clip(text)
        if text is None:
            return None
        reason = blocked_reason(text)
        if reason:
            self.add(kind, "reddedildi", reason, field=field)
            return None
        return text


def items_for(db: Session, conversation_id) -> list[FormulationItem]:
    return list(
        db.scalars(
            select(FormulationItem)
            .where(FormulationItem.conversation_id == conversation_id)
            .order_by(FormulationItem.created_at, FormulationItem.id)
        ).all()
    )


def formulation_for(db: Session, conversation_id) -> Formulation | None:
    return db.scalar(select(Formulation).where(Formulation.conversation_id == conversation_id))


def stated_cycle_fields(turn: _Turn, analysis: MessageAnalysis) -> dict[str, Any]:
    """Bu mesajda kullanıcının söylediği döngü alanları (tahmin yok)."""
    fields: dict[str, Any] = {}
    for name, value in (
        ("durum", analysis.durum),
        ("dusunce", analysis.otomatik_dusunce),
        ("davranis", analysis.davranis),
    ):
        cleaned = turn.clean("dongu", name, value)
        if cleaned:
            fields[name] = cleaned
    emotions = [e for e in analysis.duygular if e != "belirsiz"][:MAX_EMOTIONS]
    if emotions:
        fields["duygular"] = emotions
    if analysis.davranis_turu != "yok" and fields.get("davranis"):
        fields["davranis_turu"] = analysis.davranis_turu
    return fields


def _problem_for_topic(
    db: Session,
    turn: _Turn,
    conversation_id,
    message_id,
    analysis: MessageAnalysis,
    situation: str | None,
    problems: list[FormulationItem],
) -> tuple[FormulationItem | None, bool]:
    """Mesajın konusundaki sorun; gerekirse yeni sorun önerir. (sorun, bu turda mı açıldı)"""
    match = next((p for p in problems if (p.fields or {}).get("konu") == analysis.konu), None)
    if match is not None:
        if match.status not in OPEN_PROBLEM:
            turn.add("sorun", "atlandi", "reddedilen ya da kapanan sorun yeniden önerilmez")
            return None, False
        if analysis.pratik_sorun and not match.fields.get("pratik_sorun"):
            match.fields = {**match.fields, "pratik_sorun": True}
            match.status_message_id = message_id
        return match, False

    if situation is None:
        return None, False
    if sum(p.status in OPEN_PROBLEM for p in problems) >= MAX_OPEN_PROBLEMS:
        turn.add("sorun", "atlandi", f"en fazla {MAX_OPEN_PROBLEMS} açık sorun")
        return None, False
    problem = FormulationItem(
        conversation_id=conversation_id,
        kind="sorun",
        text=situation,
        fields={"konu": analysis.konu, "pratik_sorun": analysis.pratik_sorun},
        status="onerildi",
        source_message_id=message_id,
    )
    db.add(problem)
    db.flush()
    problems.append(problem)
    turn.add("sorun", "eklendi", "yeni konuda somut bir durum anlatıldı", status="onerildi")
    return problem, True


def _update_cycle(
    db: Session,
    turn: _Turn,
    conversation_id,
    message_id,
    problem: FormulationItem,
    cycles: list[FormulationItem],
    stated: dict[str, Any],
) -> None:
    if not any(stated.get(f) for f in CYCLE_FIELDS):
        return
    draft = next((c for c in reversed(cycles) if c.status == "taslak"), None)
    new_example = (
        draft is not None
        and bool(draft.fields.get("durum"))
        and bool(stated.get("durum"))
        and not same_text(draft.fields["durum"], stated["durum"])
    )
    if draft is None or new_example:
        if len(cycles) >= MAX_CYCLES:
            turn.add("dongu", "atlandi", f"sorun başına en fazla {MAX_CYCLES} örnek")
            return
        db.add(
            FormulationItem(
                conversation_id=conversation_id,
                kind="dongu",
                problem_id=problem.id,
                fields=stated,
                status="taslak",
                source_message_id=message_id,
            )
        )
        reason = "yeni bir durum anlatıldı; yeni örnek" if new_example else "ilk örnek"
        turn.add("dongu", "eklendi", reason, fields=sorted(k for k in stated if k in CYCLE_FIELDS))
        return

    merged = dict(draft.fields)
    filled: list[str] = []
    for name in CYCLE_FIELDS:
        value = stated.get(name)
        if not value:
            continue
        if name == "duygular":
            union = list(dict.fromkeys([*merged.get("duygular", []), *value]))[:MAX_EMOTIONS]
            if union != merged.get("duygular", []):
                merged["duygular"] = union
                filled.append(name)
        elif not merged.get(name):
            merged[name] = value
            filled.append(name)
    if "davranis_turu" in stated and not merged.get("davranis_turu"):
        merged["davranis_turu"] = stated["davranis_turu"]
    if filled:
        draft.fields = merged
        draft.status_message_id = message_id
        turn.add("dongu", "guncellendi", "eksik parça söylendi", fields=filled)


def _add_goal(
    db: Session,
    turn: _Turn,
    conversation_id,
    message_id,
    problem: FormulationItem | None,
    goals: list[FormulationItem],
    analysis: MessageAnalysis,
) -> None:
    text = turn.clean("hedef", "hedef_ifadesi", analysis.hedef_ifadesi)
    if text is None:
        return
    if problem is None:
        turn.add("hedef", "atlandi", "bağlanacak sorun yok")
        return
    if any(same_text(g.text, text) for g in goals):
        return
    if len(goals) >= MAX_GOALS:
        turn.add("hedef", "atlandi", f"sorun başına en fazla {MAX_GOALS} hedef")
        return
    db.add(
        FormulationItem(
            conversation_id=conversation_id,
            kind="hedef",
            problem_id=problem.id,
            text=text,
            fields={},
            status="onerildi",
            source_message_id=message_id,
        )
    )
    turn.add("hedef", "eklendi", "kullanıcı neyin farklı olmasını istediğini söyledi")


def stop_reason(
    analysis: MessageAnalysis | None, risk_level: str, listening_mode: bool
) -> str | None:
    if analysis is None:
        return "analiz yok"
    if risk_level != "low":
        return "risk düşük değil; bu mesaj formülasyona dayanak olmaz"
    if listening_mode:
        return "dinleme modu açık"
    if analysis.konu == "asistan_hakkinda":
        return "konu asistanın kendisi"
    return None


def update(
    db: Session,
    conversation_id,
    message_id,
    analysis: MessageAnalysis | None,
    risk_level: str,
    listening_mode: bool,
    include_text: bool = False,
) -> dict[str, Any]:
    """Formülasyonu bu turun analiziyle günceller; karar izi için özet döndürür."""
    turn = _Turn()
    reason = stop_reason(analysis, risk_level, listening_mode)
    if reason is None and analysis is not None:
        items = items_for(db, conversation_id)
        problems = [i for i in items if i.kind == "sorun"]
        stated = stated_cycle_fields(turn, analysis)
        problem, created = _problem_for_topic(
            db, turn, conversation_id, message_id, analysis, stated.get("durum"), problems
        )
        formulation = formulation_for(db, conversation_id)
        if problem is not None:
            if formulation is None:
                formulation = Formulation(conversation_id=conversation_id)
                db.add(formulation)
            if formulation.active_problem_id is None:
                formulation.active_problem_id = problem.id
                turn.add("sorun", "etkin", "ilk sorun")
            elif formulation.active_problem_id != problem.id and not created:
                formulation.active_problem_id = problem.id
                turn.add("sorun", "etkin", "kullanıcı bu konuya döndü")
            cycles = [i for i in items if i.kind == "dongu" and i.problem_id == problem.id]
            _update_cycle(db, turn, conversation_id, message_id, problem, cycles, stated)
        elif any(stated.get(f) for f in CYCLE_FIELDS):
            turn.add("dongu", "atlandi", "bu konuda henüz bir durum anlatılmadı")
        goals = [
            i
            for i in items
            if i.kind == "hedef" and problem is not None and i.problem_id == problem.id
        ]
        _add_goal(db, turn, conversation_id, message_id, problem, goals, analysis)
        db.flush()
    return {
        "mode": "gozlem",
        "updated": any(c["action"] in {"eklendi", "guncellendi", "etkin"} for c in turn.changes),
        "reason": reason,
        "changes": turn.changes,
        "state": snapshot(db, conversation_id, include_text),
    }


def snapshot(db: Session, conversation_id, include_text: bool = False) -> dict[str, Any]:
    """Formülasyonun bu turdan sonraki hâli (panel için). Metinler yalnızca demo modunda."""
    formulation = formulation_for(db, conversation_id)
    items = items_for(db, conversation_id)

    def text_of(value: str | None) -> dict[str, Any]:
        return {"text": value} if include_text else {}

    problems = []
    for p in (i for i in items if i.kind == "sorun"):
        cycles = []
        for c in (i for i in items if i.kind == "dongu" and i.problem_id == p.id):
            said = [f for f in CYCLE_FIELDS if c.fields.get(f)]
            cycle: dict[str, Any] = {
                "status": c.status,
                "said": said,
                "missing": [f for f in CYCLE_FIELDS if f not in said],
                "duygular": c.fields.get("duygular", []),
                "davranis_turu": c.fields.get("davranis_turu"),
            }
            if include_text:
                cycle["fields"] = {
                    f: c.fields.get(f) for f in ("durum", "dusunce", "davranis") if f in said
                }
            cycles.append(cycle)
        goals = [
            {"status": g.status, **text_of(g.text)}
            for g in items
            if g.kind == "hedef" and g.problem_id == p.id
        ]
        problems.append(
            {
                "status": p.status,
                "konu": p.fields.get("konu"),
                "pratik_sorun": bool(p.fields.get("pratik_sorun")),
                "active": formulation is not None and formulation.active_problem_id == p.id,
                **text_of(p.text),
                "cycles": cycles,
                "goals": goals,
            }
        )
    return {
        "problems": problems,
        "plan": {
            "technique": formulation.technique if formulation else None,
            "step": formulation.step if formulation else None,
        },
    }
