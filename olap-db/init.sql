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
