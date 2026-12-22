"""F1: BDT esinli vaka formülasyonu, gözlem modu (plan: "Vaka formülasyonu katmanı planı").

Formülasyon her turda kodda güncellenir, yanıtı değiştirmez; yalnızca karar izinde ve demo
panelinde görünür. Tanı etiketi hiçbir öğeye yazılmaz; yalnızca kullanıcının söyledikleri yazılır.
"""

import json

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.formulation import update as formulation
from app.formulation.models import Formulation, FormulationItem
from app.llm.fake import NEUTRAL_ANALYSIS
from app.orchestrator.models import PipelineTrace


def analysis_json(**fields) -> str:
    base = json.loads(NEUTRAL_ANALYSIS)
    return json.dumps({**base, **fields}, ensure_ascii=False)


MEETING = {
    "konu": "kariyer_is",
    "duygular": ["kaygi"],
    "olasi_duygular": ["utanc"],
    "otomatik_dusunce": "Saçmalayacağım.",
    "durum": "toplantıda söz almam gerekti",
    "davranis": "sustum",
    "davranis_turu": "geri_cekilme",
}


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


@pytest.fixture
def say(client, auth_headers, conversation_id):
    def _say(text: str = "Bir şey anlatmak istiyorum.", conversation: str | None = None) -> dict:
        response = client.post(
            f"/conversations/{conversation or conversation_id}/messages",
            json={"content": text},
            headers=auth_headers,
        )
        assert response.status_code == 201, response.text
        return response.json()["assistant_message"]

    return _say


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_mode", True)


def traces(db) -> list[dict]:
    db.expire_all()
    return [t.data for t in db.scalars(select(PipelineTrace).order_by(PipelineTrace.created_at))]


def items(db, kind: str) -> list[FormulationItem]:
    db.expire_all()
    return list(
        db.scalars(
            select(FormulationItem)
            .where(FormulationItem.kind == kind)
            .order_by(FormulationItem.created_at)
        ).all()
    )


def active_problem(db) -> FormulationItem | None:
    db.expire_all()
    row = db.scalar(select(Formulation))
    return db.get(FormulationItem, row.active_problem_id) if row and row.active_problem_id else None


# --- Süzgeç (birim) ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "depresyondayım galiba",
        "anksiyete bozukluğum var",
        "OKB yüzünden kontrol ediyorum",
        "DEHB tanısı konmuştu",
        "panik bozukluk atağı",
        "klinik düzeyde kaygı",
    ],
)
def test_diagnosis_labels_are_blocked(text):
    assert formulation.blocked_reason(text) == "tanı etiketi"


@pytest.mark.parametrize("text", ["mükemmeliyetçiyim", "kaçıngan biriyim"])
def test_personality_labels_are_blocked(text):
    assert formulation.blocked_reason(text) == "kişilik etiketi"


@pytest.mark.parametrize(
    "text",
    ["toplantıda söz almam gerekti", "sustum", "sınava çalışmayı erteledim", "annemle tartıştık"],
)
def test_ordinary_sentences_pass(text):
    assert formulation.blocked_reason(text) is None


def test_long_text_is_clipped_to_the_column_limit():
    assert len(formulation.clip("a " * 200)) == 120


# --- Sohbet içinde güncelleme (sahte LLM) -------------------------------------------------------


def test_first_situation_opens_a_problem_and_a_draft_cycle(say, fake_llm, db):
    fake_llm.analyses = [analysis_json(**MEETING, hedef_ifadesi="toplantıda bir kez konuşmak")]

    say("Toplantıda saçmalayacağım diye çok kaygılandım ve sustum.")

    [problem] = items(db, "sorun")
    assert (problem.status, problem.text) == ("onerildi", "toplantıda söz almam gerekti")
    assert problem.fields == {"konu": "kariyer_is", "pratik_sorun": False}
    assert active_problem(db).id == problem.id
    [cycle] = items(db, "dongu")
    assert cycle.status == "taslak"
    assert cycle.problem_id == problem.id
    assert cycle.fields == {
        "durum": "toplantıda söz almam gerekti",
        "dusunce": "Saçmalayacağım.",
        "duygular": ["kaygi"],
        "davranis": "sustum",
        "davranis_turu": "geri_cekilme",
    }
    [goal] = items(db, "hedef")
    assert (goal.status, goal.text, goal.problem_id) == (
        "onerildi",
        "toplantıda bir kez konuşmak",
        problem.id,
    )
    trace = traces(db)[-1]["formulation"]
    assert trace["mode"] == "gozlem"
    assert trace["updated"] is True
    actions = [(c["kind"], c["action"]) for c in trace["changes"]]
    assert actions == [
        ("sorun", "eklendi"),
        ("sorun", "etkin"),
        ("dongu", "eklendi"),
        ("hedef", "eklendi"),
    ]


def test_guessed_emotions_are_never_written(say, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(**{**MEETING, "duygular": ["belirsiz"], "olasi_duygular": ["kaygi"]})
    ]

    say("Toplantıda söz almam gerekince sustum.")

    [cycle] = items(db, "dongu")
    assert "duygular" not in cycle.fields
    assert traces(db)[-1]["formulation"]["state"]["problems"][0]["cycles"][0]["missing"] == [
        "duygular"
    ]


def test_missing_part_fills_the_same_cycle_without_overwriting(say, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(konu="kariyer_is", durum="toplantıda söz almam gerekti"),
        analysis_json(
            konu="kariyer_is", davranis="sustum", davranis_turu="geri_cekilme", duygular=["utanc"]
        ),
        analysis_json(konu="kariyer_is", davranis="çıktım", duygular=["kaygi"]),
    ]

    say("Toplantıda söz almam gerekti.")
    say("Sustum, utandım.")
    say("Sonra çıktım, kaygılıydım.")

    [cycle] = items(db, "dongu")
    assert cycle.fields["davranis"] == "sustum"
    assert cycle.fields["davranis_turu"] == "geri_cekilme"
    assert cycle.fields["duygular"] == ["utanc", "kaygi"]
    assert traces(db)[1]["formulation"]["changes"] == [
        {
            "kind": "dongu",
            "action": "guncellendi",
            "reason": "eksik parça söylendi",
            "fields": ["duygular", "davranis"],
        }
    ]


def test_new_situation_on_the_same_topic_opens_a_new_example(say, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(konu="kariyer_is", durum="toplantıda söz almam gerekti"),
        analysis_json(konu="kariyer_is", durum="müdürüm sunum istedi"),
    ]

    say("Toplantıda söz almam gerekti.")
    say("Bugün de müdürüm sunum istedi.")

    assert len(items(db, "sorun")) == 1
    assert [c.fields["durum"] for c in items(db, "dongu")] == [
        "toplantıda söz almam gerekti",
        "müdürüm sunum istedi",
    ]


def test_cycles_are_limited_per_problem(say, fake_llm, db):
    fake_llm.analyses = [analysis_json(konu="kariyer_is", durum=f"durum {i}") for i in range(6)]

    for i in range(6):
        say(f"Mesaj {i}")

    assert len(items(db, "dongu")) == formulation.MAX_CYCLES
    assert traces(db)[-1]["formulation"]["changes"][-1]["action"] == "atlandi"


def test_active_problem_changes_only_when_the_user_returns_to_a_topic(say, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(konu="kariyer_is", durum="toplantıda söz almam gerekti"),
        analysis_json(konu="aile", durum="annemle tartıştık"),
        analysis_json(konu="aile", davranis="odama kapandım"),
        analysis_json(konu="kariyer_is"),
    ]

    say("Toplantıda söz almam gerekti.")
    say("Bir de annemle tartıştık.")
    first, second = items(db, "sorun")
    assert second.status == "onerildi"
    assert active_problem(db).id == first.id

    say("Odama kapandım.")
    assert active_problem(db).id == second.id

    say("İş konusuna dönersek...")
    assert active_problem(db).id == first.id


def test_open_problems_are_limited_to_three(say, fake_llm, db):
    topics = ["kariyer_is", "aile", "egitim", "iliskiler"]
    fake_llm.analyses = [analysis_json(konu=t, durum=f"{t} durumu") for t in topics]

    for t in topics:
        say(t)

    assert len(items(db, "sorun")) == formulation.MAX_OPEN_PROBLEMS
    assert traces(db)[-1]["formulation"]["changes"][0] == {
        "kind": "sorun",
        "action": "atlandi",
        "reason": "en fazla 3 açık sorun",
    }


def test_rejected_problem_is_not_proposed_again(say, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(konu="kariyer_is", durum="toplantıda söz almam gerekti"),
        analysis_json(konu="kariyer_is", durum="müdürüm sunum istedi"),
    ]
    say("Toplantıda söz almam gerekti.")
    [problem] = items(db, "sorun")
    problem.status = "reddedildi"
    db.commit()

    say("Müdürüm sunum istedi.")

    assert len(items(db, "sorun")) == 1
    assert len(items(db, "dongu")) == 1
    assert traces(db)[-1]["formulation"]["changes"][0]["action"] == "atlandi"


def test_goals_are_linked_deduplicated_and_limited(say, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(konu="kariyer_is", durum="toplantı", hedef_ifadesi="fikrimi söylemek"),
        analysis_json(konu="kariyer_is", hedef_ifadesi="Fikrimi söylemek"),
        analysis_json(konu="kariyer_is", hedef_ifadesi="daha sakin olmak"),
        analysis_json(konu="kariyer_is", hedef_ifadesi="soru sorabilmek"),
    ]

    for text in ("bir", "iki", "üç", "dört"):
        say(text)

    assert [g.text for g in items(db, "hedef")] == ["fikrimi söylemek", "daha sakin olmak"]
    assert traces(db)[-1]["formulation"]["changes"][-1]["reason"] == "sorun başına en fazla 2 hedef"


def test_goal_without_a_problem_is_skipped(say, fake_llm, db):
    fake_llm.analyses = [analysis_json(konu="kariyer_is", hedef_ifadesi="fikrimi söylemek")]

    say("Keşke fikrimi söyleyebilsem.")

    assert items(db, "hedef") == []
    assert traces(db)[-1]["formulation"]["changes"] == [
        {"kind": "hedef", "action": "atlandi", "reason": "bağlanacak sorun yok"}
    ]


def test_diagnosis_label_is_never_stored(say, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(konu="saglik", durum="depresyonum yüzünden işe gidemedim"),
        analysis_json(**{**MEETING, "davranis": "OKB yüzünden üç kez kontrol ettim"}),
    ]

    say("Depresyonum yüzünden işe gidemedim.")
    assert items(db, "sorun") == []
    assert traces(db)[-1]["formulation"]["changes"] == [
        {"kind": "dongu", "action": "reddedildi", "reason": "tanı etiketi", "field": "durum"}
    ]

    say("Toplantıda sustum.")
    [cycle] = items(db, "dongu")
    assert "davranis" not in cycle.fields
    assert "davranis_turu" not in cycle.fields
    stored = [i.text or "" for i in items(db, "sorun")] + [json.dumps(cycle.fields)]
    assert not any(formulation.blocked_reason(s) for s in stored)


def test_risk_turn_does_not_change_the_formulation(say, fake_llm, db):
    fake_llm.structured = [
        json.dumps({"level": "medium", "signals": ["umutsuzluk"], "rationale": "x"})
    ]
    fake_llm.analyses = [analysis_json(**MEETING)]

    say("Umudum kalmadı.")

    assert items(db, "sorun") == []
    trace = traces(db)[-1]["formulation"]
    assert trace["updated"] is False
    assert trace["reason"].startswith("risk düşük değil")


def test_listening_mode_turn_does_not_change_the_formulation(say, fake_llm, db):
    fake_llm.analyses = [analysis_json(**MEETING, dinleme_tercihi="yalnizca_dinlenmek")]

    say("Analiz etme, sadece dinle. Toplantıda sustum.")

    assert items(db, "sorun") == []
    assert traces(db)[-1]["formulation"]["reason"] == "dinleme modu açık"


def test_formulation_does_not_change_the_reply(
    say, fake_llm, db, client, auth_headers, monkeypatch
):
    """F1 gözlem modu: formülasyon açıkken ve kapalıyken LLM'e giden talimat aynıdır."""
    texts = ["Toplantıda söz almam gerekti.", "Sustum.", "Keşke konuşabilsem."]
    turns = [
        analysis_json(konu="kariyer_is", durum="toplantıda söz almam gerekti"),
        analysis_json(konu="kariyer_is", davranis="sustum", davranis_turu="geri_cekilme"),
        analysis_json(konu="kariyer_is", hedef_ifadesi="konuşabilmek"),
    ]
    fake_llm.analyses = list(turns)
    for text in texts:
        say(text)
    with_formulation = [system for system, _ in fake_llm.calls]

    monkeypatch.setattr(formulation, "update", lambda *a, **k: {"mode": "kapali"})
    other = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    fake_llm.calls.clear()
    fake_llm.analyses = list(turns)
    for text in texts:
        say(text, conversation=other)
    without_formulation = [system for system, _ in fake_llm.calls]

    assert len(items(db, "sorun")) == 1
    assert with_formulation == without_formulation


def test_failure_does_not_stop_the_chat(say, fake_llm, db, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("bozuk")

    monkeypatch.setattr(formulation, "update", broken)
    fake_llm.analyses = [analysis_json(**MEETING)]

    reply = say("Toplantıda sustum.")

    assert reply["kind"] == "normal"
    assert traces(db)[-1]["formulation"] == {
        "mode": "gozlem",
        "updated": False,
        "error": "RuntimeError",
    }


def test_trace_keeps_no_text_outside_demo_mode(say, fake_llm, db):
    fake_llm.analyses = [analysis_json(**MEETING, hedef_ifadesi="konuşabilmek")]

    say("Toplantıda çok kaygılandım ve sustum.")

    trace = traces(db)[-1]
    raw = json.dumps(trace["formulation"], ensure_ascii=False)
    assert "toplantıda" not in raw and "sustum" not in raw and "konuşabilmek" not in raw
    problem = trace["formulation"]["state"]["problems"][0]
    assert problem["cycles"][0]["said"] == ["durum", "dusunce", "duygular", "davranis"]
    assert "fields" not in problem["cycles"][0]
    for name in ("durum", "davranis", "hedef_ifadesi"):
        assert name not in trace["analysis"]


def test_trace_shows_the_working_note_in_demo_mode(say, fake_llm, db, demo):
    fake_llm.analyses = [analysis_json(**MEETING, hedef_ifadesi="konuşabilmek")]

    say("Toplantıda sustum.")

    trace = traces(db)[-1]
    state = trace["formulation"]["state"]
    [problem] = state["problems"]
    assert problem["text"] == "toplantıda söz almam gerekti"
    assert problem["active"] is True
    assert problem["cycles"][0]["fields"] == {
        "durum": "toplantıda söz almam gerekti",
        "dusunce": "Saçmalayacağım.",
        "davranis": "sustum",
    }
    assert problem["goals"] == [{"status": "onerildi", "text": "konuşabilmek"}]
    assert state["plan"] == {"technique": None, "step": None}
    assert trace["analysis"]["durum"] == "toplantıda söz almam gerekti"
    assert trace["analysis"]["davranis_turu"] == "geri_cekilme"


def test_deleting_the_conversation_deletes_the_formulation(
    say, fake_llm, db, client, auth_headers, conversation_id
):
    fake_llm.analyses = [analysis_json(**MEETING, hedef_ifadesi="konuşabilmek")]
    say("Toplantıda sustum.")

    response = client.delete(f"/conversations/{conversation_id}", headers=auth_headers)

    assert response.status_code == 204
    db.expire_all()
    assert db.scalars(select(Formulation)).all() == []
    assert db.scalars(select(FormulationItem)).all() == []


def test_old_analyses_without_the_new_fields_still_parse():
    from app.analysis.analyzer import MessageAnalysis

    old = MessageAnalysis.model_validate_json(NEUTRAL_ANALYSIS)

    assert (old.durum, old.davranis, old.davranis_turu) == (None, None, "yok")
    assert (old.pratik_sorun, old.hedef_ifadesi) == (False, None)
