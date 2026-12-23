import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.settings import get_settings
from app.storage import bucket
from tests.auth import headers

client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_reaches_the_database_and_the_bucket() -> None:
    response = client.get("/ready", headers=headers())

    assert response.status_code == 200
    assert response.json() == {"database": True, "storage": True}


@pytest.mark.parametrize(
    ("name", "value", "down"),
    [
        ("DATABASE_URL", "postgresql://nobody@localhost:1/none", "database"),
        ("BUCKET", "no-such-bucket", "storage"),
        ("STORAGE_EMULATOR_URL", "http://localhost:1", "storage"),
    ],
)
def test_ready_names_the_part_that_is_down(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, down: str
) -> None:
    with monkeypatch.context() as patch:
        patch.setenv(name, value)
        get_settings.cache_clear()
        bucket.cache_clear()
        response = client.get("/ready", headers=headers())
    get_settings.cache_clear()
    bucket.cache_clear()

    assert response.status_code == 503
    assert response.json() == {"database": True, "storage": True} | {down: False}


def test_only_the_website_may_call_from_a_browser() -> None:
    def allowed(origin: str) -> str | None:
        return client.get("/health", headers={"Origin": origin}).headers.get(
            "access-control-allow-origin"
        )

    assert allowed(get_settings().site_origin) == get_settings().site_origin
    assert allowed("https://evil.example") is None
