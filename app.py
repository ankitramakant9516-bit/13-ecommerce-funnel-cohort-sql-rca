from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.analytics import detect_rca_anomalies, get_average_order_value, run_all_queries
from src.generate_marketplace_db import build_marketplace_db

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "marketplace.db"
SQL_DIR = ROOT / "sql"

st.set_page_config(page_title="Marketplace Funnel, Cohort & SQL RCA", layout="wide")


@st.cache_data
def load_analysis() -> tuple[dict[str, pd.DataFrame], pd.DataFrame, float]:
    if not DB_PATH.exists():
        build_marketplace_db(DB_PATH, n_users=5000, seed=42)
    results = run_all_queries(DB_PATH, SQL_DIR)
    aov = get_average_order_value(DB_PATH)
    anomalies = detect_rca_anomalies(results["04_rca_payment_dropoff"], avg_order_value_inr=aov)
    return results, anomalies, aov


results, anomalies, aov = load_analysis()
funnel_df = results["01_conversion_funnel"]
cohort_df = results["02_cohort_retention"]
ltv_df = results["03_ltv_cac_by_channel"]
rca_df = results["04_rca_payment_dropoff"]
tier_df = results["05_rca_by_city_tier"]

st.title("Marketplace Funnel Drop-Off, Cohort Retention & SQL RCA")
st.caption("Normalized SQLite telemetry (5,000 users, ~28,000 sessions) analyzed via CTE and window-function SQL.")

m1_ret = cohort_df[cohort_df["month_index"] == 1]["retention_pct"].mean()
top_inc = anomalies.iloc[0] if not anomalies.empty else None

c1, c2, c3, c4 = st.columns(4)
c1.metric("Landing Sessions", f"{int(funnel_df.iloc[0]['sessions']):,}")
c2.metric("Overall Conversion", f"{funnel_df.iloc[-1]['cumulative_conversion_pct']:.2f}%")
c3.metric("Avg M1 Retention", f"{m1_ret:.1f}%")
c4.metric(
    "Top RCA Incident",
    f"{top_inc['month']} {top_inc['device']} {top_inc['payment_method']}" if top_inc is not None else "None",
    f"{top_inc['delta_vs_baseline_pp']:.1f} pp" if top_inc is not None else None,
    delta_color="inverse",
)

tab_funnel, tab_cohort, tab_ltv, tab_rca, tab_sql = st.tabs(
    ["Conversion Funnel", "Cohort Retention", "Channel LTV:CAC", "Payment RCA", "SQL Sandbox"]
)

with tab_funnel:
    fig_funnel = go.Figure(
        go.Funnel(
            y=funnel_df["stage"],
            x=funnel_df["sessions"],
            textinfo="value+percent initial+percent previous",
        )
    )
    fig_funnel.update_layout(height=420, margin=dict(t=20, b=20))
    st.plotly_chart(fig_funnel, use_container_width=True)
    st.dataframe(funnel_df, use_container_width=True, hide_index=True)

with tab_cohort:
    metric_choice = st.radio(
        "Cohort Metric",
        ["retention_pct", "order_retention_pct", "cumulative_gmv_per_user"],
        horizontal=True,
    )
    pivot = cohort_df.pivot(index="cohort_month", columns="month_index", values=metric_choice)
    fig_heat = px.imshow(
        pivot,
        text_auto=".1f",
        color_continuous_scale="YlGnBu",
        labels=dict(x="Months Since Signup", y="Signup Cohort", color=metric_choice),
        aspect="auto",
    )
    fig_heat.update_layout(height=480)
    st.plotly_chart(fig_heat, use_container_width=True)

with tab_ltv:
    fig_ltv = px.bar(
        ltv_df.melt(
            id_vars="acquisition_channel",
            value_vars=["realized_ltv_inr", "cac_inr"],
            var_name="metric",
            value_name="inr",
        ),
        x="acquisition_channel",
        y="inr",
        color="metric",
        barmode="group",
        title="12-Month Realized Contribution LTV vs CAC (INR)",
    )
    st.plotly_chart(fig_ltv, use_container_width=True)
    st.dataframe(ltv_df, use_container_width=True, hide_index=True)

with tab_rca:
    st.subheader("Automatically Flagged Conversion & Latency Anomalies")
    st.dataframe(anomalies, use_container_width=True, hide_index=True)

    selected_method = st.selectbox("Payment Method", sorted(rca_df["payment_method"].unique()), index=2)
    slice_df = rca_df[rca_df["payment_method"] == selected_method].sort_values("month")

    col_a, col_b = st.columns(2)
    with col_a:
        fig_conv = px.line(
            slice_df,
            x="month",
            y="payment_success_pct",
            color="device",
            markers=True,
            title=f"{selected_method} Checkout -> Payment Success (%)",
        )
        st.plotly_chart(fig_conv, use_container_width=True)
    with col_b:
        fig_lat = px.line(
            slice_df,
            x="month",
            y="avg_latency_ms",
            color="device",
            markers=True,
            title=f"{selected_method} Avg Gateway Latency (ms)",
        )
        st.plotly_chart(fig_lat, use_container_width=True)

    st.subheader("Regional Consistency Check (Android UPI across City Tiers)")
    st.dataframe(tier_df, use_container_width=True, hide_index=True)

with tab_sql:
    sql_files = {p.name: p.read_text(encoding="utf-8") for p in sorted(SQL_DIR.glob("*.sql"))}
    preset = st.selectbox("Load SQL File", list(sql_files.keys()))
    query_text = st.text_area("Read-Only SQLite Query", value=sql_files[preset], height=260)
    if st.button("Execute Query"):
        cleaned = query_text.strip().lstrip(";").lower()
        if not (cleaned.startswith("select") or cleaned.startswith("with")):
            st.error("Only read-only SELECT / WITH queries are permitted in the explorer.")
        else:
            with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as conn:
                out_df = pd.read_sql_query(query_text, conn)
            st.dataframe(out_df, use_container_width=True, hide_index=True)
