#!/bin/bash
# Monthly restore test (VG-243): recover postgres-ember-dominion from the
# backups into a throwaway cluster, run a smoke query, delete the cluster.
# Success: one log line. Failure: a Sentry event (no Cron slot needed).
set -euo pipefail
NS=games
NAME=ember-restore-test
POD="${NAME}-1"

sentry() {
  [ -n "${SENTRY_DSN:-}" ] || return 0
  local key="${SENTRY_DSN#https://}"; key="${key%%@*}"
  local rest="${SENTRY_DSN#*@}"; local host="${rest%%/*}"; local project="${rest##*/}"
  printf '{}\n{"type":"event"}\n{"level":"error","logger":"restore-test","platform":"other","environment":"production","tags":{"job":"ember-restore-test"},"message":{"formatted":"Ember restore test failed: %s"}}\n' "$1" |
    curl -sS -m 20 -X POST "https://${host}/api/${project}/envelope/" \
      -H "X-Sentry-Auth: Sentry sentry_version=7, sentry_key=${key}, sentry_client=restore-test/1" \
      -H 'Content-Type: application/x-sentry-envelope' --data-binary @- >/dev/null || true
}
fail() { echo "FAIL: $1"; sentry "$1"; exit 1; }
cleanup() { kubectl -n "$NS" delete cluster "$NAME" --ignore-not-found --wait=false >/dev/null || true; }

# A leftover from a crashed run would make this run pass on old data
kubectl -n "$NS" delete cluster "$NAME" --ignore-not-found --wait=true --timeout=10m ||
  fail "cannot delete the old test cluster"
trap cleanup EXIT

t0=$(date +%s)
kubectl apply -f /config/cluster.yaml || fail "cannot create the test cluster"
kubectl -n "$NS" wait "cluster/$NAME" --for=condition=Ready --timeout=50m \
  || fail "test cluster not Ready within 50 min"
t1=$(date +%s)

q() { kubectl -n "$NS" exec "$POD" -c postgres -- psql -d ember -At -v ON_ERROR_STOP=1 -c "$1"; }
migrations=$(q "SELECT count(*) FROM _sqlx_migrations WHERE success") || fail "no _sqlx_migrations"
accounts=$(q "SELECT count(*) FROM account") || fail "no account table"
identities=$(q "SELECT count(*) FROM common.identity") || fail "no common.identity table"
# The newest write we can see: how much a restore would lose (upper bound)
last_seen=$(q "SELECT coalesce(max(last_seen_at)::text, 'none') FROM account") || true

[ "$migrations" -gt 0 ] || fail "0 migrations in the restored database"
[ "$accounts" -gt 0 ] || fail "0 accounts in the restored database"
[ "$identities" -gt 0 ] || fail "0 identities in the restored database"

echo "OK restore=$((t1 - t0))s migrations=${migrations} accounts=${accounts} identities=${identities} last_seen=${last_seen}"
