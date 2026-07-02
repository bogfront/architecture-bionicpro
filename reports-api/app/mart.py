import csv
import io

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


def render_csv(row: dict) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["field", "value"])
    writer.writerow(["Пользователь", row["keycloak_username"]])
    writer.writerow(["Имя", row["name"]])
    writer.writerow(["Страна", row["country"]])
    writer.writerow(["Тип протеза", row["prosthesis_type"]])
    writer.writerow(["Число сессий", row["sessions_count"]])
    writer.writerow(["Средняя частота сигнала (Гц)", round(row["avg_signal_frequency"], 2)])
    writer.writerow(["Средняя амплитуда сигнала", round(row["avg_signal_amplitude"], 2)])
    writer.writerow(["Суммарная длительность сигналов (мс)", row["total_signal_duration"]])
    writer.writerow(["Последний сигнал", row["last_signal_time"]])
    writer.writerow(["Отчёт сформирован", row["generated_at"]])
    return buffer.getvalue()
