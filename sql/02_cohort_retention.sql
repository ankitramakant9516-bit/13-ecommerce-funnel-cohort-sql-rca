-- Monthly signup cohort retention (session activity + ordering) and cumulative GMV per user.
WITH user_cohorts AS (
    SELECT
        user_id,
        strftime('%Y-%m', signup_date) AS cohort_month,
        CAST(strftime('%Y', signup_date) AS INTEGER) * 12
            + CAST(strftime('%m', signup_date) AS INTEGER) AS cohort_ym_num
    FROM users
),
cohort_sizes AS (
    SELECT
        cohort_month,
        cohort_ym_num,
        COUNT(*) AS cohort_size
    FROM user_cohorts
    GROUP BY cohort_month, cohort_ym_num
),
session_activity AS (
    SELECT
        uc.cohort_month,
        (CAST(strftime('%Y', s.session_start) AS INTEGER) * 12
            + CAST(strftime('%m', s.session_start) AS INTEGER)) - uc.cohort_ym_num AS month_index,
        COUNT(DISTINCT s.user_id) AS active_users
    FROM sessions s
    JOIN user_cohorts uc
        ON uc.user_id = s.user_id
    GROUP BY uc.cohort_month, month_index
),
order_activity AS (
    SELECT
        uc.cohort_month,
        (CAST(strftime('%Y', o.order_date) AS INTEGER) * 12
            + CAST(strftime('%m', o.order_date) AS INTEGER)) - uc.cohort_ym_num AS month_index,
        COUNT(DISTINCT o.user_id) AS ordering_users,
        SUM(o.gmv) AS cohort_month_gmv
    FROM orders o
    JOIN user_cohorts uc
        ON uc.user_id = o.user_id
    GROUP BY uc.cohort_month, month_index
),
joined_cohorts AS (
    SELECT
        cs.cohort_month,
        sa.month_index,
        cs.cohort_size,
        sa.active_users,
        COALESCE(oa.ordering_users, 0) AS ordering_users,
        COALESCE(oa.cohort_month_gmv, 0.0) AS cohort_month_gmv
    FROM session_activity sa
    JOIN cohort_sizes cs
        ON cs.cohort_month = sa.cohort_month
    LEFT JOIN order_activity oa
        ON oa.cohort_month = sa.cohort_month
        AND oa.month_index = sa.month_index
    WHERE sa.month_index >= 0
)
SELECT
    cohort_month,
    month_index,
    cohort_size,
    active_users,
    ordering_users,
    ROUND(100.0 * active_users / NULLIF(cohort_size, 0), 2) AS retention_pct,
    ROUND(100.0 * ordering_users / NULLIF(cohort_size, 0), 2) AS order_retention_pct,
    ROUND(
        SUM(cohort_month_gmv) OVER (
            PARTITION BY cohort_month
            ORDER BY month_index
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) / NULLIF(cohort_size, 0),
        2
    ) AS cumulative_gmv_per_user
FROM joined_cohorts
ORDER BY cohort_month, month_index;
