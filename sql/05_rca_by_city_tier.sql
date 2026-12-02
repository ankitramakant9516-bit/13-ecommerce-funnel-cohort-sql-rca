-- Regional diagnostic: verify whether the August Android payment drop is uniform across city tiers (gateway issue) or localized (ISP/regional issue).
WITH checkout_tier AS (
    SELECT
        strftime('%Y-%m', s.session_start) AS month,
        s.device,
        s.city_tier,
        e.payment_method,
        e.session_id,
        MAX(CASE WHEN e.event_type = 'checkout' THEN 1 ELSE 0 END) AS reached_checkout,
        MAX(CASE WHEN e.event_type = 'payment_success' THEN 1 ELSE 0 END) AS completed_payment,
        AVG(CASE WHEN e.event_type = 'checkout' THEN e.gateway_latency_ms END) AS latency_ms
    FROM events e
    JOIN sessions s
        ON s.session_id = e.session_id
    WHERE e.event_type IN ('checkout', 'payment_success')
      AND s.device = 'Android'
      AND e.payment_method = 'UPI'
    GROUP BY month, s.device, s.city_tier, e.payment_method, e.session_id
),
period_agg AS (
    SELECT
        city_tier,
        CASE WHEN month = '2025-08' THEN '2025-08 (Incident)' ELSE 'Other Months (Baseline)' END AS period,
        SUM(reached_checkout) AS checkout_sessions,
        SUM(completed_payment) AS paid_sessions,
        ROUND(100.0 * SUM(completed_payment) / NULLIF(SUM(reached_checkout), 0), 2) AS payment_success_pct,
        ROUND(AVG(latency_ms), 1) AS avg_latency_ms
    FROM checkout_tier
    WHERE reached_checkout = 1
    GROUP BY city_tier, period
)
SELECT
    city_tier,
    period,
    checkout_sessions,
    paid_sessions,
    payment_success_pct,
    avg_latency_ms
FROM period_agg
ORDER BY city_tier, period;
