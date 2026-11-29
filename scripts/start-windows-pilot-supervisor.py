"""Join the network namespace of the QEMU process owned by the private QA seat."""
import os
from pathlib import Path
import pwd
import subprocess
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
SEAT_CGROUP = Path("/sys/fs/cgroup/system.slice/pcg-v2-windows-seat01.service")
STUN_RULE = "pcg-windows-qa-stun"


def find_namespace():
    guests = []
    for pid in (SEAT_CGROUP / "cgroup.procs").read_text().split():
        try:
            process = Path("/proc") / pid
            if (process / "exe").resolve(strict=True).name != "qemu-system-x86_64":
                continue
            if b"pcg-v2-windows-installer" in (process / "cmdline").read_bytes().split(b"\0"):
                guests.append(pid)
        except FileNotFoundError:
            continue
    if len(guests) != 1:
        raise RuntimeError("The private Windows seat does not own exactly one QEMU guest")
    name = subprocess.check_output(["ip", "netns", "identify", guests[0]], text=True, timeout=5).strip()
    prefix = "pcg-staging-"
    if not name.startswith(prefix):
        raise RuntimeError("The private Windows seat has no staging network")
    namespace = UUID(name.removeprefix(prefix))
    if name != f"{prefix}{namespace}":
        raise RuntimeError("The private Windows seat has an unexpected network name")
    return name, namespace


def allow_pilot_stun(namespace):
    table = f"pcg_{namespace.hex}"
    link = f"pg{namespace.hex[:12]}"
    if (Path("/sys/class/net") / link / "ifalias").read_text().strip() != f"pcg-staging:{namespace}":
        raise RuntimeError("The private Windows seat has an unexpected network owner")
    chain = ["inet", table, "forward"]
    rules = subprocess.check_output(["nft", "list", "chain", *chain], text=True, timeout=6)
    if f'comment "{STUN_RULE}"' not in rules:
        subprocess.run([
            "nft", "insert", "rule", *chain, "iifname", link, "oifname", "eno1",
            "ip", "saddr", "172.31.254.242", "ip", "daddr", "31.97.46.227",
            "udp", "dport", "27049", "ct", "direction", "original",
            "ct", "state", "{ new, established }", "counter", "accept", "comment", f'"{STUN_RULE}"',
        ], check=True, timeout=6)


def main():
    name, namespace = find_namespace()
    if os.environ.get("PCG_V2_WINDOWS_PILOT_STUN_SENDER") == "1":
        allow_pilot_stun(namespace)
    owner = pwd.getpwuid(ROOT.stat().st_uid)
    python = ROOT.parent / "private-cloud-gaming/.venv/bin/python"
    os.environ["PCG_WINDOWS_PILOT_DATABASE_URL"] = f"dbname=postgres host={ROOT / 'runtime'} port=55442"
    os.execvp("ip", [
        "ip", "netns", "exec", name, "setpriv", "--reuid", str(owner.pw_uid),
        "--regid", str(owner.pw_gid), "--clear-groups", str(python),
        str(ROOT / "scripts/windows-pilot-supervisor.py"), str(namespace),
    ])


if __name__ == "__main__":
    main()
