"""BDT esinli adımlar (Sevcan'ın kararı 2026-12-18, izin sorusuz hâli 2026-12-30).

Akış: anlama -> dusunce -> inceleme -> adim -> anlama. Geçişler kodda yapılır.
Sınırlar: terapist rolü yok, tanı yok, ödev yok; risk ve dinleme modu akışı durdurur.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.analysis.analyzer import MessageAnalysis
from app.chat.models import Conversation
from app.core.config import get_settings
from app.knowledge.documents import find_documents, parse_document
from app.knowledge.embeddings import get_embedder
from app.knowledge.ingest import ingest_directory
from app.llm.fake import NEUTRAL_ANALYSIS, FakeLLM
from app.llm.prompt_loader import load_prompt
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import handle_message
from app.safety.validator.rules import has_role_claim
from app.strategy import bdt_flow, selector
from app.users.models import User

KB_DIR = Path(__file__).resolve().parents[1] / "knowledge_base"


def analysis(**fields) -> MessageAnalysis:
    return MessageAnalysis.model_validate_json(NEUTRAL_ANALYSIS).model_copy(update=fields)


def analysis_json(**fields) -> str:
    base = json.loads(NEUTRAL_ANALYSIS)
    return json.dumps({**base, **fields}, ensure_ascii=False)


def conv(phase="anlama", turns=0, asked=False):
    return SimpleNamespace(bdt_phase=phase, bdt_turns=turns, bdt_asked=asked)


# --- Geçiş kuralları (birim) ---------------------------------------------------------------------


def step(c, risk="low", listening=False, **fields) -> str:
    return bdt_flow.advance(c, risk, analysis(**fields), listening).after


def test_signals_not_message_count_open_the_steps():
    c = conv()
    assert [step(c) for _ in range(6)] == ["anlama"] * 6
    assert step(c, anlati="olay_anlasildi") == "dusunce"


def test_first_message_always_stays_with_the_event():
    c = conv()
    assert step(c, anlati="olay_anlasildi", otomatik_dusunce="Beceremem.") == "anlama"
    assert step(c, otomatik_dusunce="Beceremem.") == "inceleme"


def test_skipped_thought_is_not_asked_again_but_a_new_one_is_heard():
    c = conv("dusunce", asked=True)
    assert step(c, anlati="soruyu_gecti") == "anlama"
    assert [step(c, anlati="olay_anlasildi") for _ in range(8)] == ["anlama"] * 8
    assert step(c, otomatik_dusunce="Beni sevmiyorlar.") == "inceleme"


def test_a_new_view_or_three_turns_lead_to_the_small_step():
    quick, slow = conv("inceleme", asked=True), conv("inceleme", asked=True)
    assert step(quick, anlati="yeni_bakis") == "adim"
    assert [step(slow) for _ in range(3)] == ["inceleme", "inceleme", "adim"]
    assert step(slow) == "anlama"


@pytest.mark.parametrize(
    "stop",
    [
        {"risk": "medium"},
        {"listening": True},
        {"yogunluk": "yuksek"},
        {"duygular": ["rahatlama"]},
    ],
)
def test_risk_listening_intensity_and_relief_return_to_the_event(stop):
    assert step(conv("inceleme", 1, asked=True), otomatik_dusunce="Olmaz.", **stop) == "anlama"


def test_step_waits_when_another_rule_answered():
    c = conv("inceleme", 1, asked=False)
    assert (step(c), c.bdt_turns) == ("inceleme", 1)


def test_old_permission_phase_is_read_as_the_event():
    assert step(conv("onay", asked=True)) == "anlama"


def test_more_specific_rules_win_over_bdt_steps():
    decision = selector.select("low", analysis(kararsizlik=True), [], bdt_phase="dusunce")
    assert decision.kural_id == "K8_kararsizlik"
    decision = selector.select("medium", analysis(), [], bdt_phase="inceleme")
    assert decision.kural_id == "K3_yogun_sikinti"


# --- Sohbet (sahte LLM) -------------------------------------------------------------------------


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


@pytest.fixture
def say(client, auth_headers, conversation_id):
    def _say(text: str) -> dict:
        response = client.post(
            f"/conversations/{conversation_id}/messages",
            json={"content": text},
            headers=auth_headers,
        )
        assert response.status_code == 201, response.text
        return response.json()["assistant_message"]

    return _say


def traces(db) -> list[dict]:
    db.expire_all()
    return [t.data for t in db.scalars(select(PipelineTrace).order_by(PipelineTrace.created_at))]


WALK = [
    ("Ustaya verdiğim parça yanlış takılmış.", {}, "anlama"),
    ("Bana danışmadan kesmiş, suçu da bana attı.", {"anlati": "olay_anlasildi"}, "dusunce"),
    ("Beni adam yerine koymuyor.", {"otomatik_dusunce": "Beni önemsemiyor."}, "inceleme"),
    ("Belki o gün acelesi vardı.", {"anlati": "yeni_bakis", "duygular": ["ofke"]}, "adim"),
    ("Yarın bir çay içip konuşurum.", {}, "anlama"),
]


def test_conversation_walks_through_the_steps(say, fake_llm, db):
    fake_llm.analyses = [analysis_json(**fields) for _, fields, _ in WALK]
    for text, _, _ in WALK:
        say(text)

    assert [t["bdt"]["after"] for t in traces(db)] == [phase for _, _, phase in WALK]
    for (system, _), (_, _, phase), trace in zip(fake_llm.calls, WALK, traces(db), strict=True):
        used = phase != "anlama"
        assert (trace["strategy"]["rule_id"] == bdt_flow.RULE_ID) is used
        assert ("## Örnek sohbet" in system) is used
        assert all((s.instruction in system) is (n == phase) for n, s in bdt_flow.STEPS.items())
        assert "birlikte incelemek için izin" not in system
        assert "en fazla bir tane sor" in system
        assert not (used and "Önceki yanıtın soruyla bitti" in system)


def test_steps_can_be_closed_for_the_comparison(db):
    user = User(nickname="kapali", password_hash="-")
    db.add(user)
    db.flush()
    conversation = Conversation(user_id=user.id)
    db.add(conversation)
    db.commit()
    llm = FakeLLM(analyses=[analysis_json(**fields) for _, fields, _ in WALK])
    for text, _, _ in WALK:
        handle_message(db, conversation, text, llm, bdt=False)
    assert all(bdt_flow.RULE_ID != t["strategy"]["rule_id"] for t in traces(db))


def test_small_step_searches_activation_and_problem_solving_notes(say, fake_llm, db, monkeypatch):
    """Küçük adım aşaması davranışsal aktivasyon ve problem çözme etiketli dokümanlarda arar."""
    ingest_directory(db, KB_DIR, get_embedder())
    monkeypatch.setattr(get_settings(), "rag_min_score", 0.0)
    fake_llm.analyses = [analysis_json(**fields) for _, fields, _ in WALK[:4]]
    for text, _, _ in WALK[:4]:
        say(text)

    last = traces(db)[-1]
    assert last["bdt"]["after"] == "adim"
    assert last["rag"]["used"] is True
    # Etiket filtresi: yalnızca bu iki etiketten birini taşıyan dokümanlar aday olur (eski
    # felaketleştirme dokümanı da problem_cozme etiketli). Yeni dokümanlardan biri gelmeli.
    tags = {"davranissal_aktivasyon", "problem_cozme"}
    allowed = {
        parse_document(path).meta.id
        for path in find_documents(KB_DIR)
        if tags & set(parse_document(path).meta.stratejiler)
    }
    found = {d["id"] for d in last["rag"]["documents"]}
    assert found <= allowed
    assert found & {"davranissal-aktivasyon", "problem-cozme"}
    assert "Bilgi tabanından ilgili notlar" in fake_llm.calls[-1][0]


def test_listening_request_closes_the_steps(say, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(),
        analysis_json(anlati="olay_anlasildi"),
        analysis_json(dinleme_tercihi="yalnizca_dinlenmek", otomatik_dusunce="Beceremem."),
    ]
    for text in ("bir", "iki", "Sadece dinle."):
        say(text)

    last = traces(db)[-1]
    assert (last["bdt"]["before"], last["bdt"]["after"]) == ("dusunce", "anlama")
    assert last["strategy"]["rule_id"] == "K7_dinleme_modu"


def test_medium_risk_resets_the_flow(say, fake_llm, db):
    fake_llm.analyses = [analysis_json(), analysis_json(anlati="olay_anlasildi")]
    for text in ("bir", "iki"):
        say(text)
    fake_llm.structured = [
        json.dumps({"level": "medium", "signals": ["umutsuzluk"], "rationale": "x"})
    ]

    say("Umudum kalmadı.")

    last = traces(db)[-1]
    assert last["bdt"]["before"] == "dusunce"
    assert last["bdt"]["after"] == "anlama"
    assert last["strategy"]["rule_id"] == "K3_yogun_sikinti"


# --- Rol ve tanı sınırı -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "Terapistin olarak sana şunu söyleyebilirim.",
        "Bu seans sonunda bir ödev verelim.",
        "Sende depresyon olabilir.",
        "Tedavi planımızı birlikte yapalım.",
    ],
)
def test_role_and_diagnosis_claims_are_caught(sentence):
    assert has_role_claim(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "Ben bir terapist değilim, yapay zekâyım.",
        "Bir terapistle konuşmak da iyi gelebilir.",
        "Bunu bir uzman değerlendirebilir.",
    ],
)
def test_boundary_sentences_are_not_caught(sentence):
    assert not has_role_claim(sentence)


def test_role_claim_sentence_is_removed_from_the_reply(say, fake_llm, db):
    fake_llm.replies = [
        "Bunu paylaştığın için teşekkürler. Terapistin olarak buna bakabiliriz. Bugün ne oldu?"
    ]

    reply = say("Bugün zor geçti.")

    assert reply["content"] == "Bunu paylaştığın için teşekkürler. Bugün ne oldu?"
    assert traces(db)[-1]["llm"]["role_claim_removed"] is True


def test_system_prompt_describes_cbt_inspired_reflection_not_therapy():
    prompt = load_prompt("system_tr")

    assert "Bilişsel davranışçı yaklaşımdan esinlenen" in prompt
    assert "Bu bir terapi ya da tedavi değildir" in prompt
    assert "Kendini asla psikolog, psikiyatrist, terapist" in prompt
