#!/usr/bin/env bash
# Read-only snapshot. Excludes firmware serial numbers and service environments.
set -u
section() { printf '\n[%s]\n' "$1"; shift; "$@" || printf 'Unavailable (%s)\n' "$?"; }
section kernel uname -r
section boot cat /proc/cmdline
section cpu lscpu
section microcode awk '/^microcode/ {print;exit}' /proc/cpuinfo
section firmware bash -c 'for k in board_name board_version bios_vendor bios_version bios_date; do printf "%s=" "$k"; cat "/sys/class/dmi/id/$k"; done'
section gpu nvidia-smi --query-gpu=pci.bus_id,uuid,name,driver_version,temperature.gpu,power.draw,pcie.link.gen.current,pcie.link.gen.max,pcie.link.width.current,pcie.link.width.max --format=csv
section topology lspci -Dtv
section slots sudo -n dmidecode -t slot
section pcie sudo -n lspci -Dvv
section aer bash -c 'for f in /sys/bus/pci/devices/*/{aer_dev_correctable,aer_dev_nonfatal,aer_dev_fatal}; do if [[ -r "$f" ]]; then printf "%s " "$f"; paste -sd, "$f"; fi; done'
section iommu bash -c 'find /sys/kernel/iommu_groups -maxdepth 3 -type l -path "*/devices/*" -printf "%p\n"'
section power bash -c 'for f in /sys/module/pcie_aspm/parameters/policy /sys/devices/system/cpu/cpu0/cpuidle/state*/{name,disable} /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor /sys/devices/system/edac/mc/mc*/{ce_count,ue_count}; do if [[ -r "$f" ]]; then printf "%s " "$f"; cat "$f"; fi; done'
section bmc sudo -n timeout 12 ipmitool mc info
section sel sudo -n timeout 15 ipmitool sel elist
section sensors sudo -n timeout 14 ipmitool sensor list
section recent_kernel bash -c 'sudo -n journalctl -k -b --no-pager -g "AER|PERR|GHES|Hardware Error|EDAC|IOMMU" -n 80'
section interrupts cat /proc/interrupts
section workloads sudo -n docker ps --format '{{.Names}} {{.Status}}'
section worker systemctl is-active pcg-rig-worker
section qemu qemu-system-x86_64 --version
