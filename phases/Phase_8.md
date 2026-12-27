# Phase 8/8: Polish and Portfolio

Motto: exact numbers, one meaning per word, nothing hidden.

Status: built on 2026-12-22 to 2026-12-26. Step 8.7 (account move) was skipped and one exit
criterion was descoped (section 8).

## 1. The story so far

After Phase 7 every layer existed: tested models, orchestration, governance, a documentation
assistant and a semantic view. Some promises were still open: exact money types, blocking lint and
observability. The data set was small for a 50 hotel group. And parts of the documentation no
longer matched the code.

A front desk analogy: the hotel is built and open. This phase is the inspection before the first
guest walks in.

## 2. What we built

| Step | What | Result |
|---|---|---|
| 8.1 to 8.2 | Kickoff decisions, lint baseline | 135 lint violations in 11 of 33 files |
| 8.3 | Money as exact decimals | Source amounts `NUMBER(18,2)`, revenue per night `NUMBER(18,6)`, 0 rows changed against the old values |
| 8.4 to 8.5 | SQL style cleanup, blocking lint in CI | 0 violations, a lint error now stops a pull request |
| 8.6 | Small cleanups | Slim CI repaired, stale example test removed |
| 8.7 | Move to a new Snowflake account | Skipped, the current account was still running |
| 8.8 | Elementary observability | Run and test results stored in each database, HTML report |
| 8.9 | Larger data set with a validator | 812,924 reservations, 99 hotel rules with 0 violations |
| 8.9b | Airflow check on the full data set | All three DAGs succeed again after a timeout fix |
| 8.10 | One definition of direct booking | One rule in every model, a test that keeps it that way |
| 8.11 | Column descriptions and wording | 43 descriptions completed, no undocumented mart column left |
| 8.12 | README, diagrams, limitations | README matches what is built |
| 8.13 | This document and the last merge | |

## 3. Concepts in plain words

| Term | Meaning |
|---|---|
| Exact decimal | A number type that stores 0.10 exactly. `FLOAT` stores a close approximation, and small errors add up over many rows |
| Linter | A tool that checks code style. Blocking means that a violation fails the pull request |
| Slim CI | The pull request check builds only the changed models and what depends on them, by comparing with the manifest of the last deploy |
| Observability | Keeping the history of runs and tests, so that a problem can be seen over time and not only at the moment it happens |
| Validator | A script that checks the generated data against hotel rules before it is loaded |
| As-of date | The day the data pretends to be today (2024-12-31). A stay that ends before it is checked out, a later arrival is only confirmed |

## 4. The data set

1,774 rooms in 50 hotels and 812,924 reservations over three years. Each stay is given to a real free
room, so no hotel sells more than it has. Prices depend on brand, room type, season, weekday,
flexibility and channel.

| Year | Occupancy | ADR | RevPAR |
|---|---|---|---|
| 2022 | 62.0% | EUR 120.42 | EUR 74.61 |
| 2023 | 65.9% | EUR 133.08 | EUR 87.70 |
| 2024 | 67.4% | EUR 138.23 | EUR 93.16 |

The shape is deliberate: 2022 as a recovery year, a strong rise in 2023 and slower growth in 2024.
It is loosely based on published results of hotel groups, with assumptions. The data is synthetic.

The validator checks 99 rules on the clean data with 0 violations. On the raw data it runs 108
checks, where only the injected messiness may break a rule and its counts must be exact.

## 5. Results

| Check | Result |
|---|---|
| Prod build on merge (PR #12) | PASS=405 WARN=1 ERROR=0 SKIP=0 TOTAL=406 |
| The one warning | 1,336 stays whose nights do not match their dates, injected on purpose |
| Semantic view against mart SQL on prod | 0 failed checks |
| Five business questions on prod as the analyst role | 5 of 5 |
| Smoke test | all checks passed, including the 4 RBAC tests |
| Direct booking ratio | 0.5532, before the fix 26.0% in one mart and 55.3% in another |
| Column documentation | 29 models checked against the warehouse, 0 empty, 0 undeclared |

## 6. Key decisions

- Money becomes `NUMBER(18,2)` in staging. Revenue per night keeps 6 decimals, because a stay
  split over its nights must still add up to the folio total.
- The hotel rules were written as a validator before the generator was extended. The same seed
  gives identical files on every machine, checked by checksum.
- A no-show is a one night booking with a room charge. The models count every booked night as
  sold, so the data has to follow that rule.
- A booking is direct when no third party commission is due. In the data this means that no
  travel agent is on it. Website, mobile app, loyalty and agent-free corporate bookings count.
- Elementary never stores failing rows, because they could hold guest data.
- The account move was skipped. The rebuild kit had already been proven by one real move.

## 7. Tradeoffs and limitations

- Guest data gaps are random and not linked to the booking channel, so OTA and direct guests
  cannot be compared on data quality.
- The Elementary report does not list a singular test that belongs to no single table.
- The documentation assistant was not indexed again after the new descriptions.
- CI, deploy and Airflow need a live Snowflake account.
- dbt is 1.8.8 locally and 1.9.5 in CI.

The full list is in the README under "Known limitations".

## 8. Exit criteria

| Criterion | Status |
|---|---|
| All dbt tests pass | met, with 1 warning by design |
| SQL lint clean and blocking | met |
| Both GitHub Actions workflows green | met |
| Environment story true and documented | met |
| RBAC tests documented, 7 semantic metrics | met |
| Documentation assistant 8 of 10 | DESCOPED: 6 of 10. It runs on a small local model without paid services, and the Phase 6 result is kept as measured |
| Elementary installed with a report | met |
| Every phase document ends with challenges | met |
| README complete, with diagram and limitations | met |
| Rebuild runbook proven by a real account move | met on 2026-12-03 |
| Repository clean, `main` protected | met |

## 9. Blockers

None that stopped the phase. The trial account ends about 2027-01-01, so everything that needs
Snowflake was done first.

## 10. Challenges

### 1. Room counts stayed old after a reload
- What: `dim_property` still showed the old room counts after new raw data was loaded.
- Root cause: the snapshot looks for a newer `created_at`, and that date had not changed.
- Fix: a backup, then the snapshot was dropped and built again in each database.
- Learning: a timestamp snapshot cannot see a change that does not move its timestamp.

### 2. Codes loaded as numbers
- What: columns such as `room_number` and `card_last4` arrived as numbers, which loses leading zeros.
- Root cause: the loader let pandas guess the types.
- Fix: these columns are read as text.
- Learning: a code made of digits is text. Never let a tool guess the type of an identifier.

### 3. Slim CI had never worked
- What: every pull request did a full build, although CI was green.
- Root cause: the manifest was searched only in the current run, and the relative state path
  pointed to the wrong folder.
- Fix: download the manifest of the last successful deploy and pass an absolute path.
- Learning: a CI feature is proven by its log, not by a green check.

### 4. The linter passed locally and failed in CI
- What: the first blocking run failed on a rule that no local run had shown.
- Root cause: SQLFluff 3.2.5 locally and 3.3.1 in CI. The newer version has one more rule.
- Fix: the same version on the laptop, in pre-commit and in CI.
- Learning: a check is only useful when every place runs the same version of it.

### 5. The Airflow DAGs stopped loading
- What: all three DAGs failed to import after 30 seconds.
- Root cause: Cosmos installs the dbt packages while Airflow reads the DAG file. The new packages
  probably made this step longer (the time was not measured).
- Fix: longer import timeouts in the `Dockerfile`.
- Learning: a green dbt build does not prove that the orchestrator loads. Check Airflow again
  after every package change.

### 6. Two marts disagreed on "direct booking"
- What: 26.0% of bookings were direct in `fct_bookings` and 55.3% in the other models.
- Root cause: `fct_bookings` worked the flag out again from the rate channel instead of using the
  source flag.
- Fix: one business rule, one source flag, and a test that compares the two marts.
- Learning: one column name must have one meaning. Tests on a single table cannot see that two
  tables disagree.

### 7. The planned analysis had no answer in the data
- What: OTA guests were expected to have worse contact data than direct guests. The rates were
  the same, for example 7.87 to 8.05% bad emails.
- Root cause: the generator adds these gaps at random, while the documentation said that they
  come from OTA bookings.
- Fix: no model was built. The documentation was corrected and the limit is written down.
- Learning: check that the data can answer a question before building a model for it, and report
  the empty result.

### 8. A file was different although git said it was clean
- What: a scripted edit worked on a fresh clone and failed on the laptop.
- Root cause: the local file had Windows line endings on all 435 lines. Git normalises them, so
  `git status` showed nothing.
- Fix: convert the file to Unix line endings, then edit.
- Learning: a clean `git status` does not prove that the bytes on disk are the same.

### 9. A check passed while half of the change was missing
- What: the documentation check said PASS, but the wording edit had not run at all.
- Root cause: the check covered descriptions and tests, not the wording.
- Fix: the commit now also needed the expected number of files, no old wording and a matching
  file hash.
- Learning: a gate protects only what it looks at. List every part of the change, then check
  each one.
