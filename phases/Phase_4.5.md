# Phase 4.5 - Hardening

**Branch:** phase/4.5-hardening | **Date:** 2026-11-16 | **Status:** DONE

## What

Closed the exit-criteria debt of Phases 0 to 3 before governance work. Steps H1 to H7 of the blueprint were completed. Writing the unit tests exposed three real bugs in the revenue KPIs, which were fixed test-first.

| Step | Result |
|---|---|
| H1 Repo hygiene | 27 deprecated `tests:` keys renamed to `data_tests:` (loyalty 11, operations 16), `dbt parse` has 0 warnings. 3 merged branches deleted. `main` protected by a ruleset |
| H2 Unit tests | 9 unit tests on `int_revenue_by_property_daily` (5) and `int_stay_duration_metrics` (4). 3 bugs fixed. Unit tests excluded from `deploy.yml` |
| H3 Reconciliation | 4 singular tests: 2 error level, 2 warn level |
| H4 Contracts | Enforced on dim_date, dim_property, fct_revpar_daily, fct_adr_daily, fct_bookings, fct_occupancy_daily. Negative test confirmed enforcement |
| H5 Occupancy | `occupancy_rate` between 0 and 1 is an error at property grain, with `store_failures` |
| H6 Money types | Decision: keep FLOAT, documented as a tradeoff (see Key Decisions) |
| H7 Tooling | pre-commit hook false positives fixed, `.gitattributes` added, Phase_4.md Challenge 3 corrected |

Final state: `dbt build` with 0 errors, 9 unit tests, 4 reconciliation tests.

## Why

Phase 5 (governance) and Phases 6 and 7 (RAG assistant, semantic layer) read from the marts. A wrong KPI would have been repeated confidently by an assistant built on top. The base had to be verified first.

## KPI impact of the fixes

Measured on the current data set. "Before" is the original model from the git history, run on the same data.

| Metric | Before | After | Source of truth |
|---|---|---|---|
| Sold room-nights | 7,673,259 | 1,249,068 | Equal to the clean staged nights inside the availability calendar (2022-01-01 to 2024-12-31), checked by a test |
| Room revenue (EUR) | 2,622.21M | 163.44M | Within EUR 1 of the staged revenue, checked by a test |
| Occupancy range | -245 to 259 | 0.32 to 1.00 | n/a |
| Minimum available rooms | -6 | 15 | n/a |

The two warn tests that were accepted as a data limitation in Phase 3 disappeared after the fix. They were symptoms of the model bugs, not of the data.

## Key Decisions

| # | Decision | Reason |
|---|---|---|
| H2-a | Property rooms = SUM of room type inventory per date (total minus out of order) | The calendar is the sellable inventory and out of order rooms are recorded per room type. The property master `total_rooms` knows nothing about out of order rooms |
| H2-b | A stay's room folio is spread evenly across its nights (amount / nights) `[AVENOIREL]` | RevPAR and ADR are per night metrics. The synthetic data holds one ROOM line per stay, so the even spread simulates nightly posting |
| H2-c | Test first: write failing unit tests, then fix the model | Proves each bug and prevents regressions |
| H2-d | ADR is NULL when no rooms are sold, rooms sold and revenue stay 0 | ADR is a ratio, 0/0 is undefined. A 0 would pull any later average down |
| H2-e | ALOS excludes CANCELLED bookings, test records and duplicates. The rows stay in the model | A cancelled booking never became a stay. Downstream marts still need the rows |
| H3-a | KPI models exclude reservations flagged `is_test_record` or `is_duplicate_reservation` (M7, M6). Flags are COALESCEd to FALSE | Accepted tradeoff: the flags are generator ground truth. Production would detect these cases with logic |
| H3-b | Reconciliation scope = CHECKED_IN, CHECKED_OUT, NO_SHOW, clean rows, inside the availability calendar. Tolerance EUR 1 for revenue | Same business rule as the KPI models |
| H4 | Contracts on the 6 marts Phase 7 consumes, key columns not_null. Types: varchar, number(p,s), date, boolean, float, timestamp_ltz | Contract spelling accepted by dbt-snowflake 1.8.4 and verified by a deliberate mismatch |
| H5 | Occupancy above 1 at property grain is an error | Overbooking is only valid at room type level. Values far outside 0 to 1 were the fan-out bug |
| H6 | Money stays FLOAT in raw, staging and marts. Suffix standard `_eur` / `_local` unchanged (D6) | Tradeoff accepted for a synthetic portfolio dataset. Revenue reconciles within EUR 1. Follow-up in Phase 8: cast money to NUMBER(18,2) in staging, contracts will flag every mart column that changes |
| H7 | dbt-checkpoint `check-model-has-description` excludes macros, tests, snapshots and the pre-commit config | The hook only knows models. See Challenge 3 |

## Reconciliation rules (H3)

| Test | Level | Rule |
|---|---|---|
| assert_sold_room_nights_reconcile | error | Model sold room-nights equal clean staged room-nights inside the calendar |
| assert_room_revenue_reconciles | error | Model room revenue equals clean ROOM folio revenue spread per night, tolerance EUR 1 |
| assert_nights_match_stay_dates | warn | 1,336 sold reservations have a `nights` value that differs from check-out minus check-in. This is an injected data issue (M8), reported and not hidden in staging |
| assert_property_rooms_match_inventory | warn | The room types in the calendar must add up to the property master `total_rooms`. All 50 properties match |

Duplicate flags: 3,301 sold reservations (6,327 nights) are duplicates and 2,007 sold reservations (3,882 nights) are test records. `confirmation_number` itself is unique in staging (812,924 rows, 812,924 distinct), so the M6 duplicates carry different confirmation numbers.

## Tradeoffs

- The M6 and M7 flags are generator ground truth. Using them in the models is a shortcut; a production pipeline would derive them.
- Money stays FLOAT (H6).
- Contract types are tied to the current build. A change of data type in a model now fails the build, which is the intent.
- CI and deploy still share one database secret, so the three environment story is not real yet. Resolved at Phase 5 kickoff (K2).

## Blockers

- None open. The pre-commit failures listed in Challenge 3 were resolved in this phase.

## Not done, moved on

- README rewrite and `tests/dags/test_dag_example.py` (Astro example test): Phase 8.
- SQLFluff cleanup and blocking lint in CI: Phase 8.
- Elementary: Phase 8 (D3).
- Money type change to NUMBER(18,2): Phase 8 candidate.

## Challenges

### Challenge 1: KPIs were 6x to 16x too high while the data tests passed

**What Challenge:** While designing the first unit test for `int_revenue_by_property_daily`, the model read the availability table before it was rolled up. Room-nights were 7.67M against 1.25M real ones and revenue was EUR 2,622M against EUR 163M.

**Root Cause:** Three combined mistakes. (1) The availability table has 5 to 7 rows per property and date (one per room type) and every reservation joined to all of them. (2) `MAX(total_rooms)` was used as the property inventory, which is never right (0 matches in 54,800 property days). (3) The single ROOM folio line holds the whole stay, but it was booked on every night.

**Fix:** Roll availability up per property and date with SUM, divide each stay's room revenue by its nights, group by the availability keys. Written test first: 3 failing tests, then the fix, then 5 passing tests.

**Learning:** Data tests check the shape of the data, unit tests check the formula. Reconcile each layer to the source with a number. "Synthetic data" is not an explanation until the model is ruled out: the impossible occupancy values and the 2 accepted warns were these bugs.

### Challenge 2: Test records and duplicate reservations counted as sold rooms

**What Challenge:** After the fan-out fix, 2,007 test records and 3,301 duplicates (about 0.8 percent of nights) still entered rooms sold, revenue and ALOS.

**Root Cause:** The models read all sold statuses and ignored the M6 and M7 ground truth flags.

**Fix:** Filter both flags with `COALESCE(flag, FALSE) = FALSE`. A plain `NOT flag` would drop rows whose flag is NULL, including every row of the earlier unit tests. One unit test per model.

**Learning:** NULL handling is part of the filter design. Decide explicitly which rows must reconcile before writing the reconciliation test.

### Challenge 3: pre-commit blocked commits, which had forced `--no-verify` in Phase 3

**What Challenge:** `check-model-has-description` failed on singular tests and then on `snap_hotel_properties.sql` although the snapshot has a description.

**Root Cause:** The hook definition runs on every staged yaml or sql file (`types_or: [yaml, sql]`) but only understands models. Staging a singular test, a snapshot properties file or `.pre-commit-config.yaml` made it report missing descriptions.

**Fix:** Excluded `macros`, `tests`, `snapshots` and `.pre-commit-config.yaml` from the hook. All later commits passed without `--no-verify`.

**Learning:** Read the hook definition in the pre-commit cache before guessing. Fix the hook configuration instead of bypassing the hook.

### Challenge 4: A replace-all ran in the wrong direction

**What Challenge:** The planned rename of 11 bare `tests:` keys in the loyalty schema showed 8 matches, and the pasted file showed 19 bare keys.

**Root Cause:** Find and replace were swapped, so the 8 correct `data_tests:` keys were turned into `tests:`.

**Fix:** The count mismatch was investigated before anything was committed. The file was rewritten with `data_tests:` everywhere, and `git diff --stat` was checked against the expected 27 changed lines plus 3 whitespace lines.

**Learning:** Count the matches before a replace-all and compare `git diff --stat` with the expected number.

### Challenge 5: Windows line endings can make dbt ignore tests

**What Challenge:** Git kept warning that LF would be replaced by CRLF in dbt yaml files.

**Root Cause:** `core.autocrlf` on Windows. CRLF in dbt yaml can silently drop tests.

**Fix:** Added `.gitattributes` with `eol=lf` for yml, yaml, sql, py, sh and md. The warning disappeared on the next commit. Unit test and data test counts were checked after each run.

**Learning:** Check the test count after every change to a yaml file.

### Challenge 6: dbt failed with a missing environment variable

**What Challenge:** `dbt parse` failed with `Env var required but not provided: SNOWFLAKE_ACCOUNT` although the virtualenv prompt was active.

**Root Cause:** The virtualenv was active but `activate.sh`, which also exports the Snowflake variables, had not been sourced in that terminal.

**Fix:** `source activate.sh` in a new terminal.

**Learning:** The `(.venv)` prompt does not prove that the environment variables are loaded.
