#!/bin/bash
# A read-only host-side health check for the isolated, single-slot pilot.
set -euo pipefail
cd "$(dirname "$0")/.."
test "$(hostname -s)" = paul-ioan-somesan-rig-ai-2
systemctl is-active --quiet pcg-v2-windows-seat01.service
test -s /run/pcg-v2-windows-slot-01/vfio.json
for function in 0 1; do
  test "$(basename "$(readlink "/sys/bus/pci/devices/0000:01:00.$function/driver")")" = vfio-pci
done
test "$(docker inspect -f '{{.State.Running}}' pearl-gpu-01)" = false
test -S runtime/windows-installer/guest-agent.sock
test -S runtime/windows-installer/vnc.sock
pilot=$(fuser /dev/vfio/49 2>/dev/null | tr -d '[:space:]')
[[ "$pilot" =~ ^[0-9]+$ ]]
tr '\0' '\n' < "/proc/$pilot/cmdline" | grep -Fxq pcg-v2-windows-installer
owner=$(stat -c %U .)
sudo -n -u "$owner" "$PWD/../private-cloud-gaming/.venv/bin/python" scripts/windows-slot-hold.py verify
printf 'Windows QA guest owns both VFIO functions of slot 01; host miner is stopped.\n'
