from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RecordIn(BaseModel):
    patient_ref: str = Field(min_length=1, max_length=128)
    kind: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=512)
    recorded_at: datetime = Field(default_factory=_utc_now)


class RecordOut(RecordIn):
    id: str
