"""Searching over HTTP."""

from fastapi import APIRouter

from app.auth import Owner
from app.search.find import Found, Search, find

router = APIRouter(tags=["search"])


@router.post("/search")
def search_invoices(search: Search, owner: Owner) -> Found:
    """Find invoices in your files by words, by meaning and with filters. Every result says why it
    is one, and every value in it has its own `status`."""
    # A POST, because addresses end up in the request logs and words may not.
    return find(owner, search)
