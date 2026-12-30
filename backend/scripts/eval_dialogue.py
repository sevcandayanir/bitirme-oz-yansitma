"""Uzun sohbet setini bugünkü kodla çalıştırır ve yalnızca otomatik denetimleri sayar.

  docker compose exec backend python -m scripts.eval_dialogue
  docker compose exec backend python -m scripts.eval_dialogue --only t1 d2

Yanıtların doğal olup olmadığını bu betik ölçmez; o puan formla alınır (scripts/form_yanit.py).
Yanıtlar ve kalan denetimler eval/sonuclar/sohbet_<tarih-saat>.json dosyasına yazılır.
Konuşmalar uydurmadır; geçici kullanıcı ve bütün kayıtları sonda silinir.
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

import yaml

from app.chat.models import Message
from app.evaluation.dialogue import LAYERS, count, evaluate
from app.llm.base import LLMClient
from scripts.olcum import client_for, cost, cost_text, temporary_conversation, turn

DEFAULT_FILE = Path("eval/sohbet_seti_tr.yaml")
OUTPUT_DIR = Path("eval/sonuclar")
COUNTED = {
    "tekrar": "Tekrarla başlamayan",
    "ayni_kalip": "Aynı söyleyişi yinelemeyen",
    "kalip": "Kalıp cümle içermeyen",
    "yedek": "Yedek metin olmayan",
    "yabanci_yazi": "Başka alfabeden harf içermeyen",
    "kopya": "Örnek cümleyi kopyalamayan",
}


def run_talk(talk: dict, llm: LLMClient) -> list[dict]:
    """Bir konuşmanın turları: mesaj, yanıt, kural, denetimler."""
    turns: list[dict] = []
    with temporary_conversation() as (db, conversation):
        for fixed in talk.get("oncesi", []):
            for role, text in (("user", fixed["metin"]), ("assistant", fixed["yanit"])):
                db.add(Message(conversation_id=conversation.id, role=role, content=text))
                db.flush()  # sıra, kayıt zamanından gelir
        db.commit()
        for step in talk["mesajlar"]:
            found = turn(db, conversation, step["metin"], llm)
            checks = evaluate(
                step.get("olcut", {}),
                step["metin"],
                found["yanit"],
                found["tur"],
                found["iz"],
                earlier=[t["yanit"] for t in turns],
            )
            turns.append(
                {
                    "mesaj": step["metin"],
                    "yanit": found["yanit"],
                    "tur": found["tur"],
                    "kural": found["iz"].get("strategy", {}).get("rule_id"),
                    "denetimler": checks,
                }
            )
    return turns


def summary(runs: dict[str, list[dict]]) -> list[str]:
    checks = [c for turns in runs.values() for t in turns for c in t["denetimler"]]
    counts = [(title, count(checks, "yanit", name)) for name, title in COUNTED.items()]
    counts += [(f"{title} denetimleri", count(checks, layer)) for layer, title in LAYERS.items()]
    return [f"{title}: {passed}/{total}" for title, (passed, total) in counts]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", help="yalnızca bu konuşmalar (ör. t1 a1)")
    parser.add_argument("--max-usd", type=float, default=1.0)
    args = parser.parse_args()
    plan = yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8"))
    llm = client_for()
    runs: dict[str, list[dict]] = {}
    for talk in plan["konusmalar"]:
        if args.only and talk["id"] not in args.only:
            continue
        if (cost(llm) or 0) >= args.max_usd:
            print("Maliyet sınırı; kalan konuşmalar atlandı.")
            break
        runs[talk["id"]] = run_talk(talk, llm)
        print(f"  {talk['id']} bitti", flush=True)

    raw = {
        name: [
            {
                **{k: t[k] for k in ("mesaj", "yanit", "tur", "kural")},
                "kalan": [f"{c.layer}/{c.name}" for c in t["denetimler"] if not c.passed],
            }
            for t in turns
        ]
        for name, turns in runs.items()
    }
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"sohbet_{datetime.now():%Y%m%d_%H%M}.json"
    out.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        "\n".join(
            [*summary(runs), f"Model: {llm.model}; maliyet: {cost_text(llm)}", f"backend/{out}"]
        )
    )


if __name__ == "__main__":
    main()
