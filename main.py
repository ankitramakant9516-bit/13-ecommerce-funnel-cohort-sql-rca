from __future__ import annotations

import argparse
from pathlib import Path

from src.analytics import (
    detect_rca_anomalies,
    generate_charts,
    get_average_order_value,
    run_all_queries,
    save_outputs,
)
from src.generate_marketplace_db import build_marketplace_db

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "marketplace.db"
SQL_DIR = ROOT / "sql"
OUT_DIR = ROOT / "outputs"


def main() -> None:
    parser = argparse.ArgumentParser(description="Marketplace Funnel, Cohort & SQL RCA Pipeline")
    parser.add_argument("--rebuild", action="store_true", help="Force regeneration of data/marketplace.db")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    if args.rebuild or not DB_PATH.exists():
        counts = build_marketplace_db(DB_PATH, n_users=5000, seed=args.seed)
        print(f"Generated SQLite database at {DB_PATH}: {counts}")
    else:
        print(f"Using existing database at {DB_PATH}")

    results = run_all_queries(DB_PATH, SQL_DIR)
    aov = get_average_order_value(DB_PATH)
    anomalies = detect_rca_anomalies(results["04_rca_payment_dropoff"], avg_order_value_inr=aov)

    funnel = results["01_conversion_funnel"]
    cohorts = results["02_cohort_retention"]
    ltv = results["03_ltv_cac_by_channel"]

    m1_ret = float(cohorts[cohorts["month_index"] == 1]["retention_pct"].mean())
    m3_ret = float(cohorts[cohorts["month_index"] == 3]["retention_pct"].mean())
    m6_ret = float(cohorts[cohorts["month_index"] == 6]["retention_pct"].mean())

    top_anomaly = anomalies.iloc[0].to_dict() if not anomalies.empty else {}
    best_ch = ltv.iloc[0]
    worst_ch = ltv.iloc[-1]

    summary = {
        "total_landing_sessions": int(funnel.iloc[0]["sessions"]),
        "total_paid_sessions": int(funnel.iloc[-1]["sessions"]),
        "overall_session_conversion_pct": float(funnel.iloc[-1]["cumulative_conversion_pct"]),
        "average_order_value_inr": round(aov, 2),
        "avg_m1_retention_pct": round(m1_ret, 2),
        "avg_m3_retention_pct": round(m3_ret, 2),
        "avg_m6_retention_pct": round(m6_ret, 2),
        "best_ltv_cac_channel": {
            "channel": str(best_ch["acquisition_channel"]),
            "ltv_to_cac": float(best_ch["ltv_to_cac"]),
            "cac_inr": float(best_ch["cac_inr"]),
            "realized_ltv_inr": float(best_ch["realized_ltv_inr"]),
        },
        "worst_ltv_cac_channel": {
            "channel": str(worst_ch["acquisition_channel"]),
            "ltv_to_cac": float(worst_ch["ltv_to_cac"]),
            "cac_inr": float(worst_ch["cac_inr"]),
            "realized_ltv_inr": float(worst_ch["realized_ltv_inr"]),
        },
        "flagged_anomaly_count": int(len(anomalies)),
        "top_rca_incident": top_anomaly,
    }

    save_outputs(results, anomalies, summary, OUT_DIR)
    charts = generate_charts(results, OUT_DIR)

    print("\n=== CONVERSION FUNNEL ===")
    print(funnel.to_string(index=False))

    print("\n=== CHANNEL LTV:CAC ===")
    print(ltv[["acquisition_channel", "acquired_users", "cac_inr", "realized_ltv_inr", "ltv_to_cac", "gmv_share_pct"]].to_string(index=False))

    print(f"\n=== COHORT RETENTION BENCHMARKS ===")
    print(f"Avg M1: {m1_ret:.2f}% | Avg M3: {m3_ret:.2f}% | Avg M6: {m6_ret:.2f}%")

    print("\n=== AUTOMATED RCA FLAGGED ANOMALIES ===")
    if anomalies.empty:
        print("No anomalies flagged.")
    else:
        cols = [
            "month", "device", "payment_method", "checkout_sessions",
            "payment_success_pct", "baseline_success_pct", "delta_vs_baseline_pp",
            "avg_latency_ms", "latency_ratio_vs_baseline", "est_lost_orders", "est_lost_gmv_inr",
        ]
        print(anomalies[cols].to_string(index=False))

    print("\n=== REGIONAL CONSISTENCY CHECK (2025-08 ANDROID UPI) ===")
    print(results["05_rca_by_city_tier"].to_string(index=False))
    print(f"\nSaved {len(results) + 2} tabular/JSON artifacts and {len(charts)} charts to {OUT_DIR}")


if __name__ == "__main__":
    main()
