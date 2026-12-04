#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
[[ $# == 1 && $1 =~ ^https://[a-z0-9.-]+(:[0-9]+)?$ ]]
if [[ ${PCG_PUBLIC_GATEWAY:-0} == 1 ]]; then
    : "${PCG_PRIVATE_GUEST_ORIGIN:?Set the original private guest origin}"
    if [[ $1 == https://31.97.46.227 ]]; then
        export PCG_GATEWAY_PORT=8878 PCG_DASHBOARD_PORT=8879
    elif [[ $1 == https://cloudgaming.ro ]]; then
        export PCG_GATEWAY_PORT=8882 PCG_DASHBOARD_PORT=8883
    else
        export PCG_GATEWAY_PORT=8876 PCG_DASHBOARD_PORT=8877
    fi
    export PCG_OPEN_REGISTRATION=0
else
    [[ $1 =~ ^https://[a-z0-9.-]+\.ts\.net$ ]]
fi
export APP_ORIGIN=$1 STREAM_ORIGIN=$1 PCG_BOOKINGS=1
export DATABASE_URL="dbname=postgres host=$PWD/runtime/socket port=55432"
export STREAM_SOCKETS="/run/user/$(id -u)/pcg-browser"
package="$PWD/runtime/selkies-package/selkies-2.2.1-ubuntu24.04-amd64.deb"
printf '%s  %s\n' '4bc87969acf45951fbf6148b9d7e23717df58411e5a47d361b99b78842caaa8c' "$package" | sha256sum -c -
stage=$(mktemp -d "$PWD/runtime/selkies-ui.XXXXXXXX")
dpkg-deb -x "$package" "$stage"
export SELKIES_ASSETS="$stage/opt/selkies/lib/python3.12/site-packages/selkies/selkies_web"
test -f "$SELKIES_ASSETS/index.html"
.venv/bin/python scripts/patch-selkies-pointer.py "$SELKIES_ASSETS/selkies-core.js"
.venv/bin/python scripts/patch-selkies-audio.py "$SELKIES_ASSETS/selkies-core.js"
mkdir -m 0700 -p "$STREAM_SOCKETS"
.venv/bin/gunicorn --bind "127.0.0.1:${PCG_DASHBOARD_PORT:-8875}" --workers 2 app:app &
dashboard=$!
trap 'kill "$dashboard" 2>/dev/null || true' EXIT
.venv/bin/python stream_gateway.py
