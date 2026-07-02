from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Keycloak / OIDC
    keycloak_internal_url: str = "http://keycloak:8080"
    keycloak_public_url: str = "http://localhost:8080"
    keycloak_realm: str = "reports-realm"
    keycloak_client_id: str = "reports-frontend"
    redirect_uri: str = "http://localhost:8000/auth/callback"

    # Where the browser lands after a successful login
    frontend_success_url: str = "http://localhost:3000/"
    frontend_login_url: str = "http://localhost:3000/"

    # Cookies
    session_cookie_name: str = "session_id"
    txn_cookie_name: str = "oauth_txn"
    cookie_secure: bool = True
    cookie_domain: str | None = None

    # Session lifetime must exceed the access token lifetime (<=2 min) so a
    # refresh always has room to happen before the session itself expires.
    session_ttl_seconds: int = 1800
    oauth_txn_ttl_seconds: int = 300

    # Redis
    redis_url: str = "redis://redis:6379/0"

    # Postgres (Yandex-brokered profile storage)
    database_url: str = (
        "postgresql://bionicpro_auth:bionicpro_auth@bionicpro_auth_db:5432/bionicpro_auth"
    )

    # Downstream service this gateway proxies /api/* to (e.g. reports-api,
    # built in Задание 2). Defaults to a local echo for standalone testing.
    downstream_api_url: str = "http://reports-api:8000"

    class Config:
        env_prefix = "AUTH_"


settings = Settings()
