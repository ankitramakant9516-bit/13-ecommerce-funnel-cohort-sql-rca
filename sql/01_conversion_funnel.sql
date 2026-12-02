-- End-to-end session conversion funnel with step-to-step and cumulative drop-off metrics.
WITH stage_order(stage_rank, event_type) AS (
    VALUES
        (1, 'landing'),
        (2, 'search'),
        (3, 'product_view'),
        (4, 'add_to_cart'),
        (5, 'checkout'),
        (6, 'payment_success')
),
stage_counts AS (
    SELECT
        so.stage_rank,
        so.event_type AS stage,
        COUNT(DISTINCT e.session_id) AS sessions,
        COUNT(DISTINCT e.user_id) AS unique_users
    FROM stage_order so
    LEFT JOIN events e
        ON e.event_type = so.event_type
    GROUP BY so.stage_rank, so.event_type
),
funnel_windows AS (
    SELECT
        stage_rank,
        stage,
        sessions,
        unique_users,
        FIRST_VALUE(sessions) OVER (ORDER BY stage_rank) AS landing_sessions,
        LAG(sessions) OVER (ORDER BY stage_rank) AS prev_stage_sessions
    FROM stage_counts
)
SELECT
    stage_rank,
    stage,
    sessions,
    unique_users,
    COALESCE(prev_stage_sessions - sessions, 0) AS step_dropoff_sessions,
    ROUND(
        100.0 * sessions / NULLIF(COALESCE(prev_stage_sessions, sessions), 0),
        2
    ) AS step_conversion_pct,
    ROUND(
        100.0 * COALESCE(prev_stage_sessions - sessions, 0)
        / NULLIF(COALESCE(prev_stage_sessions, sessions), 0),
        2
    ) AS step_dropoff_pct,
    ROUND(100.0 * sessions / NULLIF(landing_sessions, 0), 2) AS cumulative_conversion_pct
FROM funnel_windows
ORDER BY stage_rank;
