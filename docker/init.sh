#!/bin/sh
# Runs once, when the database volume is empty. The application role owns its database and nothing else.
set -eu
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -v pw="$ATLAS_DB_APP_PASSWORD" <<'SQL'
create role atlas login password :'pw' nosuperuser nocreatedb nocreaterole;
create database atlas owner atlas;
SQL
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d atlas -c "create extension if not exists postgis; create extension if not exists pg_trgm; revoke all on schema public from public; grant all on schema public to atlas;"
