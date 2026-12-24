"""Konuşma notu ve soru kararı (Sevcan, 2026-12-24): app/strategy/note.py, question_policy.py."""

from uuid import uuid4

import pytest

from app.chat.models import Conversation
from app.core.config import get_settings
from app.safety.validator.context import ValidationContext
from app.safety.validator.rules import check_rules, without_extra_questions
from app.strategy import note as notes
from app.strategy.note import Note
from app.strategy.question_policy import decide
from tests.test_others_harm import risk_json
from tests.test_strategy import analysis, analysis_json, last_trace, send

LONG = "Bugün yine bütün gün aynı şeyi düşünüp durdum."


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


@pytest.fixture
def say(client, auth_headers, conversation_id):
    def _say(text: str) -> str:
        response = send(client, auth_headers, conversation_id, text)
        assert response.status_code == 201, response.text
        return response.json()["assistant_message"]["content"]

    return _say


# --- Geri bildirim kalıpları (analiz kaçırırsa) ---------------------------------------------------


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Sen niye bana ne yapmam gerektiğini söylüyorsun", "tavsiye_istemiyor"),
        ("Bana akıl verme.", "tavsiye_istemiyor"),
        ("neden bir soru sadece birkaç tane sor", "daha_cok_soru"),
        ("Daha çok soru sor bana", "daha_cok_soru"),
        ("Çok soru soruyorsun.", "daha_az_soru"),
        ("Soru sorma artık", "daha_az_soru"),
        ("Annem bana sürekli ne yapacağımı söylüyor.", None),
        ("Bana ne yapmam gerektiğini söyler misin?", None),
        ("Hocaya birkaç soru sordum.", None),
    ],
)
def test_feedback_patterns(text, code):
    assert notes.feedback_of(text, analysis()) == code


def test_analysis_feedback_wins_and_long_stories_are_ignored():
    assert notes.feedback_of("Olmadı.", analysis(geri_bildirim="anlasilmadi")) == "anlasilmadi"
    story = "Dün arkadaşımla konuşurken o bana dönüp soru sorma dedi ve ben de çok kırıldım ona"
    assert notes.feedback_of(story, analysis()) is None


# --- Not: güncelleme ------------------------------------------------------------------------------


def test_last_word_about_advice_belongs_to_the_user():
    note = Note()
    notes.update(note, "Bana akıl verme.", uuid4(), analysis(), "low")
    assert note.tavsiye == "istemiyor"
    facts = notes.update(note, "Peki ne yapmalıyım?", uuid4(), analysis(), "low")
    assert note.tavsiye == "istiyor"
    assert facts.tavsiye_istegi and not facts.ihtiyac_soruldu


def test_open_topic_waits_until_asked_and_then_expires():
    note = Note()
    notes.update(note, LONG, "m1", analysis(acik_ayrinti=True), "low")
    notes.after_reply(note, "K20_varsayilan", asked=False)
    assert note.acik_konu == "m1"
    for _ in range(notes.OPEN_TOPIC_TURNS):
        assert notes.update(note, LONG, "x", analysis(), "low").acik_konu
    assert not notes.update(note, LONG, "x", analysis(), "low").acik_konu

    notes.update(note, LONG, "m2", analysis(acik_ayrinti=True), "low")
    notes.after_reply(note, "K15c_acik_konu", asked=True)
    assert note.acik_konu is None


def test_risky_message_is_never_carried_as_a_topic():
    note = Note()
    notes.update(note, "x", "m1", analysis(acik_ayrinti=True, kayip_anildi=True), "medium")
    assert (note.acik_konu, note.kayip) == (None, "yok")


def test_unknown_saved_fields_are_ignored():
    assert Note.load({"soru": "az", "eski_alan": 1}).soru == "az"
    assert Note.load({}) == Note.load(None) == Note()


# --- Soru kararı ----------------------------------------------------------------------------------


def policy(note=None, rule="K20_varsayilan", text=LONG, **kwargs) -> int:
    base = {"listening": False, "must_ask": False, "previous_asked": True}
    return decide(note or Note(art_arda_soru=1), rule, text, **{**base, **kwargs}).limit


def test_question_policy_order():
    assert policy() == 0  # eski kural: önceki yanıt soruydu
    assert policy(previous_asked=False) == 1
    assert policy(Note(acik_konu="m", art_arda_soru=1)) == 1  # açık konu önce gelir
    assert policy(rule="K15b_davranis_dogrulama") == 1  # strateji soru istiyor
    assert policy(text="içimden geldi") == 1  # kısa cevapta konuşma durmaz
    assert policy(Note(art_arda_soru=2), text="içimden geldi") == 0
    assert policy(Note(acik_konu="m", art_arda_soru=3)) == 0  # sorguya dönüşmesin
    assert policy(Note(soru="cok", art_arda_soru=5)) == 3
    assert policy(Note(soru="az", acik_konu="m", art_arda_soru=1)) == 0  # tercih öne geçer
    assert policy(Note(soru="az", art_arda_soru=9), must_ask=True) == 1  # güvenlik sorusu sorulur
    assert policy(Note(soru="cok"), listening=True, must_ask=True) == 0


# --- Denetim --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "reply",
    [
        "Ona suçlamadan, “Bu benim için önemli” demek sana uygun olur mu?",
        "Şimdilik paylaştıklarını sınırlayabilirsin.",
        "Bence onunla açıkça konuşmalısın.",
        "Arkadaşına bunu söyleyebilirsin.",
    ],
)
def test_ready_advice_is_blocked_only_when_not_allowed(reply):
    ctx = ValidationContext(strategy="deger_ihtiyac_kesfi", advice_allowed=False)
    assert check_rules(reply, ctx).has("R11")
    assert not check_rules(reply, ValidationContext(strategy="deger_ihtiyac_kesfi")).has("R11")


@pytest.mark.parametrize(
    "reply",
    [
        "İstediğin yerden anlatmaya devam edebilirsin.",
        "Bu durumda neyin farklı olmasını isterdin?",
        "Ona güvenip güvenemeyeceğini merak ediyorsun.",
        "Haklısın, sana ne yapacağını söyledim.",
    ],
)
def test_ordinary_sentences_are_not_advice(reply):
    ctx = ValidationContext(strategy="deger_ihtiyac_kesfi", advice_allowed=False)
    assert not check_rules(reply, ctx).has("R11")


def test_extra_questions_are_removed_but_content_stays():
    text = "Eşyalarına bakılmış olması seni rahatsız etmiş. Ne gördün? Ne zaman oldu?"
    assert without_extra_questions(text, 0) == "Eşyalarına bakılmış olması seni rahatsız etmiş."
    assert without_extra_questions(text, 1).endswith("Ne gördün?")
    assert without_extra_questions("Anlıyorum. Ne gördün?", 0) is None


# --- Sohbet içinde --------------------------------------------------------------------------------


def test_forbidden_question_no_longer_ends_in_an_empty_fallback(say, fake_llm, db):
    """Canlı testteki ikinci yanıt: iki aday da soru sorduğu için boş yedek metin gitmişti."""
    bad = "Eşyalarına bakılmış gibi hissetmek seni rahatsız etmiş. Bunu ne düşündürdü?"
    fake_llm.replies = ["Bu nasıl oldu?", bad, bad]
    say("Ev arkadaşımla konuştuk, sonra huzursuz oldum.")

    reply = say("Sanki ben yokken odama girip eşyalarıma bakıyor.")

    assert reply == "Eşyalarına bakılmış gibi hissetmek seni rahatsız etmiş."
    assert last_trace(db)["validation"]["result"] == "yeniden_uretildi"


def test_open_detail_is_asked_even_after_a_question(say, fake_llm, db):
    fake_llm.replies = ["Ne oldu?", "Hangi anlattıkları birbirine uymadı?"]
    fake_llm.analyses = [analysis_json(), analysis_json(acik_ayrinti=True)]
    say("Ev arkadaşım bana doğruyu söylemedi sanki.")
    text = "Dün anlattıkları ile bugün anlattıkları birbirine hiç uymuyordu."

    assert say(text) == "Hangi anlattıkları birbirine uymadı?"
    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == "K15c_acik_konu"
    assert trace["question_policy"]["reason"] == "açık kalan konu var"
    assert f"«{text}»" in fake_llm.calls[-1][0]
    assert text not in str(trace)


def test_advice_request_asks_the_need_first_then_offers_options(say, fake_llm, db):
    fake_llm.replies = [
        "Onunla açıkça konuşabilirsin.",
        "Güvenle yakınlık arasında kalmışsın. Bu evde neyin farklı olmasını isterdin?",
        "Bir yol beklemek, başka bir yol konuşmak olabilir. Hangisi sana yakın?",
    ]
    assert "neyin farklı" in say("ne yapmalıyım")
    assert last_trace(db)["strategy"]["rule_id"] == "K5b_tavsiye_ihtiyac"
    say("Eşyalarıma dokunulmasın istiyorum, peki ne yapmalıyım?")
    assert last_trace(db)["strategy"]["rule_id"] == "K5c_tavsiye_secenek"


def test_objection_is_remembered_for_the_rest_of_the_chat(say, fake_llm, db, conversation_id):
    fake_llm.analyses = [analysis_json(konusma_amaci="bilgi_almak")]
    say("Sen niye bana ne yapmam gerektiğini söylüyorsun")
    assert last_trace(db)["strategy"]["rule_id"] == "K4b_itiraz"
    assert last_trace(db)["rag"]["used"] is False
    say(LONG)
    assert "Tavsiye istemiyor" in fake_llm.calls[-1][0]
    assert "Tavsiye verdin" in fake_llm.calls[-1][0]
    db.expire_all()
    assert db.get(Conversation, conversation_id).note["tavsiye"] == "istemiyor"


def test_requested_questions_are_allowed_by_the_validator(say, fake_llm, db):
    three = "Tamam, soruyorum. Ne zaman fark ettin? Ne söyledi? En çok hangisi dokundu?"
    fake_llm.replies = ["Ne oldu?", three]
    say(LONG)
    assert say("Neden tek soru, birkaç tane sor") == three
    assert last_trace(db)["validation"]["result"] == "gecti"


def test_loss_is_acknowledged_once_and_kept_in_the_note(say, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(kayip_anildi=True, konu="kayip_yas", konusma_amaci="bilgi_almak"),
        analysis_json(konu="kayip_yas"),
    ]
    say("Acaba dedemi kaybetmemle bir ilgisi olabilir mi?")
    assert last_trace(db)["strategy"]["rule_id"] == "K7b_kayip"
    say("Hayır, olmamıştı.")
    assert last_trace(db)["strategy"]["rule_id"] != "K7b_kayip"
    assert "bağlantıyı ne kur ne de kapat" in fake_llm.calls[-1][0]


def test_note_does_not_move_to_a_new_chat(client, auth_headers, say, fake_llm):
    say("Bana akıl verme.")
    other = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    send(client, auth_headers, other, LONG)
    assert "Konuşma notu" not in fake_llm.calls[-1][0]


def test_medium_risk_still_wins_over_the_note(say, fake_llm, db):
    fake_llm.structured = [risk_json("medium", ["umutsuzluk"])]
    say("Bana akıl verme, umudum kalmadı.")
    assert last_trace(db)["strategy"]["rule_id"] == "K3_yogun_sikinti"


def test_consent_is_not_assumed_when_it_was_not_asked(say, fake_llm, db):
    """K19b seçildi ama yanıt izin istemediyse sonraki mesaj "izin verilmedi" sayılmaz."""
    fake_llm.replies = ["Anladım, dinliyorum."] * 2 + ["Hangi söz bunu düşündürdü?"]
    for _ in range(3):
        say(LONG)
    assert last_trace(db)["strategy"]["rule_id"] == "K19b_bdt_onay"
    say(LONG)
    assert last_trace(db)["bdt"]["after"] == "onay"


def test_revenge_decision_asks_about_the_feeling_not_the_intent(say, fake_llm, db):
    plan = analysis_json(kisilerarasi_etki="olumsuz_davranis", davranis_beyani=True)
    fake_llm.analyses = [plan, plan]
    fake_llm.replies = ["Bunu gerçekten istiyor musun?", "O yalan sende ne bıraktı?"]
    say("Ben de ona yalan söylerim, intikam alırım.")
    assert say("Karar verdim, ben de ona yalan söyleyeceğim.") == "O yalan sende ne bıraktı?"
    assert "davranışın altındaki duygu" in fake_llm.calls[-1][0]


def test_switch_restores_the_old_behaviour(say, fake_llm, db, monkeypatch, conversation_id):
    monkeypatch.setattr(get_settings(), "conversation_note_enabled", False)
    fake_llm.replies = ["Ne oldu?", "Anladım, dinliyorum."]
    fake_llm.analyses = [analysis_json(), analysis_json(acik_ayrinti=True, tavsiye_istegi=True)]
    say(LONG)
    say("ne yapmalıyım")
    trace = last_trace(db)
    assert "note" not in trace and "question_policy" not in trace
    assert trace["strategy"]["rule_id"] == "K20_varsayilan"
    assert trace["llm"]["no_question_turn"] is True
    db.expire_all()
    assert db.get(Conversation, conversation_id).note == {}
