#!/usr/bin/env bash
# Starts the orders binary, checks which store it uses, then creates an order and reads it back.
# Called by workflows/test-matrix.yml after go test; DATABASE_URL picks the store.
# Author: Animesh Kumar Dubey
#
#   smoke.sh <orders binary> <expected store: memory|postgres>
set -euo pipefail

bin="${1:?usage: smoke.sh <orders binary> <memory|postgres>}"
want="${2:?usage: smoke.sh <orders binary> <memory|postgres>}"
port="${PORT:-18080}"
base="http://127.0.0.1:$port"
log="$(mktemp)"

PORT="$port" "$bin" >"$log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; rm -f "$log"' EXIT

for _ in $(seq 1 50); do
  curl -fsS "$base/healthz/ready" >/dev/null 2>&1 && break
  sleep 0.2
done
if ! curl -fsS "$base/healthz/ready" >/dev/null; then
  echo "smoke: the service never became ready; its log:" >&2
  cat "$log" >&2
  exit 1
fi

store="$(curl -fsS "$base/version" | grep -o '"store":"[a-z]*"' | cut -d'"' -f4)"
if [ "$store" != "$want" ]; then
  echo "smoke: store is $store, expected $want (check DATABASE_URL)" >&2
  exit 1
fi

created="$(curl -fsS -X POST -H 'Content-Type: application/json' -d '{"item":"smoke-test","quantity":2}' "$base/orders")"
id="$(printf '%s' "$created" | grep -o '"id":[0-9]*' | cut -d: -f2)"
# Not "curl | grep -q": grep stops at the first match, and with pipefail curl's broken pipe would fail the step.
[[ "$(curl -fsS "$base/orders/$id")" == *'"item":"smoke-test"'* ]]
echo "smoke: store=$store, order $id created and read back"
