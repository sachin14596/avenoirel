WITH reservations AS (
    SELECT * FROM {{ ref('stg_hotel_reservations') }}
),

prop AS (
    SELECT * FROM {{ ref('dim_property') }}
    WHERE is_current = true
),

folio AS (
    SELECT * FROM {{ ref('int_booking_payment_reconciliation') }}
),

joined AS (
    SELECT
        reservations.*,
        prop.property_key,
        folio.total_cost_eur
    FROM reservations
    LEFT JOIN prop ON reservations.property_code = prop.property_code
    LEFT JOIN folio ON reservations.confirmation_number = folio.confirmation_number
),

bookings AS (
    SELECT
        {{ dbt_utils.generate_surrogate_key(['CONFIRMATION_NUMBER']) }} AS booking_key,
        confirmation_number,
        property_key,
        property_code,
        guest_profile_id,
        booking_date,
        check_in_date,
        check_out_date,
        rate_channel,
        booking_status,
        datediff(DAY, check_in_date, check_out_date) AS length_of_stay_nights,
        datediff(DAY, booking_date, check_in_date) AS lead_time_days,
        total_cost_eur,
        coalesce(upper(rate_channel) = 'DIRECT', false) AS is_direct_booking,
        coalesce(is_test_record, false) AS is_test_record,
        coalesce(is_duplicate_reservation, false) AS is_duplicate_reservation,
        current_timestamp(2) AS loaded_at
    FROM joined
)

SELECT * FROM bookings
