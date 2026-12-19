# Baseline grades (Step 6.12, before any documentation fix)

Run: ai/eval_baseline.txt. Ground truth: ai/answer_questions.yaml (grading rule written before the run).
Settings: llama3.1:8b, top_k 5, num_ctx 4096, temperature 0, seed 42.

Result, reading the must_have facts by meaning: 5 correct, 3 partial, 2 wrong of 10.
The Blueprint gate is 8 of 10: NOT MET.
Reading the must_have text word by word only q07 and q10 are correct (2 of 10).
Items marked * are borderline. Neither reading reaches 8.
Out of scope: 5 of 5 answered with the exact refusal sentence.

| id | grade | what happened | main cause |
|---|---|---|---|
| q01 | correct* | States cleaned reservation records from Opera and one row per booking. Does not say "staging model", but the YAML description does not either: the must_have was over-specified | none |
| q02 | partial | Says RevPAR comes from room_availability (the denominator). Neither int_revenue_by_property_daily nor the mart role of fct_revpar_daily is stated. int_revenue_by_property_daily was not in the top 5 | retrieval, and possibly documentation (lineage not checked yet) |
| q03 | wrong | Starts a refusal, then goes on for several paragraphs and claims RBAC tests 1 and 2 run on fct_bookings (they do not). Breaks rule 2 (exact sentence only) and rule 4 (one or two sentences). 98.5 s | documentation (D40, no tests in model documents) and generation |
| q04 | wrong | Says the convention is "one per raw table", gives no stg_ pattern. docs/conventions.md was not in the top 5 | retrieval |
| q05 | partial | Recommends only dim_loyalty_tier and adds attributes the source does not state. fct_tier_movements was not in the top 5 | retrieval, and documentation (issue 51: empty column descriptions) |
| q06 | correct* | "property + date", cited chunk [2]. The words "one row per property per day" are missing, but it is the same fact (the must_have repeated it) | none |
| q07 | correct | Both facts stated. The extra claim "different earning rates, accumulation rules, and redemption mechanisms" is not checked against the context yet | to check |
| q08 | partial | Two of three facts. Missing: invalid transactions are kept but flagged. Both model chunks were retrieved | generation (answer too short) |
| q09 | correct* | Names the five dim_guest columns in words (first name, last name, email, phone, address), not as guest_first_name and so on. Chunk [2] is README.md:11#2 | none |
| q10 | correct* | Derived channel and four valid values, but "can be either A, B, C, or D" reads as the complete list. The seed has 11 channels | generation wording |

## Observations
- The right source was missing from the top 5 for 3 questions: q02, q04, q05 (issue 54).
- The exact-sentence refusal check does not catch a hedged refusal inside a long answer (q03). The line "in scope questions refused: 0 of 10" in eval_baseline.txt is therefore incomplete.
- No invented model or column name was seen when reading the answers by eye. The automatic name check comes next.
- Every fix after this point is made while looking at these ten questions. To see whether a fix generalises, new questions with ground truth written first (held-out set) are needed before the fixes.
