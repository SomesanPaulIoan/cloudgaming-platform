#!/usr/bin/env bash
# Sample the dedicated Windows seat while the matching gameplay stimulus runs.
set -euo pipefail
seconds=${1:-12}
if [[ ! $seconds =~ ^([5-9]|[12][0-9]|30)$ ]]; then
    echo 'Use a sampling window between 5 and 30 seconds.' >&2
    exit 2
fi

seat=pcg-v2-windows-seat01.service
cgroup=$(systemctl show "$seat" -p ControlGroup --value)
[[ $cgroup == "/system.slice/$seat" ]]
stats="/sys/fs/cgroup$cgroup/cpu.stat"
mapfile -t guests < <(pgrep -f '^qemu-system-x86_64 -name pcg-v2-windows-installer ')
[[ ${#guests[@]} -eq 1 ]]
pid=${guests[0]}
grep -Fxq "0::$cgroup" "/proc/$pid/cgroup"

read_cpu() {
    awk '$1 == "user_usec" || $1 == "system_usec" { print $2 }' "$stats"
}
mapfile -t before < <(read_cpu)
echo "seat=$seat qemu_pid=$pid trace_seconds=$seconds"
sudo -n timeout "$((seconds + 8))" bpftrace -q -e "
    tracepoint:kvm:kvm_exit /pid == $pid/ { @exits[args->exit_reason] = count(); }
    tracepoint:kvm:kvm_mmio /pid == $pid && (args->gpa & 0xfffff000) == 0xfee00000/ {
        @apic_mmio[args->gpa & 0xfff] = count();
    }
    tracepoint:kvm:kvm_apic_ipi /pid == $pid/ { @apic_ipi = count(); }
    tracepoint:kvm:kvm_apic_accept_irq /pid == $pid/ { @apic_irq = count(); }
    tracepoint:kvm:kvm_hv_send_ipi,tracepoint:kvm:kvm_hv_send_ipi_ex /pid == $pid/ { @hv_ipi = count(); }
    interval:s:$seconds { exit(); }
"
mapfile -t after < <(read_cpu)
grep -Fxq "0::$cgroup" "/proc/$pid/cgroup"
echo "cgroup_user_usec=$((after[0] - before[0]))"
echo "cgroup_system_usec=$((after[1] - before[1]))"
