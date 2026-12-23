"""The private bucket that holds uploaded files. Locally, a stand-in runs in Docker."""

from functools import cache

from google.auth.credentials import AnonymousCredentials
from google.cloud import storage

from app.settings import get_settings


@cache
def bucket() -> storage.Bucket:
    settings = get_settings()
    if settings.storage_emulator_url:
        client = storage.Client(
            project="local",
            credentials=AnonymousCredentials(),
            client_options={"api_endpoint": settings.storage_emulator_url},
        )
    else:
        client = storage.Client()
    return client.bucket(settings.bucket)
