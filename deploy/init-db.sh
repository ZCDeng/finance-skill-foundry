#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --file=/migrations/001_workspace.sql
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv password FOUNDRY_DB_PASSWORD
CREATE ROLE foundry_app LOGIN PASSWORD :'password' NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO foundry_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON foundry_records, foundry_sequences TO foundry_app;
GRANT SELECT, INSERT ON foundry_events TO foundry_app;
SQL
