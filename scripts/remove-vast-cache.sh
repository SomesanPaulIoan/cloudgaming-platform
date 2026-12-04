#!/bin/bash
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 1 && $(hostname -s) =~ ^paul-ioan-somesan-rig-ai-[34]$ ]]
backup=$1
[[ $backup =~ ^/var/backups/pcg-vast-decommission\.[A-Za-z0-9]{8}$ && -d $backup ]]
[[ -f $backup/SHA256SUMS && $(stat -c '%u:%a' "$backup") == 0:700 ]]
for unit in vastai vast_metrics vastai_bouncer; do
    [[ $(systemctl show -p LoadState --value "$unit") == not-found ]]
done
mapfile -t containers < <(docker ps -aq)
usage=$(docker inspect --type container -f '{{.Image}}' "${containers[@]}")
docker image ls --format '{{.Repository}}:{{.Tag}}' | awk '/^vastai\// && !/:<none>$/' >"$backup/image-tags"
while IFS= read -r tag; do
    id=$(docker image inspect -f '{{.ID}}' "$tag")
    printf '%s %s\n' "$tag" "$id" >>"$backup/image-ids"
    if grep -Fxq "$id" <<<"$usage"; then
        printf 'Preserved in-use image %s\n' "$tag"
        continue
    fi
    docker image rm --no-prune "$tag"
done <"$backup/image-tags"
