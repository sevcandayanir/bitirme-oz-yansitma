"""Geri getirme (retrieval) kalitesinin ölçümü: hit@k ve MRR.

hit@k: beklenen doküman ilk k sonuç içinde mi? (soruların yüzde kaçında)
MRR (Mean Reciprocal Rank): beklenen doküman kaçıncı sırada? 1. sıra 1 puan, 2. sıra 0,5, ...
"""

from dataclasses import dataclass
from pathlib import Path

import yaml
from sqlalchemy.orm import Session

from app.knowledge.embeddings import Embedder
from app.knowledge.retrieval import retrieve


@dataclass(frozen=True)
class EvalCase:
    question: str
    expected: str  # beklenen doküman id'si


@dataclass(frozen=True)
class CaseResult:
    case: EvalCase
    ranked_documents: list[str]

    @property
    def rank(self) -> int | None:
        """Beklenen dokümanın sırası (1'den başlar); bulunamadıysa None."""
        try:
            return self.ranked_documents.index(self.case.expected) + 1
        except ValueError:
            return None


def load_cases(path: Path) -> list[EvalCase]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [EvalCase(question=c["soru"], expected=c["beklenen"]) for c in data["sorular"]]


def unique_in_order(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def hit_at_k(results: list[CaseResult], k: int) -> float:
    hits = sum(1 for r in results if r.rank is not None and r.rank <= k)
    return hits / len(results) if results else 0.0


def mean_reciprocal_rank(results: list[CaseResult]) -> float:
    return sum(1 / r.rank for r in results if r.rank) / len(results) if results else 0.0


def evaluate(
    db: Session, cases: list[EvalCase], embedder: Embedder, k: int = 5
) -> list[CaseResult]:
    results = []
    for case in cases:
        chunks = retrieve(
            db, case.question, embedder, k=k * 3
        )  # bir dokümandan çok parça gelebilir
        ranked = unique_in_order([c.document_id for c in chunks])[:k]
        results.append(CaseResult(case=case, ranked_documents=ranked))
    return results
