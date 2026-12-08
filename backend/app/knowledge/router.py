"""Bilgi tabanında elle arama yapmak için geliştirme uç noktası.

Yalnızca ENVIRONMENT=development iken vardır; üretimde 404 döner.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.core.config import get_settings
from app.knowledge.embeddings import Embedder, get_embedder
from app.knowledge.retrieval import retrieve
from app.users.deps import CurrentUser, DbSession

router = APIRouter(prefix="/admin/kb", tags=["bilgi tabanı (geliştirme)"])


class SearchResult(BaseModel):
    document_id: str
    title: str
    heading: str
    text: str
    score: float


def development_only() -> None:
    if get_settings().environment != "development":
        raise HTTPException(status.HTTP_404_NOT_FOUND)


@router.get("/search", dependencies=[Depends(development_only)])
def search(
    _: CurrentUser,
    db: DbSession,
    embedder: Annotated[Embedder, Depends(get_embedder)],
    q: Annotated[str, Query(min_length=2, max_length=500)],
    k: Annotated[int, Query(ge=1, le=10)] = 3,
    strategy: Annotated[list[str] | None, Query()] = None,
) -> list[SearchResult]:
    chunks = retrieve(db, q, embedder, k=k, strategies=strategy)
    return [
        SearchResult(
            document_id=c.document_id, title=c.title, heading=c.heading, text=c.text, score=c.score
        )
        for c in chunks
    ]
