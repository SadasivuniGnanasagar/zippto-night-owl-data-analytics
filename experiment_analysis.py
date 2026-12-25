"""
Zippto Night Owl — experiment readout
Run from the project root:
    python experiment_analysis.py

Expected input files in ./data/:
    orders.csv, experiment_assignment.csv, stores.csv,
    cost_rider_by_hour.csv, cost_sheet.json

Outputs are written to ./experiment_output/.
"""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(".")
DATA = ROOT / "data"
OUT = ROOT / "experiment_output"
OUT.mkdir(exist_ok=True)

LAUNCH = pd.Timestamp("2026-09-28 00:00:00")
N_BOOT = 5000
SEED = 42

def read_csv(name, **kwargs):
    path = DATA / name
    if not path.exists():
        raise FileNotFoundError(f"Missing {path}. Put the original challenge files in ./data/.")
    return pd.read_csv(path, **kwargs)

orders = read_csv("orders.csv", dtype={"created_at": "string"})
assign = read_csv("experiment_assignment.csv")
stores = read_csv("stores.csv")
rider_costs = read_csv("cost_rider_by_hour.csv")
with open(DATA / "cost_sheet.json", encoding="utf-8") as f:
    cost_sheet = json.load(f)

# Preserve source timestamp strings: Z means UTC; naive timestamps are IST.
raw_ts = orders["created_at"].astype("string").str.strip()
is_utc = raw_ts.str.endswith("Z", na=False)
parsed_utc = pd.to_datetime(raw_ts.where(is_utc), utc=True, errors="coerce").dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
parsed_ist = pd.to_datetime(raw_ts.where(~is_utc), errors="coerce")
orders["created_ist"] = parsed_ist.fillna(parsed_utc)

orders["is_test"] = orders["is_test"].astype(str).str.lower().isin(["true", "1", "yes"])
orders["city_clean"] = (orders["city"].astype(str).str.strip().str.lower()
    .replace({"bangalore":"bengaluru", "blr":"bengaluru", "bombay":"mumbai",
              "gurgaon":"gurugram", "hyd":"hyderabad"})
    .map({"bengaluru":"Bengaluru", "mumbai":"Mumbai",
          "gurugram":"Gurugram", "hyderabad":"Hyderabad"}))
for col in ["gmv", "discount", "delivery_fee", "promised_minutes", "delivered_minutes"]:
    orders[col] = pd.to_numeric(orders[col], errors="coerce")

# Remove duplicate order rows; keep one row per order_id.
orders = orders.sort_values(["order_id", "source_system"], kind="stable")
dedup = orders.drop_duplicates("order_id", keep="first").copy()

# Refunds are separate negative rows. Attach refund value to the base order.
refunds = dedup.loc[dedup["status"].eq("REFUNDED"), ["order_id", "gmv"]].copy()
refunds["base_order_id"] = refunds["order_id"].astype(str).str.replace(r"-R$", "", regex=True)
refunds["refund_gmv"] = refunds["gmv"].abs()
refund_by_order = refunds.groupby("base_order_id")["refund_gmv"].sum()

delivered = dedup.loc[
    dedup["status"].eq("DELIVERED") & ~dedup["is_test"] & dedup["created_ist"].notna()
].copy()
delivered["refund_gmv"] = delivered["order_id"].map(refund_by_order).fillna(0.0)
delivered["is_night"] = delivered["created_ist"].dt.hour.lt(4)
delivered["week_start"] = delivered["created_ist"].dt.to_period("W-SUN").dt.start_time

# Assignment is the analysis population (intent-to-treat). Keep zero-order users.
assign["experiment_group"] = assign["experiment_group"].astype(str).str.strip().str.lower()
assign = assign.drop_duplicates("customer_id", keep="first")
launch = delivered.loc[delivered["created_ist"].ge(LAUNCH)].copy()
night = launch.loc[launch["is_night"]].copy()

user = assign[["customer_id", "experiment_group"]].copy()
night_user = night.groupby("customer_id").agg(
    night_orders=("order_id", "nunique"),
    night_gmv=("gmv", "sum"),
    night_refunds=("refund_gmv", "sum"),
    night_discount=("discount", "sum"),
    night_delivery_fee=("delivery_fee", "sum"),
).reset_index()
user = user.merge(night_user, on="customer_id", how="left")
for c in ["night_orders", "night_gmv", "night_refunds", "night_discount", "night_delivery_fee"]:
    user[c] = user[c].fillna(0)

# User-level metrics and Welch CIs for treatment minus control.
def mean_diff_ci(x, y, alpha=0.05):
    x, y = np.asarray(x, float), np.asarray(y, float)
    diff = x.mean() - y.mean()
    se = np.sqrt(x.var(ddof=1)/len(x) + y.var(ddof=1)/len(y))
    df_num = (x.var(ddof=1)/len(x) + y.var(ddof=1)/len(y))**2
    df_den = ((x.var(ddof=1)/len(x))**2/(len(x)-1) +
              (y.var(ddof=1)/len(y))**2/(len(y)-1))
    df = df_num/df_den if df_den else np.inf
    crit = stats.t.ppf(1-alpha/2, df)
    p = stats.ttest_ind(x, y, equal_var=False, nan_policy="omit").pvalue
    return diff, diff-crit*se, diff+crit*se, p

def bootstrap_ratio_ci(treat, control, reps=N_BOOT):
    rng = np.random.default_rng(SEED)
    t, c = np.asarray(treat, float), np.asarray(control, float)
    vals = np.empty(reps)
    for i in range(reps):
        tm = rng.choice(t, len(t), replace=True).mean()
        cm = rng.choice(c, len(c), replace=True).mean()
        vals[i] = (tm/cm - 1)*100 if cm else np.nan
    return np.nanpercentile(vals, [2.5, 97.5])

def user_metric(label, col, binary=False):
    c = user.loc[user.experiment_group.eq("control"), col].to_numpy()
    t = user.loc[user.experiment_group.eq("free_delivery"), col].to_numpy()
    diff, lo, hi, p = mean_diff_ci(t, c)
    base = c.mean()
    lift = (t.mean()/base-1)*100 if base else np.nan
    rlo, rhi = bootstrap_ratio_ci(t, c)
    return {"metric":label, "control_mean":base, "free_delivery_mean":t.mean(),
            "absolute_effect_treatment_minus_control":diff,
            "absolute_95ci_low":lo, "absolute_95ci_high":hi,
            "relative_lift_pct":lift, "relative_95ci_low_pct":rlo,
            "relative_95ci_high_pct":rhi, "welch_p_value":p}

# Conversion and frequency at assigned-user level.
user["night_converter"] = user["night_orders"].gt(0).astype(int)
metrics = [
    user_metric("Night conversion (share with >=1 night order)", "night_converter", True),
    user_metric("Night orders per assigned user", "night_orders"),
    user_metric("Night GMV per assigned user", "night_gmv"),
    user_metric("Night refunds per assigned user", "night_refunds"),
    user_metric("Night discounts per assigned user", "night_discount"),
]
metrics_df = pd.DataFrame(metrics)

# Order-level AOV is descriptive among observed night orders; user-level AOV
# comparison uses each user's mean order GMV, including only users who ordered.
aov_user = night.groupby("customer_id")["gmv"].mean().rename("night_aov").reset_index()
user = user.merge(aov_user, on="customer_id", how="left")
aov_c = user.loc[user.experiment_group.eq("control"), "night_aov"].dropna()
aov_t = user.loc[user.experiment_group.eq("free_delivery"), "night_aov"].dropna()
aov_diff = mean_diff_ci(aov_t, aov_c)
metrics_df = pd.concat([metrics_df, pd.DataFrame([{
    "metric":"Night AOV among night-ordering users",
    "control_mean":aov_c.mean(), "free_delivery_mean":aov_t.mean(),
    "absolute_effect_treatment_minus_control":aov_diff[0],
    "absolute_95ci_low":aov_diff[1], "absolute_95ci_high":aov_diff[2],
    "relative_lift_pct":(aov_t.mean()/aov_c.mean()-1)*100,
    "relative_95ci_low_pct":np.nan, "relative_95ci_high_pct":np.nan,
    "welch_p_value":aov_diff[3]
}])], ignore_index=True)

# Contribution margin per order, using the supplied cost sheet.
rider_costs.columns = [c.strip() for c in rider_costs.columns]
stores.columns = [c.strip() for c in stores.columns]
hour_col = "hour" if "hour" in rider_costs.columns else rider_costs.columns[0]
rider_col = next(c for c in rider_costs.columns if "cost" in c.lower())
store_enabled_col = next(c for c in stores.columns if "night_enabled" in c.lower())
store_id_col = "store_id"
night_cost = float(cost_sheet["night_store_cost_per_store_per_night_inr"])
packaging = float(cost_sheet["packaging_cost_per_order"])
goods_margin = float(cost_sheet["gross_margin_on_goods"])

launch["hour"] = launch["created_ist"].dt.hour
launch = launch.merge(rider_costs[[hour_col, rider_col]], left_on="hour", right_on=hour_col, how="left")
launch = launch.merge(stores[[store_id_col, store_enabled_col]], on=store_id_col, how="left")
launch["night_enabled_order"] = launch["is_night"] & launch[store_enabled_col].fillna(False).astype(bool)
launch["store_night"] = launch["store_id"].astype(str) + "|" + launch["created_ist"].dt.strftime("%Y-%m-%d")
# Count actual delivered orders for each enabled store-night.
counts = launch.loc[launch["night_enabled_order"]].groupby("store_night")["order_id"].transform("nunique")
launch["store_night_orders"] = np.nan
launch.loc[launch["night_enabled_order"], "store_night_orders"] = counts
# Allocate the fixed night-store cost across every enabled store-night,
# including store-nights with zero orders. Empty store-nights cannot have a
# per-order allocation, so their cost is retained as unallocated fixed overhead.
# Allocate each enabled store-night's fixed cost across that specific
# store-night's delivered night orders. This is the same method used by
# analysis.sql and dashboard_orders.csv.
launch["store_cost_alloc"] = np.where(
    launch["night_enabled_order"], night_cost / launch["store_night_orders"], 0.0
)
launch["net_revenue"] = goods_margin * (launch["gmv"] - launch["discount"].fillna(0)) + launch["delivery_fee"].fillna(0)
launch["variable_contribution"] = (
    launch["net_revenue"] - launch[rider_col] - packaging
)
launch["contribution_margin"] = (
    launch["variable_contribution"] - launch["store_cost_alloc"]
)

# Audit the full fixed-cost pool across every enabled store and calendar night.
# Also report whether any expected enabled store-night had no delivered orders.
last_night = launch.loc[launch["is_night"], "created_ist"].max()
night_dates = pd.date_range(LAUNCH.normalize(), last_night.normalize(), freq="D")
enabled_stores = stores.loc[
    stores[store_enabled_col].fillna(False).astype(bool), store_id_col
].astype(str).unique()
expected_store_nights = len(enabled_stores) * len(night_dates)
active_store_nights = int(
    launch.loc[launch["night_enabled_order"], "store_night"].nunique()
)
zero_order_store_nights = expected_store_nights - active_store_nights
enabled_store_count = len(enabled_stores)
fixed_store_cost_pool = enabled_store_count * len(night_dates) * night_cost
night_order_count = int(launch["is_night"].sum())

print("\\nNIGHT STORE FIXED-COST AUDIT")
print(f"Night dates in analysis window: {len(night_dates)}")
print(f"Night-enabled stores: {enabled_store_count}")
print(f"Expected enabled store-nights: {expected_store_nights}")
print(f"Active enabled store-nights: {active_store_nights}")
print(f"Zero-order enabled store-nights: {zero_order_store_nights}")
print(f"Total fixed night-store cost: INR {fixed_store_cost_pool:,.2f}")
print(f"Delivered night orders: {night_order_count}")
print("Fixed cost allocated per order within its own store-night.")

# User-level margin outcomes for ITT experiment comparison.
cm_user = night.groupby("customer_id")["order_id"].count().rename("night_orders_check").reset_index()
night_cm_user = launch.loc[launch["is_night"]].groupby("customer_id")["contribution_margin"].sum().rename("night_cm").reset_index()
user = user.merge(night_cm_user, on="customer_id", how="left")
user["night_cm"] = user["night_cm"].fillna(0)
cm_c = user.loc[user.experiment_group.eq("control"), "night_cm"].to_numpy()
cm_t = user.loc[user.experiment_group.eq("free_delivery"), "night_cm"].to_numpy()
cm_result = mean_diff_ci(cm_t, cm_c)
metrics_df = pd.concat([metrics_df, pd.DataFrame([{
    "metric":"Night contribution margin per assigned user",
    "control_mean":cm_c.mean(), "free_delivery_mean":cm_t.mean(),
    "absolute_effect_treatment_minus_control":cm_result[0],
    "absolute_95ci_low":cm_result[1], "absolute_95ci_high":cm_result[2],
    "relative_lift_pct":(cm_t.mean()/cm_c.mean()-1)*100 if cm_c.mean() else np.nan,
    "relative_95ci_low_pct":np.nan, "relative_95ci_high_pct":np.nan,
    "welch_p_value":cm_result[3]
}])], ignore_index=True)

# Pre-launch balance check: assigned-user pre-period delivered order count and GMV.
pre = delivered.loc[delivered["created_ist"].lt(LAUNCH)].groupby("customer_id").agg(
    pre_orders=("order_id", "nunique"), pre_gmv=("gmv", "sum")
).reset_index()
balance = assign.merge(pre, on="customer_id", how="left").fillna({"pre_orders":0, "pre_gmv":0})
balance_rows = []
for col in ["pre_orders", "pre_gmv"]:
    c = balance.loc[balance.experiment_group.eq("control"), col].to_numpy()
    t = balance.loc[balance.experiment_group.eq("free_delivery"), col].to_numpy()
    d, lo, hi, p = mean_diff_ci(t, c)
    balance_rows.append({"pre_period_metric":col, "control_mean":c.mean(),
                         "free_delivery_mean":t.mean(), "difference":d,
                         "ci95_low":lo, "ci95_high":hi, "p_value":p})

# Weekly novelty effect: include all assigned users as denominator every week.
weekly_orders = (night.groupby(["customer_id", "week_start"]).size()
                 .rename("orders").reset_index())
weeks = sorted(night["week_start"].dropna().unique())
weekly_rows = []
for week in weeks:
    counts_w = (assign[["customer_id", "experiment_group"]]
                .merge(weekly_orders.loc[weekly_orders.week_start.eq(week),
                                         ["customer_id", "orders"]],
                       on="customer_id", how="left").fillna({"orders":0}))
    c = counts_w.loc[counts_w.experiment_group.eq("control"), "orders"].mean()
    t = counts_w.loc[counts_w.experiment_group.eq("free_delivery"), "orders"].mean()
    weekly_rows.append({"week_start":week, "control_orders_per_assigned_user":c,
                        "free_delivery_orders_per_assigned_user":t,
                        "relative_lift_pct":(t/c-1)*100 if c else np.nan})

# Write reproducible outputs.
metrics_df.to_csv(OUT / "experiment_metrics.csv", index=False)
pd.DataFrame(balance_rows).to_csv(OUT / "randomisation_balance.csv", index=False)
pd.DataFrame(weekly_rows).to_csv(OUT / "weekly_novelty_effect.csv", index=False)
user.to_csv(OUT / "experiment_user_level.csv", index=False)

print("\nEXPERIMENT METRICS (treatment = free_delivery; control = control)")
print(metrics_df.to_string(index=False, float_format=lambda x: f"{x:,.6f}"))
print("\nPRE-EXPERIMENT RANDOMISATION BALANCE")
print(pd.DataFrame(balance_rows).to_string(index=False, float_format=lambda x: f"{x:,.6f}"))
print("\nWEEKLY NOVELTY EFFECT")
print(pd.DataFrame(weekly_rows).to_string(index=False, float_format=lambda x: f"{x:,.6f}"))
print(f"\nSaved detailed CSV outputs in: {OUT.resolve()}")
print("\nInterpretation note: A non-significant balance p-value does not prove perfect randomisation.")
print("AOV is conditional on ordering; contribution margin is analysed per assigned user (ITT).")
print("Fixed store overhead is allocated within each enabled store-night, matching the SQL and dashboard methodology.")
