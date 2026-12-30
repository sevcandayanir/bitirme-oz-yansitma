"""Bir metne anlamca en yakın bilgi tabanı parçalarını getirir (RAG'deki "R")."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.knowledge.embeddings import Embedder
from app.knowledge.models import KbChunk, KbDocument


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    title: str
    heading: str
    text: str
    score: float  # kosinüs benzerliği: 1 çok benzer, 0 ilgisiz


def retrieve(
    db: Session,
    query: str,
    embedder: Embedder,
    k: int = 3,
    strategies: list[str] | None = None,
    topics: list[str] | None = None,
    skip_headings: list[str] | None = None,
) -> list[RetrievedChunk]:
    """En benzer `k` parçayı döndürür.

    strategies: verilirse yalnızca bu stratejilerden en az biriyle etiketli dokümanlar aranır
    (Aşama 6'da seçilen strateji buraya verilecek). topics: konu filtresi.
    skip_headings: bu başlıklı bölümler getirilmez.
    """
    query_vector = embedder.embed_query(query)
    distance = KbChunk.embedding.cosine_distance(query_vector)
    statement = (
        select(KbChunk, KbDocument.title, distance.label("distance"))
        .join(KbDocument)
        .order_by(distance)
        .limit(k)
    )
    if strategies:
        statement = statement.where(KbDocument.strategies.overlap(strategies))
    if topics:
        statement = statement.where(KbDocument.topic.in_(topics))

    if skip_headings:
        statement = statement.where(KbChunk.heading.not_in(skip_headings))

    return [
        RetrievedChunk(
            chunk_id=str(chunk.id),
            document_id=chunk.document_id,
            title=title,
            heading=chunk.heading,
            text=chunk.text,
            score=round(1 - float(dist), 4),
        )
        for chunk, title, dist in db.execute(statement)
    ]
