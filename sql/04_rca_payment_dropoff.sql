-- Root-cause slicing of checkout -> payment_success conversion and gateway latency across month, device, and payment method.
WITH checkout_sessions AS (
    SELECT
        e.session_id,
        strftime('%Y-%m', s.session_start) AS month,
        s.device,
        e.payment_method,
        MAX(CASE WHEN e.event_type = 'checkout' THEN 1 ELSE 0 END) AS reached_checkout,
        MAX(CASE WHEN e.event_type = 'payment_success' THEN 1 ELSE 0 END) AS completed_payment,
        AVG(CASE WHEN e.event_type = 'checkout' THEN e.gateway_latency_ms END) AS checkout_latency_ms
    FROM events e
    JOIN sessions s
        ON s.session_id = e.session_id
    WHERE e.event_type IN ('checkout', 'payment_success')
    GROUP BY e.session_id, month, s.device, e.payment_method
),
slice_monthly AS (
    SELECT
        month,
        device,
        payment_method,
        SUM(reached_checkout) AS checkout_sessions,
        SUM(completed_payment) AS paid_sessions,
        100.0 * SUM(completed_payment) / NULLIF(SUM(reached_checkout), 0) AS payment_success_pct,
        AVG(checkout_latency_ms) AS avg_latency_ms
    FROM checkout_sessions
    WHERE reached_checkout = 1
    GROUP BY month, device, payment_method
),
slice_with_baselines AS (
    SELECT
        month,
        device,
        payment_method,
        checkout_sessions,
        paid_sessions,
        payment_success_pct,
        avg_latency_ms,
        -- Leave-one-out baseline: exclude current month from the slice mean so a single-month incident does not dilute its own baseline
        (SUM(payment_success_pct) OVER (PARTITION BY device, payment_method) - payment_success_pct)
            / NULLIF(COUNT(*) OVER (PARTITION BY device, payment_method) - 1, 0) AS baseline_success_pct,
        (SUM(avg_latency_ms) OVER (PARTITION BY device, payment_method) - avg_latency_ms)
            / NULLIF(COUNT(*) OVER (PARTITION BY device, payment_method) - 1, 0) AS baseline_latency_ms,
        LAG(payment_success_pct) OVER (
            PARTITION BY device, payment_method
            ORDER BY month
        ) AS prev_month_success_pct
    FROM slice_monthly
)
SELECT
    month,
    device,
    payment_method,
    checkout_sessions,
    paid_sessions,
    ROUND(payment_success_pct, 2) AS payment_success_pct,
    ROUND(baseline_success_pct, 2) AS baseline_success_pct,
    ROUND(payment_success_pct - baseline_success_pct, 2) AS delta_vs_baseline_pp,
    ROUND(payment_success_pct - prev_month_success_pct, 2) AS mom_delta_pp,
    ROUND(avg_latency_ms, 1) AS avg_latency_ms,
    ROUND(baseline_latency_ms, 1) AS baseline_latency_ms,
    ROUND(avg_latency_ms / NULLIF(baseline_latency_ms, 0), 2) AS latency_ratio_vs_baseline
FROM slice_with_baselines
ORDER BY delta_vs_baseline_pp ASC, checkout_sessions DESC;
