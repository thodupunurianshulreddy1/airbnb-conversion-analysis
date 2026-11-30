-- =====================================================================
-- 02_marts.sql  --  analysis-ready tables answering the 5 questions
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS marts;

-- ---------------------------------------------------------------------
-- fct_session_funnel: one row per session, flag per funnel step reached
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE marts.fct_session_funnel AS
WITH e AS (
    SELECT
        session_id,
        MAX(CASE WHEN event_name = 'listing_view'           THEN 1 ELSE 0 END) AS s1_view,
        MAX(CASE WHEN event_name = 'listing_engaged'        THEN 1 ELSE 0 END) AS s2_engaged,
        MAX(CASE WHEN event_name = 'dates_selected'         THEN 1 ELSE 0 END) AS s3_dates_selected,
        MAX(CASE WHEN event_name = 'price_breakdown_viewed' THEN 1 ELSE 0 END) AS s5_price_viewed,
        MAX(CASE WHEN event_name = 'checkout_started'       THEN 1 ELSE 0 END) AS s6_checkout,
        MAX(CASE WHEN event_name = 'booking_confirmed'      THEN 1 ELSE 0 END) AS s7_booked,
        MAX(CASE WHEN event_name = 'dates_unavailable'      THEN 1 ELSE 0 END) AS hit_unavailable,
        MAX(CASE WHEN event_name = 'payment_failed'         THEN 1 ELSE 0 END) AS payment_failed,
        MAX(unavailable_reason)                                                AS unavailable_reason,
        MAX(fee_shock_pct)                                                     AS fee_shock_pct,
        MAX(CASE WHEN event_name = 'price_breakdown_viewed' THEN total_amount END) AS quoted_total,
        MAX(CASE WHEN event_name = 'booking_confirmed'      THEN total_amount END) AS booking_revenue
    FROM staging.events
    GROUP BY session_id
)
SELECT
    s.*,
    e.s1_view, e.s2_engaged, e.s3_dates_selected,
    CASE WHEN e.s3_dates_selected = 1 AND e.hit_unavailable = 0 THEN 1 ELSE 0 END AS s4_available,
    e.s5_price_viewed, e.s6_checkout, e.s7_booked,
    e.hit_unavailable, e.unavailable_reason, e.payment_failed,
    e.fee_shock_pct, e.quoted_total, COALESCE(e.booking_revenue, 0) AS booking_revenue
FROM staging.sessions s
JOIN e USING (session_id);

-- ---------------------------------------------------------------------
-- Q3 Conversion funnel: where do users drop off?
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE marts.funnel_overall AS
WITH steps AS (
    SELECT 1 AS step_no, 'Listing view'          AS step, SUM(s1_view)           AS sessions FROM marts.fct_session_funnel UNION ALL
    SELECT 2, 'Engaged (photos/reviews)',               SUM(s2_engaged)                     FROM marts.fct_session_funnel UNION ALL
    SELECT 3, 'Dates selected',                         SUM(s3_dates_selected)              FROM marts.fct_session_funnel UNION ALL
    SELECT 4, 'Dates available',                        SUM(s4_available)                   FROM marts.fct_session_funnel UNION ALL
    SELECT 5, 'Saw full price breakdown',               SUM(s5_price_viewed)                FROM marts.fct_session_funnel UNION ALL
    SELECT 6, 'Started checkout',                       SUM(s6_checkout)                    FROM marts.fct_session_funnel UNION ALL
    SELECT 7, 'Booking confirmed',                      SUM(s7_booked)                      FROM marts.fct_session_funnel
)
SELECT
    step_no, step, sessions,
    ROUND(100.0 * sessions / FIRST_VALUE(sessions) OVER (ORDER BY step_no), 2)        AS pct_of_views,
    ROUND(100.0 * sessions / LAG(sessions) OVER (ORDER BY step_no), 1)                AS step_conversion_pct,
    LAG(sessions) OVER (ORDER BY step_no) - sessions                                  AS lost_sessions
FROM steps
ORDER BY step_no;

CREATE OR REPLACE TABLE marts.funnel_by_device AS
SELECT
    device,
    COUNT(*)                                                          AS views,
    SUM(s5_price_viewed)                                              AS saw_price,
    SUM(s6_checkout)                                                  AS checkouts,
    SUM(s7_booked)                                                    AS bookings,
    ROUND(100.0 * SUM(s7_booked) / COUNT(*), 2)                       AS view_to_booking_pct,
    ROUND(100.0 * SUM(s7_booked) / NULLIF(SUM(s6_checkout), 0), 1)    AS checkout_to_booking_pct,
    SUM(payment_failed)                                               AS payment_failures
FROM marts.fct_session_funnel
GROUP BY device
ORDER BY views DESC;

CREATE OR REPLACE TABLE marts.unavailable_reasons AS
SELECT
    unavailable_reason,
    COUNT(*) AS sessions,
    ROUND(100.0 * COUNT(*) / (SELECT SUM(s3_dates_selected) FROM marts.fct_session_funnel), 1) AS pct_of_date_selections
FROM marts.fct_session_funnel
WHERE hit_unavailable = 1
GROUP BY unavailable_reason
ORDER BY sessions DESC;

-- ---------------------------------------------------------------------
-- Q2 Hidden costs: fee shock by stay length
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE marts.fee_shock_by_nights AS
SELECT
    nights_requested                                                  AS nights,
    SUM(s5_price_viewed)                                              AS saw_price,
    ROUND(AVG(fee_shock_pct) FILTER (WHERE s5_price_viewed = 1) * 100, 1) AS avg_fee_shock_pct,
    ROUND(AVG(quoted_total)  FILTER (WHERE s5_price_viewed = 1), 0)   AS avg_quoted_total,
    SUM(s6_checkout)                                                  AS checkouts,
    ROUND(100.0 * SUM(s6_checkout) / NULLIF(SUM(s5_price_viewed), 0), 1) AS price_to_checkout_pct,
    SUM(s7_booked)                                                    AS bookings
FROM marts.fct_session_funnel
GROUP BY nights_requested
ORDER BY nights;

-- ---------------------------------------------------------------------
-- Q1 Pricing: our listing vs comparable listings
-- ---------------------------------------------------------------------
-- Works with either competitor file: simulated (has cleaning fees) or real
-- Inside Airbnb (no cleaning fees published -> cleaning columns are NULL).
CREATE OR REPLACE TABLE marts.price_benchmark AS
WITH c AS (
    SELECT
        ROUND(QUANTILE_CONT(nightly_price, 0.25), 1) AS p25_price,
        ROUND(MEDIAN(nightly_price), 1)              AS median_price,
        ROUND(QUANTILE_CONT(nightly_price, 0.75), 1) AS p75_price,
        MEDIAN(cleaning_fee)                         AS median_cleaning,
        ROUND(MEDIAN(rating), 2)                     AS median_rating,
        AVG(CASE WHEN min_nights = 1 THEN 1.0 ELSE 0 END) AS share_min1,
        COUNT(*)                                     AS n_comps
    FROM staging.competitors
),
o AS (SELECT * FROM staging.our_listing)
SELECT
    o.nightly_price                                               AS our_price,
    c.median_price, c.p25_price, c.p75_price,
    ROUND(100.0 * (o.nightly_price / c.median_price - 1), 1)      AS price_premium_pct,
    -- share of comparable listings that are CHEAPER than ours
    (SELECT ROUND(100.0 * AVG(CASE WHEN nightly_price < o.nightly_price THEN 1 ELSE 0 END), 0)
       FROM staging.competitors)                                  AS price_percentile,
    o.cleaning_fee                                                AS our_cleaning_fee,
    c.median_cleaning,
    -- how much fees add on top of price x nights for a 2-night stay (incl. 14% service fee)
    ROUND(100.0 * ((2 * o.nightly_price + o.cleaning_fee) * 1.14 - 2 * o.nightly_price)
          / (2 * o.nightly_price), 1)                             AS our_fees_pct_2n,
    ROUND((2 * o.nightly_price + o.cleaning_fee) * 1.14, 0)       AS our_total_2n,
    o.rating                                                      AS our_rating,
    c.median_rating,
    o.min_nights                                                  AS our_min_nights,
    ROUND(100.0 * c.share_min1, 0)                                AS pct_comps_allow_1_night,
    c.n_comps,
    (SELECT MIN(source) FROM staging.competitors)                 AS comp_source
FROM o, c;

CREATE OR REPLACE TABLE marts.competitor_points AS
SELECT listing_id, nightly_price, rating, review_count, min_nights, 'competitor' AS kind
FROM staging.competitors
UNION ALL
SELECT listing_id, nightly_price, rating, review_count, min_nights, 'ours'
FROM staging.our_listing;

-- ---------------------------------------------------------------------
-- Trend (sanity check: is it a seasonal / tracking issue?)
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE marts.weekly_trend AS
SELECT
    CAST(DATE_TRUNC('week', session_date) AS DATE) AS week,
    COUNT(*)                          AS views,
    SUM(s7_booked)                    AS bookings,
    ROUND(100.0 * SUM(s7_booked) / COUNT(*), 2) AS conversion_pct
FROM marts.fct_session_funnel
GROUP BY 1
ORDER BY 1;

-- ---------------------------------------------------------------------
-- Q5 Experiment: A (control) vs B (transparent & competitive pricing)
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE marts.experiment_funnel AS
WITH e AS (
    SELECT
        session_id,
        MAX(CASE WHEN event_name = 'price_breakdown_viewed' THEN 1 ELSE 0 END) AS saw_price,
        MAX(CASE WHEN event_name = 'checkout_started'       THEN 1 ELSE 0 END) AS checkout,
        MAX(CASE WHEN event_name = 'booking_confirmed'      THEN 1 ELSE 0 END) AS booked,
        MAX(CASE WHEN event_name = 'booking_confirmed'      THEN total_amount END) AS revenue
    FROM staging.exp_events
    GROUP BY session_id
)
SELECT
    s.variant,
    COUNT(*)                                             AS views,
    SUM(e.saw_price)                                     AS saw_price,
    SUM(e.checkout)                                      AS checkouts,
    SUM(e.booked)                                        AS bookings,
    ROUND(100.0 * SUM(e.booked) / COUNT(*), 3)           AS conversion_pct,
    ROUND(100.0 * SUM(e.checkout) / NULLIF(SUM(e.saw_price),0), 1) AS price_to_checkout_pct,
    ROUND(SUM(COALESCE(e.revenue, 0)), 2)                AS gross_booking_value,
    -- host keeps nights + cleaning; the 14% guest service fee goes to the platform
    ROUND(SUM(COALESCE(e.revenue, 0)) / 1.14, 2)         AS host_revenue,
    ROUND(SUM(COALESCE(e.revenue, 0)) / 1.14 / COUNT(*), 3) AS host_revenue_per_view,
    ROUND(SUM(COALESCE(e.revenue, 0)) / 1.14 / NULLIF(SUM(e.booked), 0), 2) AS avg_host_revenue_per_booking
FROM staging.exp_sessions s
JOIN e USING (session_id)
GROUP BY s.variant
ORDER BY s.variant;
