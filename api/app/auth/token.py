"""The owner of every request comes from here: a verified Clerk token, and nothing else."""

import logging
from functools import cache
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.settings import get_settings

log = logging.getLogger("auth")

bearer = HTTPBearer(auto_error=False, description="A Clerk session token")


@cache
def signing_keys() -> jwt.PyJWKClient:
    """Clerk's public keys, fetched once and kept for a while."""
    return jwt.PyJWKClient(f"{get_settings().clerk_issuer}/.well-known/jwks.json", timeout=5)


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
        log.exception("Clerk's keys could not be fetched")
        raise HTTPException(503, "Sign-in can't be checked right now") from error
    except jwt.PyJWTError as error:
        raise _refused() from error
    # The site the token was made for. Another site using the same Clerk app is not ours.
    if claims["azp"] != settings.site_origin or not claims["sub"]:
        raise _refused()
    return str(claims["sub"])


def _refused() -> HTTPException:
    return HTTPException(401, "Sign in first", headers={"WWW-Authenticate": "Bearer"})


Owner = Annotated[str, Depends(owner)]
