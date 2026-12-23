"""Günlük sohbet hakkı uç noktası."""

from fastapi import APIRouter

from app.usage.schemas import UsageResponse
from app.usage.service import get_status
from app.users.deps import CurrentUser, DbSession

router = APIRouter(prefix="/me", tags=["hesabım"])


@router.get("/usage")
def read_usage(user: CurrentUser, db: DbSession) -> UsageResponse:
    """Kalan sohbet süresi. Arayüz bunu düzenli olarak sorar."""
    return UsageResponse.model_validate(get_status(db, user.id))
