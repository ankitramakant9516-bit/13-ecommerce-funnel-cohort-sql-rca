from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def run_sql_file(conn: sqlite3.Connection, sql_path: Path) -> pd.DataFrame:
    query = sql_path.read_text(encoding="utf-8")
    return pd.read_sql_query(query, conn)


def run_all_queries(db_path: Path, sql_dir: Path) -> dict[str, pd.DataFrame]:
    results: dict[str, pd.DataFrame] = {}
    with sqlite3.connect(db_path) as conn:
        for sql_file in sorted(sql_dir.glob("*.sql")):
            results[sql_file.stem] = run_sql_file(conn, sql_file)
    return results


def detect_rca_anomalies(
    rca_df: pd.DataFrame,
    avg_order_value_inr: float,
    min_sessions: int = 25,
    drop_threshold_pp: float = -12.0,
    latency_ratio_threshold: float = 2.0,
) -> pd.DataFrame:
    """Flag statistically significant checkout->payment drops and estimate lost orders and GMV."""
    eligible = rca_df[rca_df["checkout_sessions"] >= min_sessions].copy()
    if eligible.empty:
        return eligible

    # Binomial z-score against the slice leave-one-out baseline rate
    p0 = np.clip(eligible["baseline_success_pct"].to_numpy(dtype=float) / 100.0, 1e-4, 1.0 - 1e-4)
    p_hat = eligible["payment_success_pct"].to_numpy(dtype=float) / 100.0
    n = eligible["checkout_sessions"].to_numpy(dtype=float)
    se = np.sqrt(p0 * (1.0 - p0) / n)
    eligible["z_score"] = np.round((p_hat - p0) / se, 2)

    flagged = eligible[
        (
            (eligible["delta_vs_baseline_pp"] <= drop_threshold_pp)
            & (eligible["z_score"] <= -3.0)
        )
        | (
            (eligible["latency_ratio_vs_baseline"] >= latency_ratio_threshold)
            & (eligible["delta_vs_baseline_pp"] <= -8.0)
        )
    ].copy()

    expected_paid = flagged["checkout_sessions"] * (flagged["baseline_success_pct"] / 100.0)
    flagged["est_lost_orders"] = np.maximum(0.0, expected_paid - flagged["paid_sessions"]).round(1)
    flagged["est_lost_gmv_inr"] = (flagged["est_lost_orders"] * avg_order_value_inr).round(2)

    return flagged.sort_values("est_lost_orders", ascending=False).reset_index(drop=True)


def get_average_order_value(db_path: Path) -> float:
    with sqlite3.connect(db_path) as conn:
        row = conn.execute("SELECT AVG(gmv) FROM orders").fetchone()
    return float(row[0]) if row and row[0] is not None else 0.0


def generate_charts(
    results: dict[str, pd.DataFrame],
    out_dir: Path,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "font.size": 10})

    # 1. Conversion funnel bar chart
    funnel = results["01_conversion_funnel"]
    fig, ax = plt.subplots(figsize=(9, 4.8))
    bars = ax.barh(funnel["stage"][::-1], funnel["sessions"][::-1], color="#1f5aa6")
    ax.set_xlabel("Unique Sessions")
    ax.set_title("Marketplace End-to-End Session Conversion Funnel")
    for bar, cum_pct, step_pct in zip(
        bars,
        funnel["cumulative_conversion_pct"][::-1],
        funnel["step_conversion_pct"][::-1],
    ):
        w = bar.get_width()
        ax.text(
            w + funnel["sessions"].max() * 0.015,
            bar.get_y() + bar.get_height() / 2,
            f"{int(w):,} ({cum_pct:.1f}% cum | {step_pct:.1f}% step)",
            va="center",
            fontsize=8.8,
        )
    ax.set_xlim(0, funnel["sessions"].max() * 1.42)
    fig.tight_layout()
    p1 = out_dir / "01_funnel_dropoff.png"
    fig.savefig(p1, dpi=150)
    plt.close(fig)
    saved.append(p1)

    # 2. Cohort retention heatmap
    cohort = results["02_cohort_retention"]
    pivot = cohort.pivot(index="cohort_month", columns="month_index", values="retention_pct")
    fig, ax = plt.subplots(figsize=(10, 5.5))
    data_mat = pivot.to_numpy(dtype=float)
    masked = np.ma.masked_invalid(data_mat)
    im = ax.imshow(masked, cmap="YlGnBu", aspect="auto", vmin=0, vmax=100)
    ax.set_xticks(range(len(pivot.columns)))
    ax.set_xticklabels([f"M{int(c)}" for c in pivot.columns])
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels(pivot.index)
    ax.set_xlabel("Months Since Signup")
    ax.set_ylabel("Signup Cohort")
    ax.set_title("Monthly Signup Cohort Activity Retention (%)")
    for i in range(data_mat.shape[0]):
        for j in range(data_mat.shape[1]):
            val = data_mat[i, j]
            if not np.isnan(val):
                color = "white" if val > 55 else "#111111"
                ax.text(j, i, f"{val:.0f}", ha="center", va="center", color=color, fontsize=8)
    fig.colorbar(im, ax=ax, label="Retention %")
    fig.tight_layout()
    p2 = out_dir / "02_cohort_retention_heatmap.png"
    fig.savefig(p2, dpi=150)
    plt.close(fig)
    saved.append(p2)

    # 3. Channel LTV vs CAC
    ltv = results["03_ltv_cac_by_channel"]
    fig, ax = plt.subplots(figsize=(9, 4.8))
    x = np.arange(len(ltv))
    width = 0.36
    ax.bar(x - width / 2, ltv["realized_ltv_inr"], width, label="12M Realized LTV (INR)", color="#1d7a5f")
    ax.bar(x + width / 2, ltv["cac_inr"], width, label="CAC (INR)", color="#c95b3c")
    ax.set_xticks(x)
    ax.set_xticklabels(ltv["acquisition_channel"], rotation=15, ha="right")
    ax.set_ylabel("INR per Acquired User")
    ax.set_title("Acquisition Channel Unit Economics: Realized LTV vs CAC")
    for idx, row in ltv.iterrows():
        top = max(row["realized_ltv_inr"], row["cac_inr"])
        ax.text(idx, top * 1.03, f"{row['ltv_to_cac']:.2f}x", ha="center", fontsize=9, fontweight="bold")
    ax.set_ylim(0, max(ltv["realized_ltv_inr"].max(), ltv["cac_inr"].max()) * 1.18)
    ax.legend(frameon=False)
    fig.tight_layout()
    p3 = out_dir / "03_ltv_cac_channels.png"
    fig.savefig(p3, dpi=150)
    plt.close(fig)
    saved.append(p3)

    # 4. RCA trend: Android UPI vs iOS/Web UPI conversion & latency by month
    rca = results["04_rca_payment_dropoff"]
    upi = rca[rca["payment_method"] == "UPI"].sort_values("month")
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9.5, 6.2), sharex=True)
    palette = {"Android": "#c0392b", "iOS": "#1f5aa6", "Web": "#1d7a5f"}
    for dev in ["Android", "iOS", "Web"]:
        sub = upi[upi["device"] == dev]
        ax1.plot(sub["month"], sub["payment_success_pct"], marker="o", linewidth=2, label=dev, color=palette[dev])
        ax2.plot(sub["month"], sub["avg_latency_ms"], marker="s", linewidth=2, label=dev, color=palette[dev])

    ax1.axvline("2025-08", color="#666666", linestyle="--", alpha=0.7)
    ax2.axvline("2025-08", color="#666666", linestyle="--", alpha=0.7)
    ax1.set_ylabel("Checkout -> Paid (%)")
    ax1.set_title("RCA Drilldown: UPI Payment Success Rate & Gateway Latency by Device")
    ax1.legend(frameon=False, loc="lower left")
    ax2.set_ylabel("Avg Gateway Latency (ms)")
    ax2.set_xlabel("Month")
    plt.xticks(rotation=30, ha="right")
    fig.tight_layout()
    p4 = out_dir / "04_rca_android_upi_spike.png"
    fig.savefig(p4, dpi=150)
    plt.close(fig)
    saved.append(p4)

    return saved


def save_outputs(
    results: dict[str, pd.DataFrame],
    anomalies: pd.DataFrame,
    summary: dict,
    out_dir: Path,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, df in results.items():
        df.to_csv(out_dir / f"{name}.csv", index=False)
    anomalies.to_csv(out_dir / "rca_flagged_anomalies.csv", index=False)
    (out_dir / "executive_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
