# AVENOIREL

**A hotel-group analytics platform on Snowflake, dbt Core, Airflow and GitHub Actions: from messy raw bookings to trusted, governed KPIs (RevPAR, ADR, occupancy).**

AVENOIREL is built on the structure of OPERA Cloud, the hotel property management system (PMS) used at the front desk. It models 812,924 synthetic reservations, 1,235,841 folios and a loyalty programme through a tested, layered dbt project. Releases are gated by CI, pipelines run on Airflow with Cosmos, and guest personal data is masked by role. Everything is rebuildable from code and a fixed, checksummed data set. The results are shown in a two page Tableau dashboard.

> All data is synthetic. No real guest, property or booking data is used anywhere in this repository. This is an independent hotel data platform, built to production standards.

---

## Dashboard

A two page Tableau dashboard on the prod marts, connected live to Snowflake as `ANALYST_ROLE`. The KPI totals match Snowflake query results for all three years.

**Group Performance:** how much did the group earn, and where did it come from?

![Group Performance dashboard, 2024: revenue, RevPAR, ADR, occupancy, monthly trend, brands and countries](docs/images/avenoirel_group_performance_2024.png)

**Bookings:** where do the bookings come from, and do they hold?

![Bookings dashboard, 2024: direct share, cancellation rate, average stay, channels and lead time](docs/images/avenoirel_bookings_2024.png)

| KPI | 2022 | 2023 | 2024 |
|---|---|---|---|
| Room revenue (EUR) | 47.7M | 56.1M | 59.7M |
| RevPAR (EUR) | 74.61 | 87.70 | 93.16 |
| ADR (EUR) | 120.42 | 133.08 | 138.23 |
| Occupancy | 61.96% | 65.90% | 67.40% |

The patterns come from the data generator, so they are not market findings. What each number shows, what it hides and which KPIs are missing is in [`docs/tableau_dashboard.md`](docs/tableau_dashboard.md).

---

## Contents

1. [Project status](#project-status)
2. [Tech stack](#tech-stack)
3. [Architecture](#architecture)
4. [Data model](#data-model)
5. [KPIs and business rules](#kpis-and-business-rules)
6. [Semantic layer](#semantic-layer)
7. [Data quality and testing](#data-quality-and-testing)
8. [Orchestration](#orchestration)
9. [CI/CD](#cicd)
10. [Governance and security](#governance-and-security)
11. [Key design decisions](#key-design-decisions)
12. [Repository layout](#repository-layout)
13. [How to run it](#how-to-run-it)
14. [Known limitations](#known-limitations)
15. [Possible next steps](#possible-next-steps)

---

## Project status

| Phase | What it adds | Status |
|---|---|---|
| 0 Foundation | Snowflake setup, synthetic raw data, loader, three environments | Built |
| 1 Staging | 10 staging views and 5 seeds | Built |
| 2 Intermediate | 7 business-logic views, revenue per property per day | Built |
| 3 Marts | Fact and dimension marts, SCD Type 2 property history | Built |
| 4 Orchestration | 3 Airflow DAGs with Cosmos, CI and deploy workflows | Built |
| 4.5 Hardening | Data contracts, unit tests, reconciliation tests, protected `main` | Built |
| 5 Governance and Security | Role hierarchy, dynamic masking, classification tags, RBAC tests, rebuild kit | Built |
| 6 AI Layer | RAG assistant over the dbt metadata and documentation (ChromaDB, local Ollama model) | Built, accuracy gate not met |
| 7 Semantic Layer | Semantic view over the marts with 7 governed metrics | Built, natural language not connected |
| 8 Polish and Portfolio | Larger data set with a data validator, exact decimals for money, blocking SQL lint, Elementary observability, one definition of direct booking | Built |
| Dashboard | Two page Tableau dashboard on the prod marts, shown as images | Built |

Each phase has a write-up in [`phases/`](phases/) covering what was built, why, the trade-offs, and the challenges met on the way.

---

## Tech stack

| Area | Tool and version |
|---|---|
| Warehouse | Snowflake Enterprise, AWS Frankfurt |
| Transformation | dbt Core (1.8.8 locally, 1.9.5 in CI) with `dbt_utils` 1.4.1 |
| Orchestration | Airflow 3 on Astro Runtime 3.0-6, Astronomer Cosmos 1.16.0 |
| CI/CD | GitHub Actions, SQLFluff 3.3.1, pre-commit |
| Observability | Elementary 0.26.1 |
| Semantic layer | Snowflake semantic view, built with `dbt_semantic_view` 1.0.6 |
| AI assistant | ChromaDB 0.5.20, sentence-transformers 3.3.1, Ollama with `llama3.1:8b` |
| Dashboard | Tableau Desktop Free Edition, live connection to Snowflake |
| Scripts | Python 3.12, Bash |

---

## Architecture

### Data flow

```mermaid
flowchart TB
    subgraph SRC["1. Source and load"]
        GEN["Python generator<br/>fixed seed, 99 rules validated"] --> CSV["10 CSV files<br/>MD5 verified"]
        CSV --> LOAD["Python loader<br/>stamps _LOADED_AT in UTC"]
    end

    subgraph SF["2. Snowflake: the same layers in dev, preprod and prod"]
        RAW["RAW<br/>10 tables"] --> STG["STAGING<br/>10 views and 5 seeds"]
        STG --> INT["INTERMEDIATE<br/>7 views, business logic"]
        STG --> SNAP["SNAPSHOT<br/>snap_hotel_properties, SCD Type 2"]
        INT --> MART["MARTS<br/>12 tables, contracts on 7"]
        SNAP --> MART
        GOV["GOVERNANCE<br/>masking policy and tag"] -.->|"post-hook masks PII"| MART
        MART --> SEM["SEMANTIC<br/>1 semantic view, 7 KPIs"]
        MART -.->|"test and run results"| ELE["ELEMENTARY<br/>observability tables"]
    end

    LOAD --> RAW
    MART --> ANA["ANALYST_ROLE in prod<br/>marts with PII masked,<br/>and the semantic view"]
    SEM --> ANA
    ANA --> BI["Tableau dashboard<br/>2 pages, live connection"]
    ELE --> REP["Elementary HTML report"]
    DOCS["dbt metadata and docs"] --> AI["RAG assistant<br/>ChromaDB and local Ollama"]
```

Airflow and GitHub Actions build these layers. Their flow is in the next diagram.

### Environments and delivery

```mermaid
flowchart LR
    PR["Pull request"] --> CI["ci.yml, check dbt_ci<br/>blocking SQL lint, parse, unit tests<br/>Slim CI: state:modified+"]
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

Ten raw tables, built from a fixed set of CSV files. Column names are in [`docs/schema_lock.md`](docs/schema_lock.md) and business meaning is in [`docs/raw_tables_reference.md`](docs/raw_tables_reference.md).

| Raw table | Rows | What it holds |
|---|---|---|
| `properties` | 50 | Hotel master data |
| `room_types` | 305 | Room types per property |
| `guests` | 203,234 | Guest profiles (contains personal data) |
| `reservations` | 812,924 | Bookings with status, dates and channel |
| `folios` | 1,235,841 | Charges per reservation |
| `cancellations` | 150,622 | Cancelled and no-show bookings with reasons |
| `room_availability` | 334,280 | Daily inventory per property and room type |
| `avenir_members` | 85,435 | Loyalty members |
| `avenir_points_transactions` | 536,037 | Loyalty points earned, status and reward points |
| `avenir_tier_history` | 111,671 | Loyalty tier changes over time |

The data is deliberately messy: duplicate reservations, test records, nights that disagree with stay dates, and negative availability. Each issue carries a ground-truth flag so that tests can prove it was handled.

**The data follows hotel logic.** 1,774 rooms in 50 hotels. Every stay is allocated against the real room inventory (out of order rooms first), so no property night is above 100% occupancy. Prices are set by brand, room type, season, weekday, rate flexibility and channel, and every status follows the as-of date 2024-12-31. A validator (`scripts/validate_data.py`) checks 99 rules on the clean data (0 violations) and 108 on the raw data, where only the injected messiness may break a rule and the injected counts must be exact.

Group results from the prod marts:

| Year | Occupancy | ADR | RevPAR |
|---|---|---|---|
| 2022 | 62.0% | EUR 120.42 | EUR 74.61 |
| 2023 | 65.9% | EUR 133.08 | EUR 87.70 |
| 2024 | 67.4% | EUR 138.23 | EUR 93.16 |

**dbt layers** (30 models in total, plus 5 seeds and 1 snapshot)

| Layer | Objects | Purpose |
|---|---|---|
| Staging | 10 views, 5 seeds | One view per raw table: rename, cast, standardise |
| Intermediate | 7 views | Business logic: revenue per property per day, cancellation signals, stay length, loyalty tier movement, channel enrichment, payment reconciliation |
| Marts | 12 tables | Analyst-facing facts and dimensions |
| Semantic | 1 semantic view | One governed definition of each KPI |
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
| Cancellation rate | Cancelled bookings divided by all bookings | No-shows are not counted as cancelled |
| Direct booking ratio | Bookings with no travel agent divided by all bookings | A booking is direct when no third party commission is due |
| Loyalty tier distribution | Members counted by their latest tier | Each member is counted once |

Rules that affect every number:

- **Sold stays** are `CHECKED_IN`, `CHECKED_OUT` and `NO_SHOW`. Duplicate reservations and test records are excluded.
- **Room revenue** comes from each stay's room folio, spread evenly over its nights.
- **Available rooms** are summed over room types as total rooms minus out-of-order rooms, taken from the availability calendar. The property master room count is not used for KPIs.
- **Occupancy above 1** at property level is treated as an error.
- **Direct booking** has one definition in every model, the source flag. A test compares the two marts that show it, because they once disagreed (26% against 55%).

---

## Semantic layer

`sem_hotel_performance` is a Snowflake semantic view, built as a dbt model on top of the marts. It defines the seven KPIs above once, so every tool that reads it gets the same number. `ANALYST_ROLE` can read the prod view, and it exposes no guest personal data.

```sql
SELECT brand_name, revpar
FROM SEMANTIC_VIEW(
    avenoirel_prod.semantic.sem_hotel_performance
    DIMENSIONS hotels.brand_name
    METRICS daily.revpar
    WHERE daily.stay_year = 2023
);
```

Seven comparisons against SQL on the marts and five business questions are checked by the scripts in [`semantic_eval/`](semantic_eval/). The answers are in [`semantic_eval/demo_results.md`](semantic_eval/demo_results.md).

---

## Data quality and testing

Tests are treated as features. When one fails, the first question is whether the data or the expectation is wrong.

| Check | Count | Where |
|---|---|---|
| Generic data tests (for example `unique`, `not_null` and range checks) | 333 | `schema.yml` files |
| Unit tests on KPI formulas | 9 | `models/intermediate/*_unit_tests.yml` |
| Singular tests | 5 | `dags/dbt/tests/` |
| Model contracts enforced | 7 marts | `schema.yml` |
| Source freshness | 10 sources | `sources.yml` |

Four singular tests reconcile the models with the source: sold room nights, room revenue (tolerance EUR 1), nights against stay dates, and property room counts against inventory. The fifth checks that a booking has the same direct flag in every mart. The nights test is set to warn, because it surfaces a data issue that is injected on purpose (1,336 stays with mismatched nights). The unit tests caught 3 bugs in the revenue KPIs that the data tests had missed. On the current data the old logic gives a room revenue of EUR 2,622M, the corrected logic gives EUR 163M. The story is in [`phases/Phase_4.5.md`](phases/Phase_4.5.md).

A full build of one environment runs 404 nodes and is expected to end with `PASS=403 WARN=1 ERROR=0`: 30 project models, 5 seeds, 1 snapshot, 338 data tests and 30 Elementary models. Unit tests run in CI and are excluded from the deploy build.

**Observability.** Elementary stores every model run and test result in its own schema, and its report tool turns them into an HTML page. Failing rows are never copied into its tables, because they could hold guest data.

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
| `ci.yml` (check `dbt_ci`) | Pull request to `main` | `dbt deps`, blocking SQLFluff lint, `dbt parse`, then Slim CI on dev: only changed models and what depends on them, with their tests and unit tests (`state:modified+` and `--defer`, full build when no manifest exists) |
| `deploy.yml` | Push to `main` | Full `dbt build` into prod as `PROD_ROLE`, `dbt docs generate`, uploads the `prod-manifest` artifact that Slim CI compares against |

`main` is protected by a ruleset: changes need a pull request, the `dbt_ci` check must pass, and force pushes and deletions are blocked. Pre-commit hooks lint SQL with the dbt templater before a commit is made.

---

## Governance and security

**Role hierarchy.** `PROD_ROLE` holds `DEV_ROLE` and `ANALYST_ROLE`.

| Role | Can do |
|---|---|
| `DEV_ROLE` | Full access to `avenoirel_dev`. No access to preprod or prod. |
| `PROD_ROLE` | Owns preprod and prod. Builds and deploys. |
| `ANALYST_ROLE` | `SELECT` on the 12 prod marts and the prod semantic view. No access to raw. |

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
| Fixed raw data | Every rebuild starts from the same 10 files, generated from a fixed seed and verified by checksum. |
| Numbered, idempotent SQL scripts for all Snowflake setup | A new account is rebuilt from code, not by hand in a console. |
| Money as exact decimals | Source amounts are cast to `NUMBER(18,2)` in staging. Room revenue per night is `NUMBER(18,6)`, so splitting a stay over its nights does not drift from the folio total. |
| One definition of direct booking | Every model passes through the source flag. No model works it out again from the rate channel. |
| No KPI logic in the dashboard | Joins and rules stay in dbt. Tableau only adds up and divides, so two reports cannot show two different RevPARs. |
| Semantic view as a dbt model | KPI definitions are versioned, reviewed and deployed like every other model. |

A lesson that shaped the rebuild kit: a column that had once been added by hand became a hidden dependency of the pipeline and broke the first rebuild. Everything the pipeline needs is now created by a script and checked by a smoke test.

---

## Repository layout

```
.
├── dags/
│   ├── revenue_hotel_daily.py, loyalty_tier_weekly.py, ops_bookings_hourly.py
│   └── dbt/                    dbt project: models, seeds, snapshots, macros, tests
│       ├── models/             staging, intermediate, marts, semantic
│       ├── tests/              singular tests
│       └── profiles.yml.example
├── scripts/
│   ├── generate_data.py        synthetic data generator (settings in generator_config.yaml)
│   ├── validate_data.py        hotel rules: 99 on the clean data, 108 on the raw data
│   ├── profile_data.py         occupancy, ADR and RevPAR by year, quarter, brand, country
│   ├── load_to_snowflake.py    loads the CSVs into raw and stamps _LOADED_AT
│   ├── snowflake/              numbered SQL scripts 00 to 06 and tests/ (RBAC tests)
│   ├── rebuild_account.sh      one command to rebuild a Snowflake account
│   ├── run_sql.py              runs the numbered scripts through the connector
│   └── smoke_test.py           checks a freshly built account end to end
├── ai/                         RAG assistant: indexing, hybrid search, answers, evaluation
│   └── eval/                   raw answers and grades of the test questions
├── semantic_eval/              semantic view checks, ground truth and demo queries
├── docs/                       schema lock, conventions, table reference, rebuild runbook, checksums, dashboard and images/
├── phases/                     one write-up per phase
├── .github/workflows/          ci.yml and deploy.yml
├── .pre-commit-config.yaml     sqlfluff with the dbt templater, dbt checks
├── activate.sh                 loads the virtual environment and .env (Windows Git Bash)
├── Dockerfile                  Astro Runtime image and Airflow settings
├── requirements.txt            CI and Astro dependencies
├── requirements-ai.txt         optional AI layer dependencies
├── requirements-edr.txt        optional Elementary report tool, in its own environment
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

The runner executes these steps in order and stops at the first failure: `data` (generates the CSVs when they are missing, verifies the checksums and runs the validator), `sql` (scripts 00 to 06), `load`, `clone`, `dbt` (build on dev, preprod and prod) and `smoke`. You can run a single step, for example `bash scripts/rebuild_account.sh smoke`. The full procedure is in [`docs/rebuild_runbook.md`](docs/rebuild_runbook.md).

**4. Work with dbt directly**

```bash
dbt build --project-dir dags/dbt --profiles-dir dags/dbt --target dev
```

**5. Start Airflow locally**

```bash
astro dev start
```

The command prints the address of the UI, the port can differ per machine. The `snowflake_default` connection lives in the Airflow metadata database, and the runbook explains how to recreate it.

**6. Optional: AI layer**

The documentation assistant needs Ollama with the `llama3.1:8b` model and `requirements-ai.txt`. It is not part of the default rebuild. The steps are in section 9 of [`docs/rebuild_runbook.md`](docs/rebuild_runbook.md).

**7. Optional: Elementary report**

The report tool needs its own virtual environment, because it brings a newer dbt version. The commands are at the top of [`requirements-edr.txt`](requirements-edr.txt).

---

## Known limitations

Each limitation is a known trade-off, with what would change in production.

**Data**

- **All data is synthetic.** The generator follows the structure of OPERA Cloud and the kind of messiness seen at a front desk. Business impact is shown through correctness and governance, not real revenue.
- **No ingestion layer.** CSV files are loaded straight into raw. In production the data would arrive through the PMS integration API and an ingestion tool or an event stream. The dbt layers would keep the same raw contract.
- **Guest data gaps are random.** Missing phones, addresses and dummy emails are not linked to the booking channel, so OTA and direct guests cannot be compared on data quality.
- **Duplicates and test records are excluded through ground-truth flags.** Production would need detection logic.
- **No profit KPI.** GOPPAR needs cost data, which the source does not have. The dashboard shows revenue performance, not profit.
- **Payment reconciliation is approximate.** `int_booking_payment_reconciliation` compares all folio charges with the room cost, so bookings with extras show a difference.

**Platform**

- **Snowflake runs on a trial account.** CI, deploy and the Airflow runs need a live account. The rebuild kit has already been used for one real move to a new account.
- **Airflow runs locally, on the dev target.** The managed Astronomer deployment and its approval gate are paid, so they are documented but not built.
- **Preprod is built by hand** with the runner. It is not part of CI or deploy.
- **The dashboard is shown as images only.** The free Tableau licence does not allow sharing the workbook.
- **dbt versions differ**: 1.8.8 locally and 1.9.5 in CI.
- **Intermediate models are views** in every environment.

**Security**

- **`member_number` is not masked.** It is a join key in the loyalty marts and an indirect identifier.
- **Masking is attached just after a table is built.** For a few seconds of a rebuild the new `dim_guest` table may have no policy. This is reasoned, not tested.
- **`PROD_ROLE` is broad.** It has all privileges on preprod and prod.

**AI and semantic layer**

- **The AI assistant did not reach its accuracy gate.** 6 of 10 test questions were answered fully right, the target was 8. Causes and fixes tried are in [`phases/Phase_6.md`](phases/Phase_6.md).
- **The assistant uses a local 8B model.** It answers questions about the dbt metadata and documentation, not about the rows in the marts.
- **The semantic view has no natural language service.** The trial account does not allow the AI functions. Details are in [`phases/Phase_7.md`](phases/Phase_7.md).

---

## Possible next steps

- Connect a natural language service to the semantic view, on an account that allows it.
- Improve the ranking of the AI assistant and measure it again with a new question set.
- Add total revenue per available room (TRevPAR), using the food and other revenue already in the folios.
- Align the local and CI dbt versions, and build preprod in the deploy workflow.
