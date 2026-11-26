#!/bin/bash
# Core host agent decommission on Rig 3/4 after the owner's confirmation.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 1 && $1 == --confirmed-no-contracts ]]
[[ $(hostname -s) =~ ^paul-ioan-somesan-rig-ai-[34]$ ]]
exec 9>/run/lock/private-cloud-gaming-vast-removal.lock
flock -n 9
units=(vastai.service vast_metrics.service vastai_bouncer.service)
paths=(etc/systemd/system/vastai.service etc/systemd/system/vast_metrics.service
       etc/systemd/system/vastai_bouncer.service etc/cron.d/vastai_kaalia_update
       etc/cron.d/vastai_restart_everything usr/local/bin/vastai-run-update)
for path in "${paths[@]}"; do
    [[ -f /$path && ! -L /$path && $(stat -c %u "/$path") == 0 ]]
done
[[ -d /var/lib/vastai_kaalia && ! -L /var/lib/vastai_kaalia ]]
for unit in "${units[@]}"; do
    [[ $(systemctl show -p FragmentPath --value "$unit") == "/etc/systemd/system/$unit" ]]
    [[ -z $(systemctl show -p DropInPaths --value "$unit") ]]
done
if findmnt -rn -o TARGET | awk '$0=="/var/lib/vastai_kaalia" || index($0,"/var/lib/vastai_kaalia/")==1 {found=1} END {exit !found}'; then
    echo 'Vast data has mounts. Inspect before removal.' >&2
    exit 1
fi
check_containers() {
    local names name info
    names=$(docker ps -a --format '{{.Names}}')
    while read -r name; do
        [[ -n $name ]] || continue
        if [[ $name =~ ^pearl-(miner|gpu-(01|41|42|81|c1))$ ]]; then continue; fi
        info=$(docker inspect -f '{{.Config.Image}} {{.HostConfig.AutoRemove}} {{len .Mounts}} {{len .HostConfig.DeviceRequests}} {{.State.Status}}' "$name") || return 1
        case "$info" in
            'vastai/test:bandwidth-test-nvidia true 0 0 created'|'vastai/test:bandwidth-test-nvidia true 0 0 exited')
                if [[ ${1:-} == --remove-vast-probes ]]; then docker rm -- "$name" >/dev/null || return 1; fi
                ;;
            *) echo "Unidentified or active container $name. Inspect before continuing." >&2; return 1 ;;
        esac
    done <<<"$names"
}
check_containers
miners=(pearl-gpu-01 pearl-gpu-41 pearl-gpu-42 pearl-gpu-81 pearl-gpu-c1)
miner_fingerprint() {
    docker inspect -f '{{.Name}} {{.State.Running}} {{.State.StartedAt}} {{.RestartCount}}' "${miners[@]}"
}
before=$(miner_fingerprint)
[[ $(grep -c ' true ' <<<"$before") == 5 ]]
vendor=/usr/bin/nvidia-container-runtime
legacy=/var/lib/vastai_kaalia/latest/kaalia_docker_shim
runtime=$(docker info --format '{{json .Runtimes}}' | python3 -c 'import json,sys; print(json.load(sys.stdin).get("nvidia", {}).get("path", ""))')
if [[ $runtime == "$legacy" ]]; then
    [[ -x $vendor && $(stat -Lc %u "$vendor") == 0 ]]
fi
backup=$(mktemp -d /var/backups/pcg-vast-decommission.XXXXXXXX)
printf 'Root-only backup %s\n' "$backup"
systemctl is-active "${units[@]}" >"$backup/active" || true
systemctl is-enabled "${units[@]}" >"$backup/enabled" || true
printf '%s\n' "${paths[@]}" >"$backup/paths"
tar --acls --xattrs --numeric-owner -C / -cpf "$backup/config.tar" -T "$backup/paths"
changed=0
committed=0
rollback() {
    status=$?
    if ((changed && !committed)); then
        if [[ -d $backup/removed/var/lib/vastai_kaalia && $runtime == "$legacy" ]]; then
            if [[ $(readlink "$legacy" 2>/dev/null) == "$vendor" ]]; then rm -- "$legacy"; fi
            rmdir -- /var/lib/vastai_kaalia/latest /var/lib/vastai_kaalia 2>/dev/null || true
        fi
        for path in "${paths[@]}" var/lib/vastai_kaalia; do
            if [[ -e $backup/removed/$path || -L $backup/removed/$path ]]; then
                if [[ ! -e /$path && ! -L /$path ]]; then mv -T -- "$backup/removed/$path" "/$path"; fi
            fi
        done
        systemctl daemon-reload || true
        mapfile -t enabled <"$backup/enabled"
        mapfile -t active <"$backup/active"
        for i in "${!units[@]}"; do
            if [[ ${enabled[i]:-} == enabled ]]; then systemctl enable "${units[i]}" || true; fi
            if [[ ${active[i]:-} == active ]]; then systemctl start "${units[i]}" || true; fi
        done
    fi
    exit "$status"
}
trap rollback EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
trap 'exit 129' HUP
changed=1
for path in "${paths[@]}"; do
    if [[ $path == etc/cron.d/* ]]; then
        install -d -m 0700 "$backup/removed/${path%/*}"
        mv -T -- "/$path" "$backup/removed/$path"
    fi
done
check_containers
systemctl disable --now "${units[@]}"
# Retire a leftover updater spawned by cron before its entry was moved.
vast_uid=$(id -u vastai_kaalia)
while read -r pid; do
    [[ -r /proc/$pid/cmdline && -r /proc/$pid/cgroup ]] || continue
    grep -Fxq '0::/system.slice/cron.service' "/proc/$pid/cgroup" || continue
    if tr '\0' '\n' <"/proc/$pid/cmdline" | grep -Fxq '/var/lib/vastai_kaalia/update_launcher.sh'; then
        pgid=$(ps -p "$pid" -o pgid= | tr -d ' ')
        [[ $pgid == "$pid" ]]
        ps -eo pgid=,uid= | awk -v p="$pgid" -v u="$vast_uid" '$1==p && $2!=u {bad=1} END {exit bad}'
        kill -TERM -- "-$pgid"
    fi
done < <(pgrep -u vastai_kaalia || true)
for _ in {1..10}; do
    if ! pgrep -u vastai_kaalia >/dev/null; then break; fi
    sleep 1
done
if pgrep -u vastai_kaalia >/dev/null; then
    echo 'Vast account still has processes.' >&2
    exit 1
fi
check_containers --remove-vast-probes
tar --one-file-system --acls --xattrs --numeric-owner -C / -cpf "$backup/data.tar" var/lib/vastai_kaalia
tar -tf "$backup/data.tar" >/dev/null
(cd "$backup" && sha256sum config.tar data.tar > SHA256SUMS)
for path in "${paths[@]}" var/lib/vastai_kaalia; do
    if [[ -e /$path || -L /$path ]]; then
        install -d -m 0700 "$backup/removed/${path%/*}"
        mv -T -- "/$path" "$backup/removed/$path"
    fi
done
if [[ $runtime == "$legacy" ]]; then
    install -d -m 0755 -o root -g root /var/lib/vastai_kaalia/latest
    ln -s "$vendor" "$legacy"
fi
systemctl daemon-reload
for unit in "${units[@]}"; do
    [[ $(systemctl show -p LoadState --value "$unit") == not-found ]]
done
[[ $(miner_fingerprint) == "$before" ]]
committed=1
echo 'Core Vast services, cron, updater and data decommissioned. All five Pearl miners retained their original start times.'
