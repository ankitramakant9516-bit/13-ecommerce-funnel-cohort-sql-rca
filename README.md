# Marketplace Funnel Drop-Off, Cohort Retention & SQL Root-Cause Analysis Suite

**Author:** Ankit Prajapati (`ankitramakant9516-bit`) | M.Tech, IIT Kanpur

An end-to-end Product Operations & Business Analytics suite built on a normalized SQLite marketplace warehouse (`users`, `sessions`, `events`, `orders`, `marketing_spend`). All funnel, cohort retention, channel LTV:CAC, and payment drop-off root-cause diagnostics are executed directly in SQLite using Common Table Expressions (CTEs) and window functions (`FIRST_VALUE`, `LAG`, `SUM() OVER`), paired with automated anomaly detection and an interactive Streamlit SQL Explorer.

## Architecture & Repository Layout

```text
13-ecommerce-funnel-cohort-sql-rca/
├── data/
│   └── marketplace.db                 # Reproducible SQLite warehouse (5,000 users, 27,476 sessions)
├── sql/
│   ├── 01_conversion_funnel.sql       # Step & cumulative funnel conversion via FIRST_VALUE / LAG
│   ├── 02_cohort_retention.sql        # Monthly signup cohort retention & cumulative GMV per user
│   ├── 03_ltv_cac_by_channel.sql      # Acquisition CAC, 12M realized contribution LTV, LTV:CAC
│   ├── 04_rca_payment_dropoff.sql     # Leave-one-out window baseline RCA by month/device/payment
│   └── 05_rca_by_city_tier.sql        # Regional consistency check (gateway vs regional outage)
├── src/
│   ├── generate_marketplace_db.py     # Deterministic marketplace telemetry & incident generator
│   └── analytics.py                   # SQL runner, binomial z-score anomaly detector, chart builder
├── outputs/                           # Generated CSVs, executive_summary.json, and PNG charts
├── tests/test_funnel_rca.py           # End-to-end SQL & RCA verification tests
├── main.py                            # Headless pipeline CLI runner
└── app.py                             # Streamlit SQL Analytics Explorer & read-only SQL sandbox
```

## Key Verified Findings (`main.py` Run)

Database snapshot: **5,000 users**, **27,476 sessions**, **73,585 funnel events**, **2,569 completed orders**, and **60 monthly marketing spend records** across FY 2025.

### 1. Conversion Funnel (`sql/01_conversion_funnel.sql`)

| Stage | Sessions | Unique Users | Step Conversion | Step Drop-Off | Cumulative Conversion |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `landing` | 27,476 | 5,000 | 100.00% | 0.00% | 100.00% |
| `search` | 20,628 | 4,841 | 75.08% | 24.92% | 75.08% |
| `product_view` | 13,925 | 4,500 | 67.51% | 32.49% | 50.68% |
| `add_to_cart` | 5,611 | 3,180 | 40.29% | 59.71% | 20.42% |
| `checkout` | 3,376 | 2,333 | 60.17% | 39.83% | 12.29% |
| `payment_success` | 2,569 | 1,931 | 76.10% | 23.90% | 9.35% |

Largest structural funnel leak: `product_view -> add_to_cart` (**59.71% drop-off**, 8,314 lost sessions).

### 2. Cohort Retention (`sql/02_cohort_retention.sql`)

- **M0 Activation:** 100.00% across all 12 signup cohorts
- **Average M1 Activity Retention:** 47.91%
- **Average M3 Activity Retention:** 27.04%
- **Average M6 Activity Retention:** 17.54%

### 3. Channel Unit Economics (`sql/03_ltv_cac_by_channel.sql`)

| Channel | Acquired Users | CAC (INR) | 12M Realized LTV (INR) | LTV:CAC | GMV Share |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Organic Search | 1,493 | 138.53 | 275.12 | 1.99x | 33.07% |
| Referral | 583 | 262.14 | 277.55 | 1.06x | 12.80% |
| Paid Search | 1,376 | 376.81 | 237.04 | 0.63x | 25.84% |
| Affiliate | 501 | 388.31 | 223.94 | 0.58x | 8.97% |
| Social Ads | 1,047 | 604.43 | 232.01 | 0.38x | 19.32% |

Within the 12-month observation window, **Organic Search (1.99x)** and **Referral (1.06x)** achieve payback inside year one, while **Social Ads (0.38x, CAC INR 604.43)** is heavily underwater and a prime candidate for bid throttling and budget reallocation.

### 4. Automated Payment Drop-Off RCA (`sql/04_rca_payment_dropoff.sql` & `sql/05_rca_by_city_tier.sql`)

Using leave-one-out slice baselines in SQL plus binomial z-score filtering (`z <= -3.0` and drop `<= -12 pp`), the pipeline isolated **1 root-cause incident with zero false positives**:

- **Incident Slice:** `2025-08 | Android | UPI`
- **Conversion Drop:** `31.03%` vs `74.32%` leave-one-out baseline (**-43.29 pp**) across 87 checkout sessions
- **Latency Surge:** `3,609.4 ms` average gateway latency (**8.29x** baseline)
- **Estimated Business Impact:** **37.7 lost orders** / **INR 67,788.23 lost GMV**
- **Regional Verification (`sql/05_rca_by_city_tier.sql`):** Payment success collapsed uniformly across **Tier 1 (28.21% vs 70.95%)**, **Tier 2 (37.50% vs 73.33%)**, and **Tier 3 (25.00% vs 82.11%)** with 3.3s–3.9s latency everywhere—ruling out a regional telecom/ISP outage and isolating an Android UPI client/gateway integration regression.

## Quickstart

```bash
pip install -r requirements.txt

# Run full warehouse build, SQL suite, RCA detector, and chart export
python main.py --rebuild

# Run unit & integration test suite
pytest -q

# Launch interactive Streamlit SQL Analytics Explorer
streamlit run app.py
```
