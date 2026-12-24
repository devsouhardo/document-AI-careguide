"""The button that puts the demo back."""

from fastapi import APIRouter, HTTPException

from app.auth import Owner
from app.demo import samples
from app.jobs import limits
from app.settings import get_settings

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/reset", status_code=204)
def reset_demo(owner: Owner) -> None:
    """Put the demo account back as it was, for everyone who has it open. Nobody else can call
    this, because it deletes every file of the person who asks."""
    settings = get_settings()
    if not settings.demo_owner or owner != settings.demo_owner:
        raise HTTPException(404, "Not found")
    if not limits.reserve("demo_resets", limits.day(), settings.demo_resets_a_day):
        raise HTTPException(409, "The demo was put back many times today. Try again tomorrow")
    samples.reset(owner)
