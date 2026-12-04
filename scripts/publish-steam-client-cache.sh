#!/bin/bash
# Replicate the verified client disk once per rig. Each publish is atomic.
set -euo pipefail
[[ $# == 1 ]]
image=$(realpath "$1")
name=${image##*/}
[[ $name =~ ^steam-client-([0-9]{10})-r2\.img$ && -f $image ]]
sha=
checksum() {
    if [[ -z $sha ]]; then
        sha=$(sha256sum "$image")
        sha=${sha%% *}
    fi
}
dest=/var/lib/libvirt/images/gaming-pilot
publish='
set -euo pipefail
source=$1
dest=$2
name=$3
sha=$4
[[ $name =~ ^steam-client-[0-9]{10}-r2\.img$ && $sha =~ ^[0-9a-f]{64}$ ]]
[[ -d $dest && ! -L $dest ]]
expected="$sha  $source"
printf "%s\n" "$expected" | sha256sum -c --status
[[ $(blkid -p -s LABEL -o value "$source") == PCG_STEAM_CLIENT ]]
exec 9>/run/lock/pcg-steam-cache-publish.lock
flock -x 9
if [[ -e $dest/$name ]]; then
    printf "%s  %s\n" "$sha" "$dest/$name" | sha256sum -c --status
else
    pending=$(mktemp "$dest/.steam-client.XXXXXXXX")
    trap "rm -f -- \"\$pending\"" EXIT
    cp --sparse=always -- "$source" "$pending"
    printf "%s  %s\n" "$sha" "$pending" | sha256sum -c --status
    chmod 0444 "$pending"
    mv -T -- "$pending" "$dest/$name"
fi
previous=$(readlink "$dest/steam-client.current" || :)
if [[ $previous =~ ^steam-client-[0-9]{10}-r2\.img$ && $previous > $name ]]; then
    echo "Newer cache already active"
    exit 0
fi
link_dir=$(mktemp -d "$dest/.steam-link.XXXXXXXX")
ln -s "$name" "$link_dir/current"
mv -Tf -- "$link_dir/current" "$dest/steam-client.current"
rmdir "$link_dir"
printf "Active Steam client: %s\n" "$name"
'
if [[ $(readlink "$dest/steam-client.current" || :) != "$name" ]]; then
    checksum
    sudo -n bash -c "$publish" _ "$image" "$dest" "$name" "$sha"
fi
publish_rig() {
    local rig=$1 address=$2 host transport stage
    local -a remote
    host="paul-ioan-somesan-rig-ai-$rig@$address"
    transport="ssh -o BatchMode=yes -o ConnectTimeout=5 -i $HOME/.ssh/pcg-rig-audit-ed25519"
    remote=(ssh -o BatchMode=yes -o ConnectTimeout=5 -i "$HOME/.ssh/pcg-rig-audit-ed25519" "$host")
    if [[ $("${remote[@]}" -n "sudo -n readlink '$dest/steam-client.current'") == "$name" ]]; then return 0; fi
    checksum
    stage=$("${remote[@]}" -n 'mktemp -d /var/tmp/pcg-steam-cache.XXXXXXXX')
    [[ $stage =~ ^/var/tmp/pcg-steam-cache\.[A-Za-z0-9]{8}$ ]]
    rsync -zS --bwlimit=12000 -e "$transport" -- "$image" "$host:$stage/$name"
    printf '%s\n' "$publish" | "${remote[@]}" "sudo -n bash -s -- '$stage/$name' '$dest' '$name' '$sha'"
    "${remote[@]}" -n "rm -- '$stage/$name' && rmdir -- '$stage'"
}
pids=()
for pair in '1 100.121.132.6' '3 100.123.210.104' '4 100.80.13.40'; do
    read -r rig address <<< "$pair"
    publish_rig "$rig" "$address" &
    pids+=("$!")
done
status=0
for pid in "${pids[@]}"; do
    wait "$pid" || status=1
done
exit "$status"
