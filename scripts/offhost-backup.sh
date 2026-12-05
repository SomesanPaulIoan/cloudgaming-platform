#!/usr/bin/env bash
set -euo pipefail
umask 077

root=$(cd "$(dirname "$0")/.." && pwd)
pg_bin=${PG_BIN:-"$root/runtime/backup-tools/usr/lib/postgresql/16/bin"}
export LD_LIBRARY_PATH="$root/runtime/backup-tools/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
db_url=${DATABASE_URL:-"dbname=postgres host=$root/runtime/socket port=55432"}
ssh_key=${PCG_BACKUP_SSH_KEY:-"$HOME/.ssh/pcg-hostinger-edge-ed25519"}
ssh_target=${PCG_BACKUP_SSH_TARGET:-root@31.97.46.227}
public_key=${PCG_BACKUP_PUBLIC_KEY:-"$HOME/.config/cloudgaming-backup/public.asc"}
gnupg_home=${PCG_BACKUP_GNUPG_HOME:-"$HOME/.config/cloudgaming-backup/gnupg"}
remote_root=${PCG_BACKUP_REMOTE_ROOT:-/var/backups/cloudgaming/controller}
retention_days=${PCG_BACKUP_RETENTION_DAYS:-30}
backup_id=$(date -u +%Y%m%dT%H%M%SZ)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

test -x "$pg_bin/pg_dump"
test -x "$pg_bin/pg_restore"
test -r "$public_key"
test -r "$ssh_key"
[[ $retention_days =~ ^[1-9][0-9]?$ ]]
install -d -m 0700 "$gnupg_home"
chmod 0700 "$gnupg_home"
gpg --homedir "$gnupg_home" --batch --quiet --import "$public_key"
fingerprint=$(gpg --homedir "$gnupg_home" --batch --with-colons \
  --list-keys backup@cloudgaming.ro |
  awk -F: '$1=="fpr" {print $10; exit}')
[[ $fingerprint =~ ^[A-F0-9]{40}$ ]]

"$pg_bin/pg_dump" "$db_url" --format=custom --compress=9 \
  --file="$work/controller.dump"
"$pg_bin/pg_restore" --list "$work/controller.dump" >/dev/null

configs=(
  /etc/pcg-windows-catalog-warm01.json
  /etc/pcg-windows-catalog-warm81.json
  /etc/pcg-windows-catalog-warm82.json
  /etc/pcg-windows-catalog-warmc1.json
  /etc/pcg-windows-catalog-warmc2.json
  /etc/pcg-windows-control-token
  /etc/pcg-windows-profile.key
  /etc/systemd/system/pcg-v2-windows-catalog@.service
)
present=()
for path in "${configs[@]}"; do
  test -e "$path" && present+=("$path")
done
test "${#present[@]}" -gt 0
sudo -n tar -C / -czf "$work/configuration.tar.gz" \
  "${present[@]/#//}"
sudo -n chown "$(id -u):$(id -g)" "$work/configuration.tar.gz"

plain_sha=$(sha256sum "$work/controller.dump" | cut -d' ' -f1)
item="$backup_id"
stage="$work/$item"
install -d -m 0700 "$stage"
mv "$work/controller.dump" "$stage/controller.dump"
mv "$work/configuration.tar.gz" "$stage/configuration.tar.gz"
printf 'backup_id=%s\ncreated_at=%s\ndatabase_plain_sha256=%s\nrelease=%s\n' \
  "$backup_id" "$(date -u +%FT%TZ)" "$plain_sha" \
  "$(readlink -f /opt/cloudgaming-windows-all-current)" > "$stage/metadata.txt"

tar -C "$stage" -czf "$work/$item.tar.gz" .
gpg --homedir "$gnupg_home" --batch --yes --trust-model always \
  --recipient "$fingerprint" --output "$work/$item.tar.gz.gpg" \
  --encrypt "$work/$item.tar.gz"
cipher_sha=$(sha256sum "$work/$item.tar.gz.gpg" | cut -d' ' -f1)
printf '%s  %s.tar.gz.gpg\n' "$cipher_sha" "$item" > "$work/SHA256SUMS"

remote_path="$remote_root/$backup_id"
ssh -o BatchMode=yes -i "$ssh_key" "$ssh_target" \
  "install -d -m 0700 '$remote_path'"
scp -q -o BatchMode=yes -i "$ssh_key" \
  "$work/$item.tar.gz.gpg" "$work/SHA256SUMS" "$ssh_target:$remote_path/"
ssh -o BatchMode=yes -i "$ssh_key" "$ssh_target" \
  "cd '$remote_path' && sha256sum -c SHA256SUMS"

remote_plain_sha=$(ssh -o BatchMode=yes -i "$ssh_key" "$ssh_target" \
  "gpg --homedir /var/lib/cloudgaming-backup/gnupg --batch --quiet \
    --pinentry-mode loopback \
    --passphrase-file /etc/cloudgaming-backup/gpg-passphrase \
    --decrypt '$remote_path/$item.tar.gz.gpg' |
   tar -xzOf - ./controller.dump |
   sha256sum | cut -d' ' -f1")
test "$remote_plain_sha" = "$plain_sha"

ssh -o BatchMode=yes -i "$ssh_key" "$ssh_target" \
  "find '$remote_root' -mindepth 2 -maxdepth 2 -type d \
     -mtime +$retention_days -print -exec rm -rf -- {} +"
"$root/.venv/bin/python" - "$db_url" "$backup_id" "$cipher_sha" "$plain_sha" <<'PY'
import json
import sys
import psycopg
from psycopg.types.json import Jsonb

dsn, backup_id, cipher_sha, plain_sha = sys.argv[1:]
with psycopg.connect(dsn) as conn:
    conn.execute("""INSERT INTO system_heartbeats(name,first_seen_at,last_seen_at,detail)
        VALUES ('offhost-backup',clock_timestamp(),clock_timestamp(),%s)
        ON CONFLICT (name) DO UPDATE SET last_seen_at=excluded.last_seen_at,
          detail=excluded.detail""",
        (Jsonb({"backup_id": backup_id, "cipher_sha256": cipher_sha,
                "plain_sha256": plain_sha}),))
PY
printf 'OFFHOST_BACKUP_OK id=%s cipher_sha256=%s plain_sha256=%s\n' \
  "$backup_id" "$cipher_sha" "$plain_sha"
