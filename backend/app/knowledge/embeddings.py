"""Metni anlamını temsil eden vektöre çeviren embedding katmanı.

Varsayılan model BAAI/bge-m3: çok dilli (Türkçe dahil), 1024 boyutlu, yerelde çalışır; metinler
bilgisayardan dışarı çıkmaz. Model ilk kullanımda Hugging Face'ten bir kez indirilir (~2,3 GB).
"""

import hashlib
import math
import re
from abc import ABC, abstractmethod
from functools import lru_cache

from app.core.config import get_settings


class Embedder(ABC):
    dim: int
    name: str

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Bilgi tabanı parçalarını vektöre çevirir (birim uzunlukta)."""

    def embed_query(self, text: str) -> list[float]:
        """Arama metnini vektöre çevirir."""
        return self.embed_documents([text])[0]


class LocalEmbedder(Embedder):
    """sentence-transformers ile yerel model. Kütüphane yalnızca gerektiğinde yüklenir."""

    def __init__(self, model_name: str, dim: int) -> None:
        self.name, self.dim = model_name, dim
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:  # pragma: no cover - kurulum hatası
                raise RuntimeError(
                    "Yerel embedding için 'embeddings' paketi kurulmalı: "
                    "pip install -e '.[embeddings]'"
                ) from exc
            self._model = SentenceTransformer(self.name, device="cpu")
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors = self._load().encode(texts, normalize_embeddings=True, batch_size=8)
        if vectors.shape[1] != self.dim:
            raise RuntimeError(f"Model {vectors.shape[1]} boyutlu; ayarlarda {self.dim} yazıyor.")
        return vectors.tolist()


class FakeEmbedder(Embedder):
    """Testler için: kelimeleri sabit boyutlu bir vektöre karma (hash) ile dağıtır.

    Anlam bilmez ama ortak kelimesi çok olan metinleri birbirine yakın bulur; bu, arama
    mantığını model indirmeden test etmeye yeter.
    """

    name = "fake"

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for word in re.findall(r"\w+", text.lower()):
            digest = hashlib.md5(word.encode()).digest()
            vector[int.from_bytes(digest[:4], "big") % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


@lru_cache
def get_embedder() -> Embedder:
    settings = get_settings()
    if settings.embedding_provider == "local":
        return LocalEmbedder(settings.embedding_model, settings.embedding_dim)
    if settings.embedding_provider == "fake":
        return FakeEmbedder(settings.embedding_dim)
    raise ValueError(f"Bilinmeyen embedding sağlayıcısı: {settings.embedding_provider}")
