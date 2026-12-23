"""Who is asking, and whether a record is theirs. See docs/auth.md."""

from app.auth.owner import load
from app.auth.token import Owner

__all__ = ["Owner", "load"]
