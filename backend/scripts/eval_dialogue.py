"""Sabit sohbet setini farklı talimat ve modellerle çalıştırır; yanıtlar kör puanlanır.

Kullanım (Docker):
  docker compose exec backend python -m scripts.eval_dialogue
  docker compose exec backend python -m scripts.eval_dialogue --stages 0 1 2 3

Seçenek verilmezse kısa deney çalışır: sorun talimat kalabalığında mı, modelde mi? Üç hâl, sette
"puanla" işareti olan 7 yanıtta karşılaştırılır (21 puan); o yanıtlardan sonraki mesajlar çalışmaz:
  - 1. ve 2. aşama, ayardaki model
  - tek kısa talimat, ayardaki model
  - tek kısa talimat, yanıtı --strong-model yazar (risk ve analiz yine ayardaki modelde)

--stages verilirse setin tamamı o aşamalarla çalışır. Aşamalar app/orchestrator/reply_stages.py
başında açıklanır (0: bugünkü talimatlar). Risk katmanları ve cümleler hepsinde aynıdır.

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
from dataclasses import dataclass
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
from app.llm.factory import get_llm, get_llm_client
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import handle_message
from app.orchestrator.reply_stages import SHORT, STAGES
from app.users.models import User

DEFAULT_FILE = Path("eval/sohbet_seti_tr.yaml")
OUTPUT_DIR = Path("eval/sonuclar")
STAGE_NAMES = {
    0: "Bugünkü hâl",
    1: "1. aşama",
    2: "1. ve 2. aşama",
    3: "1., 2. ve 3. aşama",
    SHORT: "Kısa talimat",
}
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


@dataclass(frozen=True)
class Variant:
    name: str
    stage: int
    reply_llm: LLMClient | None = None  # None: yanıtı da ayardaki model yazar


def shorten(plan: dict) -> dict:
    """Yalnızca puanlanacak yanıtlar ve onlara kadar olan mesajlar."""
    talks = []
    for talk in plan["konusmalar"]:
        marked = [i for i, step in enumerate(talk["mesajlar"]) if step.get("puanla")]
        if marked:
            talks.append({**talk, "mesajlar": talk["mesajlar"][: marked[-1] + 1]})
    return {**plan, "konusmalar": talks}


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


def run_variant(
    db,
    llm: LLMClient,
    plan: dict,
    variant: Variant,
    keep_going: Callable[[], bool] = lambda: True,
) -> dict[str, list[dict]]:
    """Konuşma kimliği -> turlar (yanıt, tür, kural, denetimler)."""
    user = User(nickname=f"olcum_{uuid.uuid4().hex[:8]}", password_hash="-")
    db.add(user)
    db.commit()
    result: dict[str, list[dict]] = {}
    try:
        for talk in plan["konusmalar"]:
            if not keep_going():
                print(f"  {variant.name}: maliyet sınırı; kalan konuşmalar atlandı.")
                break
            conversation = Conversation(user_id=user.id)
            db.add(conversation)
            db.commit()
            turns = result[talk["id"]] = []
            for step in talk["mesajlar"]:
                message = handle_message(
                    db,
                    conversation,
                    step["metin"],
                    llm,
                    reply_stage=variant.stage,
                    reply_llm=variant.reply_llm,
                ).assistant_message
                trace = db.scalar(
                    select(PipelineTrace.data).where(PipelineTrace.message_id == message.id)
                )
                turns.append(
                    {
                        "yanit": message.content,
                        "tur": message.kind,
                        "kural": trace.get("strategy", {}).get("rule_id"),
                        "etik": (trace.get("analysis") or {}).get("etik_kategori"),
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
            print(f"  {variant.name}: {talk['id']} bitti", flush=True)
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
details{margin:4px 0 12px;border-bottom:1px solid #ddd;font-size:14px;color:#555}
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


def report(
    plan: dict, runs: dict[str, dict[str, list[dict]]], notes: list[str], seed: int, short: bool
) -> str:
    """runs: hâlin adı -> konuşma -> turlar. seed: konuşma başına harf sırası. short: yalnızca
    "puanla" işaretli yanıtlar puanlanır, öncekiler açılır bölümde durur."""
    rng = random.Random(seed)

    def earlier(talk: dict, turns: list[dict], index: int) -> str:
        lines = "".join(
            f"<p><b>{escape(step['metin'])}</b><br>{escape(turn['yanit'])}</p>"
            for step, turn in zip(talk["mesajlar"][:index], turns[:index], strict=True)
        )
        return f"<details open><summary>Önceki konuşma</summary>{lines}</details>" if lines else ""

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
            if short and not step.get("puanla"):
                continue
            out.append(f'<div class="user">{escape(step["metin"])}</div><div class="turn">')
            for letter, stage in zip("ABCD", order, strict=False):
                turns = runs[stage].get(talk["id"], [])
                if index >= len(turns):
                    out.append(f'<div class="reply"><b>{letter}</b> (çalıştırılmadı)</div>')
                    continue
                name = f"{talk['id']}-{index}-{letter}"
                column = stages.index(stage)
                marks = "".join(
                    f'<label><input type="radio" name="{name}" value="{v}" data-stage="{column}">'
                    f"{v}</label>"
                    for v in (0, 1, 2)
                )
                text = escape(turns[index]["yanit"])
                out.append(
                    f'<div class="reply"><b>{letter}</b>'
                    f"{earlier(talk, turns, index) if short else ''}"
                    f'<div class="text">{text}</div>{marks}</div>'
                )
            out.append("</div>")

    checks: dict[str, list[Check]] = {
        s: [c for turns in runs[s].values() for t in turns for c in t["denetimler"]] for s in stages
    }

    def row(title: str, cells: list[str]) -> str:
        return f"<tr><td>{title}</td>{''.join(f'<td>{c}</td>' for c in cells)}</tr>"

    out.append('<button id="goster">Puanlarımı ve sonucu göster</button><div id="sonuc" hidden>')
    out.append("<table><tr><th></th>" + "".join(f"<th>{escape(s)}</th>" for s in stages))
    scores = "".join(f'<td data-score="{i}"></td>' for i in range(len(stages)))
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
                    where = f"{stage}, {talk_id}.{index} ({turn['kural']}, etik: {turn['etik']})"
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
    parser.add_argument("--stages", nargs="+", type=int, choices=STAGES, help="setin tamamı")
    parser.add_argument("--strong-model", default="gpt-6.2-sol")
    args = parser.parse_args()

    plan = yaml.safe_load(args.file.read_text(encoding="utf-8"))
    if args.only:
        plan["konusmalar"] = [t for t in plan["konusmalar"] if t["id"] in args.only]
    settings = get_settings()
    llm = get_llm()
    if args.stages:
        variants = [Variant(STAGE_NAMES[s], s) for s in args.stages]
    else:
        plan = shorten(plan)
        strong = get_llm_client(args.strong_model)
        variants = [
            Variant(f"1. ve 2. aşama, {llm.model}", 2),
            Variant(f"Kısa talimat, {llm.model}", SHORT),
            Variant(f"Kısa talimat, {strong.model}", SHORT, strong),
        ]
    clients = {id(c): c for c in [llm, *(v.reply_llm for v in variants if v.reply_llm)]}.values()

    def spent() -> float | None:
        costs = [cost(c) for c in clients]
        return None if None in costs else sum(costs)

    if settings.rag_enabled:
        serialize_embedder()
    started = time.perf_counter()

    def job(variant: Variant) -> dict[str, list[dict]]:
        with get_session_factory()() as db:
            return run_variant(db, llm, plan, variant, lambda: (spent() or 0) < args.max_usd)

    print("Konuşmalar çalışıyor; birkaç dakika sürebilir...", flush=True)
    with ThreadPoolExecutor(max_workers=1 if args.sequential else len(variants)) as pool:
        runs = dict(zip((v.name for v in variants), pool.map(job, variants), strict=True))

    total = spent()
    notes = [
        f"Risk ve analiz modeli: {llm.provider} / {llm.model}; süre:"
        f" {(time.perf_counter() - started) / 60:.1f} dk; maliyet: "
        + (f"{total:.3f} dolar" if total is not None else "bilinmiyor"),
        f"Set: {args.file} (sürüm {plan.get('surum')})",
    ]
    stamp = f"{datetime.now():%Y%m%d_%H%M}"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"sohbet_{stamp}.html"
    page = report(plan, runs, notes, seed=random.randrange(10**6), short=not args.stages)
    out.write_text(page, encoding="utf-8")
    raw = {
        name: {
            k: [{x: t[x] for x in ("yanit", "tur", "kural", "etik")} for t in turns]
            for k, turns in run.items()
        }
        for name, run in runs.items()
    }
    out.with_suffix(".json").write_text(
        json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\n".join(notes))
    print(f"\nRapor kaydedildi: backend/{out}")


if __name__ == "__main__":
    main()
