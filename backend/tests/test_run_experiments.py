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
