#!/bin/sh
# Runs once, when the database is first made. What each login may do is in the schema files.
set -eu
psql --set ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set app="$DB_APP_PASSWORD" --set reader="$DB_TRACE_READER_PASSWORD" <<'SQL'
CREATE ROLE deskagent_writer NOLOGIN;
CREATE ROLE deskagent_trace_reader NOLOGIN;
CREATE ROLE deskagent_app LOGIN PASSWORD :'app' IN ROLE deskagent_writer;
CREATE ROLE deskagent_reader LOGIN PASSWORD :'reader' IN ROLE deskagent_trace_reader;
SQL
