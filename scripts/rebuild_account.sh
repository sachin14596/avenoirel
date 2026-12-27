#!/usr/bin/env bash
# AVENOIREL rebuild runner. Full story and manual steps: docs/rebuild_runbook.md
# Usage: source activate.sh && bash scripts/rebuild_account.sh [step ...]
# Steps, in this order (default: all): data sql load clone dbt smoke
#   data  : generate the 10 CSVs if missing (same seed, identical files), verify the checksums, run the validator
#   sql   : scripts 00, 01, 02, 03, 04, 06 through the connector
#   load  : load the CSVs into avenoirel_dev.raw as DEV_ROLE
#   clone : script 05, clone raw into preprod and prod
#   dbt   : dbt deps, then dbt build for dev, preprod, prod
#   smoke : scripts/smoke_test.py (state checks and the 4 RBAC tests)
#   ai    : optional, NOT in the default run: Ollama check, model pull, dbt docs generate,
#           index build and reload check (needs a finished dbt build, runbook section 9)
# Stops at the first failure.
set -euo pipefail

if [ -z "${SNOWFLAKE_ACCOUNT:-}" ]; then
  echo "Run 'source activate.sh' first (it loads .env)"
  exit 1
fi

RAW_DIR="data/raw"
# unit tests excluded, the only warning is assert_nights_match_stay_dates (injected data issue M8)
EXPECTED_BUILD="PASS=403 WARN=1 ERROR=0 SKIP=0 TOTAL=404"
DBT_ARGS="--project-dir dags/dbt --profiles-dir dags/dbt"
SQL=scripts/snowflake
DEV_ENV="SNOWFLAKE_ROLE=DEV_ROLE SNOWFLAKE_DATABASE=AVENOIREL_DEV SNOWFLAKE_WAREHOUSE=AVENOIREL_WH"

step_data() {
  if [ "$(ls "$RAW_DIR"/*.csv 2>/dev/null | wc -l)" -ne 10 ]; then
    echo "Generating the raw data (the same seed gives identical files on any machine)"
    python scripts/generate_data.py
  fi
  md5sum -c docs/raw_checksums.txt
  python scripts/validate_data.py raw
}

step_sql() {
  python scripts/run_sql.py "$SQL/00_bootstrap_account.sql" "$SQL/01_roles_and_grants.sql" \
    "$SQL/02_masking_policies.sql" "$SQL/03_classification_tags.sql" \
    "$SQL/04_governance_preprod_prod.sql" "$SQL/06_userland_schemas.sql"
}

step_load() {
  env $DEV_ENV SNOWFLAKE_SCHEMA=RAW python scripts/load_to_snowflake.py "$RAW_DIR"
}

step_clone() {
  python scripts/run_sql.py "$SQL/05_clone_raw_to_preprod_prod.sql"
}

step_dbt() {
  if [ ! -f dags/dbt/profiles.yml ]; then
    cp dags/dbt/profiles.yml.example dags/dbt/profiles.yml
  fi
  dbt deps $DBT_ARGS
  for target in dev preprod prod; do
    log="$(mktemp)"
    env $DEV_ENV dbt --no-use-colors build --target "$target" --exclude-resource-type unit_test $DBT_ARGS | tee "$log"
    echo "RESULT $target: $(grep -E 'Done\. PASS=' "$log" | tail -1)"
    if [ "$target" != "dev" ] && ! grep -q "$EXPECTED_BUILD" "$log"; then
      echo "Expected for $target: $EXPECTED_BUILD"
      exit 1
    fi
  done
}

step_smoke() {
  python scripts/smoke_test.py
}

step_ai() {
  # Optional step, not in the default run. Needs a finished dbt build (the catalog reads the warehouse).
  if ! command -v ollama >/dev/null 2>&1; then
    echo "Ollama is not installed. See docs/rebuild_runbook.md section 9 (Windows: winget install Ollama.Ollama)"
    exit 1
  fi
  if ! curl -fs http://localhost:11434/api/version >/dev/null; then
    echo "Ollama is not running. Start it (the tray app, or: ollama serve) and run this step again"
    exit 1
  fi
  model="$(python -c "import yaml; print(yaml.safe_load(open('ai/corpus.yaml'))['generation']['model'])")"
  echo "Generator model from ai/corpus.yaml: $model"
  if ! ollama list | grep "^$model" >/dev/null; then
    ollama pull "$model"
  fi
  pip install -r requirements-ai.txt
  env $DEV_ENV dbt --no-use-colors docs generate $DBT_ARGS
  python ai/build_index.py
  log="$(mktemp)"
  python ai/build_index.py --check 2>&1 | tee "$log"
  grep -q "RESULT: PASS" "$log"
}

steps=("$@")
if [ ${#steps[@]} -eq 0 ]; then
  steps=(data sql load clone dbt smoke)
fi
for s in "${steps[@]}"; do
  echo
  echo "=== step: $s ==="
  "step_$s"
done
echo
echo "Finished steps: ${steps[*]}"
