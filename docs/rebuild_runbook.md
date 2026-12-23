# AVENOIREL rebuild runbook

How to rebuild the whole AVENOIREL setup in a new, empty Snowflake account, starting from zero.
Every step has a check. If a check fails, stop and find the root cause before going on.

Status tags: `[VERIFIED]` proven by running it, `[ASSUMED]` taken from documentation, not yet run.
Sections 2 to 5 were run end to end on the existing account on 2026-11-23 (`[VERIFIED]`, the scripts
are safe to repeat). In section 0 the venv and the imports were verified in a fresh venv the same
day. Sections 0, 1 and 6 were followed in the first real migration (December 2026), and what it
taught is in section 8.

## Sections

0. Local machine
1. Snowflake trial account
2. Snowflake scripts 00 to 06
3. Raw data (raw-v2, and raw-v1 for a rollback)
4. Load, clone and dbt build
5. Smoke test
6. GitHub secrets, CI and Airflow
7. If something fails
8. Notes from the first real migration (December 2026)
9. AI layer (Phase 6, optional)

## 0. Local machine

Why: dbt, the loader and the checks run on your computer and talk to Snowflake.

Tools (versions used and verified):
- Shell: bash (MSYS2 UCRT64 on Windows)
- Git 2.56
- Python 3.12.10 (3.14 is not compatible)
- Docker Desktop 29.0.1 and Astro CLI 1.45.0: only for local Airflow (section 6)

Steps:
1. Clone the repo (any folder works, the original is `D:\Projects\avenoirel`):
   `git clone https://github.com/sachin14596/avenoirel.git && cd avenoirel`
2. Create the venv and install the pinned packages:
   `python -m venv .venv && source .venv/Scripts/activate && pip install -r requirements-local.txt`
   Do not use `requirements.txt` for this: it belongs to CI and Astro (dbt 1.9.5).
3. Install the git hooks: `pre-commit install`
4. Create `.env` in the repo root (it is gitignored, never commit it). One `NAME=value` per line:
   - `SNOWFLAKE_ACCOUNT` = account identifier from section 1 (format `org-account`)
   - `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD` = from section 1
   - `SNOWFLAKE_WAREHOUSE=AVENOIREL_WH`
   - `SNOWFLAKE_DATABASE=AVENOIREL_DEV`
   - `SNOWFLAKE_SCHEMA=RAW` (upper case: the loader quotes the name, so `raw` is not found)
   - `SNOWFLAKE_ROLE=DEV_ROLE`
   - `DBT_ENV=dev` (a label, nothing reads it)
   - `ANTHROPIC_API_KEY` is only needed from Phase 6, leave it out for a rebuild
   Fill account, user and password after section 1. The role works only after section 2.
5. Create the dbt profile: `cp dags/dbt/profiles.yml.example dags/dbt/profiles.yml`
   (gitignored). It has three targets: dev (reads the env vars), prod and preprod (role
   `prod_role`, databases `avenoirel_prod` and `avenoirel_preprod`).
6. In every new terminal run `source activate.sh`. It activates the venv and loads `.env`.
7. Fix the default dbt profile once. `~/.dbt/profiles.yml` lives outside the repo and can still hold
   an old account. Its `avenoirel` profile must read account, user and password with `env_var(...)`,
   the same way `dags/dbt/profiles.yml.example` does, so no later migration needs a hand edit. Leave
   other profiles in that file alone and never print the file (it can hold passwords). Check:
   `dbt debug --project-dir dags/dbt` (without `--profiles-dir`) connects to the new account. In every
   normal dbt command still pass `--project-dir dags/dbt --profiles-dir dags/dbt`.

Check:
- `source activate.sh` prints the new account identifier
- `dbt --version` shows core 1.8.8 and snowflake 1.8.4
- `python -c "import pandas, dotenv, yaml, faker, snowflake.connector"` prints no error
- `dbt debug` is checked after section 2, when the roles exist

## 1. Snowflake trial account

Why: everything below runs inside a Snowflake account. A trial lasts 30 days or until the free
credits are used, whichever comes first, so this section is repeated every time the trial ends.

1. Open https://signup.snowflake.com and fill in the form. A valid email is enough, no payment
   details are needed.
2. Choose these three options. They cannot be changed later. If one is wrong, create a new trial.
   - Edition: Enterprise (masking policies and 90 day Time Travel for prod need it)
   - Cloud: AWS
   - Region: Europe (Frankfurt), region code AWS_EU_CENTRAL_1
3. Wait for the activation email, open the link, choose a user name and a password.
   Keep the password in a password manager. Never put it in the repo or in a chat.
4. Log in to Snowsight. Write down the account identifier (format `org-account`) and the
   trial end date shown in the banner.
5. MFA: trial accounts are exempt from the default MFA policy in Snowflake's documentation.
   If Snowsight asks to enrol, use an authenticator app.

Check: in a Snowsight worksheet run
`SELECT CURRENT_ACCOUNT(), CURRENT_REGION(), CURRENT_VERSION();`
Expected: the region is `AWS_EU_CENTRAL_1`. The edition is proven later: script 02 creates a
masking policy and fails on a Standard edition account.

## 2. Snowflake scripts 00 to 06

Why: they build everything inside Snowflake: databases, warehouse, roles, governance objects.
Every script is safe to run twice and starts with `USE ROLE`.

Before you run: in `scripts/snowflake/00_bootstrap_account.sql` set `CREDIT_QUOTA` (20 by default,
about 5 times the observed monthly use) for the credits of the new account.

Run (automatic): `bash scripts/rebuild_account.sh sql`
It runs 00, 01, 02, 03, 04, 06 in this order through the connector in one session and stops at
the first error. Script 05 runs after the load (section 4).

Run (manual alternative): for each script `clip < scripts/snowflake/<file>`, paste into a Snowsight
worksheet, Run all. "Run all" shows only the last result, so a success message is not proof: use
the checks below.

| Script | Role | Builds | Quick check in Snowsight |
|---|---|---|---|
| 00_bootstrap_account | ACCOUNTADMIN | 3 databases (retention 1, 7, 90 days), 4 schemas each, warehouse AVENOIREL_WH, resource monitor | `SHOW DATABASES LIKE 'AVENOIREL%'` and `SHOW WAREHOUSES LIKE 'AVENOIREL_WH'` |
| 01_roles_and_grants | ACCOUNTADMIN | 3 roles, hierarchy, grants, future grants, the roles for the user who runs it | `SHOW GRANTS TO USER <your user>` |
| 02_masking_policies | DEV_ROLE | governance schema and masking policy in dev | `SHOW MASKING POLICIES IN SCHEMA avenoirel_dev.governance` |
| 03_classification_tags | DEV_ROLE | tag data_classification in dev | `SHOW TAGS IN SCHEMA avenoirel_dev.governance` |
| 04_governance_preprod_prod | PROD_ROLE | governance schema, policy and tag in preprod and prod | `SHOW MASKING POLICIES IN ACCOUNT` |
| 06_userland_schemas | DEV_ROLE | sandbox schema avenoirel_dev.dev_sachin | `SHOW SCHEMAS LIKE 'DEV_SACHIN' IN DATABASE avenoirel_dev` |

Check:
- `dbt debug --project-dir dags/dbt --profiles-dir dags/dbt --target dev` passes, and the same for
  `--target preprod` and `--target prod`
- Script 02 creates a masking policy. If it fails with an edition error, the account is not
  Enterprise: create a new trial (section 1).
- The smoke test (section 5) repeats all of this.

## 3. Raw data (raw-v2, and raw-v1 for a rollback)

Why: every rebuild loads the same data. There are two versions, both synthetic (Faker). Never put real
or live guest data here.

- raw-v2 (default, `RAW_VERSION=v2`): 10 CSVs in `data/raw_v2/`. They come from `scripts/generate_data_v2.py`
  with the seed in `scripts/generator_config_v2.yaml`. The same seed gives identical files on any machine,
  and `docs/raw_checksums_v2.txt` proves it. They are also published as GitHub Release `raw-v2` (asset
  `avenoirel-raw-v2.zip`).
- raw-v1 (`RAW_VERSION=v1`): the first data set, frozen. GitHub Release `raw-v1` (asset
  `avenoirel-raw-v1.zip`), a private backup and one copy outside the machine. It was made once by
  `scripts/generate_data.py` (seed 42). The generator of raw-v2 never writes into `data/raw/` or `data/clean/`.

Run (automatic): `bash scripts/rebuild_account.sh data`
- v2: generates the CSVs when `data/raw_v2/` holds fewer than 10, then runs
  `md5sum -c docs/raw_checksums_v2.txt` and `python scripts/validate_data_v2.py raw`.
- v1: downloads the zip when `data/raw/` holds fewer than 10 CSVs, then runs
  `md5sum -c docs/raw_checksums.txt`.

Run (manual alternative for v2):
`curl -fL -o raw-v2.zip https://github.com/sachin14596/avenoirel/releases/download/raw-v2/avenoirel-raw-v2.zip`
`python -m zipfile -e raw-v2.zip .` then `md5sum -c docs/raw_checksums_v2.txt`
(the manual alternative for v1 is the same with `raw-v1` and `docs/raw_checksums.txt`)

Check: all 10 files say OK and the validator ends with `RESULT: PASS`. If one does not, stop: do not load.

If the data ever has to change again: make a new version (a new generator or config, a new folder), publish it
as a new release, write a new checksum file, and update this runbook and the smoke test numbers together.

Go back to raw-v1: `RAW_VERSION=v1 bash scripts/rebuild_account.sh data load clone dbt smoke`.
One thing does not come back by itself: the dbt snapshot `snap_hotel_properties` keeps the room counts of the
data that was loaded when it first ran (same property codes and the same created_at, so the timestamp strategy
sees no change). After switching the data version, drop the snapshot table in that database before the dbt
step, or restore it from the `RAW_V1_BACKUP` schema when one was made. A fresh account has no such problem.

Note: `docs/raw_checksums.txt` and `docs/raw_checksums_v2.txt` must keep LF line endings (`.gitattributes` has
`*.txt text eol=lf`), otherwise `md5sum -c` fails on Windows.

## 4. Load, clone and dbt build

Run: `bash scripts/rebuild_account.sh load clone dbt`

- load: the loader runs as DEV_ROLE into `AVENOIREL_DEV.RAW`. The runner sets role, database,
  warehouse and the schema (upper case `RAW`) itself. Dev owns the tables and PROD_ROLE reads them
  through the role hierarchy. The runner passes the data folder to the loader (`data/raw_v2` for v2, `data/raw` for v1). The loader exits with an error if a CSV is missing or a table fails.
- clone: script 05 as PROD_ROLE clones the 10 raw tables (zero copy, table by table) into preprod
  and prod.
- dbt: `dbt deps`, then `dbt build --exclude-resource-type unit_test` for dev, preprod and prod.
  It took 3.5 to 4 minutes per target with raw-v2 (measured: 3m40, 3m51, 3m32).

Expected for each target with raw-v2: `PASS=402 WARN=1 ERROR=0 SKIP=0 TOTAL=403` (the 9 unit tests are
excluded, the Elementary models are included). The runner stops if preprod or prod differ. The 1 WARN is
a known data issue: assert_nights_match_stay_dates (1,336 rows, the sold reservations among the 1,625
rows of the invalid date injection M8). assert_property_rooms_match_inventory passes because the room
types add up to the property rooms. dbt prints 5 "Masked and tagged" lines for dim_guest per target.
The raw-v1 value in the runner (371 and 373) was measured before the Elementary package was added and
has not been measured again.

Check: the smoke test (section 5) compares the raw row counts and the object counts.

## 5. Smoke test

Run: `python scripts/smoke_test.py` (or `bash scripts/rebuild_account.sh smoke`). `RAW_VERSION=v2` is the
default, `RAW_VERSION=v1` expects the raw-v1 numbers (they are in the script).
Exit code 0 and "All checks passed" means the rebuilt account is proven.

| Check | Expected |
|---|---|
| Databases | 3, retention dev 1 / preprod 7 / prod 90 |
| Warehouse | AVENOIREL_WH X-Small, auto-suspend 60, query acceleration false, monitor AVENOIREL_MONITOR |
| Roles | dev_role and analyst_role granted to prod_role, the admin user holds all 3 roles |
| Governance | mask_pii_string and data_classification in all 3 databases, owner DEV_ROLE in dev, PROD_ROLE in preprod and prod |
| Raw rows (all 3 databases) | raw-v2: properties 50, room_types 305, guests 203,234, avenir_members 85,435, reservations 812,924, folios 1,235,841, cancellations 150,622, room_availability 334,280, avenir_points_transactions 536,037, avenir_tier_history 111,671 (raw-v1: 50, 305, 45,000, 29,173, 60,300, 78,241, 14,034, 334,280, 30,343, 45,190) |
| Objects per schema (all 3) | RAW 10, STAGING 15, INTERMEDIATE 7, MARTS 12, SNAPSHOT 1, DBT_TEST__AUDIT 2 |
| dim_guest | 203,234 rows in all 3 (45,000 with raw-v1), 5 columns masked and tagged PII |
| analyst_role | 12 SELECT on the prod marts, USAGE on prod and prod.marts |
| Semantic view | analyst_role can query the prod view; the dev, preprod and prod views match the mart SQL |
| RBAC tests 1 to 4 | pass, each with a positive control |

The RBAC tests are the 3 files in `scripts/snowflake/tests/`. The smoke test runs them part by part.
The expected ERROR in test 1 (part 3B) and in test 4 (part 4C) counts as a PASS. Every part runs
with `USE SECONDARY ROLES NONE`: a user who holds all roles would otherwise carry the privileges
of all of them, and the test would prove the wrong thing.

## 6. GitHub secrets, CI and Airflow

GitHub secrets (repository settings): `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD`,
`SNOWFLAKE_WAREHOUSE`, and for `ci.yml` also `SNOWFLAKE_ROLE` and `SNOWFLAKE_DATABASE` (dev values:
`DEV_ROLE`, `AVENOIREL_DEV`) `[VERIFIED]`. `deploy.yml` writes `prod_role` and `avenoirel_prod`
itself. Never paste secret values anywhere.

Steps:
1. Update the secrets for the new account from `.env`, without typing or printing the values:
   `printf '%s' "$SNOWFLAKE_PASSWORD" | gh secret set SNOWFLAKE_PASSWORD`, and the same for the
   other names. The user name can differ per account. Check names and update times with
   `gh secret list`.
2. Re-run the `dbt_ci` check (re-run it on a pull request).
3. After the next merge to main, watch the `deploy.yml` run.
4. Airflow: the connection `snowflake_default` lives only in the Airflow metadata database, not in
   the repo, so it must be recreated for every new account. Run `astro dev start`, then run the
   commands inside the scheduler container, so the container's own `SNOWFLAKE_*` env vars fill the
   values and nothing secret is typed or printed. On a first run the delete line may say it found
   nothing, which is fine:

   ```
   C=$(docker ps --format '{{.Names}}' | grep -i scheduler | head -n 1)
   docker exec -i "$C" sh -s <<'EOS'
   airflow connections delete snowflake_default
   airflow connections add snowflake_default \
     --conn-type snowflake \
     --conn-login "$SNOWFLAKE_USER" \
     --conn-password "$SNOWFLAKE_PASSWORD" \
     --conn-schema "$SNOWFLAKE_SCHEMA" \
     --conn-extra "{\"account\": \"$SNOWFLAKE_ACCOUNT\", \"warehouse\": \"$SNOWFLAKE_WAREHOUSE\", \"database\": \"$SNOWFLAKE_DATABASE\", \"role\": \"$SNOWFLAKE_ROLE\"}"
   EOS
   ```

   Print the connection with the secrets masked. `password` AND `get_uri` must both be masked,
   because the URI contains the password. Check that the account and login are the new ones:

   ```
   docker exec "$C" airflow connections get snowflake_default -o json 2>&1 | grep -v -E "WARNING|Warning" | sed -E 's/"(password|get_uri)": *"[^"]*"/"\1": "<hidden>"/Ig' | cut -c1-400
   ```

   Then trigger the DAGs. Every run must end `success`.

## 7. If something fails

- Stop. Do not skip a step and do not retry blind. Read the exact error text.
- Every script is safe to run again after a fix.
- "Successful" is not proof. Use the SHOW output, a count or the smoke test.
- "does not exist or not authorized" is the same message for a missing object and for a missing
  privilege. Read the role named in the message first.
- Objects owned by DEV_ROLE are invisible to ACCOUNTADMIN. Run a script under the role that
  should own what it creates.
- In Snowsight, Ctrl+Enter runs only the statement at the cursor. Select the lines first.
- Always pass `--project-dir dags/dbt --profiles-dir dags/dbt` to dbt. A stale or hand-edited
  `~/.dbt/profiles.yml` can hold the wrong account or user, so its `avenoirel` profile must read
  env vars (section 0, step 7).
- `dbt_source_freshness` fails with `invalid identifier '_LOADED_AT'`: the raw tables have no load
  timestamp. The loader stamps it (`stamp_loaded_at`), so reload the raw tables. Never add the
  column by hand.
- Never print an Airflow connection unmasked: `get_uri` contains the password.
- Schema names in `.env` for the loader are upper case (`RAW`).

## 8. Notes from the first real migration (December 2026)

The kit was run on a real new account for the first time. It worked, and it exposed three gaps that
are now closed.

What ran, in order: trial signup, scripts 00 to 06, raw data download and checksums, load, clone,
`dbt build` on dev, preprod and prod, the smoke test, the GitHub secrets, CI, a deploy to the new
prod, and the Airflow connection with a run of each DAG.

Result: the smoke test passed, `dbt build` passed on all three targets, `dbt_ci` and `deploy.yml`
were green, and all three DAGs ended `success`.

Facts worth knowing:
- The trial gave 400 USD of credit for 30 days. The 20 credit resource monitor from script 00 was
  kept. The next move is due when the trial ends.
- The user name can differ per account. Check it at signup, then use it in `.env`, the GitHub
  secrets and the Airflow connection.

The three gaps, now closed:
1. `_LOADED_AT`. The loader never created this column, it had once been added by hand. On a rebuilt
   account source freshness failed with an invalid identifier. Now the loader stamps the column
   after each load, the freshness thresholds are warn after 24 hours and error after 3650 days
   (the data is static), and the smoke test checks the column on all raw tables and runs
   `dbt source freshness` on all three targets.
2. The default dbt profile. `~/.dbt/profiles.yml` still held the old account. Its `avenoirel`
   profile now reads env vars (section 0, step 7).
3. The Airflow connection. It lived only in the Airflow database and was written down nowhere.
   Section 6, step 4 now has the commands.

Rule behind all three: a fix made by hand in a console or a tool is a hidden dependency. Put it in
a script or in this runbook, and make the smoke test check it.

## 9. AI layer (Phase 6, optional)

The AI layer is a local documentation assistant. It answers questions about the dbt project from the project's own documents (dbt manifest and catalog, phase docs, README, seed files). It does not read Snowflake data, and the Snowflake rebuild does not need it, so the runner does NOT run it by default.

What it needs on a new machine:

- The local venv (section 0) and a finished dbt build (section 4). The step runs `dbt docs generate`, which reads the warehouse columns, so the Snowflake connection must work.
- The packages in `requirements-ai.txt` (the runner step installs them).
- Ollama, and the generator model named in `ai/corpus.yaml` under `generation` (now `llama3.1:8b`, about 4.9 GB). No paid API key is used: `ANTHROPIC_API_KEY` can stay empty.
- Internet on the first run only: Ollama downloads the model, and sentence-transformers downloads the embedding model `all-MiniLM-L6-v2` from HuggingFace (public, no token).
- Hardware it was tested on: 31.9 GB RAM, NVIDIA GTX 1050 Ti. An answer took about 7 to 26 seconds there. The smaller `llama3.2:3b` was also installed as an option, its answer quality was not evaluated.

### 9.1 Install and start Ollama

1. Windows: `winget install Ollama.Ollama` (package id not re-checked), or the installer from ollama.com. Other systems: ollama.com/download.
2. Ollama then runs in the background. If it does not, open a second terminal and run `ollama serve`.
3. Check: `ollama --version` (tested with 0.40.21) and `curl -s http://localhost:11434/api/version` (prints the version as JSON).

### 9.2 One command

Run it after the default run (`data sql load clone dbt smoke`) has finished:

```bash
source activate.sh
bash scripts/rebuild_account.sh ai
```

The step stops at the first failure. It does, in order: (1) checks that Ollama is installed and running, (2) pulls the model if it is missing, (3) installs `requirements-ai.txt`, (4) runs `dbt docs generate` on dev (writes `manifest.json` and `catalog.json` to `dags/dbt/target/`, which is gitignored), (5) builds the index in `chroma_db/` (gitignored, rebuildable), (6) reloads the index in a new process and compares it with the documents (`python ai/build_index.py --check`).

Expected end: a line `RESULT: PASS`, then `Finished steps: ai`. On 2026-12-19 the index held 397 chunks of 384 numbers each. The chunk count changes when the corpus changes.

### 9.3 By hand, without the runner

1. Section 0 for the venv, then `pip install -r requirements-ai.txt`.
2. Install Ollama (9.1), then `ollama pull llama3.1:8b`.
3. `dbt docs generate --project-dir dags/dbt --profiles-dir dags/dbt`. Do it again whenever models or YAML change, because the artifacts are gitignored.
4. `python ai/build_index.py`, then `python ai/build_index.py --check` (must end with `RESULT: PASS`).
5. Optional end-to-end check, about 5 minutes: `python ai/evaluate.py <a new output file name under ai/eval/>`. It puts the ten test questions through retrieval and the generator. A person must read the answers. On 2026-12-19, 6 of 10 were correct by meaning, so the Blueprint gate of 8 of 10 was not met (Step 6.12). Do not commit that output file.

### 9.4 If something fails

- "Ollama is not running": start it (9.1) and run the step again. It listens on port 11434.
- "Failed to send telemetry event ... capture() takes 1 positional argument but 3 were given": the installed posthog is too new for chromadb 0.5.20. The pin in `requirements-ai.txt` (posthog 5.4.0) fixes it. The message was only noise, the index check still passed.
- Answers miss a new model or column: the manifest is older than the models. Run `dbt docs generate` again, then rebuild the index.
- The first run is slow: the embedding model and the Ollama model download once.
- HuggingFace warnings about symlinks or `hf_xet` on Windows are harmless.
- To start over, delete the folder `chroma_db/` and run the step again. The index holds nothing that cannot be rebuilt.
