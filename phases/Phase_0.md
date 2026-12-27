# Phase 0 — Foundation
**Status:** Complete  
**Date:** September 2026

---

## What We Did

Built the complete data foundation for AVENOIREL from scratch.

- Designed domain model — 10 entities based on real Opera PMS structure
- Built Python data generator — 812,924 reservations, 10 tables, fixed seed
- Generated clean data — checked against hotel rules (99 rules, 0 violations)
- Injected deliberate messiness — 11 problem types with ground truth flags
- Locked schema — docs/schema_lock.md committed
- Loaded raw data into Snowflake avenoirel_dev.raw

---

## Key Decisions

| Decision | Reason |
|---|---|
| Opera-grounded data model | Real field names, rate codes, cancellation reasons from Opera |
| generator_config.yaml | Configuration as code — scale and messiness params separate from logic |
| Clean data validated before messiness | Fenzo Bank lesson — validate foundation before building |
| 11 deliberate messiness types | Each has ground truth flag — dbt detection accuracy measurable |
| pandas + snowflake-connector for load | Simple, reliable, no extra tooling needed |
| Rules written as a validator | `scripts/validate_data.py` defines what correct hotel data means, for example no room sold twice for one night |
| Fixed seed plus checksums | Every machine generates identical files |
| Same day booking allowed | VQ4 fix — check_in_date >= booking_date is valid in Opera |

---

## Data Scale

Numbers describe the current data set.

| Table | Rows |
|---|---|
| properties | 50 |
| room_types | 305 |
| guests | 203,234 |
| avenir_members | 85,435 |
| reservations | 812,924 (incl. 4,044 duplicates) |
| folios | 1,235,841 |
| cancellations | 150,622 |
| room_availability | 334,280 |
| avenir_points_transactions | 536,037 |
| avenir_tier_history | 111,671 |

---

## Challenges

### Challenge 1 — VQ4 Same Day Booking
**Situation:** Running validation on 100 rows  
**Problem:** 10 violations in VQ4 — check_in_date == booking_date flagged as error  
**Options Considered:** Fix generator to enforce lead_days >= 1, or fix validation logic  
**Decision:** Fixed validation query — same day booking is valid in Opera (walk-in guests)  
**Result:** VQ4 passed with 0 violations  
**Learning:** Business rules must reflect real-world operations — Opera allows same-day bookings

### Challenge 2 — Snowflake DEV_ROLE Permissions
**Situation:** Running load_to_snowflake.py  
**Problem:** DEV_ROLE had no CREATE TABLE permission on raw schema  
**Options Considered:** Use ACCOUNTADMIN for loading, or grant proper permissions  
**Decision:** Granted CREATE TABLE and CREATE STAGE to dev_role on raw schema  
**Result:** All 10 tables loaded successfully  
**Learning:** Snowflake RBAC requires explicit grants — USAGE alone is not enough for writes

### Challenge 3 — snowflake-connector pandas dependency
**Situation:** Running load_to_snowflake.py  
**Problem:** MissingDependencyError for pandas despite pandas being installed  
**Options Considered:** Downgrade connector, install pandas extra  
**Decision:** pip install snowflake-connector-python[pandas] — installed pyarrow  
**Result:** write_pandas worked correctly  
**Learning:** Snowflake connector needs pyarrow for pandas integration — always install with [pandas] extra