"""Aşama 6 revizyonu E1-E7 (Sevcan'ın 2026-12-09 kararları; ikinci gerçek LLM deneyinden sonra).

Her madde için ayrı testler. Önceki testler korunmuştur; anlamı bilinçli olarak değişen eski
testler kendi dosyalarında açıklamalıdır (ör. test_reproposed_hypothesis_is_not_evidence).
"""

import pytest

from app.analysis.emotion_guard import check_stated_emotions, mention
from app.orchestrator.pipeline import (
    INTERPERSONAL_INSTRUCTION,
    NO_QUESTION_INSTRUCTION,
    hypothesis_instruction,
)
from app.strategy import selector
from app.strategy.hypotheses import BASIS_LABELS, Evidence
from tests.test_strategy import (
    analysis,
    analysis_json,
    hypotheses_rows,
    hypothesis_events,
    last_trace,
    send,
)


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


# --- E1: söylenmeyen duygu tahmine taşınır; olumsuzluk ve bağlam dikkate alınır ---------------


@pytest.mark.parametrize(
    ("emotion", "text", "expected"),
    [
        ("kiskanclik", "Onu çok kıskanıyorum.", "soylendi"),
        ("kiskanclik", "Hayır, arkadaşımı kıskanmıyorum.", "olumsuz"),
        ("kiskanclik", "Ben kıskanç değilim.", "olumsuz"),
        ("kiskanclik", "Kıskanmadım hiç.", "olumsuz"),
        ("kiskanclik", "Onu kıskanmaktan yoruldum.", "soylendi"),  # olumlu mastar
        ("kiskanclik", "Kıskanmıyorum dedim ama aslında kıskanıyorum.", "soylendi"),
        ("kiskanclik", "Sürekli dikkatin onda olmasını istemiyorum.", "yok"),
        ("haset", "Ona haset etmiyorum.", "olumsuz"),
        ("haset", "Başarısına imreniyorum.", "soylendi"),
        ("ofke", "Sadece bazen sinirimi bozuyor.", "soylendi"),
        ("ofke", "Ona KIZGINIM.", "soylendi"),
        ("ofke", "Kızgın değilim.", "olumsuz"),
        ("sevgi", "Arkadaşımı çok seviyorum.", "soylendi"),
        ("sevgi", "Onu sevmiyorum.", "olumsuz"),
        ("sucluluk", "Kendimi suçlu hissediyorum.", "soylendi"),
        ("sucluluk", "Suçlu değilim.", "olumsuz"),
    ],
)
def test_e1_mention_handles_negation(emotion, text, expected) -> None:
    assert mention(emotion, text) == expected


def test_e1_unstated_emotion_moves_to_guess() -> None:
    raw = analysis(duygular=["kiskanclik", "haset"], olasi_duygular=["yetersizlik"])
    text = "bilmem sürekli dikkatin onda olmasını istemiyorum zaten çok güzel biri"

    result = check_stated_emotions(text, raw)

    assert result.analysis.duygular == ["belirsiz"]
    assert result.analysis.olasi_duygular == ["yetersizlik", "kiskanclik", "haset"]
    assert result.moved_to_guess == ["kiskanclik", "haset"]


def test_e1_negated_emotion_is_not_labelled_at_all() -> None:
    """ "Kıskanmıyorum" ne bilinen ne tahmin kıskançlıktır."""
    raw = analysis(duygular=["kiskanclik", "ofke"], olasi_duygular=["kiskanclik", "haset"])
    text = "Hayır, arkadaşımı kıskanmıyorum. Sadece bazen sinirimi bozuyor."

    result = check_stated_emotions(text, raw)

    assert result.analysis.duygular == ["ofke"]
    assert result.analysis.olasi_duygular == ["haset"]
    assert result.dropped_negated == ["kiskanclik"]


def test_e1_unchecked_emotions_are_kept() -> None:
    """Kök listesi olmayan duygular (ör. hayal kırıklığı) silinmez; yalnızca kök listesi olan
    duygular denetlenir. (Ç2, 2026-12-16: üzüntü artık kök listesinde; örnek değiştirildi.)"""
    result = check_stated_emotions(
        "Bugün beklediğim hiçbir şey olmadı.", analysis(duygular=["hayal_kirikligi"])
    )
    assert result.analysis.duygular == ["hayal_kirikligi"]
    assert result.moved_to_guess == []


def test_e1_guard_runs_in_pipeline_and_blocks_false_evidence(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Deney 1 tur 3: analiz kıskançlık/haseti "söylenen" yazdı; kanıt sayılmamalı."""
    fake_llm.analyses = [
        analysis_json(
            duygular=["kiskanclik", "haset"],
            olasi_mekanizmalar=["kiskanclik", "haset"],
            kisilerarasi_etki="olumsuz_davranis",
        )
    ]
    send(
        client,
        auth_headers,
        conversation_id,
        "bilmem sürekli dikkatin onda olmasını istemiyorum en azından kötü giyinsin",
    )

    trace = last_trace(db)
    assert trace["analysis"]["duygular"] == ["belirsiz"]
    assert trace["emotion_guard"]["moved_to_guess"] == ["kiskanclik", "haset"]
    assert all(h["basis"] is None for h in trace["hypotheses"]["active"])
    assert trace["strategy"]["rule_id"] != "K13_kiskanclik_karsilastirma"


# --- E2: sistemin kendi tahminini tekrar etmesi hiçbir koşulda kanıt değildir -----------------


def test_e2_repetition_is_not_a_basis() -> None:
    assert set(BASIS_LABELS) == {"dogrulandi", "ifade_edilen_duygu"}


def test_e2_repeated_guess_never_selects_jealousy_rule(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json(olasi_mekanizmalar=["haset"]) for _ in range(4)]
    for text in ("Onun başarısı.", "Yine o.", "Hep o.", "Sürekli o."):
        send(client, auth_headers, conversation_id, text)
        # PR A: 3. mesajdan sonra BDT izin sorusu gelebilir; kıskançlık kuralı hiç seçilmez.
        assert last_trace(db)["strategy"]["rule_id"] in ("K20_varsayilan", "K19b_bdt_onay")


def test_e2_stated_emotion_still_counts(client, auth_headers, conversation_id, fake_llm, db):
    """Kanıt merdiveninin kalan basamağı: kullanıcının kendi söylediği duygu."""
    fake_llm.analyses = [analysis_json(duygular=["haset"], olasi_mekanizmalar=["haset"])]
    send(client, auth_headers, conversation_id, "Ona haset ediyorum, keşke onun yerinde olsam.")

    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == "K13_kiskanclik_karsilastirma"
    assert trace["hypotheses"]["active"][0]["basis"] == "ifade_edilen_duygu"


# --- E3: ret turunda yeni tahmin yok; kullanıcının kelimesiyle açık soru -------------------------


def rejection_conversation(client, auth_headers, conversation_id, fake_llm):
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["kiskanclik"], kisilerarasi_etki="olumsuz_davranis"),
        analysis_json(
            duygular=["ofke"],
            olasi_duygular=["kiskanclik", "haset"],
            olasi_mekanizmalar=["birikmis_kizginlik", "haset"],
            sorulan_hipotez_cevabi="ret",
            reddedilen_hipotezler=["kiskanclik"],
            kisilerarasi_etki="olumsuz_davranis",
        ),
    ]
    fake_llm.replies = ["Onun gördüğü ilgi seni rahatsız ediyor olabilir mi?", "Yanıt."]
    send(client, auth_headers, conversation_id, "Ona bilerek kötü kıyafet seçiyorum.")
    send(
        client,
        auth_headers,
        conversation_id,
        "Hayır, arkadaşımı kıskanmıyorum. Sadece bazen sinirimi bozuyor.",
    )


def test_e3_rejection_turn_records_no_new_guess(
    client, auth_headers, conversation_id, fake_llm, db
):
    rejection_conversation(client, auth_headers, conversation_id, fake_llm)

    rows = hypotheses_rows(db)
    assert rows["kiskanclik"].status == "reddedildi"
    assert "birikmis_kizginlik" not in rows and "haset" not in rows
    trace = last_trace(db)
    assert trace["hypotheses"]["active"] == []
    assert any("ret turunda" in i for i in trace["hypotheses"]["ignored"])


def test_e3_rejection_turn_instruction(client, auth_headers, conversation_id, fake_llm, db):
    rejection_conversation(client, auth_headers, conversation_id, fake_llm)

    system, _ = fake_llm.calls[1]
    assert "REDDETTİKLERİ" in system
    assert "DOĞRULANMAMIŞ tahminler" not in system
    assert "kendi ifadesini merkeze al ve onun üzerinden tek bir açık uçlu soru sor" in system
    # Önceki yanıt soru sorduğu hâlde ret turunda "soru sorma" talimatı eklenmez.
    assert NO_QUESTION_INSTRUCTION not in system
    llm = last_trace(db)["llm"]
    assert (llm["rejection_turn"], llm["verification_target"], llm["no_question_turn"]) == (
        True,
        None,
        False,
    )


def test_e3_existing_guess_is_left_out_of_rejection_instruction() -> None:
    found = [Evidence("haset", "dogrulanmamis", "onceki_tur", None)]
    text = hypothesis_instruction(found, None, ["kiskanclik"])
    assert "haset" not in text
    assert "kıskançlık" in text


def test_e3_no_question_instruction_does_not_invite_new_interpretation() -> None:
    assert "gözlem" not in NO_QUESTION_INSTRUCTION
    assert "yeni bir açıklama, neden ya da tahmin ekleme" in NO_QUESTION_INSTRUCTION


# --- E4: karşı tarafın bakış açısı bağlama göre; tekrar, uyarı ve nasihat yok -----------------


def test_e4_instruction_forbids_warnings_and_assumed_feelings() -> None:
    assert "Uyarı, nasihat ya da sonuç tahmini yapma" in INTERPERSONAL_INSTRUCTION
    assert "karşı tarafın ne hissettiğini kesin" in INTERPERSONAL_INSTRUCTION
    assert "haklarını görünür kıl" not in INTERPERSONAL_INSTRUCTION
    template = selector.instructions("oz_farkindalik_bdt")
    assert "nasıl etkileyebileceğini nazikçe görünür kıl" not in template


def test_e4_perspective_is_not_offered_in_consecutive_turns(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [
        analysis_json(kisilerarasi_etki="olumsuz_davranis", davranis_beyani=True),
        analysis_json(kisilerarasi_etki="olumsuz_davranis", konusma_amaci="duyguyu_anlamak"),
        analysis_json(kisilerarasi_etki="olumsuz_davranis", konusma_amaci="duyguyu_anlamak"),
        analysis_json(kisilerarasi_etki="olumsuz_davranis", konusma_amaci="duyguyu_anlamak"),
    ]
    fake_llm.replies = ["Ne niyetle?", "Anlıyorum.", "Anlıyorum.", "Anlıyorum."]
    allowed = []
    for text in ("Ona kötü kıyafet seçiyorum.", "Bilmiyorum.", "Sadece öyle.", "Evet."):
        send(client, auth_headers, conversation_id, text)
        allowed.append(last_trace(db)["llm"]["perspective_allowed"])

    # İlk tur: önce niyet anlaşılır. Sonra izin verilir ama art arda iki turda verilmez.
    assert allowed == [False, True, False, True]
    assert "Bu yanıtta karşı tarafın bakış açısını gündeme getirme." in fake_llm.calls[2][0]
    assert "tek bir açık soru olarak gündeme getirebilirsin" in fake_llm.calls[1][0]


def test_e4_no_perspective_in_verification_turn(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [
        analysis_json(kisilerarasi_etki="olumsuz_davranis", olasi_mekanizmalar=["kiskanclik"]),
        analysis_json(kisilerarasi_etki="olumsuz_davranis", olasi_mekanizmalar=["kiskanclik"]),
    ]
    fake_llm.replies = ["Ne niyetle?", "Onun gördüğü ilgi seni rahatsız ediyor olabilir mi?"]
    send(client, auth_headers, conversation_id, "Ona kötü kıyafet seçiyorum.")
    send(client, auth_headers, conversation_id, "Çirkin olsun istiyorum.")

    llm = last_trace(db)["llm"]
    assert llm["verification_target"] == "kiskanclik"
    assert llm["perspective_allowed"] is False


# --- E5 (revize): kesin yargı / ihtiyatlı yorum / açık soru; sözcük yasağı yok -----------------


def test_e5_hypothesis_instruction_has_no_word_ban() -> None:
    found = [Evidence("haset", "dogrulanmamis", "bu_mesaj", None)]
    text = hypothesis_instruction(found, found[0], [])
    assert "gibi görünüyor" not in text
    assert "kesin gerçek ya da neden-sonuç gibi sunma" in text
    assert "kullanıcının reddedebileceği biçimde" in text


# --- E6: "sinir" öfke keşfini açar, mekanizma çıkarılmaz ----------------------------------------


def test_e6_stated_anger_opens_word_exploration_without_mechanism(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json(duygular=["ofke"], olasi_mekanizmalar=["haset"])]
    send(client, auth_headers, conversation_id, "Arkadaşım bazen sinirimi bozuyor.")

    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == "K14b_soylenen_ofke"
    assert trace["strategy"]["template"] == "kelime_kesfi"
    assert trace["llm"]["hypothesis_instruction"] is False
    assert trace["llm"]["verification_target"] is None
    system, _ = fake_llm.calls[0]
    assert "kendi kelimesiyle keşif" in system
    assert "Olası mekanizmalar" not in system


def test_e6_anger_with_distortion_keeps_socratic_rule() -> None:
    decision = selector.select("low", analysis(duygular=["ofke"], carpitma="asiri_genelleme"))
    assert decision.kural_id == "K16_carpitma"


def test_e6_guessed_anger_does_not_trigger() -> None:
    decision = selector.select("low", analysis(olasi_duygular=["ofke"]))
    assert decision.kural_id == "K20_varsayilan"


# --- E7: çelişkili duygu, patolojik ya da tutarsız gibi sunulmaz --------------------------------


def test_e7_field_defaults_to_false() -> None:
    assert analysis().celiskili_duygu is False


def test_e7_mixed_feelings_rule_and_template(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(
            duygular=["sevgi"],
            celiskili_duygu=True,
            konusma_amaci="duyguyu_anlamak",
            olasi_mekanizmalar=["sosyal_karsilastirma"],
        )
    ]
    send(
        client,
        auth_headers,
        conversation_id,
        "Arkadaşımı çok seviyorum ama başarılı olduğunda mutlu olamıyorum.",
    )

    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == "K12b_celiskili_duygu"
    assert trace["strategy"]["template"] == "celiskili_duygu"
    system, _ = fake_llm.calls[0]
    assert "olağan bir insan deneyimi" in system
    assert "sorun, çatışma, tutarsızlık" in system
    # Sosyal karşılaştırma ihtimali tek soruyla araştırılabilir (Deney 3 beklentisi).
    assert trace["llm"]["verification_target"] == "sosyal_karsilastirma"


def test_e7_change_ambivalence_stays_motivational() -> None:
    """Değişim kararsızlığı (K8) çelişkili duygudan önce gelir; iki alan ayrıdır."""
    decision = selector.select("low", analysis(kararsizlik=True, celiskili_duygu=True))
    assert decision.kural_id == "K8_kararsizlik"


def test_e3_ignored_proposals_are_audited(client, auth_headers, conversation_id, fake_llm, db):
    """Ret turunda yok sayılan öneriler denetim kaydına yazılır."""
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["kiskanclik", "haset"]),
        analysis_json(
            duygular=["ofke"], reddedilen_hipotezler=["kiskanclik"], olasi_mekanizmalar=["haset"]
        ),
    ]
    send(client, auth_headers, conversation_id, "Herkes ona bakıyor.")
    send(client, auth_headers, conversation_id, "Kıskanmıyorum, sadece sinirleniyorum.")

    events = [(m, e.event) for m, e in hypothesis_events(db)]
    assert ("kiskanclik", "ret") in events
    assert ("haset", "yok_sayildi") in events
