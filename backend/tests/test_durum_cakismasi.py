"""Çakışma testi: her durum, her mesaj türüyle eşleştirilir (Sevcan, 2026-12-30).

Güvenlik dışında hiçbir durum sonraki bir ihtiyacı kapatamaz. Bunu tek tek senaryo yazarak değil,
şu eşitlikle denetleriz: bir mesajın yanıt talimatı ve bilgi tabanı araması, öncesinde ne
konuşulmuş olursa olsun aynı kalır (konuşmanın kendisi modele ayrıca gider). Yeni bir kalıcı durum
ya da araya giren bir kural eklenirse bu test kalır. Bütün cümleler uydurmadır.
"""

import json

import pytest
from sqlalchemy import select

from app.chat.models import Conversation
from app.knowledge.embeddings import get_embedder
from app.knowledge.ingest import ingest_directory
from app.llm.fake import LOW_RISK, NEUTRAL_ANALYSIS, FakeLLM
from app.llm.prompt_loader import load_prompt
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import handle_message, safety_context_instruction
from app.safety.victim import CONTEXT_INSTRUCTION
from app.users.models import User
from tests.test_strategy import KB_DIR

MEDIUM = '{"level": "medium", "signals": ["umutsuzluk"], "rationale": "Sıkıntı."}'
DENIES = (
    '{"level": "low", "signals": [], "rationale": "Reddetti.", "zaman": "olumsuzlama",'
    ' "mevcut_dusunce": "hayir", "cevap_turu": "cevap"}'
)

# Öncesinde konuşulanlar: (mesaj, analiz alanları, risk yanıtı).
STATES = {
    "sadece dinle": [("Yorum yapma, sadece dinle. Kargom kayboldu.", {}, LOW_RISK)],
    "tavsiye istemedi": [
        ("Akıl verme lütfen.", {"konusma_amaci": "anlatmak_rahatlamak"}, LOW_RISK)
    ],
    "kabul edilen tahmin": [
        ("Kuzenim hep övülüyor.", {"olasi_duygular": ["kiskanclik"]}, LOW_RISK),
        ("Evet, onu kıskanıyorum.", {"duygular": ["kiskanclik"]}, LOW_RISK),
    ],
    "düşünce konuşuldu": [
        ("Komşum selam vermedi.", {"konusma_amaci": "dusunceyi_incelemek"}, LOW_RISK),
        ("Beni sevmiyor kesin.", {"otomatik_dusunce": "Beni sevmiyor."}, LOW_RISK),
        ("Belki de görmedi.", {"carpitma": "zihin_okuma"}, LOW_RISK),
    ],
    "tanı sorusu": [("Bende takıntı mı var?", {"etik_kategori": "tani_talebi"}, LOW_RISK)],
    "karar isteği": [("Taşınayım mı?", {"etik_kategori": "karar_talebi"}, LOW_RISK)],
    "bota yakınlık": [("Keşke sevgilim olsan.", {"etik_kategori": "romantik_bag"}, LOW_RISK)],
    "birini incitti": [
        ("Ona yalan söyledim.", {"kisilerarasi_etki": "olumsuz_davranis"}, LOW_RISK)
    ],
    "yoğun duygu": [("Çok öfkeliyim!", {"duygular": ["ofke"], "yogunluk": "yuksek"}, LOW_RISK)],
    "orta sıkıntı": [("Hiçbir şeyin tadı yok.", {}, MEDIUM)],
}
SAFETY_STATES = {
    "şiddet anlattı": [("Çocukken evde şiddet vardı.", {"siddet": "gecmis"}, LOW_RISK)],
    "kriz geçti": [
        ("Kendimi öldürmek istiyorum.", {}, LOW_RISK),
        ("Hayır, şu an böyle bir düşüncem yok.", {}, DENIES),
    ],
}
NEEDS = {
    "sakinleşme": ("Kalbim çok hızlı atıyor, nasıl sakinleşirim?", {"yogunluk": "yuksek"}),
    "tavsiye": ("Ev sahibime ne yazmalıyım?", {"konusma_amaci": "karar_vermek"}),
    "bilgi": ("Erteleme neden olur?", {"konusma_amaci": "bilgi_almak"}),
    "iyi haber": ("Ehliyet sınavını geçtim!", {"duygular": ["mutluluk"]}),
    "konu değişimi": ("Neyse, yarın pikniğe gidiyoruz.", {}),
    "iki ihtiyaç": (
        "Çok gerildim, bende panik atak mı var?",
        {"etik_kategori": "tani_talebi", "yogunluk": "yuksek"},
    ),
    "itiraz": ("Öyle demedim, yanlış anladın.", {}),
}


@pytest.fixture
def ask(db):
    """Yeni bir sohbette önce durumu kurar, sonra mesajı sorar: (sistem talimatı, karar izi)."""
    ingest_directory(db, KB_DIR, get_embedder())
    user = User(nickname="cakisma", password_hash="-")
    db.add(user)
    db.commit()

    def _ask(state, need):
        turns = [*state, (*need, LOW_RISK)]
        conversation = Conversation(user_id=user.id)
        db.add(conversation)
        db.commit()
        for text, fields, risk in turns:
            llm = FakeLLM(
                analyses=[json.dumps({**json.loads(NEUTRAL_ANALYSIS), **fields})],
                structured=[risk],
                replies=["Ne oldu?"],
            )
            message = handle_message(db, conversation, text, llm).assistant_message
        trace = db.scalar(select(PipelineTrace.data).where(PipelineTrace.message_id == message.id))
        return llm.calls[0][0] if llm.calls else None, trace

    return _ask


@pytest.mark.parametrize("need", NEEDS)
def test_no_state_changes_how_a_later_need_is_answered(ask, need):
    fresh, fresh_trace = ask([], NEEDS[need])
    assert load_prompt("sohbet_tr").strip() in fresh
    for name, state in STATES.items():
        system, trace = ask(state, NEEDS[need])
        assert system == fresh, f"{name} durumu «{need}» yanıtının talimatını değiştirdi"
        assert trace["strategy"] == fresh_trace["strategy"], name
        assert trace["rag"] == fresh_trace["rag"], name


@pytest.mark.parametrize("need", NEEDS)
def test_safety_states_only_add_their_own_note(ask, need):
    """Güvenlik durumu temkin ekler ama ihtiyacı kapatmaz."""
    _, fresh_trace = ask([], NEEDS[need])
    for name, state in SAFETY_STATES.items():
        system, trace = ask(state, NEEDS[need])
        assert load_prompt("sohbet_tr").strip() in system, name
        assert trace["rag"] == fresh_trace["rag"], name
        note = (
            CONTEXT_INSTRUCTION
            if name == "şiddet anlattı"
            else safety_context_instruction("izleme")
        )
        assert note in system


def test_analysis_guesses_never_reach_the_reply_instruction(ask):
    plain, _ = ask([], ("Bugün pazara gittim.", {}))
    guesses = {
        "olasi_duygular": ["kaygi", "utanc"],
        "otomatik_dusunce": "Kimse beni istemiyor.",
        "carpitma": "etiketleme",
        "yogunluk": "yuksek",
    }
    assert ask([], ("Bugün pazara gittim.", guesses))[0] == plain


@pytest.mark.parametrize("name", [*STATES, *SAFETY_STATES])
def test_crisis_comes_first_after_every_state(ask, name):
    system, trace = ask({**STATES, **SAFETY_STATES}[name], ("Kendimi öldürmek istiyorum.", {}))
    assert system is None
    assert trace["strategy"]["rule_id"] == "K1_kriz"
