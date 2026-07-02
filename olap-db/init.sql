-- Raw telemetry landing table. In production the prosthesis chip streams
-- EMG readings here in near real time over 4G; for local/dev use we seed a
-- fixed sample so the Airflow DAG has something to aggregate immediately.
CREATE TABLE IF NOT EXISTS emg_sensor_data (
    user_id UInt32,
    prosthesis_type String,
    muscle_group String,
    signal_frequency UInt32,
    signal_duration UInt32,
    signal_amplitude Decimal(5,2),
    signal_time DateTime
) ENGINE = MergeTree()
ORDER BY (user_id, signal_time);

INSERT INTO emg_sensor_data
SELECT *
FROM file('emg_sensor_data.csv', 'CSVWithNames');

-- Задание 4: CDC pipeline. Debezium streams row changes from CRM's
-- `customers` table (Postgres logical replication) into the Kafka topic
-- `crm.public.customers` as flat JSON (schemas.enable=false), one message
-- per insert/update/delete. This table is the ClickHouse-side Kafka
-- consumer; it holds no data of its own, it's only a read handle onto the
-- topic that the materialized view below is attached to.
CREATE TABLE IF NOT EXISTS crm_customers_kafka
(
    raw String
)
ENGINE = Kafka
SETTINGS kafka_broker_list = 'kafka:9092',
         kafka_topic_list = 'crm.public.customers',
         kafka_group_name = 'clickhouse_crm_consumer',
         kafka_format = 'JSONAsString',
         kafka_num_consumers = 1;

-- Target table mirroring CRM's customers via CDC instead of a bulk pull.
-- ReplacingMergeTree(updated_at) means the latest event per id wins once
-- ClickHouse merges parts; query with FINAL (or argMax) for a consistent
-- read in between merges.
CREATE TABLE IF NOT EXISTS crm_customers_cdc
(
    id UInt32,
    name String,
    country String,
    keycloak_username String,
    prosthesis_type String,
    is_deleted UInt8,
    updated_at DateTime
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY id;

-- ClickHouse materialized views don't support UNION ALL, so before/after
-- are picked per-row with `if(op = 'd', ...)` instead of branching via two
-- separate SELECTs.
CREATE MATERIALIZED VIEW IF NOT EXISTS crm_customers_cdc_mv
TO crm_customers_cdc
AS
SELECT
    if(JSONExtractString(raw, 'op') = 'd', JSONExtractUInt(raw, 'before', 'id'), JSONExtractUInt(raw, 'after', 'id')) AS id,
    if(JSONExtractString(raw, 'op') = 'd', JSONExtractString(raw, 'before', 'name'), JSONExtractString(raw, 'after', 'name')) AS name,
    if(JSONExtractString(raw, 'op') = 'd', JSONExtractString(raw, 'before', 'country'), JSONExtractString(raw, 'after', 'country')) AS country,
    if(JSONExtractString(raw, 'op') = 'd', JSONExtractString(raw, 'before', 'keycloak_username'), JSONExtractString(raw, 'after', 'keycloak_username')) AS keycloak_username,
    if(JSONExtractString(raw, 'op') = 'd', JSONExtractString(raw, 'before', 'prosthesis_type'), JSONExtractString(raw, 'after', 'prosthesis_type')) AS prosthesis_type,
    if(JSONExtractString(raw, 'op') = 'd', 1, 0) AS is_deleted,
    now() AS updated_at
FROM crm_customers_kafka;
