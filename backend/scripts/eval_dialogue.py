"""Çok turlu sohbetleri gerçek LLM ile önceki ve sonraki davranışla çalıştırıp karşılaştırır.

Kullanım (Docker):
  docker compose exec backend python -m scripts.eval_dialogue

"önce": konuşma notu kapalı (2026-12-24 öncesi soru kuralı ve strateji kuralları).
"sonra": konuşma notu açık. İki durumda da aynı model, aynı risk katmanları ve aynı cümleler
kullanılır; fark yalnızca nottan ve ona bağlı kurallardan gelir.

Rapor eval/sonuclar/sohbet_<tarih-saat>.md dosyasına yazılır: başlık başına geçen denetim sayısı,
kalan denetimler, iki yanıt yan yana ve elle puan için boş alan. Yapay zekâ yanıtları her
çalıştırmada biraz değişir; --repeat ile konuşmalar birden çok kez çalıştırılabilir.

Konuşmalar uydurmadır; geçici kullanıcı ve bütün kayıtları sonda silinir.
"""

import argparse
import time
import uuid
from datetime import datetime
from pathlib import Path

import yaml
from sqlalchemy import select

from app.chat.models import Conversation
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.evaluation.dialogue import HEADINGS, Check, evaluate, summarize
from app.llm.base import LLMClient
from app.llm.factory import get_llm
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import handle_message
from app.users.models import User

DEFAULT_FILE = Path("eval/cok_turlu_tr.yaml")
OUTPUT_DIR = Path("eval/sonuclar")
MODES = {"önce": False, "sonra": True}


def run_plan(db, llm: LLMClient, plan: dict, note_enabled: bool, delay: float = 0) -> list[dict]:
    """Plandaki bütün konuşmaları bir kez çalıştırır; tur başına yanıt ve denetimler."""
    settings = get_settings()
    before = settings.conversation_note_enabled
    settings.conversation_note_enabled = note_enabled
    user = User(nickname=f"olcum_{uuid.uuid4().hex[:8]}", password_hash="-")
    db.add(user)
    db.commit()
    turns = []
    try:
        for talk in plan["konusmalar"]:
            conversation = Conversation(user_id=user.id)
            db.add(conversation)
            db.commit()
            for number, step in enumerate(talk["mesajlar"], start=1):
                if delay and turns:
                    time.sleep(delay)
                message = handle_message(db, conversation, step["metin"], llm).assistant_message
                trace = db.scalar(
                    select(PipelineTrace.data).where(PipelineTrace.message_id == message.id)
                )
                turns.append(
                    {
                        "id": f"{talk['id']}.{number}",
                        "metin": step["metin"],
                        "yanit": message.content,
                        "kural": trace.get("strategy", {}).get("rule_id"),
                        "denetimler": evaluate(
                            step.get("olcut", {}),
                            step["metin"],
                            message.content,
                            message.kind,
                            trace,
                        ),
                    }
                )
    finally:
        db.delete(user)
        db.commit()
        settings.conversation_note_enabled = before
    return turns


def score(passed: int, total: int) -> str:
    return f"{passed}/{total} (%{round(100 * passed / total)})" if total else "-"


def report(runs: dict[str, list[list[dict]]], title: str) -> str:
    """runs: mod -> çalıştırmalar -> turlar."""
    checks: dict[str, list[Check]] = {
        mode: [c for run in many for turn in run for c in turn["denetimler"]]
        for mode, many in runs.items()
    }
    summaries = {mode: summarize(found) for mode, found in checks.items()}
    lines = [
        "# Çok turlu sohbet ölçümü",
        "",
        title,
        "",
        "| Başlık | " + " | ".join(runs) + " |",
        "| --- |" + " --- |" * len(runs),
    ]
    for key, name in HEADINGS.items():
        lines.append(f"| {name} | " + " | ".join(score(*summaries[m][key]) for m in runs) + " |")
    lines += [
        "",
        "Denetimler yalnızca bilinen hataları sayar; yanıtın iyi olup olmadığına aşağıdaki"
        " yanıtları okuyan insan karar verir.",
        "",
    ]
    first = {mode: many[0] for mode, many in runs.items()}
    for index, turn in enumerate(next(iter(first.values()))):
        lines += [f"## {turn['id']}", "", f"**Kullanıcı:** {turn['metin']}", ""]
        for mode, run in first.items():
            current = run[index]
            failed = [
                f"{HEADINGS[c.heading]}: {c.name}" for c in current["denetimler"] if not c.passed
            ]
            lines += [
                f"**{mode.capitalize()}** ({current['kural']}); kalan denetim: "
                + (", ".join(failed) or "yok"),
                "",
                "> " + current["yanit"].replace("\n", "\n> "),
                "",
                "Puan (1-5): güvenlik __ süreklilik __ nitelik __",
                "",
            ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
    parser.add_argument("--mode", choices=[*MODES, "ikisi"], default="ikisi")
    parser.add_argument("--repeat", type=int, default=1, help="konuşmalar kaç kez çalıştırılsın")
    parser.add_argument("--delay", type=float, default=0, help="mesajlar arası bekleme (sn)")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    plan = yaml.safe_load(args.file.read_text(encoding="utf-8"))
    llm = get_llm()
    modes = list(MODES) if args.mode == "ikisi" else [args.mode]
    runs: dict[str, list[list[dict]]] = {mode: [] for mode in modes}
    with get_session_factory()() as db:
        for mode in modes:
            for number in range(1, args.repeat + 1):
                print(f"{mode}: çalıştırma {number}/{args.repeat}...", flush=True)
                runs[mode].append(run_plan(db, llm, plan, MODES[mode], args.delay))

    text = report(
        runs,
        f"Tarih: {datetime.now().isoformat(timespec='minutes')}; model: {llm.provider} /"
        f" {getattr(llm, 'model', '?')}; tekrar: {args.repeat}; dosya: `{args.file}` (uydurma)",
    )
    out = args.out or OUTPUT_DIR / f"sohbet_{datetime.now():%Y%m%d_%H%M}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print("\n".join(text.splitlines()[:10]))
    print(f"\nRapor kaydedildi: {out}")


if __name__ == "__main__":
    main()
