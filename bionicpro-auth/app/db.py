import asyncpg

from .config import settings

_pool: asyncpg.Pool | None = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS yandex_profile (
    user_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    keycloak_sub  TEXT NOT NULL UNIQUE,
    yandex_login  TEXT NOT NULL,
    email         TEXT,
    display_name  TEXT,
    avatar_url    TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


async def init_pool() -> None:
    global _pool
    _pool = await asyncpg.create_pool(dsn=settings.database_url)
    async with _pool.acquire() as conn:
        await conn.execute('CREATE EXTENSION IF NOT EXISTS pgcrypto;')
        await conn.execute(_SCHEMA)


async def close_pool() -> None:
    if _pool is not None:
        await _pool.close()


async def upsert_yandex_profile(
    keycloak_sub: str,
    yandex_login: str,
    email: str | None,
    display_name: str | None,
    avatar_url: str | None,
) -> None:
    assert _pool is not None
    async with _pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO yandex_profile (keycloak_sub, yandex_login, email, display_name, avatar_url)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (keycloak_sub) DO UPDATE SET
                yandex_login = EXCLUDED.yandex_login,
                email = EXCLUDED.email,
                display_name = EXCLUDED.display_name,
                avatar_url = EXCLUDED.avatar_url,
                updated_at = now();
            """,
            keycloak_sub,
            yandex_login,
            email,
            display_name,
            avatar_url,
        )
