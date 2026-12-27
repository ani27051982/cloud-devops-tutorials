#!/usr/bin/env bash
# Checks that the orders service really uses PostgreSQL: an order created before a restart is there after it.
# Called by workflows/integration-db.yml; the integration test runs it against a container started the same way.
# Author: Animesh Kumar Dubey
#
#   DATABASE_URL=postgres://... db-smoke.sh <orders binary>
#   PG_CONTAINER=<id>   optional: also count the rows with psql inside the service container
set -euo pipefail

bin="${1:?usage: db-smoke.sh <orders binary>}"
: "${DATABASE_URL:?DATABASE_URL must point at the PostgreSQL service}"
port="${PORT:-18080}"
base="http://127.0.0.1:$port"
log="$(mktemp)"
pid=""

start() {
  PORT="$port" "$bin" >>"$log" 2>&1 &
  pid=$!
  for _ in $(seq 1 75); do
    curl -fsS "$base/healthz/ready" >/dev/null 2>&1 && return 0
    sleep 0.2
  done
  echo "db-smoke: the service never became ready; its log:" >&2
  cat "$log" >&2
  return 1
}

stop() {
  if [ -n "$pid" ]; then
    kill -TERM "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    pid=""
  fi
}
trap 'stop; rm -f "$log"' EXIT

start
store="$(curl -fsS "$base/version" | grep -o '"store":"[a-z]*"' | cut -d'"' -f4)"
if [ "$store" != postgres ]; then
  echo "db-smoke: store is $store, expected postgres (is DATABASE_URL set?)" >&2
  exit 1
fi
item="db-smoke-$$"
created="$(curl -fsS -X POST -H 'Content-Type: application/json' -d "{\"item\":\"$item\",\"quantity\":3}" "$base/orders")"
id="$(printf '%s' "$created" | grep -o '"id":[0-9]*' | cut -d: -f2)"

stop
start
# Not "curl | grep -q": grep stops at the first match, and with pipefail curl's broken pipe would look like a lost order.
if [[ "$(curl -fsS "$base/orders/$id")" != *"\"item\":\"$item\""* ]]; then
  echo "db-smoke: order $id is gone after a restart" >&2
  exit 1
fi
echo "db-smoke: order $id survived a restart (store=postgres)"

if [ -n "${PG_CONTAINER:-}" ]; then
  rows="$(docker exec "$PG_CONTAINER" psql -U "${PGUSER:-orders}" -d "${PGDATABASE:-orders}" -tAc 'SELECT count(*) FROM orders')"
  echo "db-smoke: psql in the service container counts $rows order(s)"
fi
