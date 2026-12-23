#!/bin/bash
# İlk açılışta çalışır: Infina'yı temsil eden kaynak DB, CDC kullanıcısı, Airflow DB.
set -e
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres \
  -v cdc="$CDC_PASSWORD" -v src="$SOURCE_PASSWORD" -v af="$AIRFLOW_DB_PASSWORD" <<'SQL'
CREATE ROLE source LOGIN PASSWORD :'src';
CREATE ROLE debezium LOGIN REPLICATION PASSWORD :'cdc';
CREATE ROLE airflow LOGIN PASSWORD :'af';
CREATE DATABASE infina OWNER source;
CREATE DATABASE airflow OWNER airflow;
SQL
