# Zippto Night Owl — submission bundle

## Decision in one line
Do not scale blanket overnight free delivery: night contribution margin is **−₹21.52/order**, and free delivery's night-order lift fades to ~0% by week 8 while margin per assigned user falls by ₹14.16.

## Files
- `Zippto_Night_Owl_Report.pdf` — analysis report with the 12 answers, quality treatment, unit economics, experiment readout and AI judgment.
- `CFO_memo.pdf` — one-page decision memo.
- `answers.md` — answer table and query/calculation for each of the 12 questions, plus experiment detail.
- `analysis.sql` — DuckDB SQL cleaning pipeline and 12 answer queries.
- `analysis.ipynb` — reproducible Python notebook.
- `app.py` — Streamlit dashboard source.
- `dashboard_orders.csv` and `experiment_users.csv` — cleaned dashboard inputs.
- `requirements.txt` — dashboard dependencies.

## Run the dashboard locally
1. Install Python 3.10+.
2. `pip install -r requirements.txt`
3. Run `streamlit run app.py`

The dashboard has city, hour-band, week and experiment-group filters; KPI cards; weekly trend; city × hour-band economics; assigned-user experiment readout; and order-level drill-down.

## Re-run the analysis
Place the original challenge data files in a `data/` folder (same names as the supplied files), then run `analysis.ipynb`. The SQL file uses DuckDB and the same relative `data/` paths.

## Important methodological choices
- Parse timestamps ending in `Z` as UTC and convert to IST; unmarked timestamps are treated as IST.
- Deduplicate on `order_id` (3,702 duplicate rows removed).
- Trim/lowercase city strings and map all source aliases to four canonical cities.
- Exclude test orders and non-delivered orders from the 12 delivered-order metrics.
- Refund rows use an `-R` suffix; strip it to link to the delivered order. Attribute refunds to the original order's city and night/day cohort.
- Night store cost is charged at ₹2,300 per night-enabled store per calendar night, 56 nights, 16 stores, ₹20,60,800 total.
- Contribution margin follows the supplied cost-sheet formula and is pre-refund; refund rates are shown separately.

## Publish
This bundle is repo-ready but has not been pushed to GitHub or deployed. Create a public repository after the brief unlocks, add these files, and deploy `app.py` to Streamlit Community Cloud to obtain a public dashboard URL. The PDF report can be linked from the repository README.
