#!/bin/bash
# Allocate a private overlay for one immutable local game build.
set -euo pipefail
umask 077
[[ $# == 3 && $1 =~ ^(3240220|271590)$ && $2 =~ ^[0-9]+$ && -d $3 ]]
base="/var/lib/libvirt/images/gaming-pilot/library/$1/$2/base.qcow2"
[[ -f $base && ! -L $base ]]
[[ $(stat -c '%u:%a' "$base") == 0:444 ]]
read -r total free < <(df -B1 --output=size,avail "$3" | tail -1)
# Allow all blocks of the game overlay to be rewritten.
budget=130000000000
if [[ $1 == 271590 ]]; then budget=175000000000; fi
((free - budget >= total / 5))
target="$3/game-$1.qcow2"
[[ ! -e $target && ! -L $target ]]
qemu-img create -f qcow2 -F qcow2 -b "$base" "$target"
