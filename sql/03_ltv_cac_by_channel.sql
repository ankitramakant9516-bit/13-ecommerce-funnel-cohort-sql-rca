-- Acquisition channel unit economics: CAC, 12-month realized LTV (contribution margin), LTV:CAC, and GMV share.
WITH channel_users AS (
    SELECT
        acquisition_channel,
        COUNT(*) AS acquired_users
    FROM users
    GROUP BY acquisition_channel
),
channel_spend AS (
    SELECT
        acquisition_channel,
        SUM(spend_inr) AS total_spend_inr,
        SUM(clicks) AS total_clicks
    FROM marketing_spend
    GROUP BY acquisition_channel
),
channel_orders AS (
    SELECT
        u.acquisition_channel,
        COUNT(DISTINCT o.user_id) AS ordering_users,
        COUNT(o.order_id) AS total_orders,
        SUM(o.gmv) AS total_gmv_inr,
        SUM(o.contribution_margin) AS total_margin_inr
    FROM users u
    LEFT JOIN orders o
        ON o.user_id = u.user_id
    GROUP BY u.acquisition_channel
),
channel_summary AS (
    SELECT
        cu.acquisition_channel,
        cu.acquired_users,
        co.ordering_users,
        co.total_orders,
        cs.total_spend_inr,
        co.total_gmv_inr,
        co.total_margin_inr,
        cs.total_spend_inr / NULLIF(cu.acquired_users, 0) AS cac_inr,
        co.total_margin_inr / NULLIF(cu.acquired_users, 0) AS realized_ltv_inr
    FROM channel_users cu
    JOIN channel_spend cs
        ON cs.acquisition_channel = cu.acquisition_channel
    JOIN channel_orders co
        ON co.acquisition_channel = cu.acquisition_channel
)
SELECT
    acquisition_channel,
    acquired_users,
    ordering_users,
    ROUND(100.0 * ordering_users / NULLIF(acquired_users, 0), 2) AS user_order_conversion_pct,
    total_orders,
    ROUND(total_spend_inr, 2) AS total_spend_inr,
    ROUND(total_gmv_inr, 2) AS total_gmv_inr,
    ROUND(100.0 * total_gmv_inr / NULLIF(SUM(total_gmv_inr) OVER (), 0), 2) AS gmv_share_pct,
    ROUND(cac_inr, 2) AS cac_inr,
    ROUND(realized_ltv_inr, 2) AS realized_ltv_inr,
    ROUND(realized_ltv_inr / NULLIF(cac_inr, 0), 2) AS ltv_to_cac,
    ROUND(
        CASE
            WHEN realized_ltv_inr > 0 THEN 12.0 * cac_inr / realized_ltv_inr
            ELSE NULL
        END,
        1
    ) AS est_payback_months
FROM channel_summary
ORDER BY ltv_to_cac DESC;
