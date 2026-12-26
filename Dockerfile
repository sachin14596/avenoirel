FROM astrocrpublic.azurecr.io/runtime:3.0-6
# Cosmos runs dbt deps and dbt ls while Airflow parses a DAG file.
# The default 30 second import timeout is too short for this project.
ENV AIRFLOW__CORE__DAGBAG_IMPORT_TIMEOUT=180
ENV AIRFLOW__DAG_PROCESSOR__DAG_FILE_PROCESSOR_TIMEOUT=200
