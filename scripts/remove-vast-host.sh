#!/bin/bash
# Run by a host administrator after confirming no active or reserved Vast contracts.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 1 && $1 == --confirmed-no-contracts ]]
[[ $(hostname -s) == paul-ioan-somesan-rig-ai-2 ]]
exec 9>/run/lock/private-cloud-gaming-vast-removal.lock
flock -n 9
mapfile -t paths <"$(dirname -- "$(realpath -- "$0")")/vast-host-paths.txt"
# Reject paths outside the exact audited list, including malformed manifest edits.
expected=(
 /etc/systemd/system/vastai.service
 /etc/systemd/system/vastai.service.d
 /etc/systemd/system/vast_metrics.service
 /etc/systemd/system/vastai_bouncer.service
 /etc/systemd/system/docker.service.d/vast-imds-filter.conf
 /etc/cron.d/vastai_kaalia_update
 /etc/cron.d/vastai_restart_everything
 /usr/local/bin/vastai-run-update
 /var/lib/vastai_kaalia
)
[[ "$(printf '%s\n' "${paths[@]}")" == "$(printf '%s\n' "${expected[@]}")" ]]
for path in "${paths[@]}"; do
  [[ -e $path || -L $path ]]
done
if findmnt -rn -o TARGET | awk '$0=="/var/lib/vastai_kaalia" || index($0,"/var/lib/vastai_kaalia/")==1 { found=1 } END {exit !found}'; then
  printf '%s\n' 'Mounted data under Vast directory requires individual review.' >&2
  exit 1
fi
# On this rig all preexisting containers outside Vast were the named Pearl containers.
if docker ps -a --format '{{.Names}}' | grep -Ev '^pearl-(miner|gpu-(01|81|82|c1|c2))$' >&2; then
  printf '%s\n' 'Unexpected containers. Reconcile their ownership before removal.' >&2
  exit 1
fi
backup=$(mktemp -d /var/backups/private-cloud-gaming-vast.XXXXXXXX)
printf 'Root-only backup: %s\n' "$backup"
printf '%s\n' "${paths[@]#/}" >"$backup/paths.txt"
tar --acls --xattrs --numeric-owner --one-file-system -C / -czf "$backup/vast-host.tar.gz" -T "$backup/paths.txt"
tar -tzf "$backup/vast-host.tar.gz" >/dev/null
(cd "$backup" && sha256sum vast-host.tar.gz >SHA256SUMS)
systemctl is-enabled vastai.service vast_metrics.service vastai_bouncer.service >"$backup/unit-enable.txt" || true
systemctl is-active vastai.service vast_metrics.service vastai_bouncer.service >"$backup/unit-active.txt" || true
# Save firewall state for audit only. Shared filter rules are deliberately untouched.
if command -v nft >/dev/null; then nft list ruleset >"$backup/nft-before.txt" || true; fi
mv -- /etc/cron.d/vastai_kaalia_update /etc/cron.d/vastai_restart_everything "$backup/"
systemctl disable --now vastai.service vast_metrics.service
systemctl stop vastai_bouncer.service
if pgrep -u vastai_kaalia >/dev/null; then
  printf '%s\n' 'Vast account still has processes. Stop and identify them before removing files.' >&2
  exit 1
fi
for path in "${paths[@]}"; do
  if [[ -e $path || -L $path ]]; then
    rm -rf --one-file-system -- "$path"
  fi
done
systemctl daemon-reload
for unit in vastai.service vast_metrics.service vastai_bouncer.service; do
  test "$(systemctl show "$unit" -p LoadState --value)" = not-found
done
printf 'Core Vast host files removed. Backup preserved at %s\n' "$backup"
