WITH revenue_by_property_daily AS (
    SELECT * FROM {{ ref('int_revenue_by_property_daily') }}
),

dim_prop AS (
    SELECT * FROM {{ ref('dim_property') }}
    WHERE is_current = true
),

joined AS (
    SELECT
        rp.*,
        p.property_key
    FROM revenue_by_property_daily AS rp
    LEFT JOIN dim_prop AS p ON rp.property_code = p.property_code

),

adr AS (
    SELECT
        {{ dbt_utils.generate_surrogate_key(['property_code', 'stay_date']) }} AS adr_key,
        property_key,
        property_code,
        stay_date,
        rooms_sold,
        room_revenue_eur,
        avg_daily_rate_eur,
        CURRENT_TIMESTAMP(2) AS loaded_at
    FROM joined
),

final AS (
    SELECT * FROM adr
)

SELECT * FROM final
