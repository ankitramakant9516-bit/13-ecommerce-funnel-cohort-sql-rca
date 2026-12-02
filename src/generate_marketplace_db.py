from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

CHANNELS = ["Organic Search", "Paid Search", "Social Ads", "Referral", "Affiliate"]
CHANNEL_WEIGHTS = [0.30, 0.28, 0.20, 0.12, 0.10]

CITY_TIERS = ["Tier 1", "Tier 2", "Tier 3"]
TIER_WEIGHTS = [0.46, 0.34, 0.20]

DEVICES = ["Android", "iOS", "Web"]
DEVICE_WEIGHTS = [0.56, 0.24, 0.20]

PAYMENT_METHODS = ["UPI", "Card", "COD", "Wallet"]
PAYMENT_WEIGHTS = [0.48, 0.24, 0.18, 0.10]

FUNNEL_STAGES = [
    "landing",
    "search",
    "product_view",
    "add_to_cart",
    "checkout",
    "payment_success",
]

# Channel-level base repeat propensity and CAC parameters
CHANNEL_RETENTION_MULT = {
    "Organic Search": 1.12,
    "Referral": 1.18,
    "Paid Search": 0.96,
    "Social Ads": 0.82,
    "Affiliate": 0.88,
}

CHANNEL_MONTHLY_SPEND = {
    "Organic Search": 14_500.0,
    "Paid Search": 36_000.0,
    "Social Ads": 44_000.0,
    "Referral": 10_500.0,
    "Affiliate": 13_500.0,
}

TIER_AOV_MEAN = {"Tier 1": 1850.0, "Tier 2": 1420.0, "Tier 3": 1080.0}

SCHEMA_SQL = """
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS events;
DROP TABLE IF EXISTS sessions;
DROP TABLE IF EXISTS marketing_spend;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    user_id INTEGER PRIMARY KEY,
    signup_date TEXT NOT NULL,
    acquisition_channel TEXT NOT NULL,
    city_tier TEXT NOT NULL,
    primary_device TEXT NOT NULL
);

CREATE TABLE sessions (
    session_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    session_start TEXT NOT NULL,
    device TEXT NOT NULL,
    city_tier TEXT NOT NULL,
    acquisition_channel TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE events (
    event_id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    event_ts TEXT NOT NULL,
    payment_method TEXT,
    gateway_latency_ms REAL,
    FOREIGN KEY (session_id) REFERENCES sessions(session_id),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    order_date TEXT NOT NULL,
    gmv REAL NOT NULL,
    contribution_margin REAL NOT NULL,
    payment_method TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(session_id),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE marketing_spend (
    spend_month TEXT NOT NULL,
    acquisition_channel TEXT NOT NULL,
    spend_inr REAL NOT NULL,
    impressions INTEGER NOT NULL,
    clicks INTEGER NOT NULL,
    PRIMARY KEY (spend_month, acquisition_channel)
);

CREATE INDEX idx_users_signup ON users(signup_date);
CREATE INDEX idx_sessions_user_start ON sessions(user_id, session_start);
CREATE INDEX idx_events_session_type ON events(session_id, event_type);
CREATE INDEX idx_events_ts ON events(event_ts);
CREATE INDEX idx_orders_user_date ON orders(user_id, order_date);
"""


def build_marketplace_db(
    db_path: str | Path,
    n_users: int = 5000,
    seed: int = 42,
) -> dict[str, int]:
    """Generate a normalized marketplace SQLite DB with an injected 2025-08 Android UPI incident."""
    rng = np.random.default_rng(seed)
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    start_ts = pd.Timestamp("2025-01-01")
    end_ts = pd.Timestamp("2025-12-31 23:59:59")
    month_starts = pd.date_range("2025-01-01", "2025-12-01", freq="MS")

    # Mild H2 growth in monthly user acquisitions
    month_weights = np.array([0.072, 0.074, 0.078, 0.080, 0.082, 0.084, 0.086, 0.088, 0.088, 0.090, 0.090, 0.088])
    month_weights /= month_weights.sum()

    signup_months = rng.choice(len(month_starts), size=n_users, p=month_weights)
    signup_dates = []
    for m_idx in signup_months:
        ms = month_starts[m_idx]
        days_in_month = ms.days_in_month
        day_offset = int(rng.integers(0, days_in_month))
        signup_dates.append(ms + pd.Timedelta(days=day_offset))

    user_channels = rng.choice(CHANNELS, size=n_users, p=CHANNEL_WEIGHTS)
    user_tiers = rng.choice(CITY_TIERS, size=n_users, p=TIER_WEIGHTS)
    user_devices = rng.choice(DEVICES, size=n_users, p=DEVICE_WEIGHTS)

    users_rows = [
        (i + 1, signup_dates[i].strftime("%Y-%m-%d"), str(user_channels[i]), str(user_tiers[i]), str(user_devices[i]))
        for i in range(n_users)
    ]

    # Generate ~28k sessions with realistic cohort decay and repeat activity
    sessions_rows: list[tuple] = []
    events_rows: list[tuple] = []
    orders_rows: list[tuple] = []

    session_id = 0
    event_id = 0
    order_id = 0

    for idx in range(n_users):
        uid = idx + 1
        s_date = signup_dates[idx]
        ch = str(user_channels[idx])
        tier = str(user_tiers[idx])
        primary_dev = str(user_devices[idx])
        ret_mult = CHANNEL_RETENTION_MULT[ch]

        # Guaranteed activation session in signup month (1-3 sessions in month 0)
        n_m0 = 1 + int(rng.poisson(1.15))
        session_times: list[pd.Timestamp] = []
        for k in range(n_m0):
            offset_days = 0 if k == 0 else int(rng.integers(0, max(1, (s_date + pd.offsets.MonthEnd(0) - s_date).days + 1)))
            sec = int(rng.integers(0, 86400))
            ts = s_date + pd.Timedelta(days=offset_days, seconds=sec)
            if ts <= end_ts:
                session_times.append(ts)

        # Subsequent monthly visits follow a power-law retention curve
        signup_m = s_date.month
        for future_m in range(signup_m + 1, 13):
            age = future_m - signup_m
            # P(active in month age) = base * age^(-0.55), scaled by acquisition channel
            p_active = min(0.85, 0.48 * (age ** -0.55) * ret_mult)
            if rng.random() < p_active:
                ms = month_starts[future_m - 1]
                n_visits = 1 + int(rng.poisson(1.35))
                for _ in range(n_visits):
                    d_off = int(rng.integers(0, ms.days_in_month))
                    sec = int(rng.integers(0, 86400))
                    session_times.append(ms + pd.Timedelta(days=d_off, seconds=sec))

        session_times.sort()
        for sess_ts in session_times:
            session_id += 1
            # Users mostly stick to primary device (88%), occasionally cross-device
            if rng.random() < 0.88:
                dev = primary_dev
            else:
                dev = str(rng.choice(DEVICES))

            sess_str = sess_ts.strftime("%Y-%m-%d %H:%M:%S")
            sessions_rows.append((session_id, uid, sess_str, dev, tier, ch))

            # Funnel transition probabilities
            p_search = 0.74 if dev != "Web" else 0.78
            p_view = 0.68
            p_cart = 0.44 if tier == "Tier 1" else (0.39 if tier == "Tier 2" else 0.34)
            p_checkout = 0.60

            # Inject August 2025 Android UPI gateway latency incident
            is_aug_incident_window = sess_ts.year == 2025 and sess_ts.month == 8
            cur_ts = sess_ts

            def _emit(stage: str, pay_method: str | None = None, latency: float | None = None) -> None:
                nonlocal event_id, cur_ts
                event_id += 1
                events_rows.append((
                    event_id,
                    session_id,
                    uid,
                    stage,
                    cur_ts.strftime("%Y-%m-%d %H:%M:%S"),
                    pay_method,
                    round(latency, 1) if latency is not None else None,
                ))
                cur_ts = cur_ts + pd.Timedelta(seconds=int(rng.integers(15, 140)))

            _emit("landing")
            if rng.random() >= p_search:
                continue
            _emit("search")
            if rng.random() >= p_view:
                continue
            _emit("product_view")
            if rng.random() >= p_cart:
                continue
            _emit("add_to_cart")
            if rng.random() >= p_checkout:
                continue

            pay_method = str(rng.choice(PAYMENT_METHODS, p=PAYMENT_WEIGHTS))

            # Baseline checkout -> payment success and gateway latency
            base_pay_prob = {"UPI": 0.78, "Card": 0.75, "COD": 0.84, "Wallet": 0.76}[pay_method]
            if dev == "iOS":
                base_pay_prob += 0.02
            elif dev == "Android":
                base_pay_prob -= 0.01

            latency_ms = float(rng.lognormal(mean=np.log(410.0), sigma=0.28))

            # Injected anomaly: 2025-08 Android UPI gateway timeout spike (+3,000ms latency, -46pp conversion)
            if is_aug_incident_window and dev == "Android" and pay_method == "UPI":
                latency_ms = float(rng.lognormal(mean=np.log(3450.0), sigma=0.32))
                base_pay_prob = 0.30
            elif is_aug_incident_window and dev == "Android" and pay_method == "Wallet":
                # Mild secondary spillover on Android Wallet
                latency_ms = float(rng.lognormal(mean=np.log(1150.0), sigma=0.25))
                base_pay_prob = 0.62

            _emit("checkout", pay_method=pay_method, latency=latency_ms)

            if rng.random() < base_pay_prob:
                _emit("payment_success", pay_method=pay_method, latency=latency_ms * 0.92)
                order_id += 1
                aov_mean = TIER_AOV_MEAN[tier] * (1.12 if dev == "iOS" else 1.0)
                gmv = float(np.clip(rng.lognormal(mean=np.log(aov_mean), sigma=0.42), 249.0, 28000.0))
                margin_rate = float(np.clip(rng.normal(0.28, 0.035), 0.16, 0.40))
                if pay_method == "COD":
                    margin_rate -= 0.04  # COD return/handling drag
                orders_rows.append((
                    order_id,
                    session_id,
                    uid,
                    cur_ts.strftime("%Y-%m-%d"),
                    round(gmv, 2),
                    round(gmv * margin_rate, 2),
                    pay_method,
                ))

    # Monthly marketing spend table across all 12 months
    spend_rows: list[tuple] = []
    for m_idx, ms in enumerate(month_starts):
        m_str = ms.strftime("%Y-%m")
        seasonal = 1.0 + 0.03 * m_idx + (0.15 if m_idx in (9, 10) else 0.0)
        for ch in CHANNELS:
            spend = round(CHANNEL_MONTHLY_SPEND[ch] * seasonal * float(rng.uniform(0.95, 1.05)), 2)
            cpm = {"Organic Search": 140, "Paid Search": 420, "Social Ads": 260, "Referral": 180, "Affiliate": 220}[ch]
            impressions = int((spend / cpm) * 1000)
            ctr = {"Organic Search": 0.045, "Paid Search": 0.038, "Social Ads": 0.019, "Referral": 0.052, "Affiliate": 0.028}[ch]
            clicks = max(100, int(impressions * ctr * float(rng.uniform(0.92, 1.08))))
            spend_rows.append((m_str, ch, spend, impressions, clicks))

    with sqlite3.connect(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.executemany("INSERT INTO users VALUES (?, ?, ?, ?, ?)", users_rows)
        conn.executemany("INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?)", sessions_rows)
        conn.executemany("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)", events_rows)
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?)", orders_rows)
        conn.executemany("INSERT INTO marketing_spend VALUES (?, ?, ?, ?, ?)", spend_rows)
        conn.commit()

    return {
        "users": len(users_rows),
        "sessions": len(sessions_rows),
        "events": len(events_rows),
        "orders": len(orders_rows),
        "marketing_spend": len(spend_rows),
    }


if __name__ == "__main__":
    out_db = Path(__file__).resolve().parents[1] / "data" / "marketplace.db"
    counts = build_marketplace_db(out_db)
    print(f"Built {out_db}: {counts}")
