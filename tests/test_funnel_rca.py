from __future__ import annotations

from pathlib import Path

import pytest

from src.analytics import detect_rca_anomalies, get_average_order_value, run_all_queries
from src.generate_marketplace_db import build_marketplace_db

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"


@pytest.fixture(scope="module")
def built_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_path = tmp_path_factory.mktemp("mkt") / "marketplace.db"
    counts = build_marketplace_db(db_path, n_users=5000, seed=42)
    assert counts["users"] == 5000
    assert 22_000 <= counts["sessions"] <= 36_000
    assert counts["orders"] > 1000
    return db_path


def test_funnel_monotonicity_and_bounds(built_db: Path) -> None:
    results = run_all_queries(built_db, SQL_DIR)
    funnel = results["01_conversion_funnel"]
    assert list(funnel["stage"]) == [
        "landing",
        "search",
        "product_view",
        "add_to_cart",
        "checkout",
        "payment_success",
    ]
    sessions = funnel["sessions"].tolist()
    assert all(sessions[i] >= sessions[i + 1] for i in range(len(sessions) - 1))
    assert funnel.iloc[0]["cumulative_conversion_pct"] == 100.0
    assert 0.0 < funnel.iloc[-1]["cumulative_conversion_pct"] < 15.0


def test_cohort_retention_month_zero(built_db: Path) -> None:
    results = run_all_queries(built_db, SQL_DIR)
    cohorts = results["02_cohort_retention"]
    m0 = cohorts[cohorts["month_index"] == 0]
    assert len(m0) == 12
    assert (m0["retention_pct"] == 100.0).all()
    assert (cohorts["retention_pct"].between(0.0, 100.0)).all()


def test_ltv_cac_channel_economics(built_db: Path) -> None:
    results = run_all_queries(built_db, SQL_DIR)
    ltv = results["03_ltv_cac_by_channel"]
    assert len(ltv) == 5
    assert pytest.approx(ltv["gmv_share_pct"].sum(), abs=0.2) == 100.0
    assert (ltv["cac_inr"] > 0).all()
    assert (ltv["realized_ltv_inr"] > 0).all()
    assert ltv.iloc[0]["acquisition_channel"] in {"Organic Search", "Referral"}


def test_rca_detects_august_android_upi_incident(built_db: Path) -> None:
    results = run_all_queries(built_db, SQL_DIR)
    aov = get_average_order_value(built_db)
    anomalies = detect_rca_anomalies(results["04_rca_payment_dropoff"], avg_order_value_inr=aov)

    assert not anomalies.empty
    top = anomalies.iloc[0]
    assert top["month"] == "2025-08"
    assert top["device"] == "Android"
    assert top["payment_method"] == "UPI"
    assert top["delta_vs_baseline_pp"] < -35.0
    assert top["latency_ratio_vs_baseline"] > 5.0
    assert top["est_lost_orders"] > 30.0
