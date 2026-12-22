# Assistant answers about the semantic view

Questions and pass conditions were committed first (rag_questions.yaml).
The view definition was added to the corpus, the index was rebuilt (265 documents,
460 chunks, index check PASS) and each question was asked once with the local model.

| Id | Topic | Result | Reason |
|----|-------|--------|--------|
| s01 | RevPAR | PASS | States room revenue divided by rooms available |
| s02 | Cancellation rate | FAIL | The quoted formula uses cancelled bookings on both sides and omits the test and duplicate exclusion |
| s03 | Members by tier | FAIL | Names the source table only, not one row per member by latest tier |

Score: 1 of 3.

## What this shows

- The right view chunks were retrieved for all three questions, but retrieval did not
  make the answer correct.
- s02 was wrong, confident and cited. A citation shows where the model looked, not that
  it read the formula correctly.
- Nothing was tuned after seeing the answers.

## Later candidates

- Keep each metric definition inside one chunk.
- Write one plain sentence per metric in the view documentation, so the model does not
  have to read SQL.
- Re-test with new questions, not these three.
