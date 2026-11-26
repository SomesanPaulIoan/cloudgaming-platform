#!/bin/bash
# Stage the two immutable GTA library images on the privately managed rigs.
set -euo pipefail
umask 077
source_root=/var/lib/libvirt/images/gaming-pilot/library
remote_root=.cloudgaming-game-library
ssh_options=(-o BatchMode=yes -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes
             -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=3
             -i "$HOME/.ssh/pcg-rig-audit-ed25519")
export RSYNC_RSH="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -i $HOME/.ssh/pcg-rig-audit-ed25519"
declare -A address=( [1]=100.121.132.6 [3]=100.123.210.104 [4]=100.80.13.40 )
rigs=("$@")
if (( ! ${#rigs[@]} )); then rigs=(3 1 4); fi
exec 9>"${XDG_RUNTIME_DIR:?}/pcg-gta-replication.lock"
flock -n 9
for rig in "${rigs[@]}"; do
    [[ $rig =~ ^[134]$ ]]
    host="paul-ioan-somesan-rig-ai-$rig@${address[$rig]}"
    ssh "${ssh_options[@]}" "$host" 'set -e; command -v rsync; command -v qemu-img;
       test "$(df -B1 --output=avail "$HOME" | tail -1)" -ge 330000000000'
    bandwidth=51200
    if [[ $rig == 4 ]]; then bandwidth=30720; fi
    if [[ $rig == 1 ]]; then bandwidth=18432; fi
    for version in 3240220/25971420 271590/24129523; do
        [[ -z ${PCG_REPLICATION_BUILD:-} || $PCG_REPLICATION_BUILD == "$version" ]] || continue
        source="$source_root/$version"
        expected=$(cat "$source/sha256")
        [[ $expected =~ ^[a-f0-9]{64}$ && -f $source/base.qcow2 && ! -L $source/base.qcow2 ]]
        echo "Rig $rig $version preparing"
        basis=()
        if ssh "${ssh_options[@]}" "$host" "test -d '$remote_root/$version'"; then
            if ssh "${ssh_options[@]}" "$host" "cd '$remote_root/$version' && printf '%s  base.qcow2\n' '$expected' | ionice -c2 -n6 nice -n 10 sha256sum -c"; then
                echo "Rig $rig $version already verified"
                continue
            else
                status=$?
                # SSH failures are different from a locally failed integrity check.
                [[ $status == 1 && $rig == 1 ]]
            fi
            printf '%s  base.qcow2\n' "$expected" | (cd "$source"; ionice -c2 -n6 nice -n 10 sha256sum -c)
            echo "Rig $rig $version repairing in staging"
            basis=(--checksum --copy-dest="/home/paul-ioan-somesan-rig-ai-$rig/$remote_root/$version")
        fi
        ssh "${ssh_options[@]}" "$host" "umask 077; mkdir -p '$remote_root/.incoming/$version'; chmod 0700 '$remote_root'"
        ionice -c2 -n6 nice -n 10 rsync --archive --sparse --partial --partial-dir=.partial \
             --timeout=150 --bwlimit="$bandwidth" --info=progress2 \
             "${basis[@]}" -- "$source/base.qcow2" "$source/sha256" "$host:$remote_root/.incoming/$version/"
        ssh "${ssh_options[@]}" "$host" bash -s -- "$version" "$expected" <<'REMOTE'
set -euo pipefail
umask 077
version=$1 expected=$2
root=$HOME/.cloudgaming-game-library
incoming="$root/.incoming/$version"
dest="$root/$version"
cd "$incoming"
test "$(cat sha256)" = "$expected"
printf '%s  base.qcow2\n' "$expected" | ionice -c2 -n6 nice -n 10 sha256sum -c
ionice -c2 -n6 nice -n 10 qemu-img check base.qcow2
chmod 0444 base.qcow2 sha256
mkdir -p "${dest%/*}"
if [[ -d $dest && ! -L $dest ]]; then
    quarantine=$(mktemp -d "$root/.quarantine.$(basename "$dest").XXXXXXXX")
    mv -T -- "$dest" "$quarantine/original"
    if ! mv -T -- "$incoming" "$dest"; then
        mv -T -- "$quarantine/original" "$dest"
        exit 1
    fi
else
    test ! -e "$dest" && test ! -L "$dest"
    mv -T -- "$incoming" "$dest"
fi
REMOTE
        echo "Rig $rig $version replicated and verified"
    done
done
