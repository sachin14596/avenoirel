# Phase 7/8: Semantic Layer

Motto: one definition per metric, whoever asks.

Status: built and verified on 2026-12-22. Branch `phase/7-semantic-layer`. Three of the seven
exit criteria are NOT met, all linked to the natural language service (section 7).

## 1. What we built

- A semantic view, `sem_hotel_performance`, defined as a dbt model in `dags/dbt/models/semantic/`
  and deployed to dev, preprod and prod by the normal build.
- Four logical tables: hotels (`dim_property`), daily (`fct_revpar_daily`), bookings
  (`fct_bookings`) and members (`fct_tier_movements`).
- Seven business metrics: RevPAR, ADR, occupancy, ALOS, cancellation rate, direct booking ratio
  and loyalty tier distribution.
- Two flags on `fct_bookings` (`is_test_record`, `is_duplicate_reservation`) so booking metrics
  can leave those rows out.
- `semantic_eval/check_view.py`, which compares the view with plain SQL on the marts.
- Read access for the analyst role on the prod view only.
- Smoke test and rebuild runbook checks for the view.
- The view definition in the documentation assistant's corpus.

## 2. Why

Without a shared definition, two people can compute "cancellation rate" differently and both
believe they are right. A front desk analogy: every shift uses the same rate card, nobody
quotes a price from memory.

## 3. Design

- Ratios are a sum divided by a sum, not an average of daily ratios.
- Booking metrics exclude test and duplicate records. ALOS also excludes cancellations.
- Members are counted once, by their latest tier.
- No guest id, confirmation number or guest personal information is exposed.

## 4. Results

| Check | Result |
|---|---|
| Ground truth for 20 questions, written before the view | committed |
| View against mart SQL, 7 comparisons | 7 of 7 on dev, preprod and prod |
| Five hand-written view queries on prod as the analyst role | 5 of 5 match the ground truth |
| Full preprod build | PASS=371 WARN=2 ERROR=0 SKIP=0 TOTAL=373 |
| Smoke test with the view checks | all checks passed |
| Documentation assistant, 3 new questions | 1 of 3 (`semantic_eval/rag_results.md`) |

Totals: RevPAR 1.8586 EUR, ADR 138.1698 EUR, occupancy 0.0135, ALOS 2.1864 nights,
cancellation rate 0.2023, direct booking ratio 0.3662.

## 5. Key decisions

- The semantic view is a dbt model, so it is versioned, reviewed and rebuilt like any other model.
- The natural language service is recorded as a limitation instead of being connected.
- The analyst grant is applied by a post-hook, for prod only.
- The view is added to the assistant through the manifest. No new corpus entry was needed.

## 6. Tradeoffs and limitations

- Natural language questions are not supported. The demo queries are written by hand, so they
  prove the definitions, not a language model's ability to use them.
- Accuracy of natural language answers was not measured.
- Test and duplicate filters are repeated inside each booking metric. A filtered mart would be
  shorter but would hide the rows from other users of `fct_bookings`.
- TRevPAR, a rate code dimension and a cancellation reason dimension were not built.
- KPI totals are unrealistically low (challenge 2).
- preprod and prod were built from the branch before the merge.

## 7. Exit criteria

| Criterion | Status |
|---|---|
| Semantic view created | met |
| All 7 metrics defined and queryable | met |
| Natural language service connected | NOT met, blocked (challenge 1) |
| 5 natural language queries demonstrated | NOT met, replaced by 5 hand-written view queries |
| Accuracy at least 85% on test questions | NOT measured |
| Evidence saved | met |
| This document with challenges | met |

## 8. Blockers

The trial account does not allow the managed AI functions the natural language service needs.

## 9. Challenges

### 1. The AI service is not available on a trial account
- What: a probe query failed saying the AI function is not available for trial accounts.
- Root cause: managed AI functions are disabled until a payment card is added.
- Fix: no card added. A per-user spend quota was tried, covered 0 users and was removed. The
  service is recorded as a limitation.
- Learning: check feature availability on the account type before planning a phase around it,
  and do not add a payment method without a spending limit that is proven to work.

### 2. The KPI totals look far too small
- What: occupancy 1.35% and RevPAR 1.86 EUR while ADR is 138 EUR.
- Root cause: the synthetic data has very few room nights sold compared with rooms available.
- Fix: none in this phase. The definitions match the mart SQL. Later option: a new raw data
  version with more bookings or less inventory.
- Learning: a KPI can be calculated correctly and still be unbelievable. Check magnitudes when
  data is generated, not at the reporting layer.

### 3. The SQL linter cannot parse a semantic view
- What: the lint hook failed on the new model.
- Root cause: the semantic view statement is not ordinary SELECT SQL.
- Fix: `models/semantic/` added to `.sqlfluffignore`.
- Learning: a new object type can fall outside existing tooling. Exclude narrowly.

### 4. Appending to a file without a final newline
- What: the new ignore path was glued to the last line of `.sqlfluffignore`.
- Root cause: the file had no trailing newline.
- Fix: split the line with a small script.
- Learning: check the end of a file before appending to it.

### 5. The linter rewrote a model during commit
- What: the auto-fix hook restyled `fct_bookings.sql` and blocked the commit.
- Root cause: the hook edits files, it does not only report.
- Fix: read the diff, rebuilt dev, compared dev and prod in both directions (0 rows differ).
- Learning: after an automatic rewrite, prove the data is unchanged.

### 6. A line-ending check gave a false alarm
- What: a count of carriage returns reported every line.
- Root cause: the pattern does not work as expected in this Windows terminal.
- Fix: check line endings at byte level in Python.
- Learning: test a check on a known good file before trusting it.

### 7. A cited answer was still wrong
- What: the assistant gave a cancellation rate formula with cancelled bookings on both sides,
  with a citation.
- Root cause: not proven. The right view chunk was retrieved, the small local model misread or
  shortened the SQL.
- Fix: none. The result is recorded and nothing was tuned on the test questions.
- Learning: a citation is not proof. Answers about metric logic need a test against the source.
