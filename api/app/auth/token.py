"""The owner of every request comes from here: a verified Clerk token, and nothing else."""

import logging
import math
import threading
from collections import Counter
from functools import cache
from time import monotonic
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.logs import where
from app.settings import get_settings

log = logging.getLogger("auth")

bearer = HTTPBearer(auto_error=False, description="A Clerk session token")


@cache
def signing_keys() -> jwt.PyJWKClient:
    """Clerk's public keys, fetched once and kept for a while."""
    return jwt.PyJWKClient(f"{get_settings().clerk_issuer}/.well-known/jwks.json", timeout=5)


class Pace:
    """Counts each person's requests in this minute. Every process has its own, because a shared
    count would keep the database awake."""

    def __init__(self) -> None:
        self.minute = 0
        self.sent = Counter[str]()
        self.lock = threading.Lock()

    def wait(self, person: str) -> int:
        """Count one request. Seconds until this person may send it, or 0 when they may now."""
        now = monotonic()
        minute = int(now // 60)
        with self.lock:
            if minute != self.minute:
                self.minute, self.sent = minute, Counter()
            self.sent[person] += 1
            if self.sent[person] <= get_settings().requests_a_minute_each:
                return 0
        return max(1, math.ceil((minute + 1) * 60 - now))


pace = Pace()


def owner(token: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> str:
    """Return the signed-in person's ID, or refuse the request."""
    if token is None:
        raise _refused()
    settings = get_settings()
    try:
        claims = jwt.decode(
            token.credentials,
            signing_keys().get_signing_key_from_jwt(token.credentials).key,
            algorithms=["RS256"],
            issuer=settings.clerk_issuer,
            leeway=5,
            options={"require": ["exp", "nbf", "iss", "sub", "azp"], "verify_aud": False},
        )
    except jwt.PyJWKClientConnectionError as error:
        log.error("Clerk's keys could not be fetched: %s", where(error))
        raise HTTPException(503, "Sign-in can't be checked right now") from error
    except jwt.PyJWTError as error:
        raise _refused() from error
    # The site the token was made for. Another site using the same Clerk app is not ours.
    if claims["azp"] != settings.site_origin or not claims["sub"]:
        raise _refused()
    person = str(claims["sub"])
    if wait := pace.wait(person):
        # The website waits this long and sends it again by itself.
        raise HTTPException(
            429,
            "Too many requests. Wait a minute and try again",
            headers={"Retry-After": str(wait)},
        )
    return person


def _refused() -> HTTPException:
    return HTTPException(401, "Sign in first", headers={"WWW-Authenticate": "Bearer"})


Owner = Annotated[str, Depends(owner)]
