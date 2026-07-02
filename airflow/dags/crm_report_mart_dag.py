"""ETL: CDC-fed CRM customers + raw EMG telemetry (ClickHouse) -> report_mart.

Задание 2 / Задача 2 originally had this DAG pull customers directly from
CRM Postgres on every run. Задание 4 replaces that bulk pull with Debezium
CDC (see docker-compose's kafka/kafka-connect/debezium-init services and
olap-db/init.sql's crm_customers_cdc materialized view) precisely because
those periodic bulk SELECTs were adding load to the CRM's OLTP path. This
DAG's only remaining job is aggregating telemetry per customer against the
now continuously-fresh crm_customers_cdc table — it no longer touches CRM
Postgres at all.
"""
from __future__ import annotations

import os
from datetime import datetime

import clickhouse_connect
from airflow import DAG
from airflow.operators.python import PythonOperator

CLICKHOUSE_HOST = os.environ.get("CLICKHOUSE_HOST", "olap_db")
CLICKHOUSE_PORT = int(os.environ.get("CLICKHOUSE_PORT", "8123"))


def _clickhouse_client():
    return clickhouse_connect.get_client(host=CLICKHOUSE_HOST, port=CLICKHOUSE_PORT)


def build_report_mart() -> None:
    """Aggregate raw telemetry per customer and (re)build report_mart.

    reports-api reads only from this table — it never touches raw
    emg_sensor_data or CRM directly, so a user's report is always whatever
    the most recent completed DAG run produced.
    """
    client = _clickhouse_client()
    client.command(
        """
        CREATE TABLE IF NOT EXISTS report_mart (
            keycloak_username String,
            customer_id UInt32,
            name String,
            country String,
            prosthesis_type String,
            sessions_count UInt64,
            avg_signal_frequency Float64,
            avg_signal_amplitude Float64,
            total_signal_duration UInt64,
            last_signal_time Nullable(DateTime),
            generated_at DateTime
        ) ENGINE = MergeTree()
        ORDER BY keycloak_username
        """
    )
    client.command("TRUNCATE TABLE report_mart")
    client.command(
        """
        INSERT INTO report_mart
        SELECT
            c.keycloak_username AS keycloak_username,
            c.id AS customer_id,
            c.name AS name,
            c.country AS country,
            c.prosthesis_type AS prosthesis_type,
            count(e.signal_time) AS sessions_count,
            coalesce(avg(e.signal_frequency), 0) AS avg_signal_frequency,
            coalesce(avg(e.signal_amplitude), 0) AS avg_signal_amplitude,
            coalesce(sum(e.signal_duration), 0) AS total_signal_duration,
            max(e.signal_time) AS last_signal_time,
            now() AS generated_at
        FROM crm_customers_cdc AS c FINAL
        LEFT JOIN emg_sensor_data AS e ON e.user_id = c.id
        WHERE c.is_deleted = 0 AND c.keycloak_username != ''
        GROUP BY c.keycloak_username, c.id, c.name, c.country, c.prosthesis_type
        """
    )


with DAG(
    dag_id="crm_report_mart",
    description="CDC-fed CRM customers + telemetry -> per-customer report mart in ClickHouse",
    schedule_interval="@hourly",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    tags=["bionicpro", "reports"],
) as dag:
    build_mart_task = PythonOperator(
        task_id="build_report_mart",
        python_callable=build_report_mart,
    )
