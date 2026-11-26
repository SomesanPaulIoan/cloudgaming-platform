#!/bin/bash
# Preserve an authorized GTA V Legacy installation from its pilot on rig 2.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 1 && $1 =~ ^[0-9a-f-]{36}$ && $(hostname -s) == paul-ioan-somesan-rig-ai-2 ]]
session=$1
cd -- "$(dirname -- "$0")/.."
repo=$PWD
owner=$(hostname -s)
pilot=/var/lib/libvirt/images/gaming-pilot
domain="gaming-$session"
db() {
    runuser -u "$owner" -- env DATABASE_URL="dbname=postgres host=$repo/runtime/socket port=55432" \
        "$repo/.venv/bin/python" "$@"
}
session_status() {
    db - "$session" <<'PY'
from app import db
import sys
with db() as conn:
    row = conn.execute("""SELECT s.state,
        b.socket_id IS NOT NULL AND b.last_seen>now()-interval '45 seconds' AS connected
        FROM sessions s JOIN browser_streams b ON b.session_id=s.id JOIN accounts a ON a.id=s.account_id
        WHERE s.id=%s AND s.game_app_id=3240220 AND s.rig='rig2' AND a.username='paul'""",(sys.argv[1],)).fetchone()
    if not row:
        raise SystemExit("This session is outside the authorized pilot")
    print(row["state"],int(bool(row["connected"])))
PY
}
guest() {
    "$repo/.venv/bin/python" scripts/guest_exec.py "$domain" "$@" 2>/dev/null
}
source=
build=
for ((attempt=0; attempt<1440; attempt++)); do
    read -r state connected < <(session_status)
    if [[ $state == COMPLETED || $state == FAILED ]]; then break; fi
    if [[ $state == READY || $state == DISCONNECTED ]]; then
        if [[ -z $source ]]; then
            source=$(virsh -c qemu:///system domblklist "$domain" --details |
                awk '$2=="disk" && $3=="vda" {print $4}')
            [[ $source =~ ^"$pilot"/network\.[A-Za-z0-9]{8}/network\.qcow2$ ]]
        fi
        if stats=$(guest /usr/bin/python3 -c '
import pathlib,re
apps=pathlib.Path("/home/gaming/.steam/debian-installation/steamapps")
manifest=apps/"appmanifest_271590.acf"
if not manifest.is_file():
    raise SystemExit(1)
fields=dict(re.findall(r"^\s*\"([^\"]+)\"\s+\"([0-9]+)\"\s*$",manifest.read_text(),re.M))
keys=("appid","StateFlags","buildid","SizeOnDisk","BytesDownloaded","BytesToDownload")
print(*(fields.get(key,"0") for key in keys))
'); then
            read -r app flags version size done total <<<"$stats"
            printf 'Legacy state=%s downloaded=%s total=%s build=%s\n' "$flags" "$done" "$total" "$version"
            if [[ $app == 271590 && $flags == 4 && $version =~ ^[1-9][0-9]*$ && $size =~ ^[1-9][0-9]*$ ]]; then
                build=$version
                if [[ $connected == 0 ]] && guest /bin/bash -c '! pgrep -u gaming -if "/GTA5[^/ ]*\\.exe([[:space:]]|$)" | grep -q .'; then
                    db -m scripts.browser_worker_db stop "$session"
                fi
            fi
        fi
    fi
    sleep 60
done
[[ -n $source && -n $build ]] || { echo 'Legacy installation not verified complete. Pilot disks retained.'; exit 1; }
[[ $state == COMPLETED || $state == FAILED ]]
[[ $(stat -c '%u:%a' "$source") == 0:600 && ! -L $source ]]
work=$(basename "$(dirname "$source")")
nice -n 12 ionice -c 2 -n 7 bash scripts/build-gta-library.sh --legacy "$work"
db scripts/register-game-build.py "$build" 271590
echo "Legacy is published in the local catalog as INSTALLED."
