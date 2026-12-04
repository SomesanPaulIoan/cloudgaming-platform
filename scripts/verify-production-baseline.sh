#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
    echo "Usage: $0 /var/backups/cloudgaming-production-baseline.TAG" >&2
    exit 1
fi

backup=$1
root=/home/paul-ioan-somesan-rig-ai-2
v2=$root/cloudgaming-v2
live=$root/private-cloud-gaming
# The extracted packages are intentionally separated: server binaries come
# from the control-plane bundle, while client utilities come from v2.
pg_server_bin=$live/runtime/tools/usr/lib/postgresql/16/bin
pg_client_bin=$v2/runtime/tools/usr/lib/postgresql/16/bin
pg_lib=$v2/runtime/tools/usr/lib/x86_64-linux-gnu:$live/runtime/tools/usr/lib/x86_64-linux-gnu
pg_share=$live/runtime/tools/usr/share/postgresql/16
workspace=$v2/runtime/production-baseline-restore-$(date -u +%Y%m%dT%H%M%SZ)
socket=$(mktemp -d /tmp/cloudgaming-baseline-restore.XXXXXXXX)
data=$workspace/db
log=$workspace/postgres.log

if [[ ! $backup =~ ^/var/backups/cloudgaming-production-baseline\.[A-Za-z0-9._-]+$ ]]; then
    echo "Unexpected backup path." >&2
    exit 1
fi
if [[ -e $workspace ]]; then
    echo "Restore workspace already exists; preserve it for inspection." >&2
    exit 1
fi

install -d -m 0700 "$workspace"
chmod 0700 "$socket"
sudo -n cat "$backup/db/production.dump" >"$workspace/production.dump"
sudo -n cat "$backup/db/row-counts.csv" >"$workspace/expected-row-counts.csv"
chmod 0600 "$workspace/production.dump"
chmod 0600 "$workspace/expected-row-counts.csv"

LD_LIBRARY_PATH=$pg_lib "$pg_server_bin/initdb" \
    -D "$data" -L "$pg_share" --auth=trust --no-locale -E UTF8 \
    >"$workspace/initdb.log"

LD_LIBRARY_PATH=$pg_lib "$pg_server_bin/pg_ctl" -D "$data" -l "$log" \
    -o "-c listen_addresses= -k $socket -p 55499" start >/dev/null
cleanup() {
    LD_LIBRARY_PATH=$pg_lib "$pg_server_bin/pg_ctl" -D "$data" -m fast stop >/dev/null 2>&1 || true
    rmdir "$socket" >/dev/null 2>&1 || true
}
trap cleanup EXIT

LD_LIBRARY_PATH=$pg_lib "$pg_client_bin/createdb" \
    -h "$socket" -p 55499 restored
LD_LIBRARY_PATH=$pg_lib "$pg_client_bin/pg_restore" \
    -h "$socket" -p 55499 --exit-on-error --single-transaction \
    --no-owner --no-acl -d restored "$workspace/production.dump"

LD_LIBRARY_PATH=$pg_lib "$pg_client_bin/psql" \
    -h "$socket" -p 55499 -d restored --csv \
    -c "SELECT 'accounts' AS object,count(*) AS rows FROM accounts
        UNION ALL SELECT 'sessions',count(*) FROM sessions
        UNION ALL SELECT 'events',count(*) FROM events
        UNION ALL SELECT 'ledger',count(*) FROM ledger
        UNION ALL SELECT 'gpu_inventory',count(*) FROM gpu_inventory
        UNION ALL SELECT 'browser_rigs',count(*) FROM browser_rigs
        UNION ALL SELECT 'gpu_bookings',count(*) FROM gpu_bookings
        UNION ALL SELECT 'commerce_orders',count(*) FROM commerce_orders
        UNION ALL SELECT 'commerce_invoices',count(*) FROM commerce_invoices
        UNION ALL SELECT 'account_access_requests',count(*) FROM account_access_requests
        UNION ALL SELECT 'game_save_versions',count(*) FROM game_save_versions
        UNION ALL SELECT 'windows_catalog_slots',count(*) FROM windows_catalog_slots
        UNION ALL SELECT 'windows_customer_streams',count(*) FROM windows_customer_streams
        ORDER BY object" \
    >"$workspace/restored-row-counts.csv"

if ! diff -u "$workspace/expected-row-counts.csv" "$workspace/restored-row-counts.csv"; then
    echo "Restored row counts do not match the backup." >&2
    exit 1
fi

mkdir -m 0700 "$workspace/save-vault"
sudo -n tar -xzf "$backup/save-vault.tar.gz" -C "$workspace/save-vault"
test -d "$workspace/save-vault/save-vault"

{
    printf 'restored_at=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'backup=%s\n' "$backup"
    printf 'database_restore=PASS\n'
    printf 'row_counts=PASS\n'
    printf 'save_vault_extract=PASS\n'
} >"$workspace/RESULT"
chmod -R go-rwx "$workspace"
echo "$workspace"
