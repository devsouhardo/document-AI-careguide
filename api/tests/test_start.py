from typing import Any

import pytest

from app.jobs import start
from app.settings import get_settings


def test_the_live_site_starts_its_cloud_run_job(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    class Session:
        def __init__(self, credentials: object) -> None: ...

        def post(self, url: str, timeout: int) -> Any:
            asked.append(url)
            return self

        def raise_for_status(self) -> None: ...

    job = "projects/p/locations/r/jobs/w"
    settings = get_settings().model_copy(update={"worker_job": job})
    monkeypatch.setattr(start, "get_settings", lambda: settings)
    monkeypatch.setattr("google.auth.default", lambda scopes: (None, None))
    monkeypatch.setattr(start, "AuthorizedSession", Session)
    start.start_worker()

    assert asked == [f"https://run.googleapis.com/v2/{job}:run"]
