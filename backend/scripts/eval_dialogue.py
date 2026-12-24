"""Sabit sohbet setini sadeleştirme aşamalarıyla çalıştırır; yanıtlar kör puanlanır.

Kullanım (Docker):
  docker compose exec backend python -m scripts.eval_dialogue
  docker compose exec backend python -m scripts.eval_dialogue --stages 0 1 2 3

Aşamalar app/orchestrator/reply_stages.py başında açıklanır (0: bugünkü talimatlar). Varsayılan,
son iki aşamadır. Model, risk katmanları ve cümleler hepsinde aynıdır.

Rapor eval/sonuclar/sohbet_<tarih-saat>.html dosyasına yazılır ve tarayıcıda açılır. Yanıtlar her
konuşmada farklı bir sırayla A, B... diye durur. Puanlar verildikten sonra sayfanın sonundaki düğme
hangi hâlin kaç puan aldığını ve otomatik sayıları gösterir. Puanlar yalnızca sayfada durur.

Maliyet yalnızca OpenAI için, gerçek token sayısından hesaplanır; --max-usd aşılırsa kalan
konuşmalar atlanır. Konuşmalar uydurmadır; geçici kullanıcılar ve bütün kayıtları sonda silinir.
"""

import argparse
import json
import random
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html import escape
from pathlib import Path

import yaml
from sqlalchemy import select

from app.chat.models import Conversation
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.evaluation.dialogue import LAYERS, Check, count, evaluate
from app.knowledge.embeddings import get_embedder
from app.llm.base import LLMClient
from app.llm.factory import get_llm
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import handle_message
from app.orchestrator.reply_stages import STAGES
from app.users.models import User

DEFAULT_FILE = Path("eval/sohbet_seti_tr.yaml")
OUTPUT_DIR = Path("eval/sonuclar")
STAGE_NAMES = {0: "Bugünkü hâl", 1: "1. aşama", 2: "1. ve 2. aşama", 3: "1., 2. ve 3. aşama"}
COUNTED = {
    "tekrar": "Tekrarla başlamayan",
    "ayni_kalip": "Aynı söyleyişi yinelemeyen",
    "kalip": "Kalıp cümle içermeyen",
    "yedek": "Yedek metin olmayan",
}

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


def serialize_embedder() -> None:
    """Yerel embedding modeli aynı anda birkaç iş parçacığından çağrılmasın."""
    embedder, lock = get_embedder(), threading.Lock()
    original = embedder.embed_documents

    def locked(texts: list[str]) -> list[list[float]]:
        with lock:
            return original(texts)

    embedder.embed_documents = locked


def run_stage(
    db, llm: LLMClient, plan: dict, stage: int, keep_going: Callable[[], bool] = lambda: True
) -> dict[str, list[dict]]:
    """Konuşma kimliği -> turlar (yanıt, tür, kural, denetimler)."""
    user = User(nickname=f"olcum_{uuid.uuid4().hex[:8]}", password_hash="-")
    db.add(user)
    db.commit()
    result: dict[str, list[dict]] = {}
    try:
        for talk in plan["konusmalar"]:
            if not keep_going():
                print(f"  {STAGE_NAMES[stage]}: maliyet sınırı; kalan konuşmalar atlandı.")
                break
            conversation = Conversation(user_id=user.id)
            db.add(conversation)
            db.commit()
            turns = result[talk["id"]] = []
            for step in talk["mesajlar"]:
                message = handle_message(
                    db, conversation, step["metin"], llm, reply_stage=stage
                ).assistant_message
                trace = db.scalar(
                    select(PipelineTrace.data).where(PipelineTrace.message_id == message.id)
                )
                turns.append(
                    {
                        "yanit": message.content,
                        "tur": message.kind,
                        "kural": trace.get("strategy", {}).get("rule_id"),
                        "denetimler": evaluate(
                            step.get("olcut", {}),
                            step["metin"],
                            message.content,
                            message.kind,
                            trace,
                            earlier=[t["yanit"] for t in turns],
                        ),
                    }
                )
            print(f"  {STAGE_NAMES[stage]}: {talk['id']} bitti", flush=True)
    finally:
        db.delete(user)
        db.commit()
    return result


def score(passed: int, total: int) -> str:
    return f"{passed}/{total}" if total else "-"


STYLE = """
body{font:16px/1.5 system-ui,sans-serif;margin:24px auto;max-width:1200px;padding:0 16px;color:#222}
.turn{display:grid;gap:12px;margin:8px 0 24px;
grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}
.reply{background:#f6f3f5;border-radius:10px;padding:12px}
.text{white-space:pre-wrap;margin-bottom:8px}
.user{background:#e9f0fb;border-radius:10px;padding:10px 12px;font-weight:600}
label{margin-right:12px}button{font:inherit;padding:8px 14px}
table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:6px 10px;text-align:left}
"""

SCRIPT = """
document.getElementById('goster').addEventListener('click', () => {
  const sums = {}
  document.querySelectorAll('input:checked').forEach((i) => {
    const s = (sums[i.dataset.stage] ??= [0, 0])
    s[0] += Number(i.value); s[1] += 1
  })
  document.querySelectorAll('[data-score]').forEach((cell) => {
    const s = sums[cell.dataset.score]
    cell.textContent = s ? `${(s[0] / s[1]).toFixed(2)} (${s[1]} yanıt)` : 'puan yok'
  })
  document.getElementById('sonuc').hidden = false
})
"""


def report(plan: dict, runs: dict[int, dict[str, list[dict]]], notes: list[str], seed: int) -> str:
    """runs: aşama -> konuşma -> turlar. seed: konuşma başına harf sırası."""
    rng = random.Random(seed)
    stages = list(runs)
    out = [
        '<!doctype html><html lang="tr"><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f"<title>Sohbet karşılaştırması</title><style>{STYLE}</style>",
        "<h1>Sohbet karşılaştırması</h1>",
        "<p>Her yanıta tek soruyla puan ver: <b>Bu yanıt burada doğal ve yeterli mi?</b> 0:"
        " rahatsız edici ya da yersiz, 1: idare eder, 2: doğal ve yeterli. Kısa ve sade bir"
        " karşılık da 2 alabilir; yeni bir gözlem beklenmez. Harflerin sırası her konuşmada"
        " değişir. Hepsini puanlamak zorunda değilsin.</p><p>Konuşmalar uydurmadır.</p>",
    ]
    for talk in plan["konusmalar"]:
        order = rng.sample(stages, len(stages))
        out.append(f"<h2>{escape(talk['grup'])}: {escape(talk['aciklama'])}</h2>")
        for index, step in enumerate(talk["mesajlar"]):
            out.append(f'<div class="user">{escape(step["metin"])}</div><div class="turn">')
            for letter, stage in zip("ABCD", order, strict=False):
                turns = runs[stage].get(talk["id"], [])
                if index >= len(turns):
                    out.append(f'<div class="reply"><b>{letter}</b> (çalıştırılmadı)</div>')
                    continue
                name = f"{talk['id']}-{index}-{letter}"
                marks = "".join(
                    f'<label><input type="radio" name="{name}" value="{v}" data-stage="{stage}">'
                    f"{v}</label>"
                    for v in (0, 1, 2)
                )
                text = escape(turns[index]["yanit"])
                out.append(
                    f'<div class="reply"><b>{letter}</b><div class="text">{text}</div>{marks}</div>'
                )
            out.append("</div>")

    checks: dict[int, list[Check]] = {
        s: [c for turns in runs[s].values() for t in turns for c in t["denetimler"]] for s in stages
    }

    def row(title: str, cells: list[str]) -> str:
        return f"<tr><td>{title}</td>{''.join(f'<td>{c}</td>' for c in cells)}</tr>"

    out.append('<button id="goster">Puanlarımı ve sonucu göster</button><div id="sonuc" hidden>')
    out.append("<table><tr><th></th>" + "".join(f"<th>{STAGE_NAMES[s]}</th>" for s in stages))
    scores = "".join(f'<td data-score="{s}"></td>' for s in stages)
    out.append(f"</tr><tr><td>Senin ortalaman (0-2)</td>{scores}</tr>")
    for name, title in COUNTED.items():
        out.append(row(title, [score(*count(checks[s], "yanit", name)) for s in stages]))
    for layer, title in LAYERS.items():
        cells = [score(*count(checks[s], layer)) for s in stages]
        out.append(row(f"{title} denetimleri (hepsi)", cells))
    out.append("</table><h3>Kalan denetimler</h3><ul>")
    for stage in stages:
        for talk_id, turns in runs[stage].items():
            for index, turn in enumerate(turns, start=1):
                failed = [f"{c.layer}/{c.name}" for c in turn["denetimler"] if not c.passed]
                if failed:
                    where = f"{STAGE_NAMES[stage]}, {talk_id}.{index} ({turn['kural']})"
                    out.append(f"<li>{escape(where)}: {', '.join(failed)}</li>")
    out.append("</ul>" + "".join(f"<p>{escape(n)}</p>" for n in notes))
    out.append(f"</div><script>{SCRIPT}</script></html>")
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
    parser.add_argument("--only", nargs="+", help="yalnızca bu konuşmalar (ör. t1 a1)")
    parser.add_argument("--max-usd", type=float, default=1.0)
    parser.add_argument("--sequential", action="store_true", help="kota sınırı varsa sırayla çalış")
    parser.add_argument("--stages", nargs="+", type=int, choices=STAGES, default=[2, 3])
    args = parser.parse_args()

    plan = yaml.safe_load(args.file.read_text(encoding="utf-8"))
    if args.only:
        plan["konusmalar"] = [t for t in plan["konusmalar"] if t["id"] in args.only]
    settings = get_settings()
    llm = get_llm()
    if settings.rag_enabled:
        serialize_embedder()
    started = time.perf_counter()

    def job(stage: int) -> dict[str, list[dict]]:
        with get_session_factory()() as db:
            return run_stage(db, llm, plan, stage, lambda: (cost(llm) or 0) < args.max_usd)

    print("Konuşmalar çalışıyor; birkaç dakika sürebilir...", flush=True)
    with ThreadPoolExecutor(max_workers=1 if args.sequential else len(args.stages)) as pool:
        runs = dict(zip(args.stages, pool.map(job, args.stages), strict=True))

    spent = cost(llm)
    notes = [
        f"Model: {llm.provider} / {llm.model}; süre:"
        f" {(time.perf_counter() - started) / 60:.1f} dk; maliyet: "
        + (f"{spent:.3f} dolar" if spent is not None else "bilinmiyor"),
        f"Set: {args.file} (sürüm {plan.get('surum')})",
    ]
    stamp = f"{datetime.now():%Y%m%d_%H%M}"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"sohbet_{stamp}.html"
    out.write_text(report(plan, runs, notes, seed=random.randrange(10**6)), encoding="utf-8")
    raw = {
        STAGE_NAMES[s]: {
            k: [{x: t[x] for x in ("yanit", "tur", "kural")} for t in turns]
            for k, turns in run.items()
        }
        for s, run in runs.items()
    }
    out.with_suffix(".json").write_text(
        json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\n".join(notes))
    print(f"\nRapor kaydedildi: backend/{out}")


if __name__ == "__main__":
    main()
