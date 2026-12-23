"""Searching over HTTP."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.auth import Owner
from app.search.find import Found, Search, find

router = APIRouter(tags=["search"])


@router.get("/search")
def search_invoices(search: Annotated[Search, Query()], owner: Owner) -> Found:
    """Find invoices in your files by words, by meaning and with filters. Every result says why it
    is one, and every value in it has its own `status`."""
    return find(owner, search)
