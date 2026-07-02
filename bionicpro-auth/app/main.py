import time

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from . import db, oauth
from .config import settings
from .sessions import (
    Session,
    create_session,
    delete_session,
    get_session,
    is_access_token_expired,
    rotate_session,
)

app = FastAPI(title="bionicpro-auth")


@app.on_event("startup")
async def on_startup() -> None:
    await db.init_pool()


@app.on_event("shutdown")
async def on_shutdown() -> None:
    await db.close_pool()


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


def _set_session_cookie(response: Response, session_id: str) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_id,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        domain=settings.cookie_domain,
        max_age=settings.session_ttl_seconds,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.session_cookie_name,
        domain=settings.cookie_domain,
        path="/",
    )


@app.get("/auth/login")
async def login() -> RedirectResponse:
    txn_id, authorize_url = await oauth.start_transaction()
    response = RedirectResponse(url=authorize_url, status_code=302)
    response.set_cookie(
        key=settings.txn_cookie_name,
        value=txn_id,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.oauth_txn_ttl_seconds,
        path="/",
    )
    return response


@app.get("/auth/callback")
async def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    if error is not None:
        return JSONResponse({"error": error}, status_code=400)

    txn_id = request.cookies.get(settings.txn_cookie_name)
    if not txn_id or not code or not state:
        return JSONResponse({"error": "missing_oauth_transaction"}, status_code=400)

    txn = await oauth.pop_transaction(txn_id)
    if txn is None or txn.state != state:
        return JSONResponse({"error": "invalid_state"}, status_code=400)

    tokens = await oauth.exchange_code_for_tokens(code, txn.code_verifier)

    access_token = tokens["access_token"]
    refresh_token = tokens["refresh_token"]
    expires_in = tokens.get("expires_in", 120)
    id_token = tokens.get("id_token")

    claims = oauth.decode_access_token_claims(access_token)
    roles = oauth.extract_roles(claims)

    session = Session(
        access_token=access_token,
        refresh_token=refresh_token,
        access_expires_at=time.time() + expires_in,
        subject=claims["sub"],
        username=claims.get("preferred_username", ""),
        roles=roles,
    )

    session_id = await create_session(session)

    # If this login came through the Yandex ID broker, its profile mapper
    # projects Yandex profile attributes onto the id_token as custom claims.
    if id_token:
        id_claims = await oauth.decode_id_token(id_token)
        yandex_login = id_claims.get("yandex_login")
        if yandex_login:
            await db.upsert_yandex_profile(
                keycloak_sub=claims["sub"],
                yandex_login=yandex_login,
                email=id_claims.get("yandex_email") or id_claims.get("email"),
                display_name=id_claims.get("yandex_display_name"),
                avatar_url=id_claims.get("yandex_avatar_url"),
            )

    response = RedirectResponse(url=settings.frontend_success_url, status_code=302)
    _set_session_cookie(response, session_id)
    response.delete_cookie(settings.txn_cookie_name, path="/")
    return response


async def _load_and_refresh_session(request: Request) -> tuple[str, Session] | None:
    """Look up the session for this request, refreshing the access token if
    needed. Returns (new_session_id, session) so callers can rotate the
    cookie, or None if there is no valid session."""
    session_id = request.cookies.get(settings.session_cookie_name)
    if not session_id:
        return None

    session = await get_session(session_id)
    if session is None:
        return None

    if is_access_token_expired(session):
        try:
            tokens = await oauth.refresh_tokens(session.refresh_token)
        except httpx.HTTPStatusError:
            await delete_session(session_id)
            return None
        claims = oauth.decode_access_token_claims(tokens["access_token"])
        session = Session(
            access_token=tokens["access_token"],
            refresh_token=tokens["refresh_token"],
            access_expires_at=time.time() + tokens.get("expires_in", 120),
            subject=claims["sub"],
            username=claims.get("preferred_username", ""),
            roles=oauth.extract_roles(claims),
        )

    # Session-fixation protection: every validated request to a protected
    # resource re-binds the tokens to a brand new session id.
    new_session_id = await rotate_session(session_id, session)
    return new_session_id, session


@app.get("/auth/whoami")
async def whoami(request: Request):
    result = await _load_and_refresh_session(request)
    if result is None:
        return JSONResponse({"authenticated": False}, status_code=401)

    new_session_id, session = result
    response = JSONResponse(
        {
            "authenticated": True,
            "username": session.username,
            "subject": session.subject,
            "roles": session.roles,
        }
    )
    _set_session_cookie(response, new_session_id)
    return response


@app.post("/auth/logout")
async def logout(request: Request):
    session_id = request.cookies.get(settings.session_cookie_name)
    response = JSONResponse({"loggedOut": True})
    if session_id:
        session = await get_session(session_id)
        if session is not None:
            await oauth.revoke_refresh_token(session.refresh_token)
        await delete_session(session_id)
    _clear_session_cookie(response)
    return response


_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-length",
    "host",
}


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def gateway_proxy(request: Request, path: str):
    """BFF gateway: every request here is a 'protected resource' access —
    session is validated, refreshed if needed, and rotated, then forwarded
    to the downstream service with a Bearer access token attached."""
    result = await _load_and_refresh_session(request)
    if result is None:
        return JSONResponse({"error": "unauthenticated"}, status_code=401)

    new_session_id, session = result
    body = await request.body()
    forward_headers = {
        k: v for k, v in request.headers.items() if k.lower() not in _HOP_BY_HOP_HEADERS
    }
    forward_headers["Authorization"] = f"Bearer {session.access_token}"

    upstream_url = f"{settings.downstream_api_url}/{path}"
    async with httpx.AsyncClient() as client:
        upstream_resp = await client.request(
            request.method,
            upstream_url,
            params=request.query_params,
            headers=forward_headers,
            content=body,
            timeout=30.0,
        )

    response = Response(
        content=upstream_resp.content,
        status_code=upstream_resp.status_code,
        media_type=upstream_resp.headers.get("content-type"),
    )
    _set_session_cookie(response, new_session_id)
    return response
