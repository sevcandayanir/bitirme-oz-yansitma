"""Bilgi tabanı tabloları: dokümanlar ve aranabilir parçaları (chunk)."""

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, utc_now

# Şemadaki vektör boyutu (bge-m3). Model değişirse yeni bir migration ile güncellenir.
EMBEDDING_DIM = 1024


class KbDocument(Base):
    __tablename__ = "kb_documents"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    topic: Mapped[str] = mapped_column(String(50), index=True)
    subtype: Mapped[str | None] = mapped_column(String(50))
    strategies: Mapped[list[str]] = mapped_column(ARRAY(String(50)))
    sources: Mapped[list[Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(30))
    version: Mapped[int] = mapped_column(Integer)
    # İçerik değişmediyse yeniden embedding hesaplanmaz.
    content_hash: Mapped[str] = mapped_column(String(64))
    embedding_model: Mapped[str] = mapped_column(String(100))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    chunks: Mapped[list["KbChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="KbChunk.position",
    )


class KbChunk(Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        # HNSW: büyük tablolarda yaklaşık en yakın komşu araması için indeks (kosinüs uzaklığı).
        Index(
            "ix_kb_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("kb_documents.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    heading: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))

    document: Mapped[KbDocument] = relationship(back_populates="chunks")
