from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.usage.service import UsageState


class UsageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    state: UsageState
    limit_minutes: int
    break_minutes: int
    remaining_minutes: int
    remaining_messages: int
    renews_at: datetime | None
