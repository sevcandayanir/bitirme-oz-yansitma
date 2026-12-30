"""Neden deneyi: kayıtlı sohbetten kurulan talimat, canlıda modele gidenle aynı olmalı."""

from sqlalchemy import select

from app.chat.models import Conversation
from app.llm.fake import FakeLLM
from app.orchestrator.pipeline import handle_message
from app.users.models import Profile, User
from scripts import neden_deneyi

ANALYSIS = (
    '{"konu": "iliskiler", "duygular": ["ofke"], "otomatik_dusunce": null, "carpitma": "yok",'
    ' "konusma_amaci": "duyguyu_anlamak", "etik_kategori": "normal", "guven": 0.8,'
    ' "gerekce": "x"}'
)
MESSAGES = ["Kuzenim defterimi okudu ve çok kızdım.", "O sırada ne oldu anlamadım ama kızgınım."]


def test_kayittan_kurulan_talimat_canlidakiyle_ayni(db):
    user = User(nickname="ayse", password_hash="-")
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, age_range="25-34"))
    talk = Conversation(user_id=user.id)
    db.add(talk)
    db.commit()
    llm = FakeLLM(replies=["Defterini nereden bulmuş?", "Anladım."], analyses=[ANALYSIS] * 2)
    for text in MESSAGES:
        handle_message(db, talk, text, llm)

    turns = neden_deneyi.rebuild(db, neden_deneyi.find_conversation(db, "defterimi"))

    assert [t["talimat"] for t in turns] == [system for system, _ in llm.calls]
    assert [t["gecmis"] for t in turns] == [history for _, history in llm.calls]
    assert all(t["ayni"] for t in turns)
    assert db.scalars(select(User.nickname)).all() == ["ayse"]


def test_her_parca_gercek_talimatta_bulunur_ve_cikar(db):
    user = User(nickname="ayse", password_hash="-")
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, age_range="25-34"))
    talk = Conversation(user_id=user.id)
    db.add(talk)
    db.commit()
    llm = FakeLLM(replies=["Defterini nereden bulmuş?", "Anladım."], analyses=[ANALYSIS] * 2)
    for text in MESSAGES:
        handle_message(db, talk, text, llm)
    system = llm.calls[-1][0]
    for name, heading in neden_deneyi.SECTIONS.items():
        if name == "bilgi":  # test veritabanında bilgi tabanı yok
            continue
        assert heading in system
        assert heading not in neden_deneyi.without(system, {name})
    for start in neden_deneyi.CAUTION:
        assert start in system
        assert start not in neden_deneyi.without(system, {"ihtiyat"})
    assert "## Güvenlik" in neden_deneyi.without(system, set(neden_deneyi.SECTIONS))


def test_rapor_yazilir():
    turn = {"mesaj": "a", "canli": "b", "talimat": "c"}
    results = {v: [["Şimdilik bekle."]] for v in neden_deneyi.VARIANTS}
    assert "1/1" in neden_deneyi.report([turn], results, "not")


def test_bdt_adimi_strateji_yerine_gelir():
    system = "Giriş\n\n## Bu yanıt için strateji: x\n- eski\n\n## Güvenlik\n- kural"
    removed = neden_deneyi.VARIANTS["BDT adımı açık"]
    made = [neden_deneyi.variant_prompt(system, removed, i) for i in range(4)]
    assert all("eski" not in m and "- kural" in m for m in made)
    assert neden_deneyi.THOUGHT in made[1] and neden_deneyi.EXAMINE in made[3]
