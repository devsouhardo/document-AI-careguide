"""Says where two files agree and where they don't. See docs/comparisons.md."""

from app.comparisons.compare import compare
from app.comparisons.router import router

__all__ = ["compare", "router"]
