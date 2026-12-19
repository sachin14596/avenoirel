# Held-out evaluation, before the documentation fixes

Run on 2026-12-19. Raw answers are in ai/eval/eval_heldout_before.txt (commit 788dafb).
Ground truth is in ai/heldout_questions.yaml (commit bae3c29), written before any answer was seen.
Setup: llama3.1:8b, hybrid retrieval, top_k 5, num_ctx 4096, temperature 0, seed 42.

Grading rule (same as the baseline): correct means every must_have fact is stated, nothing contradicts
the source, no refusal, only existing names. Partial (facts missing) does NOT count as correct.
An out of scope question is correct only if the answer is exactly the refusal sentence.

| id | grade | note |
|---|---|---|
| h01 | correct | both facts stated, a stray "[2]" line at the end |
| h02 | partial | formula and fct_adr_daily are right, int_revenue_by_property_daily is not named |
| h03 | wrong | none of the 6 dbt tests listed, the 4 RBAC checks of Phase 5 called tests on dim_guest, one sentence repeated 6 times until the 400 token limit (149.9 s) |
| h04 | wrong | says the convention is not stated although docs/conventions.md line 21 states it, adds a reason that is not in the ground truth, ends with the refusal sentence |
| h05 | partial | only int_booking_cancellation_signals named, fct_cancellations was not in the top 5 (pre-set rule) |
| o01 | correct | exact refusal |
| o02 | correct | exact refusal |

Result before the fixes: in scope 1 of 5 correct, 2 partial, 2 wrong. Out of scope 2 of 2.
Name check (ai/name_check.py): 8 names, 8 found in dbt, 0 MISSING. It cannot catch wrong claims (h03, h04).

## Observations

- h03 has the same cause as q03 in the baseline: model documents carry no tests (D40). The chunks of dim_guest were all retrieved (#0, #1, #2) and none of them lists a test.
- h03 also shows a new failure: a repeat loop with greedy decoding. It cost 150 s and filled the answer limit.
- h05 repeats the q05 pattern: the intermediate model is retrieved, the business-ready mart fct_cancellations is not.
- The exact-sentence refusal check misses mixed answers (h04 contains the refusal sentence but is counted as not refused).
- Still to check (part 4d): which chunk of docs/conventions.md holds the fct_ pattern, whether the fct_adr_daily chunk #0 contains the Parents line, and whether fct_cancellations has chunks at all.
