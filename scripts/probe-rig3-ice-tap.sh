#!/bin/bash
# Temporary, private diagnostic pilot. Accepts only a bootable initramfs.
set -Eeuo pipefail
umask 077
[[ $EUID == 0 && $(hostname -s) == paul-ioan-somesan-rig-ai-3 && $# == 1 ]]
test -f "$1"
exec 9>/run/lock/pcg-remote-pci-check.lock
flock -n 9
work=$(mktemp -d /var/tmp/pcg-ice-tap.XXXXXXXX)
chmod 0711 "$work"
echo "Evidence: $work"
client=100.106.202.56
host=100.123.210.104
guest=172.29.253.2
tap=pcgice3
namespace=pcg_ice3
[[ $(iptables -V) == *nf_tables* ]]
iptables -C FORWARD -j DOCKER-USER
iptables -S DOCKER-USER >"$work/docker-user.before"
[[ $(sysctl -n net.ipv4.ip_forward) == 1 ]]
! nft list table inet "$namespace" >/dev/null 2>&1
! ip link show dev "$tap" >/dev/null 2>&1
[[ -z $(ss -Hlun 'sport = :52000') ]]
[[ $(ip -4 route get "$client") == *'dev tailscale0'* ]]
[[ $(ip -4 route get "$guest") == *'via '* ]]
python3 - <<'PY'
import ipaddress, json, subprocess
subnet = ipaddress.ip_network("172.29.253.0/30")
routes = json.loads(subprocess.check_output(["ip", "-j", "-4", "route", "show", "table", "all"]))
for route in routes:
    dst = route.get("dst", "default")
    if dst != "default" and subnet.overlaps(ipaddress.ip_network(dst, strict=False)):
        raise SystemExit(f"Route overlaps diagnostic subnet: {dst}")
ids = subprocess.check_output(["docker", "network", "ls", "-q"], text=True).split()
for network in json.loads(subprocess.check_output(["docker", "network", "inspect", *ids])):
    for config in network.get("IPAM", {}).get("Config") or []:
        existing = ipaddress.ip_network(config["Subnet"])
        if existing.version == 4 and subnet.overlaps(existing):
            raise SystemExit(f"Docker subnet overlaps diagnostic subnet: {existing}")
PY
systemctl is-active --quiet ssh && systemctl is-active --quiet tailscaled
miner_state() {
    docker inspect -f '{{.Name}} {{.State.Running}} {{.State.StartedAt}}' \
        pearl-gpu-01 pearl-gpu-41 pearl-gpu-42 pearl-gpu-81 pearl-gpu-c1
}
miner_state >"$work/miners.before"
[[ $(awk '$2 == "true" {n++} END {print n+0}' "$work/miners.before") == 5 ]]
install -m 0444 "$1" "$work/initrd"
install -m 0444 "/boot/vmlinuz-$(uname -r)" "$work/vmlinuz"
install -d -o libvirt-qemu -m 0700 "$work/qemu"
forward=(-i tailscale0 -o "$tap" -s "$client" -d "$guest" -p udp --dport 52000 -m conntrack --ctstate NEW,ESTABLISHED --ctdir ORIGINAL --ctorigdst "$host" --ctorigdstport 52000 -m comment --comment pcg-ice3 -j ACCEPT)
reply=(-i "$tap" -o tailscale0 -s "$guest" -d "$client" -p udp --sport 52000 -m conntrack --ctstate ESTABLISHED --ctdir REPLY --ctorigdst "$host" --ctorigdstport 52000 -m comment --comment pcg-ice3 -j ACCEPT)
nft_added=0
forward_added=0
reply_added=0
tap_added=0
capture=
cleanup() {
    local status=$?
    trap - EXIT HUP INT TERM
    set +e
    [[ -z $capture ]] || { kill "$capture" 2>/dev/null; wait "$capture"; }
    (( ! tap_added )) || ip tuntap del dev "$tap" mode tap || status=1
    (( ! reply_added )) || iptables -w -D DOCKER-USER "${reply[@]}" || status=1
    (( ! forward_added )) || iptables -w -D DOCKER-USER "${forward[@]}" || status=1
    (( ! nft_added )) || nft delete table inet "$namespace" || status=1
    rm -f -- "$work/initrd" "$work/vmlinuz"
    iptables -S DOCKER-USER >"$work/docker-user.after"
    miner_state >"$work/miners.after"
    if ip link show dev "$tap" >/dev/null 2>&1 || nft list table inet "$namespace" >/dev/null 2>&1 ||
       ! cmp "$work/docker-user.before" "$work/docker-user.after" ||
       ! cmp "$work/miners.before" "$work/miners.after" ||
       ! systemctl is-active --quiet ssh || ! systemctl is-active --quiet tailscaled; then
        echo "Rollback verification failed" >&2
        status=1
    else
        echo "Rollback verified: TAP and table absent; Docker rules and miners unchanged; SSH and Tailscale active."
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 143' HUP INT TERM
cat >"$work/policy.nft" <<EOF
table inet $namespace {
    chain ingress_nat {
        type nat hook prerouting priority dstnat - 5; policy accept;
        iifname "tailscale0" ip saddr $client ip daddr $host udp dport 52000 counter dnat ip to $guest:52000
    }
    chain host_guard {
        type filter hook input priority filter - 15; policy accept;
        iifname "$tap" counter drop
    }
    chain forward_guard {
        type filter hook forward priority filter - 15; policy accept;
        iifname "tailscale0" oifname "$tap" ip saddr $client ip daddr $guest udp dport 52000 ct state { new, established } ct status dnat counter accept
        iifname "$tap" oifname "tailscale0" ip saddr $guest ip daddr $client udp sport 52000 ct state established ct status dnat counter accept
        iifname "$tap" counter drop
        oifname "$tap" counter drop
    }
}
EOF
nft -c -f "$work/policy.nft"
iptables -w -C DOCKER-USER "${forward[@]}" 2>/dev/null && exit 1
iptables -w -C DOCKER-USER "${reply[@]}" 2>/dev/null && exit 1
# Set ownership flags before commands so a delivered signal cannot skip cleanup.
nft_added=1
nft -f "$work/policy.nft"
forward_added=1
iptables -w -I DOCKER-USER 1 "${forward[@]}"
reply_added=1
iptables -w -I DOCKER-USER 1 "${reply[@]}"
tap_added=1
ip tuntap add dev "$tap" mode tap user libvirt-qemu
ip address add 172.29.253.1/30 dev "$tap"
ip link set "$tap" up
[[ ! -L /sys/class/net/$tap/master ]]
tcpdump -ni tailscale0 -U -w "$work/tail.pcap" "udp and host $client and port 52000" 2>"$work/capture.log" &
capture=$!
# The VM has no disks, PCI hostdevs, or other network devices.
result=0
timeout --kill-after=5 75 runuser -u libvirt-qemu -- qemu-system-x86_64 \
    -enable-kvm -m 1024 -display none -serial stdio -nodefaults -no-reboot \
    -kernel "$work/vmlinuz" -initrd "$work/initrd" -append 'console=ttyS0 quiet net.ifnames=0' \
    -netdev "tap,id=pcg_media,ifname=$tap,script=no,downscript=no" \
    -device virtio-net-pci,netdev=pcg_media \
    -object "filter-dump,id=diag,netdev=pcg_media,file=$work/qemu/guest.pcap" || result=$?
nft list table inet "$namespace" | tee "$work/counters"
exit "$result"
