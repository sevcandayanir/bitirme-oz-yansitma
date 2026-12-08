"""Bilgi tabanı: doküman doğrulama, parçalama, aktarma (ingest), arama ve değerlendirme.

Gerçek model yerine FakeEmbedder kullanılır: ortak kelimesi çok olan metinleri yakın bulur.
Gerçek modelin (bge-m3) kalitesi scripts/eval_retrieval.py ile ayrıca ölçülür.
"""

from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.knowledge.documents import (
    DocumentFormatError,
    chunk_markdown,
    find_documents,
    parse_document,
)
from app.knowledge.embeddings import FakeEmbedder
from app.knowledge.evaluation import (
    CaseResult,
    EvalCase,
    evaluate,
    hit_at_k,
    load_cases,
    mean_reciprocal_rank,
)
from app.knowledge.ingest import ingest_directory
from app.knowledge.models import EMBEDDING_DIM, KbChunk, KbDocument
from app.knowledge.retrieval import retrieve

KB_DIR = Path("knowledge_base")
EVAL_FILE = Path("eval/retrieval_tr.yaml")
embedder = FakeEmbedder(EMBEDDING_DIM)


def write_doc(
    directory: Path,
    doc_id: str,
    body: str,
    *,
    konu: str = "teknik",
    stratejiler: str = "[sokratik_sorgulama]",
    extra: str = "",
) -> Path:
    path = directory / f"{doc_id}.md"
    path.write_text(
        f"---\nid: {doc_id}\nbaslik: {doc_id} başlık\nkonu: {konu}\n"
        f"stratejiler: {stratejiler}\nkaynaklar: [Test kaynağı]\ndurum: taslak\nsurum: 1\n{extra}"
        f"---\n\n# {doc_id}\n\n{body}\n",
        encoding="utf-8",
    )
    return path


# --- Doküman ayrıştırma ---


def test_all_real_documents_are_valid() -> None:
    paths = find_documents(KB_DIR)
    assert len(paths) >= 6
    for path in paths:
        doc = parse_document(path)
        assert doc.chunks, path.name
        assert all(c.text.startswith(doc.meta.baslik) for c in doc.chunks)


def test_chunks_follow_sections() -> None:
    chunks = chunk_markdown("Başlık", "Giriş\n\n## Bir\nbirinci metin\n\n## İki\nikinci metin")
    assert [c.heading for c in chunks] == ["Bir", "İki"]
    assert chunks[0].text == "Başlık — Bir\nbirinci metin"
    assert [c.position for c in chunks] == [0, 1]


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ("konu: yanlis_konu\n", "konu"),
        ("stratejiler: [teshis_koyma]\n", "stratejiler"),
    ],
)
def test_invalid_metadata_is_rejected(tmp_path: Path, extra: str, reason: str) -> None:
    path = write_doc(tmp_path, "belge", "## Bölüm\nmetin")
    text = path.read_text(encoding="utf-8")
    key = reason + ":"
    lines = [line for line in text.splitlines() if not line.startswith(key)]
    lines.insert(1, extra.strip())
    path.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(DocumentFormatError, match="meta veri geçersiz"):
        parse_document(path)


def test_missing_front_matter_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "belge.md"
    path.write_text("# Başlık\n\n## Bölüm\nmetin", encoding="utf-8")
    with pytest.raises(DocumentFormatError):
        parse_document(path)


def test_id_must_match_file_name(tmp_path: Path) -> None:
    path = write_doc(tmp_path, "belge", "## Bölüm\nmetin")
    path.rename(tmp_path / "baska-ad.md")
    with pytest.raises(DocumentFormatError, match="dosya adı"):
        parse_document(tmp_path / "baska-ad.md")


def test_document_without_sections_is_rejected(tmp_path: Path) -> None:
    path = write_doc(tmp_path, "belge", "Bölümsüz düz metin")
    with pytest.raises(DocumentFormatError, match="en az bir bölüm"):
        parse_document(path)


def test_readme_is_not_a_document(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Açıklama", encoding="utf-8")
    write_doc(tmp_path, "belge", "## Bölüm\nmetin")
    assert [p.name for p in find_documents(tmp_path)] == ["belge.md"]


# --- Aktarma (ingest) ---


def chunk_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(KbChunk))


def test_ingest_adds_documents_and_chunks(db: Session, tmp_path: Path) -> None:
    write_doc(tmp_path, "bir", "## A\nelma armut\n\n## B\nkiraz")
    write_doc(tmp_path, "iki", "## A\nmuz")
    report = ingest_directory(db, tmp_path, embedder)
    assert sorted(report.added) == ["bir", "iki"]
    assert report.chunks_embedded == 3
    assert chunk_count(db) == 3
    doc = db.get(KbDocument, "bir")
    assert doc.strategies == ["sokratik_sorgulama"]
    assert doc.embedding_model == "fake"
    assert [c.heading for c in doc.chunks] == ["A", "B"]


def test_ingest_is_idempotent(db: Session, tmp_path: Path) -> None:
    write_doc(tmp_path, "bir", "## A\nelma")
    ingest_directory(db, tmp_path, embedder)
    report = ingest_directory(db, tmp_path, embedder)
    assert report.unchanged == ["bir"]
    assert report.chunks_embedded == 0
    assert chunk_count(db) == 1


def test_changed_document_is_reembedded(db: Session, tmp_path: Path) -> None:
    write_doc(tmp_path, "bir", "## A\nelma\n\n## B\narmut")
    ingest_directory(db, tmp_path, embedder)
    write_doc(tmp_path, "bir", "## Yeni\nkiraz")
    report = ingest_directory(db, tmp_path, embedder)
    assert report.updated == ["bir"]
    db.expire_all()
    assert [c.heading for c in db.get(KbDocument, "bir").chunks] == ["Yeni"]
    assert chunk_count(db) == 1  # eski parçalar silindi


def test_model_change_triggers_reembedding(db: Session, tmp_path: Path) -> None:
    write_doc(tmp_path, "bir", "## A\nelma")
    ingest_directory(db, tmp_path, embedder)

    class OtherEmbedder(FakeEmbedder):
        name = "baska-model"

    report = ingest_directory(db, tmp_path, OtherEmbedder(EMBEDDING_DIM))
    assert report.updated == ["bir"]


def test_removed_document_is_deleted(db: Session, tmp_path: Path) -> None:
    write_doc(tmp_path, "bir", "## A\nelma")
    write_doc(tmp_path, "iki", "## A\nmuz")
    ingest_directory(db, tmp_path, embedder)
    (tmp_path / "iki.md").unlink()
    report = ingest_directory(db, tmp_path, embedder)
    assert report.removed == ["iki"]
    assert db.get(KbDocument, "iki") is None
    assert chunk_count(db) == 1


def test_invalid_document_aborts_whole_ingest(db: Session, tmp_path: Path) -> None:
    write_doc(tmp_path, "bir", "## A\nelma")
    write_doc(tmp_path, "bozuk", "bölüm yok")
    with pytest.raises(DocumentFormatError):
        ingest_directory(db, tmp_path, embedder)
    assert db.scalar(select(func.count()).select_from(KbDocument)) == 0


# --- Arama ---


@pytest.fixture
def small_kb(db: Session, tmp_path: Path) -> Session:
    write_doc(
        tmp_path,
        "genelleme",
        "## Tanım\nhep hiçbir zaman herkes kimse genelleme",
        konu="bilissel_carpitma",
        stratejiler="[bilissel_yeniden_degerlendirme]",
    )
    write_doc(tmp_path, "sokratik", "## Tanım\nsoru sormak kanıt nedir sorgulama")
    write_doc(
        tmp_path,
        "duygu",
        "## Tanım\nne hissediyorum duygu adlandırma",
        konu="duygu",
        stratejiler="[duygu_kesfi, destekleyici_yansitma]",
    )
    ingest_directory(db, tmp_path, embedder)
    return db


def test_retrieve_ranks_most_similar_first(small_kb: Session) -> None:
    results = retrieve(small_kb, "kimse beni sevmiyor hep böyle", embedder, k=3)
    assert results[0].document_id == "genelleme"
    assert results[0].score > results[1].score
    assert len(results) == 3


def test_retrieve_respects_k(small_kb: Session) -> None:
    assert len(retrieve(small_kb, "duygu", embedder, k=1)) == 1


def test_retrieve_filters_by_strategy(small_kb: Session) -> None:
    results = retrieve(small_kb, "kimse beni sevmiyor", embedder, k=3, strategies=["duygu_kesfi"])
    assert [r.document_id for r in results] == ["duygu"]


def test_retrieve_filters_by_topic(small_kb: Session) -> None:
    results = retrieve(small_kb, "soru", embedder, k=3, topics=["bilissel_carpitma", "duygu"])
    assert {r.document_id for r in results} == {"genelleme", "duygu"}


def test_retrieve_on_empty_kb_returns_nothing(db: Session) -> None:
    assert retrieve(db, "herhangi bir şey", embedder) == []


# --- Değerlendirme ---


def test_metrics() -> None:
    def result(expected: str, ranked: list[str]) -> CaseResult:
        return CaseResult(EvalCase("soru", expected), ranked)

    results = [result("a", ["a", "b"]), result("a", ["b", "c", "a"]), result("a", ["b"])]
    assert results[1].rank == 3
    assert results[2].rank is None
    assert hit_at_k(results, 1) == pytest.approx(1 / 3)
    assert hit_at_k(results, 3) == pytest.approx(2 / 3)
    assert mean_reciprocal_rank(results) == pytest.approx((1 + 1 / 3) / 3)


def test_eval_set_is_valid() -> None:
    cases = load_cases(EVAL_FILE)
    ids = {parse_document(p).meta.id for p in find_documents(KB_DIR)}
    assert len(cases) >= 30
    assert {c.expected for c in cases} <= ids
    assert {c.expected for c in cases} == ids  # her doküman en az bir soruyla ölçülür


def test_evaluate_on_real_kb_runs(db: Session) -> None:
    """Gerçek dokümanlar sahte embedding ile aktarılıp değerlendirme uçtan uca çalışır."""
    ingest_directory(db, KB_DIR, embedder)
    results = evaluate(db, load_cases(EVAL_FILE), embedder, k=5)
    assert len(results) >= 30
    assert all(len(r.ranked_documents) == len(set(r.ranked_documents)) for r in results)
    assert hit_at_k(results, 5) > 0  # kelime eşleşmesiyle bile bazıları bulunmalı


# --- Geliştirme arama uç noktası ---


def test_search_endpoint_requires_login(client) -> None:
    assert client.get("/admin/kb/search", params={"q": "soru"}).status_code == 401


def test_search_endpoint_returns_results(client, auth_headers, small_kb: Session) -> None:
    response = client.get(
        "/admin/kb/search", params={"q": "kimse beni sevmiyor", "k": 2}, headers=auth_headers
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    assert body[0]["document_id"] == "genelleme"
    assert set(body[0]) == {"document_id", "title", "heading", "text", "score"}


def test_search_endpoint_hidden_outside_development(client, auth_headers, monkeypatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "environment", "production")
    response = client.get("/admin/kb/search", params={"q": "soru"}, headers=auth_headers)
    assert response.status_code == 404
