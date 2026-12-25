# Zippto Night Owl — 12 business answers

**Basis:** cleaned, non-test, delivered orders; 16-week duplicate removal by `order_id`; timestamps converted to IST; launch cutoff 2026-09-28 00:00 IST. Refund records are linked to delivered orders by stripping the `-R` suffix and matching the base `order_id`.

| # | Answer | Query / calculation |
|---:|---|---|
| 1 | **316,981 delivered orders** | `SELECT COUNT(*) FROM clean_orders WHERE status='DELIVERED' AND NOT is_test;` |
| 2 | **Bengaluru: ₹32,123,771.74; Mumbai: ₹29,164,027.49; Gurugram: ₹17,017,372.66; Hyderabad: ₹16,815,852.52** (ranked) | `SELECT city_clean, SUM(gmv)-SUM(refund_gmv) AS net_gmv FROM launch_delivered GROUP BY 1 ORDER BY 2 DESC;` |
| 3 | **16.89%** (29,343 / 173,726) | `SELECT 100.0*COUNT_IF(is_night)/COUNT(*) FROM launch_delivered;` |
| 4 | **Night ₹475.08; day ₹575.30** | `SELECT is_night, AVG(gmv) AS aov FROM launch_delivered GROUP BY 1;` |
| 5 | **Night 80.31%; day 66.58%** | `SELECT is_night, 100.0*AVG((delivered_minutes<=promised_minutes)::INT) FROM launch_delivered GROUP BY 1;` |
| 6 | **Night −₹21.52/order; day +₹97.17/order** | `SELECT is_night, AVG(net_revenue-rider_cost_per_order-7-store_cost_alloc) FROM launch_costed GROUP BY 1;` |
| 7 | **Hyderabad** (−₹52.14 per night order) | City-level night contribution margin after allocating each city's fixed night-store overhead across its night orders. |
| 8 | **85.72%** (7,687 of 8,968 night customers) | `SELECT 100.0*COUNT_IF(n>=2)/COUNT(*) FROM (SELECT customer_id, COUNT(*) n FROM launch_delivered WHERE is_night GROUP BY 1);` |
| 9 | **Night 2.72%; day 1.81%** | `SELECT is_night, 100.0*SUM(refund_gmv)/SUM(gmv) FROM launch_delivered GROUP BY 1;` |
| 10 | **3,702 duplicate rows removed** | `SELECT SUM(n-1) FROM (SELECT order_id, COUNT(*) n FROM raw_orders GROUP BY order_id HAVING COUNT(*)>1);` |
| 11 | **102,224 raw rows stamped UTC** | `SELECT COUNT(*) FROM raw_orders WHERE created_at LIKE '%Z';` |
| 12 | **Free delivery: 0.7467; control: 0.6501 night orders/assigned user; lift: 14.86%** | `SELECT a.experiment_group, SUM(COALESCE(n.night_orders,0))*1.0/COUNT(*) FROM assignments a LEFT JOIN (SELECT customer_id, COUNT(*) night_orders FROM launch_delivered WHERE is_night GROUP BY 1) n USING(customer_id) GROUP BY 1;` |

## Definitions and implementation notes

- Night is 00:00–03:59:59 IST. The launch cutoff is 2026-09-28 00:00 IST.
- The 3,702 duplicate rows are repeated `order_id` records (3,477 delivered, 123 refunded, 102 cancelled). Retain one canonical record per `order_id`; paired UTC/IST copies represent the same event and differ by exactly 5h30 after timezone conversion.
- Raw UTC-stamped rows: 102,224. Parse `Z` values as UTC then convert to Asia/Kolkata; parse unmarked timestamps as IST. Treating UTC timestamps naively as IST changes night classification for 17,710 UTC-stamped rows.
- City values were trimmed and normalized to Bengaluru, Mumbai, Gurugram and Hyderabad. 57,029 raw rows required alias/case/whitespace normalization; all rows mapped.
- Remove 900 unique test records after deduplication (870 delivered, 30 cancelled). Remaining clean status counts: 316,981 delivered, 10,005 refunded and 8,661 cancelled.
- Refund records use the `-R` suffix; stripping it links all 10,005 clean non-test refund rows to a delivered order. Refunds are attributed to the original delivered order's city, launch cohort and night/day band.
- Contribution margin follows the supplied cost-sheet definition: `0.22*(GMV-discount)+delivery_fee-rider_cost-₹7 packaging`. Rider cost is joined by IST order hour. Night store cost is ₹2,300 per night-enabled store per calendar night from 28 Sep through 22 Nov inclusive (56 nights; 16 stores; ₹2,060,800 total), allocated across each store-night's night orders.
- The fixed-cost audit found 896 active enabled store-nights out of 896 expected (16 stores × 56 nights). Thus, there were no zero-order enabled store-nights in this extract.
- Contribution margin is pre-refund because the supplied cost-sheet definition specifies net revenue as 22% of discounted GMV plus delivery fee and does not specify a refund adjustment. Refund rate is reported separately.

## Experiment readout — free delivery vs control

The experiment compares assigned users on an intention-to-treat (ITT) basis. The treatment is `free_delivery`; the control is `control`. User-level night metrics include all assigned users, including users with zero night orders. AOV is conditional on users who placed a night order.

| Metric | Free delivery | Control | Difference (free − control) | 95% CI for difference | p-value |
|---|---:|---:|---:|---:|---:|
| Night conversion (≥1 night order) | 21.53% | 21.18% | +0.35 pp | [−0.43, +1.14] pp | 0.3773 |
| Night orders / assigned user | 0.7467 | 0.6501 | +0.0966 | [+0.0670, +0.1262] | 1.66e-10 |
| Night GMV / assigned user | ₹355.09 | ₹308.51 | +₹46.57 | [+₹32.03, +₹61.11] | 3.47e-10 |
| Night refunds / assigned user | ₹9.60 | ₹8.44 | +₹1.17 | [−₹0.07, +₹2.40] | 0.0637 |
| Night discounts / assigned user | ₹8.01 | ₹7.13 | +₹0.87 | [+₹0.38, +₹1.37] | 0.000585 |
| Night AOV among night-ordering users | ₹473.89 | ₹474.34 | −₹0.45 | [−₹6.45, +₹5.56] | 0.8845 |
| Night contribution margin / assigned user | −₹24.58 | −₹5.41 | **−₹19.17** | [−₹20.50, −₹17.84] | <0.001 |

**Interpretation:** Free delivery increased night orders per assigned user by 14.86% (95% CI for relative lift: +10.10% to +19.87%). Night conversion did not increase significantly, and AOV was effectively unchanged. The treatment group also had higher discounts per assigned user. Night contribution margin per assigned user declined by ₹19.17, a statistically significant deterioration (p<0.001).

### Randomisation balance

| Pre-experiment metric | Control mean | Free-delivery mean | Difference (free − control) | 95% CI | p-value |
|---|---:|---:|---:|---:|---:|
| Pre-period orders | 3.4141 | 3.4076 | −0.0065 | [−0.0648, +0.0517] | 0.8257 |
| Pre-period GMV | ₹1,972.91 | ₹1,961.78 | −₹11.13 | [−₹46.19, +₹23.93] | 0.5337 |

Neither measured pre-period difference is statistically significant. This supports balance on these observed metrics but does not prove perfect randomisation across every possible characteristic.

### Weekly novelty / decay pattern

Weekly relative lift in night orders per assigned user (free delivery vs control):

| Week starting | Relative lift |
|---|---:|
| 2026-09-28 | +36.57% |
| 2026-10-05 | +27.19% |
| 2026-10-12 | +12.05% |
| 2026-10-19 | +14.42% |
| 2026-10-26 | +10.19% |
| 2026-11-02 | +12.51% |
| 2026-11-09 | +7.47% |
| 2026-11-16 | −0.03% |

The lift declines from 36.57% in Week 1 to approximately zero in Week 8. This is consistent with a possible novelty/decay effect, but weekly descriptive results alone do not establish the cause; week-specific uncertainty and calendar effects are not fully modelled.

## Recommendation

Do not roll out blanket free delivery overnight. The treatment increased night order frequency, but did not significantly improve night conversion or AOV, and it reduced night contribution margin per assigned user by ₹19.26. The weekly lift also faded to approximately zero by Week 8.

If the business wants to continue testing incentives, use targeted, time-limited offers and evaluate incremental contribution margin per assigned user alongside order lift. Prioritise diagnosing Hyderabad, the worst-performing city by night contribution margin. Do not describe Gurugram as the second-worst city without a verified four-city ranking.

## Caveats

1. Fixed night-store overhead is allocated within each enabled store-night, matching the SQL and dashboard methodology. This is a fully allocated accounting measure, not necessarily the incremental fixed cost caused by assigning a user to free delivery.
2. Refunds are reported separately and excluded from contribution margin because the supplied cost-sheet formula does not specify how refunds should adjust net revenue.
3. The experiment is analysed on an intention-to-treat basis. No explicit promotion-exposure or compliance field was supplied.
4. AOV is conditional on placing a night order, so it is not an all-user outcome.
5. Weekly lift is descriptive. The observed decline may reflect novelty, calendar effects or other time-varying factors; this analysis does not isolate a causal novelty mechanism.
6. The current experiment output tests night-specific user-level outcomes using the same per-store-night fixed-cost allocation as the SQL and dashboard.
