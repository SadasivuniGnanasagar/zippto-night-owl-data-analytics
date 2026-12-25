-- Zippto Night Owl: corrected DuckDB analysis
-- Run from project root. Original raw files must be under ./data/.

CREATE OR REPLACE VIEW raw_orders AS
SELECT * FROM read_csv_auto(
  'data/orders.csv',
  all_varchar=false,
  types={'created_at':'VARCHAR'}
);

CREATE OR REPLACE VIEW orders_typed AS
SELECT *,
  CASE
    WHEN ends_with(created_at, 'Z')
      THEN timezone('Asia/Kolkata', CAST(created_at AS TIMESTAMPTZ))
    ELSE CAST(created_at AS TIMESTAMP)
  END AS created_ist,
  lower(trim(city)) AS city_key
FROM raw_orders;

CREATE OR REPLACE VIEW orders_dedup AS
SELECT * EXCLUDE (rn)
FROM (
  SELECT *, row_number() OVER (PARTITION BY order_id ORDER BY source_system) AS rn
  FROM orders_typed
)
WHERE rn=1;

CREATE OR REPLACE VIEW clean_orders AS
SELECT *,
  CASE
    WHEN city_key IN ('bengaluru','bangalore','blr') THEN 'Bengaluru'
    WHEN city_key IN ('mumbai','bombay') THEN 'Mumbai'
    WHEN city_key IN ('gurugram','gurgaon') THEN 'Gurugram'
    WHEN city_key IN ('hyderabad','hyd') THEN 'Hyderabad'
    ELSE NULL
  END AS city_clean,
  date_part('hour', created_ist)::INTEGER AS order_hour,
  date_part('hour', created_ist) < 4 AS is_night
FROM orders_dedup
WHERE NOT is_test;

CREATE OR REPLACE VIEW delivered AS
SELECT * FROM clean_orders WHERE status='DELIVERED';

CREATE OR REPLACE VIEW refunds AS
SELECT regexp_replace(order_id, '-R$', '') AS base_order_id,
       sum(abs(gmv)) AS refund_gmv
FROM clean_orders
WHERE status='REFUNDED'
GROUP BY 1;

CREATE OR REPLACE VIEW delivered_with_refunds AS
SELECT d.*, coalesce(r.refund_gmv,0) AS refund_gmv
FROM delivered d
LEFT JOIN refunds r ON d.order_id=r.base_order_id;

CREATE OR REPLACE VIEW launch_delivered AS
SELECT *
FROM delivered_with_refunds
WHERE created_ist >= TIMESTAMP '2026-09-28 00:00:00';

-- Q1
SELECT count(*) AS delivered_orders_all_16_weeks FROM delivered;

-- Q2
SELECT city_clean, sum(gmv)-sum(refund_gmv) AS net_gmv
FROM launch_delivered
GROUP BY 1
ORDER BY 2 DESC;

-- Q3
SELECT 100.0*count_if(is_night)/count(*) AS night_share_pct
FROM launch_delivered;

-- Q4
SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS band,
       avg(gmv) AS aov
FROM launch_delivered
GROUP BY 1
ORDER BY 1;

-- Q5
SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS band,
       100.0*avg((delivered_minutes<=promised_minutes)::INT) AS on_time_pct
FROM launch_delivered
GROUP BY 1
ORDER BY 1;

-- Cost inputs and store-night counts.
CREATE OR REPLACE VIEW rider_cost AS
SELECT * FROM read_csv_auto('data/cost_rider_by_hour.csv');

CREATE OR REPLACE VIEW stores AS
SELECT * FROM read_csv_auto('data/stores.csv');

CREATE OR REPLACE VIEW launch_costed AS
WITH c AS (
  SELECT l.*,
         rc.rider_cost_per_order,
         coalesce(s.night_enabled, false) AS night_enabled,
         count(*) FILTER (WHERE l.is_night AND coalesce(s.night_enabled,false))
           OVER (PARTITION BY l.store_id, CAST(l.created_ist AS DATE)) AS store_night_orders
  FROM launch_delivered l
  LEFT JOIN rider_cost rc ON l.order_hour=rc.hour
  LEFT JOIN stores s USING(store_id)
)
SELECT *,
       0.22*(gmv-discount)+delivery_fee AS net_revenue,
       CASE WHEN is_night AND night_enabled
            THEN 2300.0/nullif(store_night_orders,0) ELSE 0 END AS store_cost_alloc,
       0.22*(gmv-discount)+delivery_fee-rider_cost_per_order-7.0
         AS variable_contribution
FROM c;

-- Fixed cost pool includes every calendar night since launch, including
-- enabled store-nights with zero delivered orders.
CREATE OR REPLACE VIEW night_cost_audit AS
WITH date_bounds AS (
  SELECT CAST(min(created_ist) AS DATE) AS first_date,
         CAST(max(created_ist) AS DATE) AS last_date
  FROM launch_delivered
  WHERE is_night
),
night_count AS (
  SELECT date_diff('day', first_date, last_date)+1 AS nights
  FROM date_bounds
),
enabled AS (
  SELECT city, count(*) AS enabled_stores
  FROM stores
  WHERE night_enabled
  GROUP BY city
)
SELECT sum(enabled_stores) AS enabled_stores,
       (SELECT nights FROM night_count) AS night_dates,
       sum(enabled_stores)*(SELECT nights FROM night_count)*2300.0 AS total_fixed_night_store_cost
FROM enabled;

-- Q6: aggregate night CM includes fixed cost for zero-order store-nights.
WITH totals AS (
  SELECT
    sum(variable_contribution) FILTER (WHERE NOT is_night) AS day_variable_cm,
    sum(variable_contribution) FILTER (WHERE is_night) AS night_variable_cm,
    count(*) FILTER (WHERE NOT is_night) AS day_orders,
    count(*) FILTER (WHERE is_night) AS night_orders
  FROM launch_costed
),
audit AS (SELECT total_fixed_night_store_cost FROM night_cost_audit)
SELECT 'Day' AS band,
       day_variable_cm/day_orders AS contribution_margin_per_order
FROM totals
UNION ALL
SELECT 'Night',
       (night_variable_cm-total_fixed_night_store_cost)/night_orders
FROM totals CROSS JOIN audit;

-- Q7: city-level full fixed overhead, including zero-order store-nights.
WITH city_variable AS (
  SELECT city_clean, count(*) AS night_orders,
         sum(variable_contribution) AS variable_cm
  FROM launch_costed
  WHERE is_night
  GROUP BY city_clean
),
city_enabled AS (
  SELECT city, count(*) FILTER (WHERE night_enabled) AS enabled_stores
  FROM stores
  GROUP BY city
),
dates AS (
  SELECT date_diff('day',
      DATE '2026-09-28',
      (SELECT max(CAST(created_ist AS DATE)) FROM launch_delivered WHERE is_night)
  )+1 AS nights
)
SELECT v.city_clean,
       (v.variable_cm - e.enabled_stores*d.nights*2300.0)/v.night_orders
         AS cm_per_night_order
FROM city_variable v
JOIN city_enabled e ON v.city_clean=e.city
CROSS JOIN dates d
ORDER BY 2
LIMIT 1;

-- Q8
SELECT 100.0*count_if(n>=2)/count(*) AS night_repeat_rate
FROM (
  SELECT customer_id, count(*) AS n
  FROM launch_delivered
  WHERE is_night
  GROUP BY 1
);

-- Q9
SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS band,
       100.0*sum(refund_gmv)/sum(gmv) AS refund_rate_pct
FROM launch_delivered
GROUP BY 1
ORDER BY 1;

-- Q10
SELECT sum(n-1) AS duplicate_rows_removed
FROM (
  SELECT order_id, count(*) AS n
  FROM raw_orders
  GROUP BY 1
  HAVING count(*)>1
);

-- Q11
SELECT count(*) AS utc_stamped_rows
FROM raw_orders
WHERE ends_with(created_at,'Z');

-- Q12
CREATE OR REPLACE VIEW assignments AS
SELECT * FROM read_csv_auto('data/experiment_assignment.csv');

SELECT a.experiment_group,
       sum(coalesce(n.night_orders,0))*1.0/count(*) AS night_orders_per_assigned_user
FROM assignments a
LEFT JOIN (
  SELECT customer_id, count(*) AS night_orders
  FROM launch_delivered
  WHERE is_night
  GROUP BY 1
) n USING(customer_id)
GROUP BY 1
ORDER BY 1;

-- Audit output: enabled stores, nights and total fixed cost.
SELECT * FROM night_cost_audit;

