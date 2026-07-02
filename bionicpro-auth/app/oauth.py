import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from jose import jwt

from .config import settings
from .sessions import _redis  # reuse the same Redis connection for txn storage

_TXN_PREFIX = "oauth_txn:"


def _realm_url(base: str) -> str:
    return f"{base}/realms/{settings.keycloak_realm}"


def authorize_endpoint() -> str:
    return f"{_realm_url(settings.keycloak_public_url)}/protocol/openid-connect/auth"


def token_endpoint() -> str:
    return f"{_realm_url(settings.keycloak_internal_url)}/protocol/openid-connect/token"


def logout_endpoint() -> str:
    return f"{_realm_url(settings.keycloak_internal_url)}/protocol/openid-connect/logout"


def jwks_endpoint() -> str:
    return f"{_realm_url(settings.keycloak_internal_url)}/protocol/openid-connect/certs"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_pkce_pair() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(64))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


@dataclass
class OAuthTransaction:
    code_verifier: str
    state: str
    created_at: float


async def start_transaction() -> tuple[str, str]:
    """Create a PKCE txn, return (txn_id, authorize_url)."""
    verifier, challenge = generate_pkce_pair()
    state = secrets.token_urlsafe(16)
    txn_id = secrets.token_urlsafe(16)

    txn = OAuthTransaction(code_verifier=verifier, state=state, created_at=time.time())
    await _redis.set(_TXN_PREFIX + txn_id, json.dumps(txn.__dict__), ex=settings.oauth_txn_ttl_seconds)

    params = {
        "client_id": settings.keycloak_client_id,
        "redirect_uri": settings.redirect_uri,
        "response_type": "code",
        "scope": "openid profile email",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return txn_id, f"{authorize_endpoint()}?{urlencode(params)}"


async def pop_transaction(txn_id: str) -> OAuthTransaction | None:
    key = _TXN_PREFIX + txn_id
    raw = await _redis.get(key)
    if raw is None:
        return None
    await _redis.delete(key)
    return OAuthTransaction(**json.loads(raw))


async def exchange_code_for_tokens(code: str, code_verifier: str) -> dict:
    data = {
        "grant_type": "authorization_code",
        "client_id": settings.keycloak_client_id,
        "redirect_uri": settings.redirect_uri,
        "code": code,
        "code_verifier": code_verifier,
    }
    async with httpx.AsyncClient() as client:
        resp = await client.post(token_endpoint(), data=data)
        resp.raise_for_status()
        return resp.json()


async def refresh_tokens(refresh_token: str) -> dict:
    data = {
        "grant_type": "refresh_token",
        "client_id": settings.keycloak_client_id,
        "refresh_token": refresh_token,
    }
    async with httpx.AsyncClient() as client:
        resp = await client.post(token_endpoint(), data=data)
        resp.raise_for_status()
        return resp.json()


async def revoke_refresh_token(refresh_token: str) -> None:
    data = {
        "client_id": settings.keycloak_client_id,
        "refresh_token": refresh_token,
    }
    async with httpx.AsyncClient() as client:
        try:
            await client.post(logout_endpoint(), data=data)
        except httpx.HTTPError:
            # Best-effort: the local session is deleted regardless.
            pass


_jwks_cache: dict = {"keys": [], "fetched_at": 0.0}
_JWKS_TTL_SECONDS = 300


async def _get_jwks() -> dict:
    if time.time() - _jwks_cache["fetched_at"] > _JWKS_TTL_SECONDS or not _jwks_cache["keys"]:
        async with httpx.AsyncClient() as client:
            resp = await client.get(jwks_endpoint())
            resp.raise_for_status()
            _jwks_cache["keys"] = resp.json()["keys"]
            _jwks_cache["fetched_at"] = time.time()
    return {"keys": _jwks_cache["keys"]}


async def decode_id_token(id_token: str) -> dict:
    """Verify signature against Keycloak's JWKS and return claims."""
    jwks = await _get_jwks()
    header = jwt.get_unverified_header(id_token)
    key = next(k for k in jwks["keys"] if k["kid"] == header["kid"])
    return jwt.decode(
        id_token,
        key,
        algorithms=[header["alg"]],
        audience=settings.keycloak_client_id,
        options={"verify_at_hash": False},
    )


def decode_access_token_claims(access_token: str) -> dict:
    """Claims we need (sub, preferred_username, roles) without re-verifying
    signature — the token was just obtained directly from Keycloak's token
    endpoint over a trusted server-to-server connection."""
    return jwt.get_unverified_claims(access_token)


def extract_roles(claims: dict) -> list[str]:
    return claims.get("realm_access", {}).get("roles", [])
