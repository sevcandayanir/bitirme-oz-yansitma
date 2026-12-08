"""Bilgi tabanını veritabanına aktarır. Tekrar çalıştırılabilir (idempotent).

- Yeni doküman: parçalanır, embedding hesaplanır, eklenir.
- Değişen doküman (içerik özeti ya da embedding modeli farklı): parçaları yeniden oluşturulur.
- Değişmeyen doküman: atlanır (embedding yeniden hesaplanmaz).
- Klasörden silinen doküman: veritabanından da silinir.
"""

from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.knowledge.documents import find_documents, parse_document
from app.knowledge.embeddings import Embedder
from app.knowledge.models import KbChunk, KbDocument


@dataclass
class IngestReport:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    chunks_embedded: int = 0


def ingest_directory(db: Session, directory: Path, embedder: Embedder) -> IngestReport:
    report = IngestReport()
    parsed = [parse_document(p) for p in find_documents(directory)]  # önce hepsi doğrulanır
    seen: set[str] = set()

    for doc in parsed:
        meta = doc.meta
        if meta.id in seen:
            raise ValueError(f"Aynı id iki kez kullanılmış: {meta.id}")
        seen.add(meta.id)

        existing = db.get(KbDocument, meta.id)
        if (
            existing is not None
            and existing.content_hash == doc.content_hash
            and existing.embedding_model == embedder.name
        ):
            report.unchanged.append(meta.id)
            continue

        vectors = embedder.embed_documents([c.text for c in doc.chunks])
        report.chunks_embedded += len(vectors)
        record = existing or KbDocument(id=meta.id)
        record.title = meta.baslik
        record.topic = meta.konu
        record.subtype = meta.alt_tur
        record.strategies = list(meta.stratejiler)
        record.sources = list(meta.kaynaklar)
        record.status = meta.durum
        record.version = meta.surum
        record.content_hash = doc.content_hash
        record.embedding_model = embedder.name
        record.chunks = [
            KbChunk(position=c.position, heading=c.heading, text=c.text, embedding=v)
            for c, v in zip(doc.chunks, vectors, strict=True)
        ]
        db.add(record)
        (report.updated if existing else report.added).append(meta.id)

    stale = db.scalars(select(KbDocument.id).where(KbDocument.id.not_in(seen))).all()
    if stale:
        db.execute(delete(KbDocument).where(KbDocument.id.in_(stale)))
        report.removed.extend(stale)
    db.commit()
    return report
