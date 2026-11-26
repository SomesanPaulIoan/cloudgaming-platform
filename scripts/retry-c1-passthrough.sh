#!/bin/bash
# Dedicated retry. No Vast removal, install, network change or service restart.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 0 && $(hostname -s) == paul-ioan-somesan-rig-ai-2 ]]
repo=$(cd -- "$(dirname -- "$(realpath -- "$0")")/.." && pwd -P)
pilot=/var/lib/libvirt/images/gaming-pilot
# Read the complete preceding capture as the operator. It was zero bytes at preflight.
cat /var/tmp/private-cloud-gaming-pci.ll9CPnzw
virsh --connect qemu:///system domcapabilities >/dev/null
[[ -z $(virsh --connect qemu:///system net-list --name) ]]
[[ -z $(virsh --connect qemu:///system list --all --name) ]]
# The first attempt stopped before create, so the original overlay must be clean.
qemu-img check "$pilot/session.qcow2"
[[ $(qemu-img map --output=json "$pilot/session.qcow2" | python3 -c     'import json,sys; print(any(e["depth"]==0 and e["present"] for e in json.load(sys.stdin)))') == False ]]
exec bash "$repo/scripts/rig2-pci-smoke.sh" "$pilot/domain.xml"
