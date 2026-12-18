#!/bin/sh
# Applies every *.sql file in $MIGRATIONS_DIR once, in name order, each in its own transaction,
# and records it in schema_migrations. Runs as a Helm pre-install/pre-upgrade hook (and in the tests).
# Author: Animesh Kumar Dubey
#
# Connection settings come from the standard libpq variables: PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE.
set -eu

dir="${MIGRATIONS_DIR:-/migrations}"

tries=0
until pg_isready -q; do
  tries=$((tries + 1))
  if [ "$tries" -ge 60 ]; then
    echo "database ${PGHOST:-local}:${PGPORT:-5432} not ready after 120 s" >&2
    exit 1
  fi
  sleep 2
done

psql -v ON_ERROR_STOP=1 -q -c \
  "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"

applied=0
present=0
for file in "$dir"/*.sql; do
  [ -e "$file" ] || continue
  version=$(basename "$file" .sql)
  case "$version" in
    *[!A-Za-z0-9_]*) echo "refusing migration name '$version' (letters, digits and _ only)" >&2; exit 1 ;;
  esac
  if [ "$(psql -tAq -c "SELECT 1 FROM schema_migrations WHERE version = '$version'")" = "1" ]; then
    present=$((present + 1))
    continue
  fi
  # One transaction for the file and its bookkeeping row: either both happen or neither does.
  psql -v ON_ERROR_STOP=1 -q --single-transaction -f "$file" \
    -c "INSERT INTO schema_migrations (version) VALUES ('$version')"
  echo "applied $version"
  applied=$((applied + 1))
done

echo "migrations: $applied applied, $present already present"
