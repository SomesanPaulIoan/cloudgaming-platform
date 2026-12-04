#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
    echo "Run as root." >&2
    exit 1
fi

root=/home/paul-ioan-somesan-rig-ai-2
v2=$root/cloudgaming-v2
live=$root/private-cloud-gaming
owner=paul-ioan-somesan-rig-ai-2
dest=${1:-}

if [[ ! $dest =~ ^/var/backups/cloudgaming-production-baseline\.[A-Za-z0-9._-]+$ ]]; then
    echo "Usage: $0 /var/backups/cloudgaming-production-baseline.TAG" >&2
    exit 1
fi
if [[ -e $dest ]]; then
    echo "Refusing to overwrite $dest" >&2
    exit 1
fi

install -d -m 0700 "$dest"
install -d -m 0700 "$dest/configs" "$dest/metadata" "$dest/db"

pg_bin=$v2/runtime/tools/usr/lib/postgresql/16/bin
pg_lib=$live/runtime/tools/usr/lib/x86_64-linux-gnu
pg_socket=$live/runtime/socket

runuser -u "$owner" -- env LD_LIBRARY_PATH="$pg_lib" "$pg_bin/pg_dump" \
    --dbname="dbname=postgres host=$pg_socket port=55432" \
    --format=custom --no-owner --no-acl \
    >"$dest/db/production.dump"

runuser -u "$owner" -- env LD_LIBRARY_PATH="$pg_lib" "$pg_bin/psql" \
    --dbname="dbname=postgres host=$pg_socket port=55432" --csv \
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
    >"$dest/db/row-counts.csv"

tar --one-file-system -C "$root" -czf "$dest/source-private-cloud-gaming.tar.gz" \
    --exclude='private-cloud-gaming/runtime' \
    --exclude='private-cloud-gaming/.venv' \
    --exclude='private-cloud-gaming/.git/objects' \
    private-cloud-gaming

tar -czf "$dest/configs/systemd-and-ingress.tar.gz" \
    /etc/pcg-windows-catalog*.json \
    /etc/pcg-windows-profile.key \
    /etc/systemd/system/pcg-*.service \
    /etc/systemd/system/pcg-*.service.d \
    "$root/.config/systemd/user/cloudgaming-"* \
    "$root/.config/systemd/user/private-cloud-gaming-"* \
    "$root/private-cloud-gaming/Caddyfile."* \
    2>/dev/null || true

tar -czf "$dest/configs/protected-credentials.tar.gz" \
    "$root/.config/private-cloud-gaming" \
    "$root/.config/cloudgaming" \
    "$root/.config/cloudgaming-v2" \
    2>/dev/null || true

find /var/lib/pcg-windows-catalog -type f -name leases.db -print0 |
    tar --null -czf "$dest/configs/lease-registries.tar.gz" -T -

if [[ -d $live/runtime/save-vault ]]; then
    tar -C "$live/runtime" -czf "$dest/save-vault.tar.gz" save-vault
fi

{
    printf 'captured_at=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'hostname=%s\n' "$(hostname)"
    printf 'kernel=%s\n' "$(uname -r)"
    printf 'git_head_v2=%s\n' "$(git -C "$v2" rev-parse HEAD 2>/dev/null || printf none)"
    printf 'git_head_live=%s\n' "$(git -C "$live" rev-parse HEAD 2>/dev/null || printf none)"
    printf 'windows_release=%s\n' "$(readlink -f /opt/cloudgaming-windows-all-current)"
    printf 'postgres=%s\n' "$(runuser -u "$owner" -- env LD_LIBRARY_PATH="$pg_lib" \
        "$pg_bin/psql" --dbname="dbname=postgres host=$pg_socket port=55432" \
        -Atc 'show server_version')"
    printf 'database_size=%s\n' "$(runuser -u "$owner" -- env LD_LIBRARY_PATH="$pg_lib" \
        "$pg_bin/psql" \
        --dbname="dbname=postgres host=$pg_socket port=55432" \
        -Atc 'select pg_size_pretty(pg_database_size(current_database()))')"
    printf 'database_encoding=%s\n' "$(runuser -u "$owner" -- env LD_LIBRARY_PATH="$pg_lib" \
        "$pg_bin/psql" \
        --dbname="dbname=postgres host=$pg_socket port=55432" \
        -Atc 'show server_encoding')"
} >"$dest/metadata/baseline.txt"

sha256sum /opt/cloudgaming-windows-all-current/SHA256SUMS \
    >"$dest/metadata/release-manifest.sha256"

for service in \
    private-cloud-gaming-public.service \
    private-cloud-gaming-windows-control.service \
    cloudgaming-domain-origin.service \
    cloudgaming-hostinger-origin.service \
    cloudgaming-commerce-worker.service \
    cloudgaming-access-mailer.service \
    cloudgaming-v2-https-origin.service \
    cloudgaming-v2-qa-tailnet-relay.service; do
    runuser -u "$owner" -- env XDG_RUNTIME_DIR="/run/user/$(id -u "$owner")" \
        systemctl --user show "$service" \
        -p Id -p ActiveState -p SubState -p NRestarts -p ExecMainPID \
        -p ExecMainStartTimestamp -p FragmentPath -p Result
done >"$dest/metadata/user-services.txt"

for service in 'pcg-v2-windows-catalog@*.service' pcg-rig-worker.service; do
    systemctl list-units --all --plain --no-legend "$service"
done >"$dest/metadata/system-units.txt"

ps -eo pid,etimes,args |
    grep '[q]emu-system-x86_64.*pcg-windows' \
    >"$dest/metadata/qemu-processes.txt"

chmod -R go-rwx "$dest"
(
    cd "$dest"
    find . -type f ! -name SHA256SUMS -print0 |
        sort -z |
        xargs -0 sha256sum >SHA256SUMS
)
chmod 0600 "$dest/SHA256SUMS"

echo "$dest"
