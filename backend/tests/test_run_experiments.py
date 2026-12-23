"""Deney betiği sahte LLM ile uçtan uca çalışır ve rapor yazar (gerçek LLM gerekmez)."""

import sys

from sqlalchemy import func, select

from app.core.config import get_settings
from app.users.models import User
from scripts import run_experiments


def test_experiment_script_writes_report_and_cleans_up(tmp_path, monkeypatch, fake_llm, db):
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    monkeypatch.setattr(run_experiments, "get_llm", lambda: fake_llm)
    out = tmp_path / "rapor.md"
    monkeypatch.setattr(sys, "argv", ["run_experiments", "--delay", "0", "--out", str(out)])

    run_experiments.main()

    report = out.read_text(encoding="utf-8")
    for heading in ("Deney 1 — tur 1", "Deney 2 — hipotez reddi", "Deney 3", "Deney 4"):
        assert heading in report
    assert report.count("**1. Analiz JSON'u**") == 6
    assert "Uygunluk:" in report and "**3. LLM yanıtı**" in report
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(User)) == 0  # geçici kullanıcı silindi


def test_compare_reports_side_by_side(tmp_path, monkeypatch, fake_llm, db):
    """İki rapor tur tur karşılaştırılır; farklı alanlar işaretlenir, raporlar değişmez."""
    from scripts import compare_experiments

    monkeypatch.setattr(get_settings(), "demo_mode", False)
    monkeypatch.setattr(run_experiments, "get_llm", lambda: fake_llm)
    old = tmp_path / "eski.md"
    old.write_text(
        "# Rapor\n\n### Deney 1 — tur 1\n\n**1. Analiz JSON'u**\n\n```json\n"
        '{"duygular": ["haset", "kiskanclik"], "dogrulanan_hipotezler": []}\n```\n\n'
        "- Strateji: oz_farkindalik_bdt (kural K12_kiskanclik_karsilastirma)\n"
        '- Hipotezler: {"active": []}\n\n**3. LLM yanıtı**\n\n'
        "> Bu seni rahatsız ediyor gibi görünüyor.\n\n"
        "**4. Bilgi tabanından gelen dokümanlar:** yok\n",
        encoding="utf-8",
    )
    original = old.read_text(encoding="utf-8")
    new = tmp_path / "yeni.md"
    monkeypatch.setattr(sys, "argv", ["run_experiments", "--delay", "0", "--out", str(new)])
    run_experiments.main()

    out = tmp_path / "karsilastirma.md"
    monkeypatch.setattr(sys, "argv", ["compare", str(old), str(new), "--out", str(out)])
    compare_experiments.main()

    report = out.read_text(encoding="utf-8")
    assert "## Deney 1 — tur 1" in report and "## Deney 3 — çelişkili duygu" in report
    assert "| Söylenen duygular **≠** | haset, kiskanclik |" in report
    assert "| İhtiyatlı ifadeler **≠** | gibi görünüyor | yok |" in report
    assert "| Kesin dil işaretleri | yok | yok |" in report
    assert old.read_text(encoding="utf-8") == original


def test_validation_note_lists_result_and_codes():
    note = run_experiments.validation_note(
        {
            "checked": True,
            "result": "yedek",
            "attempts": 2,
            "findings": [{"attempt": 1, "code": "R1", "action": "temizlenemedi"}],
        }
    )

    assert note == "yedek, 2 aday; bulgular: R1/temizlenemedi"
    assert "safety_flow" in run_experiments.validation_note(
        {"checked": False, "reason": "safety_flow"}
    )
