"""Geri getirme kalitesini sentetik soru setiyle ölçer (hit@1, hit@3, MRR).

Kullanım (Docker): docker compose exec backend python -m scripts.eval_retrieval
Önce `python -m scripts.ingest_kb` çalıştırılmış olmalı.
Sonda, sohbette yapılan aramanın aynısı (bölüm süzgeciyle, ilk 2 not) eşik uygulanmadan yazılır:
rag_chat_min_score bu puanlara bakılarak seçilir.
--markdown: sonucu Markdown tablo olarak yazar (CI özeti için).
"""

import argparse
import sys
from pathlib import Path

import yaml

from app.core.config import Settings
from app.core.db import get_session_factory
from app.knowledge.embeddings import get_embedder
from app.knowledge.evaluation import evaluate, hit_at_k, load_cases, mean_reciprocal_rank
from app.orchestrator.pipeline import retrieve_for_strategy
from app.strategy.selector import select

DEFAULT_CASES = Path("eval/retrieval_tr.yaml")


def chat_notes(db, title: str, messages: list[str]) -> None:
    print(f"\nSohbetteki arama: {title}")
    settings = Settings(rag_min_score=-1, rag_chat_min_score=-1)
    for message in messages:
        chunks, _ = retrieve_for_strategy(db, message, select("low", None), settings)
        notes = " | ".join(f"{c.score:.3f} {c.document_id}/{c.heading}" for c in chunks)
        print(f"{message.strip()[:70]}  → {notes}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--markdown", action="store_true")
    parser.add_argument("--min-hit3", type=float, default=0.0, help="altındaysa hata kodu döner")
    args = parser.parse_args()

    embedder = get_embedder()
    cases = load_cases(args.cases)
    with get_session_factory()() as db:
        results = evaluate(db, cases, embedder, k=5)
        if not args.markdown:
            form = yaml.safe_load(Path("eval/form_seti_tr.yaml").read_text(encoding="utf-8"))
            daily = yaml.safe_load(Path("eval/gundelik_tr.yaml").read_text(encoding="utf-8"))
            chat_notes(db, "form seti", [c["son"] for c in form["konusmalar"]])
            chat_notes(db, "not gerekmeyen mesajlar", daily["mesajlar"])
            chat_notes(db, "not gereken sorular", [c.question for c in cases])

    hit1, hit3, mrr = hit_at_k(results, 1), hit_at_k(results, 3), mean_reciprocal_rank(results)
    if args.markdown:
        print(f"### Retrieval değerlendirmesi ({embedder.name}, {len(cases)} soru)\n")
        print(f"| hit@1 | hit@3 | MRR |\n|---|---|---|\n| {hit1:.2f} | {hit3:.2f} | {mrr:.2f} |\n")
        print("| Soru | Beklenen | Sıra | İlk 3 |\n|---|---|---|---|")
        for r in results:
            top = ", ".join(r.ranked_documents[:3])
            print(f"| {r.case.question} | {r.case.expected} | {r.rank or '-'} | {top} |")
    else:
        for r in results:
            mark = "✓" if r.rank and r.rank <= 3 else "✗"
            print(f"{mark} [{r.rank or '-'}] {r.case.question}  → {r.ranked_documents[:3]}")
        print(f"\nModel: {embedder.name} | Soru: {len(cases)}")
        print(f"hit@1: {hit1:.2f}  hit@3: {hit3:.2f}  MRR: {mrr:.2f}")
    return 0 if hit3 >= args.min_hit3 else 1


if __name__ == "__main__":
    sys.exit(main())
