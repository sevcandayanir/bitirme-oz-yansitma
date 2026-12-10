"""Bilgi tabanı dokümanlarını okur, meta verisini doğrular ve parçalara (chunk) böler.

Parçalama LlamaIndex'in Markdown ayrıştırıcısıyla yapılır: her `## ` bölümü bir parçadır.
Her parçanın başına doküman ve bölüm başlığı eklenir; böylece kısa bir bölüm de neyle ilgili
olduğunu taşır ve daha isabetli aranır.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from llama_index.core import Document
from llama_index.core.node_parser import MarkdownNodeParser
from pydantic import BaseModel, Field

Strategy = Literal[
    "sokratik_sorgulama",
    "duygu_kesfi",
    "destekleyici_yansitma",
    "psikoegitim",
    "bilissel_yeniden_degerlendirme",
    "davranissal_aktivasyon",
    "problem_cozme",
    # Aşama 6'da eklenenler (Sevcan'ın onayladığı stratejiler)
    "duygusal_dogrulama",
    "motivasyonel_gorusme",
    "deger_ihtiyac_kesfi",
    "nefes_gevseme",
    # Aşama 6 revizyonu (TEST-PSY-002)
    "oz_sefkat",
    "oz_farkindalik",
]
Topic = Literal["bilissel_carpitma", "teknik", "psikoegitim", "duygu"]


class KbMetadata(BaseModel):
    """Doküman başındaki YAML meta verisinin şeması (knowledge_base/README.md)."""

    id: str = Field(pattern=r"^[a-z0-9-]+$", max_length=100)
    baslik: str = Field(max_length=200)
    konu: Topic
    alt_tur: str | None = None
    stratejiler: list[Strategy] = Field(min_length=1)
    kaynaklar: list[str] = Field(min_length=1)
    durum: Literal["taslak", "gozden_gecirildi"]
    gozden_geciren: str | None = None
    surum: int = Field(ge=1)
    # Şablon 2 (Aşama 6 revizyonu): kuramsal tanım, kullanım koşulu, sınırlar ve kaynakça
    # bölümleri zorunludur.
    sablon: Literal[1, 2] = 1
    # Künyeler asıl kaynaktan kontrol edilene kadar false kalır.
    kunye_dogrulandi: bool = False


@dataclass(frozen=True)
class Chunk:
    position: int
    heading: str
    text: str


@dataclass(frozen=True)
class ParsedDocument:
    meta: KbMetadata
    chunks: list[Chunk]
    content_hash: str


class DocumentFormatError(ValueError):
    pass


# Kaynakça bölümü okur için dokümanda durur ama aranmaz: künye listesi LLM'e not olarak gitmesin.
NOT_SEARCHED_SECTIONS = {"Kaynakça"}
TEMPLATE_2_SECTIONS = ["Kuramsal tanım", "Kullanım koşulu", "Sınırlar", "Kaynakça"]


def split_front_matter(raw: str) -> tuple[dict, str]:
    if not raw.startswith("---"):
        raise DocumentFormatError("Doküman '---' ile başlayan YAML meta verisi içermiyor.")
    try:
        _, header, body = raw.split("---", 2)
    except ValueError as exc:
        raise DocumentFormatError("Meta veri bloğu '---' ile kapatılmamış.") from exc
    return yaml.safe_load(header) or {}, body.strip()


def chunk_markdown(title: str, body: str) -> list[Chunk]:
    nodes = MarkdownNodeParser().get_nodes_from_documents([Document(text=body)])
    chunks: list[Chunk] = []
    for node in nodes:
        first_line, _, rest = node.text.partition("\n")
        if not first_line.startswith("## ") or not rest.strip():
            continue  # yalnızca başlıktan oluşan giriş düğümü atlanır
        heading = first_line.removeprefix("## ").strip()
        if heading in NOT_SEARCHED_SECTIONS:
            continue
        text = f"{title} — {heading}\n{rest.strip()}"
        chunks.append(Chunk(position=len(chunks), heading=heading, text=text))
    return chunks


def parse_document(path: Path) -> ParsedDocument:
    raw = path.read_text(encoding="utf-8")
    header, body = split_front_matter(raw)
    try:
        meta = KbMetadata.model_validate(header)
    except ValueError as exc:
        raise DocumentFormatError(f"{path.name}: meta veri geçersiz: {exc}") from exc
    if meta.id != path.stem:
        raise DocumentFormatError(f"{path.name}: id ({meta.id}) dosya adıyla aynı olmalı.")
    if meta.sablon == 2:
        headings = [
            line.removeprefix("## ").strip() for line in body.splitlines() if line.startswith("## ")
        ]
        missing = [h for h in TEMPLATE_2_SECTIONS if h not in headings]
        if missing:
            raise DocumentFormatError(
                f"{path.name}: şablon 2 bölümleri eksik: {', '.join(missing)}"
            )
    chunks = chunk_markdown(meta.baslik, body)
    if not chunks:
        raise DocumentFormatError(f"{path.name}: '## ' ile başlayan en az bir bölüm olmalı.")
    return ParsedDocument(
        meta=meta, chunks=chunks, content_hash=hashlib.sha256(raw.encode()).hexdigest()
    )


def find_documents(directory: Path) -> list[Path]:
    """README dışındaki tüm .md dosyaları (alt klasörler hariç)."""
    return sorted(p for p in directory.glob("*.md") if p.name.lower() != "readme.md")
