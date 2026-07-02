import json
import secrets
import time
from dataclasses import asdict, dataclass

import redis.asyncio as redis

from .config import settings

_redis = redis.from_url(settings.redis_url, decode_responses=True)


@dataclass
class Session:
    access_token: str
    refresh_token: str
    access_expires_at: float
    subject: str
    username: str
    roles: list[str]


def _key(session_id: str) -> str:
    return f"session:{session_id}"


def new_session_id() -> str:
    return secrets.token_urlsafe(32)


async def create_session(session: Session) -> str:
    session_id = new_session_id()
    await _redis.set(_key(session_id), json.dumps(asdict(session)), ex=settings.session_ttl_seconds)
    return session_id


async def get_session(session_id: str) -> Session | None:
    raw = await _redis.get(_key(session_id))
    if raw is None:
        return None
    return Session(**json.loads(raw))


async def rotate_session(old_session_id: str, session: Session) -> str:
    """Replace a session under a brand-new id, deleting the old one.

    This is the anti-session-fixation mechanism: every request to a
    protected resource re-binds the (possibly refreshed) tokens to a new
    session id and the caller must adopt the new cookie value.
    """
    new_id = new_session_id()
    pipe = _redis.pipeline()
    pipe.set(_key(new_id), json.dumps(asdict(session)), ex=settings.session_ttl_seconds)
    pipe.delete(_key(old_session_id))
    await pipe.execute()
    return new_id


async def delete_session(session_id: str) -> None:
    await _redis.delete(_key(session_id))


def is_access_token_expired(session: Session, skew_seconds: int = 5) -> bool:
    return time.time() >= (session.access_expires_at - skew_seconds)
