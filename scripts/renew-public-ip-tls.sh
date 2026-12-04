#!/bin/bash
# Run as the unprivileged Caddy operator with Certbot 5.4+ installed locally.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
state="$PWD/runtime/public-ip/acme"
ip=86.125.131.3
certbot="$PWD/runtime/certbot-ip/bin/certbot"
export PCG_PUBLIC_TLS_CERT="$state/config/live/$ip/fullchain.pem"
export PCG_PUBLIC_TLS_KEY="$state/config/live/$ip/privkey.pem"
caddy="$PWD/runtime/caddy-ip/caddy"
edge_unit=cloudgaming-public-ip.service
mkdir -p -m 700 "$state"
exec 9>"$state/renew.lock"
flock -n 9
renew_status=0
"$certbot" renew --non-interactive --cert-name "$ip" --config-dir "$state/config" \
    --work-dir "$state/work" --logs-dir "$state/log" || renew_status=$?
openssl verify -verify_ip "$ip" -untrusted "$PCG_PUBLIC_TLS_CERT" "$PCG_PUBLIC_TLS_CERT"
desired=$(openssl x509 -in "$PCG_PUBLIC_TLS_CERT" -noout -fingerprint -sha256)
served_fingerprint() {
    timeout 6 openssl s_client -connect 192.168.1.136:51443 -verify_return_error \
        -verify_ip "$ip" </dev/null 2>/dev/null |
        openssl x509 -noout -fingerprint -sha256
}
if [[ $(served_fingerprint || true) != "$desired" ]]; then
    "$caddy" validate --config Caddyfile.public-ip-acme --adapter caddyfile
    pid=$(systemctl --user show "$edge_unit" -p MainPID --value)
    [[ -n $pid && $(readlink -f "/proc/$pid/exe") == "$caddy" ]]
    systemctl --user kill --kill-who=main --signal=USR1 "$edge_unit"
    loaded=0
    for _ in {1..8}; do
        if [[ $(served_fingerprint || true) == "$desired" ]]; then loaded=1; break; fi
        sleep 1
    done
    [[ $loaded == 1 ]]
fi
openssl x509 -in "$PCG_PUBLIC_TLS_CERT" -checkend 172800 -noout
exit "$renew_status"
