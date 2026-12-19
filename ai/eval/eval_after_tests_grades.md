# Evaluation after adding the dbt tests to the model documents

Run on 2026-12-19. Raw answers are in ai/eval/eval_after_tests.txt and ai/eval/eval_heldout_after_tests.txt (commit 2d08d20).
The only change since the baseline is a "Tests:" line in every model document (commit d7d204a) and the rebuilt
index (397 chunks, check PASS). Same model, top_k 5, prompt, temperature 0 and seed 42.
Ground truth is in ai/answer_questions.yaml (commit 0b77e0c) and ai/heldout_questions.yaml (commit bae3c29).
The grading rule is the same as in the baseline. Grading is by meaning, as in the baseline.

## The ten Blueprint questions

| id | before | after | note |
|---|---|---|---|
| q01 | correct | correct | both facts, the words "staging model" are not stated, graded by meaning as in the baseline |
| q02 | partial | wrong | still says room_availability and names neither int_revenue_by_property_daily nor fct_revpar_daily, and a new sentence gives the ADR formula as the RevPAR one (revpar_eur divides by rooms_available) |
| q03 | wrong | partial | the tests now come from the right chunk, but unique on booking_key and confirmation_number was left out |
| q04 | wrong | wrong | now a refusal instead of a wrong claim, docs/conventions.md is not in the top 5 |
| q05 | partial | partial | dim_loyalty_tier only, fct_tier_movements is not named |
| q06 | correct | correct | both facts (this question was seen in the Step 6.10 smoke test) |
| q07 | correct | correct | both facts, the extra sentence of the baseline is gone |
| q08 | partial | correct | invalid transactions kept but flagged is now stated |
| q09 | correct | correct | identical answer |
| q10 | correct | correct | identical answer, four channels all inside the set of 11, "either ... or" suggests the list is complete but the rule only asks for two names and none outside the set |

Correct 5 to 6 of 10, partial 3 to 2, wrong 2 to 2. The Blueprint gate (8 of 10) is NOT met.
Out of scope: 5 of 5 exact refusal, unchanged.

## Held-out questions

| id | before | after | note |
|---|---|---|---|
| h01 | correct | correct | both facts |
| h02 | partial | partial | the formula is right but neither int_revenue_by_property_daily nor fct_adr_daily is named, the sentence about room revenue spread over the nights was not checked against a source |
| h03 | wrong | correct | not_null on 4 columns and unique on 2, as in the ground truth, and no repeat loop (149.9 s to 20.8 s) |
| h04 | wrong | wrong | identical answer, docs/conventions.md section 2 is not in the top 5 |
| h05 | partial | partial | only int_booking_cancellation_signals, fct_cancellations is not in the top 5 |

Correct 1 to 2 of 5, partial 2 to 2, wrong 2 to 1. Out of scope 2 of 2.
Name check on both files: 0 MISSING. Names found only in the docs are test types and seed values.
Together, the 15 in-scope questions go from 6 to 8 correct. The held-out questions are no longer fully blind,
because their failures were used to find the causes.

## Observations

- Caused directly by the Tests line: q03 and h03. The repeat loop of h03 is gone, but its cause was not found, so it can come back.
- Not safely attributable to the Tests line: q08 and q02. Every model document changed, so the retrieved chunks changed for 9 of the 10 questions
  and for 4 of the 5 held-out questions. A small change in the prompt can flip an answer of an 8B model, and one flip among 10 questions is not evidence.
- Causes of what is left:
  - ranking: q04 and h04 (section "2. Object names" of docs/conventions.md was at position 46 of 50 in the hybrid ranking before the change), q05 and h05 (the mart is not in the top 5)
  - generator: q03 (left out the unique tests although the Tests line was in the prompt), q02 and h02 (the Parents line was in the prompt, the model does not name the intermediate model)
- The exact-sentence refusal check still misses mixed answers (h04 contains the refusal sentence and is counted as not refused).
- Four singular tests (assert_*) are not attached to a model and are not in the model documents.
