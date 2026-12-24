"""The private bucket that holds uploaded files. Locally, a stand-in runs in Docker."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from functools import cache
from typing import Any

import google.auth
from google.api_core.exceptions import NotFound
from google.auth.credentials import AnonymousCredentials
from google.auth.transport.requests import Request
from google.cloud import storage
from google.oauth2.service_account import Credentials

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


def folder(document: object) -> str:
    """Where everything about one file is stored. Nothing about it may be stored anywhere else, or
    it would stay when the file is deleted."""
    return f"documents/{document}/"


def empty(place: str) -> None:
    """Delete every object in this folder. Raises if one of them may still be there."""

    def delete(blob: storage.Blob) -> None:
        try:
            blob.delete(timeout=10)
        except NotFound:
            pass

    # A file of 1,000 pages has over 2,000 objects.
    with ThreadPoolExecutor(8) as pool:
        # No retries here. Whoever calls this tries again later.
        found = bucket().list_blobs(prefix=place, timeout=10, retry=None)
        for _ in pool.map(delete, found):
            pass


def upload_link(key: str, content_type: str, size: int, lasts: timedelta) -> dict[str, Any]:
    """A link that stores one new file of exactly this size and type, once."""
    headers = {
        "Content-Type": content_type,
        "x-goog-content-length-range": f"{size},{size}",
        # Refused when the file already exists, so a used link can't replace it.
        "x-goog-if-generation-match": "0",
    }
    url = (
        bucket()
        .blob(key)
        .generate_signed_url(
            version="v4", method="PUT", expiration=lasts, headers=dict(headers), **_signer()
        )
    )
    return {"url": url, "headers": headers}


def view_link(key: str, lasts: timedelta) -> str:
    """A link that shows one stored file for a short while, to whoever has it."""
    url: str = bucket().blob(key).generate_signed_url(version="v4", expiration=lasts, **_signer())
    return url


def _signer() -> dict[str, Any]:
    """Sign as the app's own service account. There is no key file: Google signs on request."""
    emulator = get_settings().storage_emulator_url
    if emulator:
        return {"credentials": _throwaway_signer(), "api_access_endpoint": emulator}
    credentials: Any
    credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    credentials.refresh(Request())
    return {
        "service_account_email": credentials.service_account_email,
        "access_token": credentials.token,
    }


@cache
def _throwaway_signer() -> Credentials:
    """The local stand-in needs a signature but doesn't check it, so any new key will do."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    signer: Credentials = Credentials.from_service_account_info(
        {
            "client_email": "local@example.com",
            "private_key": key.decode(),
            "token_uri": "https://example.com/token",
        }
    )
    return signer
