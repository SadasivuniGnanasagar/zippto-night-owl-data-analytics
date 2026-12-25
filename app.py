import streamlit as st
import pandas as pd

st.set_page_config(page_title="Zippto Night Owl", layout="wide")
st.title("Zippto Night Owl — unit economics & experiment")
st.caption("Cleaned delivered orders since 28 Sep 2026; timestamps in IST.")

@st.cache_data
def load_orders():
    df = pd.read_csv("dashboard_orders.csv", parse_dates=["created_ist"])
    df["week_start"] = df["week_start"].astype(str)
    df["night"] = df["night"].astype(bool)
    return df

@st.cache_data
def load_users():
    return pd.read_csv("experiment_users.csv")

df = load_orders()
assigned_users = load_users()

# Operational filters
cities = sorted(df["city_clean"].dropna().unique())
bands = ["Night (00-04)", "Day"]
weeks = sorted(df["week_start"].dropna().unique())
groups = sorted(assigned_users["experiment_group"].dropna().unique())

st.subheader("Operational dashboard")
c1, c2, c3, c4 = st.columns(4)
selected_cities = c1.multiselect("City", cities, default=cities)
band = c2.multiselect("Hour band", bands, default=bands)
week = c3.multiselect("Week (order date)", weeks, default=weeks)
group = c4.multiselect("Experiment group", groups, default=groups)

f = df[
    df["city_clean"].isin(selected_cities)
    & df["hour_band"].isin(band)
    & df["week_start"].isin(week)
    & df["experiment_group"].isin(group)
].copy()

orders = len(f)
gmv = f["gmv"].sum()
aov = f["gmv"].mean() if orders else 0
margin = f["cm"].mean() if orders else 0
repeat = (f.groupby("customer_id").size().ge(2).mean() * 100) if orders else 0
ontime = f["on_time"].mean() * 100 if orders else 0

k1, k2, k3, k4, k5, k6 = st.columns(6)
k1.metric("Delivered orders", f"{orders:,}")
k2.metric("GMV", f"₹{gmv:,.0f}")
k3.metric("AOV", f"₹{aov:,.2f}")
k4.metric("Contribution / order", f"₹{margin:,.2f}")
k5.metric("Repeat customers*", f"{repeat:.1f}%")
k6.metric("On-time", f"{ontime:.1f}%")
st.caption("*Repeat customers means customers with 2+ orders in the filtered slice / customers with at least one order in that slice.")

st.subheader("Weekly trend")
if not f.empty:
    weekly = f.groupby(["week_start", "hour_band"], as_index=False).agg(
        orders=("order_id", "count"),
        gmv=("gmv", "sum"),
        contribution_margin_per_order=("cm", "mean"),
        aov=("gmv", "mean"),
        on_time=("on_time", "mean"),
    )
    weekly["on_time_pct"] = weekly["on_time"] * 100
    st.line_chart(weekly.pivot(index="week_start", columns="hour_band", values="orders"))
    st.dataframe(weekly.drop(columns=["on_time"]), use_container_width=True)
else:
    st.info("No orders match the selected operational filters.")

st.subheader("City × hour-band economics")
if not f.empty:
    city_summary = f.groupby(["city_clean", "hour_band"], as_index=False).agg(
        orders=("order_id", "count"),
        gmv=("gmv", "sum"),
        aov=("gmv", "mean"),
        contribution_margin_per_order=("cm", "mean"),
        on_time_pct=("on_time", "mean"),
    )
    city_summary["on_time_pct"] *= 100
    st.dataframe(city_summary, use_container_width=True)
else:
    st.info("No city-level results for the current filters.")

# Experiment section deliberately uses the full experiment window and night orders.
# It is independent of operational week and hour-band filters to preserve the ITT denominator.
st.divider()
st.subheader("Experiment readout — full-window intention-to-treat")
st.caption(
    "These experiment metrics always use all assigned users and all night orders in the experiment window. "
    "The operational week and hour-band filters above do not change this section. City and experiment-group "
    "filters do apply to both the assigned-user population and matching orders."
)

exp_users = assigned_users[
    assigned_users["city_clean"].isin(selected_cities)
    & assigned_users["experiment_group"].isin(group)
].copy()

night_orders = df[
    df["night"]
    & df["city_clean"].isin(selected_cities)
    & df["experiment_group"].isin(group)
].copy()

per_user = night_orders.groupby(
    ["customer_id", "experiment_group"], as_index=False
).agg(
    night_orders=("order_id", "count"),
    night_gmv=("gmv", "sum"),
    night_cm=("cm", "sum"),
    night_discounts=("discount", "sum"),
    night_refunds=("refund_gmv", "sum"),
)

exp = exp_users.merge(
    per_user,
    on=["customer_id", "experiment_group"],
    how="left",
    validate="one_to_one",
).fillna({
    "night_orders": 0,
    "night_gmv": 0,
    "night_cm": 0,
    "night_discounts": 0,
    "night_refunds": 0,
})

if exp.empty:
    st.info("No assigned users match the selected city and experiment-group filters.")
else:
    exp_summary = exp.groupby("experiment_group", as_index=False).agg(
        assigned_users=("customer_id", "nunique"),
        users_with_night_order=("night_orders", lambda x: int((x > 0).sum())),
        night_orders=("night_orders", "sum"),
        night_orders_per_assigned_user=("night_orders", "mean"),
        night_gmv_per_assigned_user=("night_gmv", "mean"),
        night_discounts_per_assigned_user=("night_discounts", "mean"),
        night_refunds_per_assigned_user=("night_refunds", "mean"),
        night_cm_per_assigned_user=("night_cm", "mean"),
        night_aov=("night_gmv", lambda x: float("nan")),  # replaced below with order-weighted AOV
    )
    # AOV is conditional on users with at least one night order; calculate from order rows.
    aov_by_group = night_orders.groupby("experiment_group")["gmv"].mean()
    exp_summary["night_aov_among_ordering_users"] = exp_summary["experiment_group"].map(aov_by_group)
    exp_summary["night_conversion_pct"] = (
        exp_summary["users_with_night_order"] / exp_summary["assigned_users"] * 100
    )
    exp_summary = exp_summary.drop(columns=["night_aov"])
    st.dataframe(exp_summary, use_container_width=True)

    st.caption(
        "Night contribution margin per assigned user sums the per-order `cm` values, including allocated night-store "
        "overhead from the supplied dashboard dataset. It is a fully allocated accounting measure, not necessarily "
        "the incremental fixed cost caused by free-delivery assignment."
    )

st.subheader("Order-level drill-down")
if not f.empty:
    st.dataframe(f.sort_values("created_ist", ascending=False), use_container_width=True, height=400)
else:
    st.info("No orders to display for the current filters.")
