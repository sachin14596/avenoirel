-- A booking must have the same direct flag in every mart that shows it.
SELECT
    b.confirmation_number,
    b.is_direct_booking AS bookings_flag,
    c.is_direct_booking AS cancellations_flag
FROM {{ ref('fct_bookings') }} AS b
INNER JOIN {{ ref('fct_cancellations') }} AS c
    ON b.confirmation_number = c.confirmation_number
WHERE b.is_direct_booking != c.is_direct_booking
