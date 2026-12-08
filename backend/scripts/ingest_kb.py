"""Bilgi tabanını veritabanına aktarır.

Kullanım (Docker): docker compose exec backend python -m scripts.ingest_kb
İlk çalıştırmada embedding modeli indirilir (bge-m3, ~2,3 GB). Sonraki çalıştırmalar
yalnızca değişen dokümanları yeniden işler.
"""

import sys
import time
from pathlib import Path

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.knowledge.documents import DocumentFormatError
from app.knowledge.embeddings import get_embedder
from app.knowledge.ingest import ingest_directory


def main() -> int:
    settings = get_settings()
    embedder = get_embedder()
    print(f"Embedding modeli: {embedder.name} ({settings.embedding_provider})")
    started = time.perf_counter()
    with get_session_factory()() as db:
        try:
            report = ingest_directory(db, Path(settings.knowledge_base_dir), embedder)
        except DocumentFormatError as exc:
            print(f"HATA: {exc}")
            return 1
    print(f"Eklenen: {report.added or '-'}")
    print(f"Güncellenen: {report.updated or '-'}")
    print(f"Değişmeyen: {len(report.unchanged)} doküman")
    print(f"Silinen: {report.removed or '-'}")
    print(f"Hesaplanan embedding: {report.chunks_embedded} parça")
    print(f"Süre: {time.perf_counter() - started:.1f} sn")
    return 0


if __name__ == "__main__":
    sys.exit(main())
