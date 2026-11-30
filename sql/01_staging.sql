-- =====================================================================
-- 01_staging.sql  --  raw CSV -> typed staging tables
-- Paths are relative to the project root (run via src/run_pipeline.py)
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS staging;

CREATE OR REPLACE TABLE staging.sessions AS
SELECT
    session_id,
    user_id,
    listing_id,
    CAST(session_start AS TIMESTAMP)        AS session_start,
    CAST(session_start AS DATE)             AS session_date,
    device,
    traffic_source,
    CAST(guests AS INTEGER)                 AS guests,
    CAST(nights_requested AS INTEGER)       AS nights_requested,
    CAST(checkin_date AS DATE)              AS checkin_date,
    CAST(lead_time_days AS INTEGER)         AS lead_time_days
FROM read_csv_auto('data/raw/sessions.csv', header = true);

CREATE OR REPLACE TABLE staging.events AS
SELECT
    session_id,
    event_name,
    CAST(event_ts AS TIMESTAMP)                                   AS event_ts,
    properties,
    TRY_CAST(json_extract(properties, '$.total_amount')  AS DOUBLE) AS total_amount,
    TRY_CAST(json_extract(properties, '$.fee_shock_pct') AS DOUBLE) AS fee_shock_pct,
    TRY_CAST(json_extract(properties, '$.cleaning_fee')  AS DOUBLE) AS cleaning_fee,
    TRY_CAST(json_extract(properties, '$.service_fee')   AS DOUBLE) AS service_fee,
    json_extract_string(properties, '$.reason')                   AS unavailable_reason,
    json_extract_string(properties, '$.stage')                    AS abandon_stage
FROM read_csv_auto('data/raw/events.csv', header = true, quote = '"', escape = '"');

CREATE OR REPLACE TABLE staging.competitors AS
SELECT * FROM read_csv_auto('data/raw/competitor_listings.csv', header = true);

CREATE OR REPLACE TABLE staging.our_listing AS
SELECT * FROM read_csv_auto('data/raw/our_listing.csv', header = true);

CREATE OR REPLACE TABLE staging.exp_sessions AS
SELECT
    session_id, variant, device, traffic_source,
    CAST(nights_requested AS INTEGER) AS nights_requested,
    CAST(session_start AS TIMESTAMP)  AS session_start
FROM read_csv_auto('data/raw/experiment_sessions.csv', header = true);

CREATE OR REPLACE TABLE staging.exp_events AS
SELECT
    session_id,
    event_name,
    CAST(event_ts AS TIMESTAMP)                                     AS event_ts,
    TRY_CAST(json_extract(properties, '$.total_amount') AS DOUBLE)  AS total_amount
FROM read_csv_auto('data/raw/experiment_events.csv', header = true, quote = '"', escape = '"');
