import time

import httpx
from fastapi import HTTPException, Request
from jose import jwt

from .config import settings

_jwks_cache: dict = {"keys": [], "fetched_at": 0.0}
_JWKS_TTL_SECONDS = 300


def _realm_url() -> str:
    return f"{settings.keycloak_internal_url}/realms/{settings.keycloak_realm}"


async def _get_jwks() -> dict:
    if time.time() - _jwks_cache["fetched_at"] > _JWKS_TTL_SECONDS or not _jwks_cache["keys"]:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{_realm_url()}/protocol/openid-connect/certs")
            resp.raise_for_status()
            _jwks_cache["keys"] = resp.json()["keys"]
            _jwks_cache["fetched_at"] = time.time()
    return {"keys": _jwks_cache["keys"]}


class AuthenticatedUser:
    def __init__(self, username: str, subject: str, roles: list[str]):
        self.username = username
        self.subject = subject
        self.roles = roles


async def require_prothetic_user(request: Request) -> AuthenticatedUser:
    """Validate the Bearer access token (attached by the bionicpro-auth
    gateway, never sent by the browser directly) and enforce that the
    caller holds the prothetic_user role. A user can only ever end up
    resolving *their own* username from *their own* token — there is no
    user-id parameter anywhere in this API, which is what makes the
    self-only access guarantee structural rather than a checked condition.
    """
    authz = request.headers.get("authorization", "")
    if not authz.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing_bearer_token")
    token = authz.split(" ", 1)[1]

    jwks = await _get_jwks()
    try:
        header = jwt.get_unverified_header(token)
        key = next(k for k in jwks["keys"] if k["kid"] == header["kid"])
        claims = jwt.decode(
            token,
            key,
            algorithms=[header["alg"]],
            options={"verify_aud": False},
        )
    except Exception:
        raise HTTPException(status_code=401, detail="invalid_token")

    roles = claims.get("realm_access", {}).get("roles", [])
    if settings.required_role not in roles:
        raise HTTPException(status_code=403, detail="forbidden")

    return AuthenticatedUser(
        username=claims.get("preferred_username", ""),
        subject=claims["sub"],
        roles=roles,
    )
