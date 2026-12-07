#!/usr/bin/env python3
"""Roll out the four-game Windows catalog one healthy slot at a time."""
from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

import psycopg
from psycopg.rows import dict_row

from staging_topology import RIG_SLOTS


EXPECTED_APPS = {
    730, 1091500, 1174180, 271590, 3240220, 990080,
    570, 2357570, 578080, 236390, 230410,
}
HOSTS = {
    "rig1": "paul-ioan-somesan-rig-ai-1@100.121.132.6",
    "rig2": "paul-ioan-somesan-rig-ai-2",
    "rig3": "paul-ioan-somesan-rig-ai-3@100.123.210.104",
    "rig4": "paul-ioan-somesan-rig-ai-4@100.80.13.40",
}
SLOTS = (
    ("rig2", "warm01", "0000:01:00.0"),
    ("rig2", "warm81", "0000:81:00.0"),
    ("rig2", "warm82", "0000:82:00.0"),
    ("rig2", "warmc1", "0000:c1:00.0"),
    ("rig2", "warmc2", "0000:c2:00.0"),
    ("rig1", "warm-rig1-17", "0000:17:00.0"),
    ("rig1", "warm-rig1-65", "0000:65:00.0"),
    ("rig1", "warm-rig1-b3", "0000:b3:00.0"),
    ("rig1", "warm-rig1-b4", "0000:b4:00.0"),
    ("rig3", "warm-rig3-01", "0000:01:00.0"),
    ("rig3", "warm-rig3-41", "0000:41:00.0"),
    ("rig3", "warm-rig3-42", "0000:42:00.0"),
    ("rig3", "warm-rig3-81", "0000:81:00.0"),
    ("rig3", "warm-rig3-c1", "0000:c1:00.0"),
    ("rig4", "warm-rig4-01", "0000:01:00.0"),
    ("rig4", "warm-rig4-41", "0000:41:00.0"),
    ("rig4", "warm-rig4-42", "0000:42:00.0"),
    ("rig4", "warm-rig4-81", "0000:81:00.0"),
    ("rig4", "warm-rig4-c1", "0000:c1:00.0"),
)
RELEASE_ROOT = "/opt/cloudgaming-windows-all-current"
SSH_KEY = Path.home() / ".ssh" / "pcg-rig-audit-ed25519"
DSN = os.environ.get(
    "DATABASE_URL",
    "dbname=postgres host=/home/paul-ioan-somesan-rig-ai-2/"
    "private-cloud-gaming/runtime/socket port=55432",
)


REMOTE_VERIFY = r'''
import json
from pathlib import Path
import re
import sys
from time import monotonic, sleep

sys.path.insert(0, "/opt/cloudgaming-windows-all-current")
from staging_topology import RIG_SLOTS
from windows_save_qga import powershell, ready_agent

configuration = json.loads(Path(sys.argv[1]).read_text())
workspace = Path(configuration["workspace"])
identity = None
for process in Path("/proc").glob("[0-9]*/cmdline"):
    try:
        arguments = process.read_bytes().split(b"\0")
    except OSError:
        continue
    command = b" ".join(arguments)
    if (arguments and arguments[0].endswith(b"qemu-system-x86_64")
            and str(workspace).encode() in command):
        match = re.search(rb"pcg-windows-([0-9a-f-]{36})", command)
        if match:
            identity = match.group(1).decode()
            break
if identity is None:
    raise SystemExit("Could not identify the active QEMU workspace")
agent = workspace / identity / "qemu" / "agent.sock"
runs = sorted(
    (path for path in workspace.glob("warm-*")
     if (path / "handoff.json").is_file()),
    key=lambda path: (path / "handoff.json").stat().st_mtime,
    reverse=True,
)
if not runs:
    raise SystemExit("The active warm handoff state is missing")
handoff = json.loads((runs[0] / "handoff.json").read_text())
if handoff.get("phase") not in ("idle", "mining"):
    raise SystemExit(f"Unexpected warm phase: {handoff.get('phase')}")

deadline = monotonic() + 900
last = None
while monotonic() < deadline:
    with ready_agent(agent, timeout=60) as send:
        raw = powershell(send, [
            "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
            "-Command",
            "Get-Content -LiteralPath 'C:\\ProgramData\\CloudGamingV2\\pearl-seat-fence.json' -Raw",
        ], timeout=30)
    fence = json.loads(raw.lstrip("\ufeff").strip())
    if fence.get("action") != "Resume":
        raise SystemExit(f"Unexpected Pearl fence action: {fence.get('action')}")
    command = (
        "& 'C:\\ProgramData\\CloudGamingV2\\Control-QAPearlSeat.ps1' "
        "-Action CheckShare "
        f"-Session '{fence['session']}' -Revision {int(fence['revision'])} "
        f"-GpuUuid '{RIG_SLOTS[__RIG__][__BDF__].uuid}' "
        "-IdleMemoryMaxMiB 512 -IdleUser 'pcg-idle'"
    )
    with ready_agent(agent, timeout=60) as send:
        raw = powershell(send, [
            "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
            "-Command", command,
        ], timeout=60)
    last = json.loads(raw.strip())
    if last.get("outcome") == "MINER_SHARE_ACCEPTED":
        print(json.dumps({"handoff": handoff, "fence": fence, "mining": last},
                         separators=(",", ":")), flush=True)
        raise SystemExit(0)
    if last.get("outcome") != "MINER_SHARE_PENDING":
        raise SystemExit(f"Unverified mining state: {last}")
    sleep(5)
raise SystemExit(f"Mining share was not accepted within eight minutes: {last}")
'''


def ssh(rig, command, *, input_text=None, timeout=540):
    if rig == "rig2":
        run = subprocess.run(
            ["bash", "-lc", command], input=input_text, text=True,
            capture_output=True, timeout=timeout, check=False)
    else:
        run = subprocess.run([
            "ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4",
            "-i", str(SSH_KEY), HOSTS[rig], command,
        ], input=input_text, text=True, capture_output=True, timeout=timeout,
            check=False)
    if run.returncode:
        raise RuntimeError(
            f"{rig} command failed ({run.returncode}): "
            f"{(run.stderr or run.stdout).strip()[-2000:]}")
    return run.stdout.strip()


def slot_row(conn, gpu):
    return conn.execute(
        """SELECT rig,gpu,state,detail,apps,last_seen,
                  EXTRACT(epoch FROM now()-last_seen) AS age_seconds,
                  license_code,license_edition
           FROM windows_catalog_slots WHERE gpu=%s""", (gpu,)).fetchone()


def healthy(row):
    return bool(
        row and row["state"] == "idle"
        and set(row["apps"]) == EXPECTED_APPS
        and row["age_seconds"] <= 30
        and row["license_code"] == "WINDOWS_LICENSE_INACTIVE"
        and "professional edition" in (row["license_edition"] or "").casefold()
    )


def verify_slot(rig, unit, gpu, started):
    service = f"pcg-v2-windows-catalog@{unit}.service"
    configuration = f"/etc/pcg-windows-catalog-{unit}.json"
    # First-time Windows prerequisite and indirect-display servicing can take
    # longer than eight minutes on a fresh permanent boot. Keep the rollout
    # strictly sequential, but do not restart an otherwise progressing slot
    # merely because that one-time provisioning phase crossed the old limit.
    deadline = monotonic() + 1200
    ready = False
    row = None
    while monotonic() < deadline:
        active = ssh(
            rig, f"systemctl show -p ActiveState --value '{service}'", timeout=30)
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            row = slot_row(conn, gpu)
        log = ssh(rig, (
            f"journalctl --no-pager -u '{service}' "
            f"--since '{started.strftime('%Y-%m-%d %H:%M:%S UTC')}'"
        ), timeout=60)
        ready = "Permanent Windows catalog worker ready for leases" in log
        if active == "active" and ready and healthy(row):
            break
        sleep(10)
    else:
        raise RuntimeError(
            f"{rig} {unit} did not become healthy: active={active} "
            f"ready={ready} row={row}")

    verify = REMOTE_VERIFY.replace("__RIG__", repr(rig)).replace(
        "__BDF__", repr(SLOTS_BY_UNIT[unit][1]))
    output = ssh(
        rig,
        f"sudo -n env PYTHONPATH={RELEASE_ROOT} /usr/bin/python3 -B - "
        f"{configuration}",
        input_text=verify, timeout=540)
    evidence = json.loads(output.splitlines()[-1])
    if evidence["mining"]["outcome"] != "MINER_SHARE_ACCEPTED":
        raise RuntimeError(f"{rig} {unit} did not confirm a fresh mining share")
    return row, evidence


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--slot", action="append", default=[],
                        help="Restart only this systemd instance suffix")
    parser.add_argument("--skip-ready", action="store_true",
                        help="Skip slots that already report six apps and a fresh heartbeat")
    parser.add_argument(
        "--allow-active-elsewhere", action="store_true",
        help="Allow a non-terminal session on a slot not selected for this rollout")
    arguments = parser.parse_args()
    requested = set(arguments.slot)
    unknown = requested - set(SLOTS_BY_UNIT)
    if unknown:
        raise SystemExit(f"Unknown slots: {', '.join(sorted(unknown))}")

    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        active = conn.execute(
            """SELECT count(*) AS count FROM sessions
               WHERE state NOT IN ('FAILED','COMPLETED')"""
        ).fetchone()["count"]
    if active and not arguments.allow_active_elsewhere:
        raise SystemExit(f"Refusing rollout with {active} non-terminal sessions")

    for rig, unit, bdf in SLOTS:
        if requested and unit not in requested:
            continue
        gpu = RIG_SLOTS[rig][bdf].uuid
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            current = slot_row(conn, gpu)
        if current and current["state"] != "idle":
            raise SystemExit(f"Refusing to restart non-idle slot {unit}: {current['state']}")
        if arguments.skip_ready and healthy(current):
            print(json.dumps({"slot": unit, "result": "ALREADY_HEALTHY"},
                             separators=(",", ":")), flush=True)
            continue

        started = datetime.now(timezone.utc) - timedelta(seconds=2)
        service = f"pcg-v2-windows-catalog@{unit}.service"
        print(json.dumps({"slot": unit, "result": "RESTARTING"},
                         separators=(",", ":")), flush=True)
        # The unit's graceful stop includes the Windows guest shutdown and can
        # legitimately exceed three minutes while a prerequisite probe drains.
        ssh(rig, f"sudo -n systemctl restart '{service}'", timeout=900)
        row, evidence = verify_slot(rig, unit, gpu, started)
        print(json.dumps({
            "slot": unit,
            "result": "HEALTHY",
            "state": row["state"],
            "apps": sorted(row["apps"]),
            "heartbeat_age_seconds": round(float(row["age_seconds"]), 1),
            "handoff": evidence["handoff"],
            "mining": evidence["mining"]["outcome"],
        }, separators=(",", ":")), flush=True)

    if requested:
        print(json.dumps({"result": "REQUESTED_SLOTS_HEALTHY"}, separators=(",", ":")))
        return

    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        rows = conn.execute(
            """SELECT rig,gpu,state,detail,apps,last_seen,
                      EXTRACT(epoch FROM now()-last_seen) AS age_seconds,
                      license_code,license_edition
               FROM windows_catalog_slots ORDER BY rig,gpu"""
        ).fetchall()
    if len(rows) != 19 or not all(healthy(row) for row in rows):
        bad = [row for row in rows if not healthy(row)]
        raise SystemExit(f"Fleet is not fully healthy after rollout: {bad}")
    print(json.dumps({"result": "FLEET_HEALTHY", "slots": len(rows)},
                     separators=(",", ":")))


SLOTS_BY_UNIT = {
    unit: (rig, bdf) for rig, unit, bdf in SLOTS
}


if __name__ == "__main__":
    main()
