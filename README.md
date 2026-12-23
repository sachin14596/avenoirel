# AVENOIREL

**A hotel-group analytics platform on Snowflake, dbt Core, Airflow and GitHub Actions: from messy raw bookings to trusted, governed KPIs (RevPAR, ADR, occupancy).**

AVENOIREL models 812,924 synthetic Opera PMS-style reservations, 1,235,841 folios and a loyalty programme through a tested, layered dbt project. Releases are gated by CI, pipelines run on Airflow with Cosmos, and guest personal data is masked by role. Everything is rebuildable from code and a fixed, checksummed data set.

> All data is synthetic. No real guest, property or booking data is used anywhere in this repository.

---

## Contents

1. [Project status](#project-status)
2. [Architecture](#architecture)
3. [Data model](#data-model)
4. [KPIs and business rules](#kpis-and-business-rules)
5. [Data quality and testing](#data-quality-and-testing)
6. [Orchestration](#orchestration)
7. [CI/CD](#cicd)
8. [Governance and security](#governance-and-security)
9. [Key design decisions](#key-design-decisions)
10. [Repository layout](#repository-layout)
11. [How to run it](#how-to-run-it)
12. [Known limitations](#known-limitations)
13. [Roadmap](#roadmap)

---

## Project status

| Phase | What it adds | Status |
|---|---|---|
| 0 Foundation | Snowflake setup, frozen raw data, loader, three environments | Built |
| 1 Staging | 10 staging views and 5 seeds | Built |
| 2 Intermediate | 7 business-logic views, revenue per property per day | Built |
| 3 Marts | Fact and dimension marts, SCD Type 2 property history | Built |
| 4 Orchestration | 3 Airflow DAGs with Cosmos, CI and deploy workflows | Built |
| 4.5 Hardening | Data contracts, unit tests, reconciliation tests, protected `main` | Built |
| 5 Governance and Security | Role hierarchy, dynamic masking, classification tags, RBAC tests, rebuild kit | Built |
| 6 AI Layer | RAG assistant over the dbt metadata and documentation (ChromaDB, local Ollama model) | Built, accuracy gate not met |
| 7 Semantic Layer | Semantic view over the marts with 7 governed metrics | Built, natural language not connected |
| 8 Polish and Portfolio | Elementary observability, lint as a blocking check, money as `NUMBER(18,2)` | Planned |

Each finished phase has a write-up in [`phases/`](phases/) covering what was built, why, the trade-offs, and the challenges met on the way.

---

## Architecture

### Data flow

```mermaid
flowchart TB
    subgraph SRC["1. Source and load"]
        CSV["10 CSV files<br/>raw-v2, MD5 verified"] --> LOAD["Python loader<br/>stamps _LOADED_AT in UTC"]
    end

    subgraph SF["2. Snowflake: the same layers in dev, preprod and prod"]
        RAW["RAW<br/>10 tables"] --> STG["STAGING<br/>10 views and 5 seeds"]
        STG --> INT["INTERMEDIATE<br/>7 views, business logic"]
        STG --> SNAP["SNAPSHOT<br/>snap_hotel_properties, SCD Type 2"]
        INT --> MART["MARTS<br/>12 tables, contracts on 7"]
        SNAP --> MART
        GOV["GOVERNANCE schema<br/>masking policy and tag"] -.->|"post-hook masks PII"| MART
    end

    LOAD --> RAW
    MART --> ANA["ANALYST_ROLE<br/>reads prod marts, PII masked"]
    MART -.-> AI["Phase 6: RAG assistant over dbt metadata and docs"]
    MART --> SEM["Semantic view: 7 metrics, prod read by ANALYST_ROLE"]
```

Airflow and GitHub Actions build these layers. Their flow is in the next diagram.

### Environments and delivery

```mermaid
flowchart LR
    PR["Pull request"] --> CI["ci.yml, check dbt_ci<br/>sqlfluff, parse, unit tests<br/>Slim CI: state:modified+"]
    CI --> DEVDB[("avenoirel_dev")]
    CI --> MERGE["Merge to main<br/>ruleset: PR and green dbt_ci"]
    MERGE --> DEPLOY["deploy.yml<br/>full dbt build as PROD_ROLE"]
    DEPLOY --> PRODDB[("avenoirel_prod")]
    DEPLOY --> MAN["prod-manifest artifact"]
    MAN -.->|"state for Slim CI"| CI
    AIR["Airflow with Cosmos<br/>3 DAGs on a schedule"] -->|"dbt build"| DEVDB
    DEVDB -.->|"zero-copy clone of raw"| PREDB[("avenoirel_preprod")]
    DEVDB -.->|"zero-copy clone of raw"| PRODDB
```

### How guest personal data is masked

```mermaid
flowchart LR
    A["Roles and grants<br/>script 01"] --> B["Governance objects<br/>schema, policy, tag"]
    B --> C["meta: pii: true<br/>on 5 dim_guest columns"]
    C --> D["dbt builds dim_guest"]
    D --> E["Post-hook<br/>apply_pii_masking"]
    E --> F{"Query by role"}
    F -->|"DEV_ROLE or PROD_ROLE"| G["Real values"]
    F -->|"ANALYST_ROLE"| H["Masked values"]
```

---

## Data model

Ten raw tables, built from a fixed set of CSV files (raw-v2, the default; the first data set raw-v1 stays available). Column names are in [`docs/schema_lock.md`](docs/schema_lock.md) and business meaning is in [`docs/raw_tables_reference.md`](docs/raw_tables_reference.md).

| Raw table | Rows | What it holds |
|---|---|---|
| `properties` | 50 | Hotel master data |
| `room_types` | 305 | Room types per property |
| `guests` | 203,234 | Guest profiles (contains personal data) |
| `reservations` | 812,924 | Bookings with status, dates and channel |
| `folios` | 1,235,841 | Charges per reservation |
| `cancellations` | 150,622 | Cancelled bookings and reasons |
| `room_availability` | 334,280 | Daily inventory per property and room type |
| `avenir_members` | 85,435 | Loyalty members |
| `avenir_points_transactions` | 536,037 | Loyalty points earned and redeemed |
| `avenir_tier_history` | 111,671 | Loyalty tier changes over time |

The data is deliberately messy: duplicate reservations, test records, nights that disagree with stay dates, and negative availability. Each issue carries a ground-truth flag so that tests can prove it was handled.

**raw-v2** is correct as hotel data, not only good for three KPIs. About 1,770 rooms in 50 hotels, stays are allocated against the real room inventory (out of order rooms first), no property night is above 100% occupancy, prices are set in EUR by brand, room type, season, weekday, rate flexibility and channel and then converted, and every status follows the as-of date 2024-12-31. Group occupancy is 62.1%, 66.1% and 67.5% in 2022, 2023 and 2024, ADR is EUR 120, 133 and 138. A validator (`scripts/validate_data_v2.py`) checks 99 rules on the clean data (0 violations) and 108 on the raw data, where only the injected messiness may break a rule and the injected counts must be exact. raw-v1 (60,300 reservations, 50 hotels, about 1.4% occupancy) stays reproducible with `RAW_VERSION=v1`.

**dbt layers** (29 models in total, plus 5 seeds and 1 snapshot)

| Layer | Objects | Purpose |
|---|---|---|
| Staging | 10 views, 5 seeds | One view per raw table: rename, cast, standardise |
| Intermediate | 7 views | Business logic: revenue per property per day, cancellation signals, stay length, loyalty tier movement, channel enrichment, payment reconciliation |
| Marts | 12 tables | Analyst-facing facts and dimensions |
| Snapshot | 1 | `snap_hotel_properties`, SCD Type 2 history that feeds `dim_property` |

**Marts by domain**

| Domain | Models |
|---|---|
| core | `dim_date`, `dim_hotel_brand` |
| revenue | `dim_property`, `fct_revpar_daily`, `fct_adr_daily` |
| operations | `dim_guest`, `fct_bookings`, `fct_cancellations`, `fct_occupancy_daily` |
| loyalty | `dim_loyalty_tier`, `fct_loyalty_points_earned`, `fct_tier_movements` |

---

## KPIs and business rules

| KPI | Definition | Edge case |
|---|---|---|
| Occupancy | Rooms sold divided by rooms available | `NULL` when no rooms are available |
| ADR (average daily rate) | Room revenue divided by rooms sold | `NULL` when no rooms are sold |
| RevPAR | Room revenue divided by rooms available | `NULL` when no rooms are available |
| ALOS (average length of stay) | Average nights per stay | Cancelled bookings, test records and duplicates excluded |

Rules that affect every number:

- **Sold stays** are `CHECKED_IN`, `CHECKED_OUT` and `NO_SHOW`. Duplicate reservations and test records are excluded.
- **Room revenue** comes from each stay's room folio, spread evenly over its nights.
- **Available rooms** are summed over room types as total rooms minus out-of-order rooms, taken from the availability calendar. The property master room count is not used for KPIs.
- **Occupancy above 1** at property level is treated as an error.

---

## Data quality and testing

Tests are treated as features. When one fails, the first question is whether the data or the expectation is wrong.

| Check | Count | Where |
|---|---|---|
| Generic data tests (for example `unique`, `not_null` and range checks) | 331 | `schema.yml` files |
| Unit tests on KPI formulas | 9 | `models/intermediate/*_unit_tests.yml` |
| Singular reconciliation tests | 4 | `dags/dbt/tests/` |
| Model contracts enforced | 7 marts | `schema.yml` |
| Source freshness | 10 sources | `sources.yml` |

The 4 reconciliation tests tie the models back to the source: sold room nights, room revenue (tolerance EUR 1), nights against stay dates, and property room counts against inventory. Two of them are set to warn because they surface known data issues (86 stays with mismatched nights, 45 properties whose inventory differs from the master). The unit tests caught 3 bugs in the revenue KPIs before any mart depended on them.

A full build on each environment ends with `PASS=368 WARN=2 ERROR=0`. That is 29 models, 5 seeds, 1 snapshot and 333 passing tests, plus the 2 warnings above (335 tests in total: 331 generic and 4 singular). Unit tests run in CI and are excluded from the deploy build.

---

## Orchestration

Three Airflow DAGs build the marts by domain, using Astronomer Cosmos to run dbt as Airflow tasks.

| DAG | Schedule | Builds |
|---|---|---|
| `revenue_hotel_daily` | Daily at 06:00 UTC | `tag:revenue` |
| `loyalty_tier_weekly` | Mondays at 06:00 UTC | `tag:loyalty` |
| `ops_bookings_hourly` | Hourly | `tag:operations` |

Every DAG runs a `source_freshness` task first, then a Cosmos `DbtTaskGroup` that selects its domain by tag. The dbt tasks retry 3 times with a 5 minute delay. The freshness task does not retry. DAGs run on the dev target and locally through the Astro CLI.

---

## CI/CD

| Workflow | Trigger | What it does |
|---|---|---|
| `ci.yml` (check `dbt_ci`) | Pull request to `main` | sqlfluff lint (non-blocking), `dbt deps`, `dbt parse`, unit tests, Slim CI on dev with `state:modified+` and `--defer` (full build when no manifest exists) |
| `deploy.yml` | Push to `main` | Full `dbt build` into prod as `PROD_ROLE`, `dbt docs generate`, uploads the `prod-manifest` artifact that Slim CI compares against |

`main` is protected by a ruleset: changes need a pull request, the `dbt_ci` check must pass, and force pushes and deletions are blocked. Pre-commit hooks lint SQL with the dbt templater before a commit is made.

---

## Governance and security

**Role hierarchy.** `PROD_ROLE` holds `DEV_ROLE` and `ANALYST_ROLE`.

| Role | Can do |
|---|---|
| `DEV_ROLE` | Full access to `avenoirel_dev`. No access to preprod or prod. |
| `PROD_ROLE` | Owns preprod and prod. Builds and deploys. |
| `ANALYST_ROLE` | `SELECT` on the 12 prod marts only. No access to raw. |

**Dynamic data masking.** Five personal columns in `dim_guest` (first name, last name, email, phone, address) are masked by a Snowflake masking policy that checks `IS_ROLE_IN_SESSION`. `DEV_ROLE` and `PROD_ROLE` see real values. Every other role sees `***MASKED***`. A dbt post-hook macro, `apply_pii_masking`, reads `meta: pii: true` from the YAML and attaches the policy and a `data_classification` tag on every build.

**Proven by tests.** Four RBAC tests, each with a positive control so that a failure means a missing permission and not a missing object:

1. `ANALYST_ROLE` cannot read raw.
2. `ANALYST_ROLE` sees masked guest columns.
3. `PROD_ROLE` sees real values.
4. `DEV_ROLE` cannot write to prod.

**Cost control.** One X-Small warehouse with 60 second auto-suspend and a resource monitor that notifies at 80% and suspends at 100% of its quota.

---

## Key design decisions

| Decision | Why |
|---|---|
| Contracts on marts, not staging | Analysts depend on marts. Staging is allowed to change shape. |
| Ground-truth flags drive exclusion of duplicates and test records | Makes the KPI logic provable. In production this would be detected by logic instead. |
| Role-based masking, not environment-based | The same table behaves correctly for every consumer in every environment. |
| Governance objects in their own `governance` schema | dbt rebuilds cannot touch the policy or the tag. |
| Sources read their database from `target.database` | The chosen dbt target decides both where models build and where they read. A prod build can never read dev raw. |
| Fixed raw data | Every rebuild starts from the same 10 files, generated from a fixed seed or downloaded from the release, verified by checksum. |
| Numbered, idempotent SQL scripts for all Snowflake setup | A new account is rebuilt from code, not by hand in a console. |
| Money kept as `FLOAT` | Documented trade-off. Converting to `NUMBER(18,2)` is planned for Phase 8. |

A lesson that shaped the rebuild kit: a column that had once been added by hand became a hidden dependency of the pipeline and broke the first rebuild. Everything the pipeline needs is now created by a script and checked by a smoke test.

---

## Repository layout

```
.
├── dags/
│   ├── revenue_hotel_daily.py, loyalty_tier_weekly.py, ops_bookings_hourly.py
│   └── dbt/                    dbt project: models, seeds, snapshots, macros, tests
│       ├── models/             staging, intermediate, marts
│       ├── tests/              singular reconciliation tests
│       └── profiles.yml.example
├── scripts/
│   ├── generate_data.py        synthetic data generator (used once to create raw-v1)
│   ├── validate_data.py        checks the generated data
│   ├── generate_data_v2.py     generator of raw-v2 (config in generator_config_v2.yaml)
│   ├── validate_data_v2.py     checks raw-v2: 99 rules on clean, 108 on raw data
│   ├── profile_data_v2.py      occupancy, ADR and RevPAR by year, quarter, brand, country
│   ├── load_to_snowflake.py    loads the CSVs into raw and stamps _LOADED_AT
│   ├── snowflake/              numbered SQL scripts 00 to 06 and tests/ (RBAC tests)
│   ├── rebuild_account.sh      one command to rebuild a Snowflake account
│   ├── run_sql.py              runs the numbered scripts through the connector
│   └── smoke_test.py           checks a freshly built account end to end
├── ai/                         RAG assistant: indexing, hybrid search, answers, evaluation
│   └── eval/                   raw answers and grades of the test questions
├── docs/                       schema lock, table reference, rebuild runbook, checksums
├── phases/                     one write-up per phase
├── .github/workflows/          ci.yml and deploy.yml
├── .pre-commit-config.yaml     sqlfluff with the dbt templater, dbt checks
├── activate.sh                 loads the virtual environment and .env (Windows Git Bash)
├── requirements.txt            CI and Astro dependencies
├── requirements-ai.txt          optional AI layer dependencies
└── requirements-local.txt      pinned local environment
```

---

## How to run it

You need a Snowflake account (a trial is enough), Python 3.12, Git, Docker for Airflow, and the Astro CLI.

**1. Clone and set up the environment**

```bash
git clone https://github.com/sachin14596/avenoirel.git
cd avenoirel
python -m venv .venv
source .venv/bin/activate   # Git Bash on Windows: source .venv/Scripts/activate
pip install -r requirements-local.txt
```

**2. Configure credentials.** Copy `dags/dbt/profiles.yml.example` to `dags/dbt/profiles.yml` and create a `.env` file with your Snowflake account, user, password, warehouse, database, schema and role. Both files are gitignored. Never commit them.

**3. Rebuild the whole platform**

```bash
source activate.sh          # Windows Git Bash: activates .venv and loads .env
bash scripts/rebuild_account.sh
```

On macOS or Linux, activate the virtual environment and export the variables from `.env` yourself, because `activate.sh` points at the Windows `.venv/Scripts` folder.

The runner executes these steps in order and stops at the first failure: `data` (generates the raw-v2 CSVs when they are missing, verifies the checksums and runs the validator; `RAW_VERSION=v1` downloads the frozen raw-v1 release instead), `sql` (scripts 00 to 06), `load`, `clone`, `dbt` (build on dev, preprod and prod) and `smoke`. You can run a single step, for example `bash scripts/rebuild_account.sh smoke`. The full procedure is in [`docs/rebuild_runbook.md`](docs/rebuild_runbook.md).

**4. Work with dbt directly**

```bash
dbt build --project-dir dags/dbt --profiles-dir dags/dbt --target dev
```

**5. Start Airflow locally**

```bash
astro dev start
```

The UI opens at `http://localhost:8080`. The `snowflake_default` connection lives in the Airflow metadata database, and the runbook explains how to recreate it.

**6. Optional: AI layer**

The documentation assistant needs Ollama with the `llama3.1:8b` model and `requirements-ai.txt`. It is not part of the default rebuild. The steps are in section 9 of [`docs/rebuild_runbook.md`](docs/rebuild_runbook.md).

---

## Known limitations

- Airflow runs locally. Astronomer Cloud is a paid service, so the managed deployment and its approval gate are documented but not built.
- Money columns are `FLOAT`. This is a documented trade-off.
- Intermediate models are views in every environment.
- `member_number` is not masked: it is a join key in the loyalty marts and is an indirect identifier.
- Preprod is built manually from the runner and is not part of CI or deploy.
- Observability with Elementary is not installed yet.
- The AI assistant did not reach its accuracy gate: 6 of the 10 test questions are answered fully right, the target was 8. Causes and fixes tried are in [`phases/Phase_6.md`](phases/Phase_6.md).
- The AI assistant runs on a local 8B model through Ollama. It answers questions about the dbt metadata and documentation, not about the rows in the marts.
- All data is synthetic, so business impact is shown through correctness and governance, not real revenue.
- The semantic view is not connected to a natural language service, because the trial account does not allow the AI functions. Details are in [`phases/Phase_7.md`](phases/Phase_7.md).
- Occupancy and RevPAR totals are unrealistically low, because the synthetic data has few room nights compared with the rooms available.

---

## Roadmap

**Phase 8: Polish and Portfolio.** Elementary observability, lint as a blocking CI check, money as `NUMBER(18,2)`, cleanup of old SQL style violations and a final documentation pass.
