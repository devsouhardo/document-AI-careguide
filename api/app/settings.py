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
    # How many tasks one worker does at once. A page takes the AI about 6 seconds and at most about
    # 12, so 3 requests at a time reach the 15 a minute below even when it is slow. The fourth
    # task is the one that opens files. More would only wait, and be lost in a crash.
    tasks_at_once: int = Field(default=4, ge=1)
    # Google's free limits for each model: requests in a minute, and in a day.
    ai_limits: dict[str, tuple[Annotated[int, Field(ge=1)], Annotated[int, Field(ge=0)]]] = {
        "gemini-3.1-flash-lite": (15, 500),
        "gemini-3.5-flash-lite": (15, 500),
        "gemini-3.8-flash": (5, 20),
        # One for each invoice, and one for each new search by meaning.
        "gemini-embedding-2": (100, 1000),
    }
    # A file is deleted for good, with everything read from it, this many days after its upload.
    # infra/file-cleanup.json deletes whatever is left in storage a few days later, so raise it too.
    files_kept_days: int = Field(default=7, ge=1)
    # How many files one person can upload in a day, and requests they can send in a minute.
    files_a_day_each: int = 100
    requests_a_minute_each: int = 300
    # How many pages one person can have read in a day, so that others get a turn.
    pages_a_day_each: int = 200
    # How many searches by meaning one person can make in a day. Searching by words has no limit.
    searches_a_day_each: int = 200
    # How many times a day one person's agents can call a tool, with all their keys together.
    agent_calls_a_day_each: int = 2000
    # How many corrections those agents can suggest in a day, so that they can't flood the review.
    suggestions_a_day_each: int = 200
    # The Document AI processor that reads scans, as projects/.../locations/.../processors/...
    # Without it only pages with their own text can be read.
    ocr_processor: str = ""
    # The first 1,000 pages a month are free, and there is no spend cap for this service.
    ocr_pages_a_month: int = 900
    # The person whose account everyone can open as a demo, by their Clerk ID. Their files are put
    # back every day. Without it there is no demo.
    demo_owner: str = ""
    # How often visitors can put it back themselves, in a day.
    demo_resets_a_day: int = 50
    # Set only for local work and tests, where a stand-in replaces Google Cloud Storage.
    storage_emulator_url: str | None = None


@cache
def get_settings() -> Settings:
    return Settings()
