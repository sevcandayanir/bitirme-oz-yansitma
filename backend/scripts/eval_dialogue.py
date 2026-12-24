"""Aynı sohbetleri birkaç yanıt biçimiyle çalıştırır ve yanıtları yan yana gösterir.

Kullanım (Docker):
  docker compose exec backend python -m scripts.eval_dialogue

Varsayılan üç biçim:
  simdiki     2026-12-24 öncesi davranış (konuşma notu ve tekrar denetimi kapalı, klasik talimat)
  sade        konuşma notu + tekrar denetimi + sade yanıt talimatı
  sade-guclu  "sade" ile aynı, yalnızca yanıtı daha güçlü bir model yazar (--strong)
İsteğe bağlı: not (konuşma notu + tekrar denetimi, klasik talimat).
Risk ve mesaj analizi her biçimde aynı modelle (LLM_MODEL) yapılır.

Rapor eval/sonuclar/sohbet_<tarih-saat>.html dosyasına yazılır ve tarayıcıda açılır. Yanıtlar
A, B, C diye karışık sırada durur; hangisinin hangisi olduğu ve sayılar sayfanın sonunda kapalıdır.
Böylece seçim, etikete değil yanıta bakılarak yapılır.

Maliyet yalnızca OpenAI için, gerçek token sayısından hesaplanır; --max-usd aşılırsa durulur.
Konuşmalar uydurmadır; geçici kullanıcı ve bütün kayıtları sonda silinir.
"""

import argparse
import random
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from html import escape
from pathlib import Path

import yaml
from sqlalchemy import select

from app.chat.models import Conversation
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.evaluation.dialogue import HEADINGS, evaluate, summarize
from app.llm.base import LLMClient
from app.llm.factory import build_client
from app.llm.split import SplitLLM
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import handle_message
from app.users.models import User

DEFAULT_FILE = Path("eval/cok_turlu_tr.yaml")
OUTPUT_DIR = Path("eval/sonuclar")
STRONG_MODEL = "gpt-6.2-sol"

OLD = {"conversation_note_enabled": False, "echo_guard_enabled": False, "reply_style": "klasik"}
NOTE = {"conversation_note_enabled": True, "echo_guard_enabled": True, "reply_style": "klasik"}
PLAIN = {**NOTE, "reply_style": "sade"}
VARIANTS = {"simdiki": OLD, "not": NOTE, "sade": PLAIN, "sade-guclu": PLAIN}
DEFAULT_VARIANTS = ["simdiki", "sade", "sade-guclu"]

# 1 milyon token için ABD doları: girdi, önbellekten girdi, çıktı.
# Kaynak: developers.openai.com/api/docs/pricing (2026-12-24).
PRICES = {
    "gpt-6-luna": (0.10, 0.01, 0.50),
    "gpt-6.1-terra": (1.00, 0.05, 5.00),
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
}


def cost(client: LLMClient) -> float | None:
    """İstemcinin şimdiye kadarki maliyeti; fiyatı ya da token sayısı bilinmiyorsa None."""
    usage, price = getattr(client, "usage", None), PRICES.get(client.model)
    if usage is None or price is None:
        return None
    fresh = usage["input"] - usage["cached"]
    parts = zip((fresh, usage["cached"], usage["output"]), price, strict=True)
    return sum(tokens * rate for tokens, rate in parts) / 1_000_000


def run_plan(
    db,
    llm: LLMClient,
    plan: dict,
    options: dict,
    delay: float = 0,
    keep_going: Callable[[], bool] = lambda: True,
) -> list[dict]:
    """Plandaki konuşmaları verilen ayarlarla çalıştırır; tur başına yanıt ve denetimler."""
    settings = get_settings()
    before = {key: getattr(settings, key) for key in options}
    for key, value in options.items():
        setattr(settings, key, value)
    user = User(nickname=f"olcum_{uuid.uuid4().hex[:8]}", password_hash="-")
    db.add(user)
    db.commit()
    turns = []
    try:
        for talk in plan["konusmalar"]:
            if not keep_going():
                print("  Maliyet sınırına ulaşıldı; kalan konuşmalar atlandı.")
                break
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
                        "yanit": message.content,
                        "tur": message.kind,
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
            print(f"  {talk['id']} bitti", flush=True)
    finally:
        db.delete(user)
        db.commit()
        for key, value in before.items():
            setattr(settings, key, value)
    return turns


def score(passed: int, total: int) -> str:
    return f"{passed}/{total} (%{round(100 * passed / total)})" if total else "-"


STYLE = """
body{font:16px/1.5 system-ui,sans-serif;margin:24px auto;max-width:1200px;padding:0 16px;color:#222}
.turn{display:grid;gap:12px;margin:8px 0 24px;grid-template-columns:repeat(var(--n),1fr)}
.reply{background:#f6f3f5;border-radius:10px;padding:12px;white-space:pre-wrap}
.user{background:#e9f0fb;border-radius:10px;padding:10px 12px;font-weight:600}
table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:6px 10px;text-align:left}
@media(max-width:700px){.turn{grid-template-columns:1fr}}
"""


def report(plan: dict, runs: dict[str, list[dict]], order: list[str], notes: list[str]) -> str:
    """runs: biçim -> turlar. order: A, B, C sırasıyla biçimler."""
    letters = {name: chr(ord("A") + i) for i, name in enumerate(order)}
    by_id = {name: {t["id"]: t for t in turns} for name, turns in runs.items()}
    out = [
        '<!doctype html><html lang="tr"><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f"<title>Sohbet karşılaştırması</title><style>{STYLE}</style>",
        f'<body style="--n:{len(order)}"><h1>Sohbet karşılaştırması</h1>',
        "<p>Her mesajın altında aynı soruya verilen yanıtlar var. Okurken hangisiyle konuşmak"
        " isteyeceğine bak; harflerin karşılığı sayfanın sonunda. Konuşmalar uydurmadır.</p>",
    ]
    for talk in plan["konusmalar"]:
        out.append(f"<h2>{escape(talk['id'])}: {escape(talk['aciklama'])}</h2>")
        for number, step in enumerate(talk["mesajlar"], start=1):
            out.append(f'<div class="user">{escape(step["metin"])}</div><div class="turn">')
            for name in order:
                turn = by_id[name].get(f"{talk['id']}.{number}")
                text = escape(turn["yanit"]) if turn else "(çalıştırılmadı)"
                out.append(f'<div class="reply"><b>{letters[name]}</b>\n{text}</div>')
            out.append("</div>")
    out.append("<details><summary>Harflerin karşılığı ve sayılar</summary><table><tr><th></th>")
    out += [f"<th>{letters[n]}: {escape(n)}</th>" for n in order]
    out.append("</tr>")
    summaries = {n: summarize([c for t in runs[n] for c in t["denetimler"]]) for n in order}
    for key, title in HEADINGS.items():
        cells = "".join(f"<td>{score(*summaries[n][key])}</td>" for n in order)
        out.append(f"<tr><td>{title}</td>{cells}</tr>")
    out.append(
        "</table><p>Sayılar yalnızca bilinen hataları sayar, yanıtın iyi olduğunu göstermez."
    )
    out.append("</p><h3>Kalan denetimler</h3><ul>")
    for name in order:
        for turn in runs[name]:
            failed = [f"{HEADINGS[c.heading]}/{c.name}" for c in turn["denetimler"] if not c.passed]
            if failed:
                out.append(
                    f"<li>{letters[name]} {turn['id']} ({escape(str(turn['kural']))}):"
                    f" {', '.join(failed)}</li>"
                )
    out.append("</ul>" + "".join(f"<p>{escape(n)}</p>" for n in notes) + "</details></body></html>")
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
    parser.add_argument("--variants", nargs="+", choices=list(VARIANTS), default=DEFAULT_VARIANTS)
    parser.add_argument("--strong", default=STRONG_MODEL, help="sade-guclu biçiminde yanıt modeli")
    parser.add_argument("--only", nargs="+", help="yalnızca bu konuşmalar (ör. c1 c7)")
    parser.add_argument("--max-usd", type=float, default=2.0)
    parser.add_argument("--delay", type=float, default=0, help="mesajlar arası bekleme (sn)")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    plan = yaml.safe_load(args.file.read_text(encoding="utf-8"))
    if args.only:
        plan["konusmalar"] = [t for t in plan["konusmalar"] if t["id"] in args.only]
    settings = get_settings()
    names = list(args.variants)
    if "sade-guclu" in names and settings.llm_provider != "openai" and args.strong == STRONG_MODEL:
        print(
            "sade-guclu atlandı: varsayılan güçlü model yalnızca OpenAI içindir (--strong verin)."
        )
        names.remove("sade-guclu")

    clients: list[LLMClient] = []

    def client(model: str) -> LLMClient:
        clients.append(build_client(model))
        return clients[-1]

    def spent() -> float:
        return sum(cost(c) or 0 for c in clients)

    runs, notes = {}, []
    with get_session_factory()() as db:
        for name in names:
            print(f"{name} çalışıyor...", flush=True)
            started, already = time.perf_counter(), spent()
            llm = client(settings.llm_model)
            if name == "sade-guclu":
                llm = SplitLLM(llm, client(args.strong))
            runs[name] = run_plan(
                db, llm, plan, VARIANTS[name], args.delay, lambda: spent() < args.max_usd
            )
            minutes = (time.perf_counter() - started) / 60
            known = all(cost(c) is not None for c in clients)
            price = f"{spent() - already:.3f} dolar" if known else "maliyet bilinmiyor"
            notes.append(f"{name}: yanıt modeli {llm.model}, {minutes:.1f} dk, {price}")
            print("  " + notes[-1], flush=True)

    order = random.sample(names, len(names))
    out = args.out or OUTPUT_DIR / f"sohbet_{datetime.now():%Y%m%d_%H%M}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report(plan, runs, order, notes), encoding="utf-8")
    print(f"\nRapor kaydedildi: backend/{out}")


if __name__ == "__main__":
    main()
