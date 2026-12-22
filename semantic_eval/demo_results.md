# Semantic view demo results

Five business questions answered from the production semantic view with the analyst role.
The queries are written by hand: the natural language layer is not connected (limitation).
Expected values come from SQL written before the view was built.

## q01: What was the group RevPAR in 2023?

```sql
SELECT revpar FROM SEMANTIC_VIEW(avenoirel_prod.semantic.sem_hotel_performance METRICS daily.revpar
  WHERE daily.stay_year = 2023)
```

- Answer: `[[1.9208]]`
- Expected: `[[1.9208]]`
- Result: PASS

## q04: Show RevPAR by brand for 2023.

```sql
SELECT brand_name, revpar FROM SEMANTIC_VIEW(avenoirel_prod.semantic.sem_hotel_performance
  DIMENSIONS hotels.brand_name METRICS daily.revpar WHERE daily.stay_year = 2023)
```

- Answer: `[['ECO', 0.7409], ['LUX', 5.7554], ['MID', 1.1629], ['PRE', 1.8616]]`
- Expected: `[['ECO', 0.7409], ['LUX', 5.7554], ['MID', 1.1629], ['PRE', 1.8616]]`
- Result: PASS

## q12: What was the cancellation rate for arrivals in 2023?

```sql
SELECT cancellation_rate FROM SEMANTIC_VIEW(avenoirel_prod.semantic.sem_hotel_performance
  METRICS bookings.cancellation_rate WHERE bookings.check_in_year = 2023)
```

- Answer: `[[0.2058]]`
- Expected: `[[0.2058]]`
- Result: PASS

## q15: Show the direct booking ratio by arrival year.

```sql
SELECT check_in_year, direct_booking_ratio FROM SEMANTIC_VIEW(avenoirel_prod.semantic.sem_hotel_performance
  DIMENSIONS bookings.check_in_year METRICS bookings.direct_booking_ratio)
```

- Answer: `[[2022.0, 0.368], [2023.0, 0.3651], [2024.0, 0.3658]]`
- Expected: `[[2022.0, 0.368], [2023.0, 0.3651], [2024.0, 0.3658]]`
- Result: PASS

## q17: How many loyalty members are in each tier today?

```sql
SELECT loyalty_tier, member_count FROM SEMANTIC_VIEW(avenoirel_prod.semantic.sem_hotel_performance
  DIMENSIONS members.loyalty_tier METRICS members.member_count)
```

- Answer: `[['CLASSIC', 11958.0], ['DIAMOND', 1425.0], ['GOLD', 5669.0], ['PLATINUM', 2864.0], ['SILVER', 7257.0]]`
- Expected: `[['CLASSIC', 11958.0], ['DIAMOND', 1425.0], ['GOLD', 5669.0], ['PLATINUM', 2864.0], ['SILVER', 7257.0]]`
- Result: PASS

Total: 5 of 5 match.
