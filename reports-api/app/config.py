from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    keycloak_internal_url: str = "http://keycloak:8080"
    keycloak_realm: str = "reports-realm"

    clickhouse_host: str = "olap_db"
    clickhouse_port: int = 8123

    # Role required to access the reports endpoint at all.
    required_role: str = "prothetic_user"

    class Config:
        env_prefix = "REPORTS_"


settings = Settings()
