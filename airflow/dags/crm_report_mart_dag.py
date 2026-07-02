"""ETL: CRM (Postgres, OLTP) + raw EMG telemetry (ClickHouse) -> report_mart.

Задание 2 / Задача 2: extracts customer records from the CRM system and
combines them with sensor telemetry already landed in the OLAP database,
producing a per-customer reporting mart that reports-api can serve without
doing any aggregation at request time.
"""
from __future__ import annotations

import os
from datetime import datetime

import clickhouse_connect
import psycopg2
import psycopg2.extras
from airflow import DAG
from airflow.operators.python import PythonOperator

CRM_DB_DSN = (
    f"host={os.environ.get('CRM_DB_HOST', 'crm_db')} "
    f"port={os.environ.get('CRM_DB_PORT', '5432')} "
    f"dbname={os.environ.get('CRM_DB_NAME', 'crm_db')} "
    f"user={os.environ.get('CRM_DB_USER', 'crm_user')} "
    f"password={os.environ.get('CRM_DB_PASSWORD', 'crm_password')}"
)
CLICKHOUSE_HOST = os.environ.get("CLICKHOUSE_HOST", "olap_db")
CLICKHOUSE_PORT = int(os.environ.get("CLICKHOUSE_PORT", "8123"))


def _clickhouse_client():
    return clickhouse_connect.get_client(host=CLICKHOUSE_HOST, port=CLICKHOUSE_PORT)


def extract_customers_to_staging() -> None:
    """Pull customers with a linked portal account from CRM and stage them
    in ClickHouse for the join in build_report_mart."""
    with psycopg2.connect(CRM_DB_DSN) as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, name, country, keycloak_username, prosthesis_type
                FROM customers
                WHERE keycloak_username IS NOT NULL AND keycloak_username <> ''
                """
            )
            customers = cur.fetchall()

    client = _clickhouse_client()
    client.command(
        """
        CREATE TABLE IF NOT EXISTS stg_customers (
            customer_id UInt32,
            name String,
            country String,
            keycloak_username String,
            prosthesis_type String
        ) ENGINE = MergeTree()
        ORDER BY customer_id
        """
    )
    client.command("TRUNCATE TABLE stg_customers")
    if customers:
        client.insert(
            "stg_customers",
            [
                [
                    c["id"],
                    c["name"] or "",
                    c["country"] or "",
                    c["keycloak_username"],
                    c["prosthesis_type"] or "",
                ]
                for c in customers
            ],
            column_names=["customer_id", "name", "country", "keycloak_username", "prosthesis_type"],
        )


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
            c.customer_id AS customer_id,
            c.name AS name,
            c.country AS country,
            c.prosthesis_type AS prosthesis_type,
            count(e.signal_time) AS sessions_count,
            coalesce(avg(e.signal_frequency), 0) AS avg_signal_frequency,
            coalesce(avg(e.signal_amplitude), 0) AS avg_signal_amplitude,
            coalesce(sum(e.signal_duration), 0) AS total_signal_duration,
            max(e.signal_time) AS last_signal_time,
            now() AS generated_at
        FROM stg_customers AS c
        LEFT JOIN emg_sensor_data AS e ON e.user_id = c.customer_id
        GROUP BY c.keycloak_username, c.customer_id, c.name, c.country, c.prosthesis_type
        """
    )


with DAG(
    dag_id="crm_report_mart",
    description="CRM + telemetry -> per-customer report mart in ClickHouse",
    schedule_interval="@hourly",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    tags=["bionicpro", "reports"],
) as dag:
    extract_task = PythonOperator(
        task_id="extract_customers_to_staging",
        python_callable=extract_customers_to_staging,
    )
    build_mart_task = PythonOperator(
        task_id="build_report_mart",
        python_callable=build_report_mart,
    )

    extract_task >> build_mart_task
