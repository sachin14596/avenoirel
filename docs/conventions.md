# AVENOIREL conventions

Naming, column and code standards for this repository. This is a technical reference for anyone who reads or changes the project. If this file and the code ever disagree, check the code and then fix this file.

## 1. Layers

| Layer | Folder (under `dags/dbt/models`) | Materialization | Purpose |
|---|---|---|---|
| Staging | `staging` | view | Rename, cast and filter null keys. No business logic. One model per raw table. |
| Intermediate | `intermediate` | view | Business logic, joins and KPI calculation. |
| Marts | `marts/<domain>` | table | Business-ready facts and dimensions, organised by domain: `core`, `revenue`, `operations`, `loyalty`. |
| Semantic | `semantic` | semantic view | One governed definition of each KPI on top of the marts. |

Seeds land in the staging schema. Snapshots live in the `snapshot` schema. Each database (dev, preprod, prod) has the schemas raw, staging, intermediate, marts, snapshot and dbt_test__audit, plus a separate governance schema for masking policies and tags.

## 2. Object names

| Object | Pattern | Example |
|---|---|---|
| Staging model | `stg_[domain]_[entity]` | `stg_hotel_reservations`, `stg_ops_room_availability`, `stg_avenir_members` |
| Intermediate model | `int_[domain]_[description]` | `int_revenue_by_property_daily` |
| Fact | `fct_[metric_or_event]` | `fct_revpar_daily` |
| Dimension | `dim_[entity]` | `dim_property` |
| Snapshot | `snap_[domain]_[entity]` | `snap_hotel_properties` |
| DAG | `[domain]_[subdomain]_[frequency]` | `revenue_hotel_daily`, `loyalty_tier_weekly`, `ops_bookings_hourly` |
| Snowflake script | `NN_[purpose].sql`, NN is the run order | `00_bootstrap_account.sql` |

Staging domain prefixes in use are `hotel`, `ops` and `avenir`. The one exception is `stg_guests`, which has no domain prefix.

Every DAG carries three tags: `owner`, `domain` and `criticality`.

## 3. Column names

| Type | Rule | Example |
|---|---|---|
| Natural keys | Keep the Opera-style names | `property_code`, `confirmation_number`, `member_number`, `guest_profile_id` |
| Surrogate keys | Suffix `_key` | `property_key` |
| Money, converted | Suffix `_eur` | `amount_eur`, `revpar_eur`, `room_revenue_eur` |
| Money, original | Suffix `_local` plus a currency column | `revenue_at_risk_local` and `local_currency` |
| Dates and timestamps | Suffix `_date` or `_at` | `booking_date`, `actual_checkin_at` |
| Booleans | Prefix `is_`, `has_` or `was_` | `is_direct_booking`, `was_upgraded` |
| Rates | Suffix `_rate` | `occupancy_rate` |
| Personal data (PII) | Prefix `guest_`, which also avoids reserved words | `guest_email` |

Money is an exact decimal from staging onwards: `NUMBER(18,2)`, and `NUMBER(18,6)` for `room_revenue_eur`, which splits a stay over its nights. Raw stays FLOAT.

## 4. SQL rules

- CTE names never match a column name. Use descriptive names, never `tmp` or `cte1`. The last CTE is named `final`.
- Do not use Snowflake reserved words as bare aliases (for example title, email, phone, address, first_name).
- `source()` is used only in staging. Everywhere else use `ref()`. Never hardcode `schema.table`.
- No circular dependencies. Cross-domain references go through marts.
- SQLFluff uses the Snowflake dialect and a maximum line length of 120.

## 5. YAML and testing rules

- Tests are written under `data_tests:` (not `tests:`).
- YAML files are saved with LF line endings. CRLF makes dbt silently ignore tests.
- dbt contracts are enforced on marts, not on staging.
- Columns that hold personal data carry `meta: pii: true`. A post-hook applies the masking policy and the classification tag to them.

## 6. Snowflake script rules

- Scripts are idempotent: use `IF NOT EXISTS` and plain GRANTs.
- Start every script with `USE ROLE <owner role>`.
- Never run `CREATE OR REPLACE` on an object that has a policy attached.
