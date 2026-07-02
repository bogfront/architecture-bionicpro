from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    keycloak_internal_url: str = "http://keycloak:8080"
    keycloak_realm: str = "reports-realm"

    clickhouse_host: str = "olap_db"
    clickhouse_port: int = 8123

    # Role required to access the reports endpoint at all.
    required_role: str = "prothetic_user"

    # S3-compatible object storage (MinIO) used to cache generated reports
    # so repeat requests for the same mart version skip OLAP entirely.
    s3_endpoint_url: str = "http://minio:9000"
    s3_access_key: str = "minio_user"
    s3_secret_key: str = "minio_password"
    s3_bucket: str = "reports"

    # HMAC secret used to derive non-enumerable object keys (see mart.py) so
    # cached report URLs aren't guessable from a username alone.
    link_secret: str = "dev-only-change-me"

    # Browser-reachable base URL of the Nginx "CDN" in front of MinIO.
    cdn_base_url: str = "http://localhost:8090"

    class Config:
        env_prefix = "REPORTS_"


settings = Settings()
