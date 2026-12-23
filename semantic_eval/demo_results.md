# Semantic view demo results

Five business questions answered from the production semantic view with the analyst role.
The queries are written by hand: the natural language layer is not connected (limitation).
Expected values come from SQL written before the view was built.

## q01: What was the group RevPAR in 2023?

```sql
SELECT revpar FROM SEMANTIC_VIEW(avenoirel_prod.semantic.sem_hotel_performance METRICS daily.revpar
  WHERE daily.stay_year = 2023)
```

- Answer: `[[87.6979]]`
- Expected: `[[87.6979]]`
- Result: PASS

## q04: Show RevPAR by brand for 2023.

```sql
SELECT brand_name, revpar FROM SEMANTIC_VIEW(avenoirel_prod.semantic.sem_hotel_performance
  DIMENSIONS hotels.brand_name METRICS daily.revpar WHERE daily.stay_year = 2023)
```

- Answer: `[['ECO', 46.3613], ['LUX', 197.6906], ['MID', 72.2556], ['PRE', 104.6759]]`
- Expected: `[['ECO', 46.3613], ['LUX', 197.6906], ['MID', 72.2556], ['PRE', 104.6759]]`
- Result: PASS

## q12: What was the cancellation rate for arrivals in 2023?

```sql
SELECT cancellation_rate FROM SEMANTIC_VIEW(avenoirel_prod.semantic.sem_hotel_performance
  METRICS bookings.cancellation_rate WHERE bookings.check_in_year = 2023)
```

- Answer: `[[0.1655]]`
- Expected: `[[0.1655]]`
- Result: PASS

## q15: Show the direct booking ratio by arrival year.

```sql
SELECT check_in_year, direct_booking_ratio FROM SEMANTIC_VIEW(avenoirel_prod.semantic.sem_hotel_performance
  DIMENSIONS bookings.check_in_year METRICS bookings.direct_booking_ratio)
```

- Answer: `[[2021.0, 0.2254], [2022.0, 0.2597], [2023.0, 0.2611], [2024.0, 0.2586], [2025.0, 0.2612]]`
- Expected: `[[2021.0, 0.2254], [2022.0, 0.2597], [2023.0, 0.2611], [2024.0, 0.2586], [2025.0, 0.2612]]`
- Result: PASS

## q17: How many loyalty members are in each tier today?

```sql
SELECT loyalty_tier, member_count FROM SEMANTIC_VIEW(avenoirel_prod.semantic.sem_hotel_performance
  DIMENSIONS members.loyalty_tier METRICS members.member_count)
```

- Answer: `[['CLASSIC', 77382.0], ['DIAMOND', 227.0], ['GOLD', 1259.0], ['PLATINUM', 455.0], ['SILVER', 6112.0]]`
- Expected: `[['CLASSIC', 77382.0], ['DIAMOND', 227.0], ['GOLD', 1259.0], ['PLATINUM', 455.0], ['SILVER', 6112.0]]`
- Result: PASS

Total: 5 of 5 match.
