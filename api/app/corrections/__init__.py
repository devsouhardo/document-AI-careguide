"""What a person decided about a value. It outranks every reading. See docs/corrections.md."""

from app.corrections.router import router
from app.corrections.store import save_page, save_result

__all__ = ["router", "save_page", "save_result"]
