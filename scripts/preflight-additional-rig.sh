#!/bin/bash
# Inventory and guarded hypervisor preparation for a new rig.
set -euo pipefail
umask 077
[[ $EUID == 0 && $(hostname -s) =~ ^paul-ioan-somesan-rig-ai-(1|3|4)$ ]]
if [[ $# != 1 || ( $1 != --inventory && $1 != --install-hypervisor && $1 != --install-hypervisor-confirmed-no-contracts ) ]]; then
    printf 'Usage: %s --inventory | --install-hypervisor | --install-hypervisor-confirmed-no-contracts\n' "$0" >&2
    exit 2
fi

root=/var/backups/private-cloud-gaming
install -d -m 0700 "$root"
backup=$(mktemp -d "$root/preflight.XXXXXXXX")
nvidia-smi --query-gpu=pci.bus_id,uuid,name --format=csv,noheader >"$backup/gpus.csv"
nvidia-smi --query-compute-apps=pid,gpu_uuid,process_name --format=csv,noheader >"$backup/processes.csv"
while IFS=, read -r pid _ process; do
    [[ $pid =~ ^[0-9]+$ && $process == *miner-cuda13 ]] || continue
    [[ -r /proc/$pid/cgroup ]] || continue
    grep -oE '[a-f0-9]{64}' "/proc/$pid/cgroup" || true
done <"$backup/processes.csv" | sort -u >"$backup/container-ids"
while IFS= read -r container; do
    if [[ $container =~ ^[a-f0-9]{64}$ ]]; then
        docker inspect --type container "$container" >"$backup/$container.inspect.json"
    fi
done <"$backup/container-ids"

version=1:8.2.2+ds-0ubuntu1.18
packages=("qemu-system-x86=$version" "qemu-system-common=$version"
          "qemu-system-data=$version" "qemu-utils=$version"
          libvirt-daemon libvirt-daemon-driver-qemu libvirt-clients ovmf)
if ! LC_ALL=C apt-get -s --no-install-recommends install "${packages[@]}" >"$backup/apt-simulation.log" 2>&1; then
    printf 'Simularea APT a eșuat. Raport: %s\n' "$backup" >&2
    exit 1
fi
printf 'Inventar și config Docker salvate local în %s\n' "$backup"
grep -E '^[0-9]+ upgraded' "$backup/apt-simulation.log"
if [[ $1 == --inventory ]]; then exit 0; fi

# The explicit owner-confirmation mode leaves Vast services untouched.
if [[ $1 == --install-hypervisor ]]; then
    [[ $(hostname -s) == paul-ioan-somesan-rig-ai-1 ]]
    for service in vastai.service vast_metrics.service; do
        if systemctl is-active --quiet "$service"; then
            printf '%s este activ. Oprim pregătirea.\n' "$service" >&2
            exit 1
        fi
    done
fi
grep -Eq '^0 upgraded, [0-9]+ newly installed, 0 to remove' "$backup/apt-simulation.log"
if grep -Eq '^Inst [^ ]+ \[|^Remv ' "$backup/apt-simulation.log"; then
    printf 'APT propune schimbări la pachetele existente. Oprim pregătirea.\n' >&2
    exit 1
fi
LC_ALL=C DEBIAN_FRONTEND=noninteractive apt-get --assume-yes --no-upgrade --no-remove --no-install-recommends install "${packages[@]}"
virsh --version
