from functools import cache
from pathlib import Path
from typing import Annotated

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Read from the environment first, then from the repo's .env."""

    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str
    bucket: str
    # Where the website is served from. Browsers on any other site can't call the API.
    site_origin: str
    # The Clerk app that signs people in. Tokens from any other are refused.
    clerk_issuer: str
    # The Cloud Run job to start when there is work, or `local` for a process on this machine.
    worker_job: str
    # Without it everything works except reading values from a page.
    gemini_api_key: str = ""
    # Google's free limits for each model: requests in a minute, and in a day.
    ai_limits: dict[str, tuple[Annotated[int, Field(ge=1)], Annotated[int, Field(ge=0)]]] = {
        "gemini-3.1-flash-lite": (15, 500),
        "gemini-3.5-flash-lite": (15, 500),
        "gemini-3.8-flash": (5, 20),
    }
    # How many pages one person can have read in a day, so that others get a turn.
    pages_a_day_each: int = 200
    # The Document AI processor that reads scans, as projects/.../locations/.../processors/...
    # Without it only pages with their own text can be read.
    ocr_processor: str = ""
    # The first 1,000 pages a month are free, and there is no spend cap for this service.
    ocr_pages_a_month: int = 900
    # Set only for local work and tests, where a stand-in replaces Google Cloud Storage.
    storage_emulator_url: str | None = None


@cache
def get_settings() -> Settings:
    return Settings()
