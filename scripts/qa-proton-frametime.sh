#!/bin/bash
# Steam launch-option wrapper for a private, disposable Rust QA guest.
set -euo pipefail
[[ $EUID -ne 0 && $# -ge 1 && -r /run/browser-seed/qa-direct-port &&
   -r /run/browser-seed/qa-selkies-rust.deb ]]
case "${SteamAppId:-${SteamGameId:-}}" in
    271590|3240220) ;;
    *) echo "Native logging is reserved for the approved GTA titles in QA" >&2; exit 2 ;;
esac
directory=$(mktemp -d "${XDG_RUNTIME_DIR:?}/pcg-native-gta.XXXXXXXX")
# Keep frame samples on session-local tmpfs. No service uploads or logging hotkey for uploads.
export MANGOHUD=1
export MANGOHUD_CONFIG="autostart_log=3,log_interval=0,log_duration=620,output_folder=$directory,alpha=0.0,background_alpha=0.0,fps_limit=0,permit_upload=0"
exec "$@"
