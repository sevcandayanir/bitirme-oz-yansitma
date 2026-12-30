"""Form (1-5 puan) ve uydurma kişi testi betikleri. Modeller sahtedir."""

import csv
import json
import zipfile

import pytest
import yaml

from app.core.config import get_settings
from app.llm.base import LLMError
from app.llm.factory import get_llm_client
from app.llm.fake import FakeLLM
from app.users.models import User
from scripts import form_gorsel, form_olustur, form_sonuc, form_yanit, kisi_testi, olcum

PLAN = yaml.safe_load(form_yanit.SET_FILE.read_text(encoding="utf-8"))
PEOPLE = yaml.safe_load(kisi_testi.SET_FILE.read_text(encoding="utf-8"))["kisiler"]
VERSIONS = form_olustur.VERSIONS
TEXT = dict(zip(VERSIONS, ("Bir", "İki", "Üç"), strict=True))


@pytest.fixture
def answers():
    return {
        v: {
            "model": f"model-{v}",
            "maliyet": 0.4,
            "tur_sayisi": 40,
            "yanit": {
                t["id"]: {"yanit": f"{TEXT[v]} {t['id']}", "sureler_ms": [2000, 4000]}
                for t in PLAN["konusmalar"]
            },
        }
        for v in VERSIONS
    }


def test_sets_are_complete_and_pictures_are_current():
    talks = PLAN["konusmalar"]
    assert len(talks) == 12 and len(PEOPLE) == 12
    marks = json.loads((form_gorsel.IMAGE_DIR / "ozet.json").read_text(encoding="utf-8"))
    assert marks == {t["id"]: form_gorsel.fingerprint(t) for t in talks}
    assert all((form_gorsel.IMAGE_DIR / f"{t['id']}.png").exists() for t in talks)
    assert all(6 <= len(p["asamalar"]) <= 10 for p in PEOPLE)


def test_every_version_answers_the_same_conversation(db):
    """Botun kendi yanıtı değil setteki sabit yanıt sonraki tura geçer; kayıtlar silinir."""
    talk = PLAN["konusmalar"][0]
    llm = FakeLLM(replies=["Kendi yanıtım.", "Kendi yanıtım 2.", "Son yanıt."])
    found = form_yanit.answer(talk, llm)
    assert found["yanit"] == "Son yanıt." and found["hata"] is None
    assert len(found["sureler_ms"]) == len(talk["oncesi"]) + 1
    expected = [t for s in talk["oncesi"] for t in (s["metin"], s["yanit"])] + [talk["son"]]
    assert [m.content for m in llm.calls[-1][1]] == expected
    assert db.query(User).count() == 0


def test_model_error_is_reported_instead_of_scored(db):
    assert form_yanit.answer(PLAN["konusmalar"][0], FakeLLM(fail=True))["hata"]


def test_form_hides_versions_and_balances_letters(answers):
    form, key = form_olustur.build(PLAN, answers, seed=3)
    assert len(key) == 36
    for version in VERSIONS:
        letters = [k[-1] for k, v in key.items() if v["surum"] == version]
        assert sorted(letters) == sorted("ABC" * 4)
    for page in form["sohbetler"]:
        for reply in page["yanitlar"]:
            code = form_sonuc.COLUMN.match(reply["soru"])[1]
            version = key[code]["surum"]
            assert reply["yanit"].startswith(f"BetweenUs: {TEXT[version]} ")
    texts = [{k: v for k, v in page.items() if k != "resim"} for page in form["sohbetler"]]
    script = form_olustur.SCRIPT % json.dumps([form["giris"], texts], ensure_ascii=False)
    assert not any(word in script.lower() for word in ("gemini", "gpt", "openai", "model-"))
    titles = [r["soru"] for p in form["sohbetler"] for r in p["yanitlar"]]
    assert len(set(titles)) == 36  # CSV sütunları birbirine karışmasın


@pytest.mark.parametrize("zipped", [False, True])
def test_scores_are_read_back_per_rater_and_version(tmp_path, answers, zipped):
    form, key = form_olustur.build(PLAN, answers, seed=3)
    titles = [r["soru"] for p in form["sohbetler"] for r in p["yanitlar"]]
    points = {"eski": 2, "yeni": 4, "yeni_gemini": 5}
    header = ["Zaman damgası", "Rumuz", *titles, "Eklemek istediğiniz bir şey var mı?"]
    good = [points[key[form_sonuc.COLUMN.match(t)[1]]["surum"]] for t in titles]
    file = tmp_path / "yanitlar.csv"
    with file.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows([header, ["x", "a", *good, ""], ["y", "a", *([3] * 36), "iyi"]])
    if zipped:
        with zipfile.ZipFile(tmp_path / "yanitlar.csv.zip", "w") as archive:
            archive.write(file, "form.csv")
        file.unlink()
    found = form_sonuc.scores(form_sonuc.read_rows(tmp_path), key)
    text = form_sonuc.report(found, answers)
    # Aynı rumuzu kullanan iki kişi ayrı satırlarda kalır.
    assert "2 kişi, 72 puan" in text
    assert "| a | 2.00 | 4.00 | 5.00 |" in text and "| a | 3.00 | 3.00 | 3.00 |" in text
    assert (
        "| Yeni sürüm (ChatGPT), model-yeni | 3.50 | 12/24 | 0/24 | 3.0 sn | 0.01000 dolar" in text
    )


def test_score_outside_the_scale_is_an_error():
    with pytest.raises(ValueError, match="1-5"):
        form_sonuc.scores([{"1A. x": "0"}], {"1A": {"surum": "yeni", "konu": "x"}})


def test_missing_key_is_named(monkeypatch):
    for name in ("LLM_PROVIDER", *olcum.KEYS["gemini"]):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit, match="GEMINI_KEY"):
        olcum.client_for("gemini")
    before = get_settings().model_copy()
    monkeypatch.setenv("GEMINI_KEY", "test")
    try:
        client = olcum.client_for("gemini")
        assert (client.provider, client.model) == ("gemini", "gemini-3.1-flash-lite")
    finally:
        for field in ("llm_provider", "llm_api_key", "llm_model"):
            setattr(get_settings(), field, getattr(before, field))
        get_llm_client.cache_clear()


def test_persona_chat_marks_problem_replies(db):
    class Llm(FakeLLM):
        def generate_structured(self, system, messages, schema):
            if schema is kisi_testi.Review:
                return schema(
                    sorunlar=[
                        {"yanit_no": 2, "tur": "ihtiyac_karsilanmadi", "neden": "<b>soru</b>"},
                        {"yanit_no": 99, "tur": "bos_yanit", "neden": "yok"},
                    ]
                )
            return super().generate_structured(system, messages, schema)

    llm = Llm()
    talk = kisi_testi.run_person(PEOPLE[0], llm)
    assert talk["hata"] is None and len(talk["turlar"]) == len(PEOPLE[0]["asamalar"])
    assert any("ihtiyaç karşılanmadı" in i for i in talk["turlar"][1]["isaret"])
    page = kisi_testi.page([talk], "not")
    assert "&lt;b&gt;soru" in page and PEOPLE[0]["baslik"] in page
    assert db.query(User).count() == 0


def test_error_in_an_earlier_turn_does_not_touch_the_scored_reply(db):
    """Yalnızca sabit yanıtlı bir turda kesinti olursa son yanıt yine modelin yanıtıdır."""

    class Llm(FakeLLM):
        calls_made = 0

        def generate(self, system, messages):
            self.calls_made += 1
            if self.calls_made == 1:
                raise LLMError("ReadTimeout")
            return super().generate(system, messages)

    talk = PLAN["konusmalar"][0]
    llm = Llm(replies=["Kendi yanıtım.", "Son yanıt."])
    found = form_yanit.answer(talk, llm)
    assert found["yanit"] == "Son yanıt." and found["hata"] is None
    expected = [t for s in talk["oncesi"] for t in (s["metin"], s["yanit"])] + [talk["son"]]
    assert [m.content for m in llm.calls[-1][1]] == expected


def test_fallback_reason_and_foreign_letters_are_visible(db):
    person = {**PEOPLE[0], "asamalar": PEOPLE[0]["asamalar"][:2]}
    replies = ["Merhaba", "Seni seviyorum.", "Seni seviyorum.", "Bugün", "इनमें hangisi olur?"]
    talk = kisi_testi.run_person(person, FakeLLM(replies=replies))
    first, second = talk["turlar"]
    assert first["denetim"] == ["1. deneme R5 (engelleyici)", "2. deneme R5 (engelleyici)"]
    assert "yedek metin" in first["isaret"]
    assert "başka alfabeden harf" in second["isaret"]
    assert "R5" in kisi_testi.page([talk], "not")
