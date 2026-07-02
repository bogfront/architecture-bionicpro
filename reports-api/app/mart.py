import clickhouse_connect

from .config import settings


def _client():
    return clickhouse_connect.get_client(
        host=settings.clickhouse_host, port=settings.clickhouse_port
    )


def get_report_row(keycloak_username: str) -> dict | None:
    """Read the (already-aggregated) report row for a user from report_mart.

    Deliberately does no aggregation here — Задача 2/Задание 2 requires
    reports to come from data Airflow has already processed, not be
    computed on demand.
    """
    client = _client()
    result = client.query(
        """
        SELECT keycloak_username, customer_id, name, country, prosthesis_type,
               sessions_count, avg_signal_frequency, avg_signal_amplitude,
               total_signal_duration, last_signal_time, generated_at
        FROM report_mart
        WHERE keycloak_username = {username:String}
        LIMIT 1
        """,
        parameters={"username": keycloak_username},
    )
    if not result.result_rows:
        return None

    row = result.result_rows[0]
    columns = result.column_names
    return dict(zip(columns, row))
