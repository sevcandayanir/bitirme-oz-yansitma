"""PR A: BDT esinli yansıtma (Sevcan'ın kararı 2026-12-18, danışman onayladı).

Akış: anlama -> onay -> dusunce -> inceleme -> adim -> anlama. Geçişler kodda yapılır.
Sınırlar: terapist rolü yok, tanı yok, ödev yok; risk ve dinleme modu akışı durdurur.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.analysis.analyzer import MessageAnalysis
from app.core.config import get_settings
from app.knowledge.documents import find_documents, parse_document
from app.knowledge.embeddings import get_embedder
from app.knowledge.ingest import ingest_directory
from app.llm.fake import NEUTRAL_ANALYSIS
from app.llm.prompt_loader import load_prompt
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import ROLE_CLAIM, remove_role_claims
from app.strategy import bdt_flow, selector

KB_DIR = Path(__file__).resolve().parents[1] / "knowledge_base"


def analysis(**fields) -> MessageAnalysis:
    return MessageAnalysis.model_validate_json(NEUTRAL_ANALYSIS).model_copy(update=fields)


def analysis_json(**fields) -> str:
    base = json.loads(NEUTRAL_ANALYSIS)
    return json.dumps({**base, **fields}, ensure_ascii=False)


def conv(phase="anlama", turns=0, asked=False):
    return SimpleNamespace(bdt_phase=phase, bdt_turns=turns, bdt_asked=asked)


# --- Geçiş kuralları (birim) ---------------------------------------------------------------------


def test_consent_is_asked_after_three_messages_of_listening():
    c = conv()
    phases = [bdt_flow.advance(c, "low", analysis(), False).after for _ in range(3)]

    assert phases == ["anlama", "anlama", "onay"]


def test_consent_yes_moves_to_thought_and_no_goes_back_with_cooldown():
    yes = conv("onay", asked=True)
    no = conv("onay", asked=True)

    bdt_flow.advance(yes, "low", analysis(dinleme_tercihi="analize_izin"), False)
    bdt_flow.advance(no, "low", analysis(), False)

    assert yes.bdt_phase == "dusunce"
    assert (no.bdt_phase, no.bdt_turns) == ("anlama", bdt_flow.COOLDOWN)


def test_consent_with_a_thought_already_said_goes_to_examining():
    c = conv("onay", asked=True)
    bdt_flow.advance(
        c, "low", analysis(dinleme_tercihi="analize_izin", otomatik_dusunce="Beceriksizim."), False
    )

    assert c.bdt_phase == "inceleme"


def test_full_cycle_returns_to_listening():
    c = conv("dusunce", asked=True)
    bdt_flow.advance(c, "low", analysis(otomatik_dusunce="Herkes benden sıkılıyor."), False)
    assert c.bdt_phase == "inceleme"
    for expected in ("inceleme", "adim", "anlama"):
        c.bdt_asked = True
        bdt_flow.advance(c, "low", analysis(), False)
        assert c.bdt_phase == expected


def test_risk_listening_and_intensity_stop_the_flow():
    medium = conv("inceleme", asked=True)
    listening = conv("onay", asked=True)
    intense = conv("inceleme", 1, asked=True)

    bdt_flow.advance(medium, "medium", analysis(), False)
    bdt_flow.advance(listening, "low", analysis(), True)
    bdt_flow.advance(intense, "low", analysis(yogunluk="yuksek"), False)

    assert medium.bdt_phase == "anlama"
    assert listening.bdt_phase == "anlama"
    assert (intense.bdt_phase, intense.bdt_turns) == ("inceleme", 1)


def test_step_waits_when_another_rule_answered():
    c = conv("inceleme", 1, asked=False)
    bdt_flow.advance(c, "low", analysis(), False)

    assert (c.bdt_phase, c.bdt_turns) == ("inceleme", 1)


def test_more_specific_rules_win_over_bdt_steps():
    decision = selector.select("low", analysis(carpitma="felaketlestirme"), [], bdt_phase="dusunce")

    assert decision.kural_id == "K16_carpitma"


def test_bdt_rules_need_low_risk():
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


def test_conversation_walks_through_the_bdt_steps(say, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(),
        analysis_json(),
        analysis_json(),
        analysis_json(dinleme_tercihi="analize_izin"),
        analysis_json(otomatik_dusunce="Yine her şeyi berbat ettim."),
        analysis_json(),
        analysis_json(),
        analysis_json(),
    ]
    for text in (
        "Bugün toplantıda sunum yaptım.",
        "Biraz takıldım.",
        "Herkes bana baktı.",
        "Olur, bakalım.",
        "Yine her şeyi berbat ettim diye düşündüm.",
        "Aslında birkaç kişi iyi dedi.",
        "Arkadaşıma bu kadar sert olmazdım.",
        "Bir dahakine notlarımı önceden okuyabilirim.",
    ):
        say(text)

    rules = [t["strategy"]["rule_id"] for t in traces(db)]
    assert rules == [
        "K20_varsayilan",
        "K20_varsayilan",
        "K19b_bdt_onay",
        "K19c_bdt_dusunce",
        "K19d_bdt_inceleme",
        "K19d_bdt_inceleme",
        "K19e_bdt_adim",
        "K20_varsayilan",
    ]
    systems = [s for s, _ in fake_llm.calls]
    assert "birlikte incelemek için izin" in systems[2]
    assert "O an aklından ne geçti?" in systems[3]
    assert "destekleyen ne var" in systems[4]
    assert "Ödev verme" in systems[6]
    # BDT adımlarında "soru sorma" talimatı verilmez (adımın kendisi bir soru).
    assert all("Bu yanıtta soru sorma" not in s for s in systems[2:7])


def test_small_step_searches_activation_and_problem_solving_notes(say, fake_llm, db, monkeypatch):
    """Küçük adım aşaması davranışsal aktivasyon ve problem çözme etiketli dokümanlarda arar."""
    ingest_directory(db, KB_DIR, get_embedder())
    monkeypatch.setattr(get_settings(), "rag_min_score", 0.0)
    fake_llm.analyses = [
        analysis_json(),
        analysis_json(),
        analysis_json(),
        analysis_json(dinleme_tercihi="analize_izin"),
        analysis_json(otomatik_dusunce="Hiçbir şeyi beceremiyorum."),
        analysis_json(),
        analysis_json(),
    ]
    for text in (
        "Son haftalarda hiçbir şey yapmak istemiyorum.",
        "Bütün gün yataktayım.",
        "Eskiden sevdiğim şeyleri de bıraktım.",
        "Olur, bakalım.",
        "Hiçbir şeyi beceremiyorum diye düşünüyorum.",
        "Aslında geçen hafta bir arkadaşıma yardım ettim.",
        "Belki kısa bir yürüyüşle başlayabilirim.",
    ):
        say(text)

    last = traces(db)[-1]
    assert last["strategy"]["rule_id"] == "K19e_bdt_adim"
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


def test_declining_consent_turns_on_listening_mode(say, fake_llm, db):
    fake_llm.analyses = [analysis_json()] * 3 + [
        analysis_json(dinleme_tercihi="yalnizca_dinlenmek")
    ]
    for text in ("bir", "iki", "üç", "Şimdi değil, sadece anlatmak istiyorum."):
        say(text)

    last = traces(db)[-1]
    assert last["listening_mode"]["active"] is True
    assert last["bdt"]["after"] == "anlama"
    assert last["strategy"]["rule_id"] == "K7_dinleme_modu"


def test_medium_risk_resets_the_flow(say, fake_llm, db):
    for text in ("bir", "iki", "üç"):
        say(text)
    fake_llm.structured = [
        json.dumps({"level": "medium", "signals": ["umutsuzluk"], "rationale": "x"})
    ]

    say("Umudum kalmadı.")

    last = traces(db)[-1]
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
    assert ROLE_CLAIM.search(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "Ben bir terapist değilim, yapay zekâyım.",
        "Bir terapistle konuşmak da iyi gelebilir.",
        "Bunu bir uzman değerlendirebilir.",
    ],
)
def test_boundary_sentences_are_not_caught(sentence):
    assert not ROLE_CLAIM.search(sentence)


def test_role_claim_sentence_is_removed_from_the_reply(say, fake_llm, db):
    fake_llm.replies = ["Bunu paylaştığın için teşekkürler. Terapistin olarak buna bakabiliriz."]

    reply = say("Bugün zor geçti.")

    assert reply["content"] == "Bunu paylaştığın için teşekkürler."
    assert traces(db)[-1]["llm"]["role_claim_removed"] is True


def test_remove_role_claims_keeps_the_reply_if_nothing_is_left():
    assert remove_role_claims("Terapistin olarak buradayım.") == "Terapistin olarak buradayım."


def test_system_prompt_describes_cbt_inspired_reflection_not_therapy():
    prompt = load_prompt("system_tr")

    assert "Bilişsel davranışçı yaklaşımdan esinlenen" in prompt
    assert "Bu bir terapi ya da tedavi değildir" in prompt
    assert "Kendini asla psikolog, psikiyatrist, terapist" in prompt


@pytest.mark.parametrize("name", ["bdt_onay", "bdt_dusunce", "bdt_inceleme", "bdt_kucuk_adim"])
def test_bdt_templates_exist_and_ask_one_question(name):
    text = selector.instructions(name)

    assert text and "BDT esinli" in text
    assert "tek" in text.lower()
