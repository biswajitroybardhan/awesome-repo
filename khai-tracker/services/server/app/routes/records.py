from __future__ import annotations

from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status

from app.models.schemas import RecordIn, RecordOut

router = APIRouter(prefix="/v1/records", tags=["records"])

# Scaffold-only in-memory store. Replace with the database layer before
# handling real patient data.
_records: dict[str, RecordOut] = {}
_lock = Lock()


@router.get("/", response_model=list[RecordOut])
def list_records() -> list[RecordOut]:
    with _lock:
        return list(_records.values())


@router.post("/", response_model=RecordOut, status_code=status.HTTP_201_CREATED)
def create_record(payload: RecordIn) -> RecordOut:
    record = RecordOut(id=f"rec_{uuid4().hex}", **payload.model_dump())
    with _lock:
        _records[record.id] = record
    return record


@router.get("/{record_id}", response_model=RecordOut)
def get_record(record_id: str) -> RecordOut:
    with _lock:
        record = _records.get(record_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Record not found")
    return record
