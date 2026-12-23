"""Signs tokens the way Clerk does, with a key made for the test run."""

import time
from types import SimpleNamespace
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.settings import get_settings

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Keys:
    """Stands in for Clerk's published keys."""

    def get_signing_key_from_jwt(self, token: str) -> SimpleNamespace:
        jwt.get_unverified_header(token)
        return SimpleNamespace(key=KEY.public_key())


def token(person: str = "ana", key: Any = KEY, **changes: Any) -> str:
    now = int(time.time())
    settings = get_settings()
    claims = {
        "sub": person,
        "iss": settings.clerk_issuer,
        "azp": settings.site_origin,
        "nbf": now - 10,
        "exp": now + 60,
    } | changes
    return jwt.encode(
        {name: value for name, value in claims.items() if value is not None}, key, "RS256"
    )


def headers(person: str = "ana") -> dict[str, str]:
    return {"Authorization": f"Bearer {token(person)}"}
