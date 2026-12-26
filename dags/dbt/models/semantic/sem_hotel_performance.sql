TABLES (
    hotels AS {{ ref('dim_property') }}
        PRIMARY KEY (property_key)
        COMMENT = 'One row per hotel property',
    daily AS {{ ref('fct_revpar_daily') }}
        PRIMARY KEY (revpar_key)
        COMMENT = 'Daily room performance per hotel, one row per hotel and stay date',
    bookings AS {{ ref('fct_bookings') }}
        PRIMARY KEY (booking_key)
        COMMENT = 'One row per reservation',
    members AS {{ ref('fct_tier_movements') }}
        PRIMARY KEY (tier_movement_key)
        COMMENT = 'Loyalty tier history, one row per tier movement'
)

RELATIONSHIPS (
    daily_to_hotels AS daily (property_key) REFERENCES hotels,
    bookings_to_hotels AS bookings (property_key) REFERENCES hotels
)

DIMENSIONS (
    hotels.property_code AS property_code,
    hotels.property_name AS property_name
        WITH SYNONYMS = ('hotel name', 'hotel'),
    hotels.brand_name AS brand_name
        WITH SYNONYMS = ('brand'),
    hotels.property_tier AS tier
        WITH SYNONYMS = ('hotel segment', 'hotel tier')
        COMMENT = 'Hotel market segment code. Not the loyalty tier of a member',
    hotels.city AS city,
    hotels.country_code AS country_code
        WITH SYNONYMS = ('country'),

    daily.stay_date AS stay_date,
    daily.stay_year AS YEAR(stay_date),
    daily.stay_month AS MONTH(stay_date),

    bookings.check_in_date AS check_in_date,
    bookings.check_in_year AS YEAR(check_in_date)
        COMMENT = 'Year used for all booking metrics',
    bookings.check_in_month AS MONTH(check_in_date),
    bookings.rate_channel AS rate_channel
        WITH SYNONYMS = ('booking channel'),
    bookings.booking_status AS booking_status,

    members.loyalty_tier AS new_tier
        WITH SYNONYMS = ('member tier', 'membership tier')
        COMMENT = 'Tier of the member after the movement'
)

METRICS (
    daily.total_room_revenue_eur AS SUM(daily.room_revenue_eur)
        COMMENT = 'Room revenue in EUR',
    daily.total_rooms_sold AS SUM(daily.rooms_sold),
    daily.total_rooms_available AS SUM(daily.rooms_available),
    daily.revpar AS SUM(daily.room_revenue_eur) / NULLIF(SUM(daily.rooms_available), 0)
        WITH SYNONYMS = ('revenue per available room')
        COMMENT = 'EUR. Room revenue divided by rooms available',
    daily.adr AS SUM(daily.room_revenue_eur) / NULLIF(SUM(daily.rooms_sold), 0)
        WITH SYNONYMS = ('average daily rate')
        COMMENT = 'EUR. Room revenue divided by rooms sold',
    daily.occupancy_rate AS SUM(daily.rooms_sold) / NULLIF(SUM(daily.rooms_available), 0)
        WITH SYNONYMS = ('occupancy')
        COMMENT = 'Fraction between 0 and 1. Rooms sold divided by rooms available',

    bookings.total_bookings AS COUNT_IF(
        NOT bookings.is_test_record AND NOT bookings.is_duplicate_reservation
    )
        COMMENT = 'All reservations including cancelled. Test and duplicate records excluded',
    bookings.cancelled_bookings AS COUNT_IF(
        NOT bookings.is_test_record AND NOT bookings.is_duplicate_reservation
        AND bookings.booking_status = 'CANCELLED'
    ),
    bookings.cancellation_rate AS COUNT_IF(
        NOT bookings.is_test_record AND NOT bookings.is_duplicate_reservation
        AND bookings.booking_status = 'CANCELLED'
    ) / NULLIF(COUNT_IF(
        NOT bookings.is_test_record AND NOT bookings.is_duplicate_reservation
    ), 0)
        COMMENT = 'Fraction between 0 and 1. Cancelled bookings divided by all bookings',
    bookings.direct_booking_ratio AS COUNT_IF(
        NOT bookings.is_test_record AND NOT bookings.is_duplicate_reservation
        AND bookings.is_direct_booking
    ) / NULLIF(COUNT_IF(
        NOT bookings.is_test_record AND NOT bookings.is_duplicate_reservation
    ), 0)
        COMMENT = 'Fraction between 0 and 1. Bookings with no travel agent divided by all bookings',
    bookings.alos AS AVG(CASE
        WHEN NOT bookings.is_test_record AND NOT bookings.is_duplicate_reservation
            AND bookings.booking_status <> 'CANCELLED'
            THEN bookings.length_of_stay_nights
    END)
        WITH SYNONYMS = ('average length of stay')
        COMMENT = 'Nights. Cancelled, test and duplicate reservations excluded',

    members.member_count AS COUNT_IF(members.is_latest_record)
        WITH SYNONYMS = ('loyalty tier distribution', 'number of members')
        COMMENT = 'Members counted once, by their latest tier'
)

COMMENT = 'Hotel performance metrics. No guest personal information'
