"""Uploaded files. Uploading arrives with #13."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from app.auth import Owner, load
from app.db import connect

router = APIRouter(prefix="/documents", tags=["documents"])


class Document(BaseModel):
    id: UUID
    filename: str
    status: Literal["uploading", "processing", "done", "failed"]
    page_count: int | None
    error: str | None
    created_at: datetime


@router.get("/{document_id}", response_model=Document)
def get_document(document_id: UUID, owner: Owner) -> dict[str, Any]:
    with connect() as db:
        return load(db, "documents", document_id, owner)
