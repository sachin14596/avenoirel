# Phase 6/8: AI Layer

Motto: the documentation answers back, and says "I don't know" when it should.

Status: built and verified on 2026-12-19. Branch `phase/6-ai-layer`. The exit gate of 8 correct answers out of 10 was NOT met (6 of 10). The reasons are in sections 6.3 and 10.

---

## 1. What we built (in one paragraph)

Before this phase, to learn what a model does or which tests run on it, you had to open YAML files, SQL files and phase docs yourself. After this phase a local assistant does the first read for you:

- It reads the project's own documents: the dbt manifest and catalog (models, columns, tests), the five seed CSV files, the phase docs, the schema notes, the naming conventions and the README. That is 236 documents, cut into 397 small chunks.
- Each chunk is turned into a list of 384 numbers (an embedding) and stored in a local vector database (ChromaDB, folder `chroma_db/`).
- A question is searched two ways, by meaning and by keywords. The best 5 chunks go to a language model that runs on this laptop (Ollama, `llama3.1:8b`). No paid service and no API key is used.
- The model must answer only from those 5 chunks. If the answer is not there it must say exactly: "I don't have documentation on this."
- We measured it. The ground truth was written before any answer was looked at. Result: 6 of 10 test questions correct, so the Blueprint gate was not met. We wrote down why and moved on, instead of tuning until the number looked good.
- A rebuild step (`bash scripts/rebuild_account.sh ai`) and a runbook section (section 9) recreate the whole layer on a new machine.

## 2. Why it matters

- A data team answers the same questions again and again: what does this model do, what is its grain, which tests run on it. An assistant that answers from the real documentation saves that time, but only if it does not invent things.
- Think of a front desk clerk who looks up the hotel manual before answering a guest. A good clerk who cannot find the page says "let me check", not a guess. The refusal sentence is that rule.
- The evaluation matters more than the assistant. It showed where the documentation is thin (16 columns with an empty description and 27 columns not declared in YAML), where the search ranks the wrong piece first, and where a small free model falls short.
- For an interview, an honest measured result (6 of 10, gate not met, reasons known) is a stronger story than a tuned 9 of 10 that nobody can check.
- It is the base for Phase 7: a semantic view can be added later as one more entry in `ai/corpus.yaml` plus 2 to 3 test questions.

## 3. The story so far

- Phase 0/8 Foundation: a fictional hotel group, 10 raw tables built on the structure of a hotel PMS, with deliberate data problems and ground-truth flags.
- Phase 1/8 Staging: 10 staging views that rename, cast and filter, nothing more.
- Phase 2/8 Intermediate: 7 models with the business logic (RevPAR, ADR, occupancy, length of stay).
- Phase 3/8 Marts: the business-ready dimension and fact tables.
- Phase 4/8 Orchestration: three Airflow DAGs, CI and deploy workflows.
- Phase 4.5/8 Hardening: unit tests, reconciliation tests and contracts, so the numbers can be trusted.
- Phase 5/8 Governance and Security: roles, masking of guest personal data, and a rebuild kit that was used for a real account migration.
- The problem Phase 6 solves: everything above is written down, but spread over YAML, SQL and phase docs. Nobody can ask it a question. And an AI that answers without reading those documents will invent model and column names.

## 4. Concepts in plain words

| Word | Plain meaning |
|---|---|
| RAG (retrieval augmented generation) | First find the few pieces of text that match the question, then give only those pieces and the question to a language model |
| Corpus | The set of files the assistant is allowed to read |
| Document | One self-contained piece of text plus labels: a model, a source table, a seed file or a section of a markdown file |
| Token | A word piece. The embedding model reads at most 256 of them |
| Chunk | A document cut to fit the model (200 tokens here). Every chunk starts with its document's header line, so a middle chunk still says what it belongs to |
| Embedding | A list of numbers (384 here) that stands for the meaning of a text. Similar meanings give similar numbers |
| Vector database (ChromaDB) | A local folder that stores chunks with their embeddings and finds the closest ones to a question |
| Cosine similarity | A score of how much two embeddings point the same way. Set explicitly, because the ChromaDB default is another measure |
| Keyword search (BM25) | A classic search that counts matching words. Good for exact names |
| Hybrid search (RRF) | Run both searches and merge the two rankings with Reciprocal Rank Fusion |
| Top-k | The k best chunks that go to the language model (k = 5) |
| Grounding | Making the answer use only the retrieved text, and refusing when the text does not hold the answer |
| Generator | The language model that writes the answer. Here a local model run by Ollama |
| Ground truth | The correct answer, written down BEFORE looking at what the system says |
| Held-out questions | A second set of questions that was never used to tune anything |
| hit@k | A question counts as a hit@k when the expected source is among the first k chunks |

## 5. How it works (flow chart)

```text
dbt docs generate -> manifest.json and catalog.json
        + phase docs, schema notes, conventions, README, 5 seed CSVs
                          |
                          v
        236 documents (each with a one line header)
                          |
                          v
        397 chunks (200 tokens, 20 overlap, header on every chunk)
                          |
                          v
        embeddings (all-MiniLM-L6-v2, 384 numbers) -> ChromaDB in chroma_db/ (cosine)

question -> hybrid search (meaning + keywords, merged by RRF) -> best 5 chunks
         -> prompt (4 rules + the numbered chunks)
         -> local model (llama3.1:8b, temperature 0, seed 42)
         -> a short answer that names its chunks, or exactly:
            I don't have documentation on this.
```

## 6. How it was built

### 6.1 The steps

| Step | What | Main commits |
|---|---|---|
| 6.1 | Pre-flight: account, branch, packages | branch `phase/6-ai-layer` |
| 6.2 | Decide the corpus (D35) | none |
| 6.3 | Decide where code, packages and the index live (D37) | none |
| 6.4 | Naming and code conventions, so there is a source for the naming question | `5001023`, `54c67ff` |
| 6.5 | Fresh `manifest.json` and `catalog.json` with `dbt docs generate` | none (files are gitignored) |
| 6.6 | Corpus config, documents reader, chunker | `203d484`, `98914db`, `460346e`, `ede27e4` |
| 6.7 | Embeddings and ChromaDB: build, save, reload and compare | `944659d` |
| 6.8 | Retrieval check without a language model: ground truth first, baseline, three methods | `666096e`, `64874ba`, `f79b843`, `d707dcb` |
| 6.9 | Choose the generator from free options (D41). Speed test of two local models | none |
| 6.10 | Grounded answer script: strict prompt and the refusal sentence | `d493562` |
| 6.11 | Ten test questions with the ground truth written first | `0b77e0c` |
| 6.12 | Evaluation, name check, held-out questions, the tests fix, re-measure | `071a394`, `af11611`, `bae3c29`, `788dafb`, `b30999e`, `d7d204a`, `2d08d20`, `337c38e` |
| 6.13 | Rebuild kit for the AI layer | `462e3d4`, `fb9185c` |
| 6.14 | This doc, README row, move of the result files, PR, merge | this PR |

### 6.2 How we tested

- Retrieval was tested first, without a language model, so a bad search cannot hide behind a good answer. Ten questions (the Blueprint list), each with the expected source written and committed before any search. A second set of the same questions in other words (paraphrases).
- The answer test used the same ten questions. The ground truth lists the facts an answer must state (`must_have`), written and committed before the generator saw the questions.
- Grading rule, fixed before the first run: correct means every required fact is stated, nothing contradicts the source, no refusal, and only existing model and column names. Partly right does NOT count as correct. A question outside the documentation is correct only if the answer is exactly the refusal sentence.
- Five out-of-scope questions test the refusal. Five held-out questions (plus 2 out of scope) were written and committed before any documentation fix, to check that a fix helps beyond the ten.
- One run per question, temperature 0, seed 42, so the same question gives the same answer.
- A script (`ai/name_check.py`) checks that every model and column name in an answer exists in the manifest or the catalog.

### 6.3 Results

The raw result files and the grades are in `ai/eval/`.

Retrieval, 10 questions per set, hits among the first k chunks (Step 6.8):

| Set | Method | hit@1 | hit@3 | hit@5 | hit@10 |
|---|---|---|---|---|---|
| Exact names | meaning | 2 | 5 | 6 | 8 |
| Exact names | keyword | 2 | 7 | 7 | 7 |
| Exact names | hybrid | 2 | 5 | 7 | 7 |
| Paraphrased | meaning | 4 | 6 | 7 | 9 |
| Paraphrased | keyword | 2 | 4 | 6 | 6 |
| Paraphrased | hybrid | 3 | 5 | 7 | 7 |

Over both sets (20 questions) hybrid had the most hits in the first 5 (14, against 13 for each of the others), so hybrid was chosen. The margin is one question of 20, which is weak evidence.

Answers by the local model (Step 6.12), graded by meaning against the written ground truth:

| Measure | Before the tests fix | After the tests fix |
|---|---|---|
| The ten, correct / partly right / wrong | 5 / 3 / 2 | 6 / 2 / 2 |
| Held-out five, correct / partly right / wrong | 1 / 2 / 2 | 2 / 2 / 1 |
| Out-of-scope questions with the exact refusal | 5 of 5, and 2 of 2 held-out | 5 of 5, and 2 of 2 held-out |
| Invented model or column names (name check) | 0 | 0 in both sets |

Reading the baseline word by word instead of by meaning, only 2 of 10 were fully right. Only two changes can be blamed on the fix: question 3 (wrong to partly right) and held-out question 3 (wrong to correct). One other question went up and one went down, but the fix changed the retrieved chunks of 9 of the ten and 4 of the 5 held-out questions, so those two flips are not evidence.

Exit criteria:

| Criterion | Result |
|---|---|
| `dbt docs generate` clean, artifacts produced | Met |
| Knowledge base builds without errors and persists | Met (reload check passes: 0 missing, 0 extra, 0 changed text) |
| 8 of 10 test questions correct | NOT met: 6 of 10 |
| Out-of-scope questions answered with the refusal sentence | Met for 7 of 7 (exact sentence), with the caveat in section 10 |
| No invented model or column names | Met (name check, 0 missing) |
| `phases/Phase_6.md` ending with Challenges | This file |

## 7. Tradeoffs

| Choice | What we gained | What it costs |
|---|---|---|
| Local free model (`llama3.1:8b`) instead of a paid hosted API | No cost, works offline, no data leaves the laptop, no key | Slower (about 3 tokens per second when writing on this laptop) and weaker at following the rules: it skips facts and sometimes names the wrong model |
| Chunks of 200 tokens (the Blueprint said about 500) | Nothing is silently cut: the embedding model reads at most 256 tokens | More, smaller chunks. A long section is split over several chunks |
| Hybrid search | Most hits in our small test | The margin over meaning search is one question of 20 |
| 5 chunks for the model | A short prompt that fits the 4096 token window | `[ASSUMED]` that 5 is enough. Only the retrieval test showed 5 equals 10, nobody tested other values with the model |
| Local ChromaDB folder | Free, rebuildable in minutes, no dependence on the Snowflake trial account | Not shared, not a managed service |
| The model SQL is not in the documents | Documents stay short | "How is X calculated" questions may fail. Not tested (open issue 52) |
| Temperature 0 and one run per question | Repeatable answers | No measure of how much answers vary |

## 8. Key decisions

| Decision | What was decided |
|---|---|
| D34 | Build our own retrieval pipeline even though the dbt MCP server exists. The alternatives are written in section 11 |
| D35 | The corpus is the manifest, the catalog, the phase docs, the schema notes, the conventions, the README and the 5 seed CSVs. Never in it: the rebuild runbook, raw data, `.env`, profiles, `run_results.json` |
| D36 | No paid services. The API key variable in `.env` stays empty |
| D37 | Code in a new `ai/` folder, packages in `requirements-ai.txt`, the index in `chroma_db/` (gitignored), settings in `ai/corpus.yaml`, and an optional runner step `ai` |
| D38 | Chunk size 200 tokens, overlap 20, counted with the embedding model's own tokenizer |
| D39 | Hybrid search (meaning plus keywords) |
| D40 | A "Tests:" line in every model document, found missing in the baseline |
| D41 | The generator is a local Ollama model, `llama3.1:8b`. The model name lives in `ai/corpus.yaml`, so it can be swapped |

A note on the free hosted option that was rejected in D36: the terms of a free cloud model API said that for users in the UK, the EEA and Switzerland the data rules of the paid service apply to free use too (read 2026-12-12, https://ai.google.dev/gemini-api/terms). The local model avoids the question.

## 9. The rebuild story

The AI layer is not part of the default rebuild, because the Snowflake rebuild does not need it. `bash scripts/rebuild_account.sh ai` does it in one command: it checks that Ollama is installed and running, pulls the model if missing, installs `requirements-ai.txt`, runs `dbt docs generate`, builds the index and requires the reload check to pass. The runbook has a new section 9 with the manual steps and the fixes for known failures.

Proven on 2026-12-19: one live run, exit code 0, `RESULT: PASS`. NOT exercised: the model download branch (the model was already installed), the "Ollama missing" and "Ollama not running" branches, and a run on a fresh machine. The Windows install command in the runbook (`winget install Ollama.Ollama`) was not re-checked.

## 10. Known limitations

- The Blueprint gate (8 of 10) was not met. What is left comes from the search ranking and from the limits of a small free generator. We chose to document it and not to run a second tuning round.
- Search ranking: for the naming question the right section of `docs/conventions.md` was at position 46 of 50 in one test, and for the loyalty and cancellation questions the marts were not in the first 5. Overlap works at only 44 of 148 chunk borders, and 77% of the chunks are markdown, so a phase-doc paragraph can outrank a model document. No retrieval change was tried. A change needs a NEW question set, because the ten and the held-out questions have been looked at.
- Generator limits: it left out the unique tests for `fct_bookings` although the line was in the prompt, it does not name the intermediate model for RevPAR although the "Parents" line was there, and it once gave the ADR formula for RevPAR.
- Documentation gaps: 16 mart columns have an empty description and 27 are not declared in YAML (open issue 51). Four singular tests belong to no model and are not in any document. Both were found, neither was fixed in this phase.
- The refusal check looks for the exact sentence, so a mixed answer that contains the sentence plus other text is counted as a refusal.
- A repeat loop of the model (400 tokens, 149.9 seconds) happened once before the fix and did not come back after it. The cause is not known and it can come back.
- The paraphrased questions were written by someone who knew the corpus, and the questions, the key and the grades were all written inside this project. This is not an independent test.
- The index is built from the artifacts of one `dbt docs generate`. After any model or YAML change the artifacts and the index must be rebuilt.
- Not tested: putting the model SQL into the documents (issue 52), a document type filter or boost in the search (issue 54), and the dbt MCP route as a baseline.

## 11. How others do it (sources)

No public source was found that describes a hotel group running a retrieval assistant over its own dbt documentation, so this design is tagged `[INDUSTRY][AVENOIREL]`. The alternatives below were read at the start of the phase and the links were re-opened on 2026-12-19. Nothing in the table was tested here, so every judgement is `[ASSUMED]`.

| Alternative | What it is | Why we did not use it |
|---|---|---|
| dbt MCP server (https://docs.getdbt.com/docs/dbt-ai/about-mcp, https://docs.getdbt.com/docs/dbt-ai/setup-local-mcp) | A server that lets an AI tool use dbt: run dbt commands, read project metadata, query the semantic layer | The tools that read platform metadata, the semantic layer and SQL need dbt platform settings (host, token, environment id), and a tool group is switched off when its settings are missing. The docs do not say whether a local setup reads our `manifest.json`. We wanted a pipeline we can measure and explain |
| dbt_context_engineering (https://docs.getdbt.com/blog/dbt-context-engineering, https://github.com/dbt-labs/dbt-context-engineering) | An open source dbt package that chunks, embeds and classifies unstructured text in the warehouse so agents can search it | It targets free text such as call transcripts and support tickets, not the documentation of dbt models, and it needs warehouse AI functions |
| Snowflake Cortex Search (https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-search/cortex-search-overview) | A managed hybrid (vector and keyword) search over text in Snowflake tables, used as the retrieval part of RAG | The index would live in the trial account, which expires and has limited credits. Our index is local and rebuildable |
| Atlan context layer (https://atlan.com/know/snowflake-intelligence-atlan-partner-talk-to-data/) | A vendor study on a text-to-SQL benchmark says business metadata made generated SQL about three times more accurate | A vendor claim, not tested by us, and about SQL generation. That belongs to Phase 7 |
| Carrefour data platform assistant (https://cloud.google.com/customers/carrefour-tech) | A vendor case study of a RAG agent in a chat tool that answers data platform questions from wikis and past chat threads | Shows the same pattern at a larger scale. Nothing to adopt, it supports the idea |

Possible later work: run the same ten questions through the dbt MCP route and compare the results with section 6.3.

## 12. Challenges

### 12.1 The chunk size in the plan would have lost text silently
- Challenge: the Blueprint said chunks of about 500 tokens.
- Root cause: the embedding model reads at most 256 tokens and cuts the rest without an error, so the end of every chunk would never have been searchable.
- Fix: 200 tokens with 20 overlap, counted with the model's own tokenizer (D38), and a hard guard in the chunker that re-counts every chunk and fails above 256.
- Learning: check the limits of a model before copying a number from a plan.

### 12.2 A shell line was committed inside a documentation file
- Challenge: the corpus reader found a 33 character "section" in `docs/conventions.md`. It was the line `cat > docs/conventions.md <<'EOF'`, the first line of the file.
- Root cause: after creating the file only the end was checked, so a stray `EOF` at the end was seen and the stray line at the start was not.
- Fix: removed in commit `54c67ff`. Since then every created file is checked at both ends, and `git grep` looks for such lines in all tracked text files.
- Learning: a reader that processes every file is also a test of the files.

### 12.3 A lax answer key would have counted a false hit
- Challenge: for the question "what tests run on `fct_bookings`" a loose key would have accepted a chunk that did not contain the tests.
- Root cause: a key that names only a model accepts any chunk of that model.
- Fix: the key was tightened to the exact source before the first search.
- Learning: write the key so that a wrong answer cannot pass.

### 12.4 Model documents silently had no tests
- Challenge: question 3 missed with every search method.
- Root cause: the documents were built from columns and descriptions only. The 11 tests of `fct_bookings` sit in separate test nodes of the manifest and were never read, so no chunk held the answer.
- Fix: a "Tests:" line in every model document, built from the manifest (commit `d7d204a`). It matches the ground truth for `dim_guest` (6 tests) and `fct_bookings` (11).
- Learning: before blaming the search, check that the answer exists in the documents.

### 12.5 A short name the small model did not understand
- Challenge: the question with "RevPAR" misses with every method, while "revenue per available room" finds the right model at rank 1.
- Root cause: the small embedding model has no reason to link the short form to the long text, and the keyword search finds only words that are in the chunk.
- Fix: none in the model. Recorded, and the paraphrased question set was added so the test shows this kind of miss.
- Learning: test with other words, not only with the exact names.

### 12.6 A test question was seen before the evaluation
- Challenge: while tuning the prompt, question 6 of the ten was used as a quick test, so its answer had been seen once.
- Root cause: no rule said that tuning must use other questions.
- Fix: a flag `seen_in_smoke_test` in the answer key and a rule: tune only on questions outside the ten, and say so in the doc.
- Learning: a test set stops being a test the moment you tune on it.

### 12.7 The baseline was measured before any fix, and two counts were reported
- Challenge: after the fix there was a temptation to compare with a baseline that had not been written down.
- Root cause: none, the order was the protection. The ground truth was committed first, then the baseline run, then the fix.
- Fix: the baseline and its grades are committed (`071a394`). By meaning 5 of 10 were right, word by word only 2 of 10, and both numbers are reported.
- Learning: say how strict the count is, next to the count.

### 12.8 A claim in my own grading was partly wrong
- Challenge: a baseline grade said that the RBAC test description did not mention `fct_bookings`.
- Root cause: it was written from memory. `phases/Phase_5.md` shows a positive control that reads `fct_bookings`.
- Fix: found by reading the file, corrected in commit `af11611`.
- Learning: a grade is a claim about a file, so check the file.

### 12.9 The refusal check could not see a mixed answer
- Challenge: held-out question 4 contained the refusal sentence and other text, and the check counted it as a refusal.
- Root cause: the check looks only for the exact sentence.
- Fix: not fixed. Written as a known limitation, and answers are read by a person.
- Learning: every automatic check has a blind spot, so write it down.

### 12.10 A documentation fix moved the chunk borders for most questions
- Challenge: after the tests fix some answers got better and one got worse.
- Root cause: every model document changed, so the chunks changed, so the retrieved text changed for 9 of the ten and 4 of the 5 held-out questions.
- Fix: only the two changes with a known cause (question 3 and held-out question 3) are claimed as caused by the fix.
- Learning: with 10 questions, one flip is noise. Claim only what you can explain.

### 12.11 A repeat loop that went away without a known cause
- Challenge: one answer repeated itself until the 400 token limit and took 149.9 seconds.
- Root cause: not found. After the tests fix the same question answered normally.
- Fix: none. The token limit stops a loop, and it is written as a limitation.
- Learning: an unexplained fix is not a fix, so say so.

### 12.12 A harmless looking error came from an indirect package
- Challenge: every run printed "Failed to send telemetry event", although telemetry was switched off in the code.
- Root cause: a new version of an indirect package (posthog 7.x) changed a call that ChromaDB 0.5.20 still makes the old way. Switching telemetry off did not stop the failing call.
- Fix: `posthog==5.4.0` pinned in `requirements-ai.txt`. After it: 0 error lines and the index check still passes.
- Learning: pin the packages that your packages pull in, when they break your output.

### 12.13 A gate that failed for the wrong reason, and a step proven only in part
- Challenge: the first gate for the rebuild step counted the word "telemetry" and failed with 17 hits.
- Root cause: all 17 lines were pip lines for packages called "opentelemetry". Nothing was wrong with the code.
- Fix: count the exact message "Failed to send telemetry". The new runner step was then proven by a live run with a real exit code and `RESULT: PASS`.
- Learning: read the lines a check matched. And write down what the live run did not exercise (model download, Ollama missing, fresh machine).

### 12.14 Two checks that lied or broke
- Challenge: a YAML file did not parse, and a shell check said that 100% of the lines of a file had Windows line endings.
- Root cause: a text with ": " inside an unquoted YAML value, and `grep -c $'\r'` counting every line in this shell.
- Fix: the parse check ran before the commit and caught the first. `cat -A` showed no `^M`, and `tr -cd '\r' < file | wc -c` replaced the grep.
- Learning: when a check looks wrong, verify it with a second tool before changing the file.
