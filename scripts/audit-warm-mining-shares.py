#!/usr/bin/env python3
"""Report verified Pearl shares for the current idle warm Windows seats."""
from argparse import ArgumentParser
from glob import glob
import json
from pathlib import Path
import re
from time import monotonic, sleep

from staging_topology import RIG_SLOTS
from windows_save_qga import powershell, ready_agent


def active_agent(workspace):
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
        raise RuntimeError("active QEMU workspace not found")
    return workspace / identity / "qemu" / "agent.sock"


def handoff(workspace):
    runs = sorted(
        (path for path in workspace.glob("warm-*")
         if (path / "handoff.json").is_file()),
        key=lambda path: (path / "handoff.json").stat().st_mtime,
        reverse=True,
    )
    if not runs:
        raise RuntimeError("warm handoff state is missing")
    return json.loads((runs[0] / "handoff.json").read_text())


def share_state(agent, gpu, idle_user, wait_seconds):
    deadline = monotonic() + wait_seconds
    last = None
    while True:
        with ready_agent(agent, timeout=60) as send:
            raw = powershell(send, [
                "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                "-Command",
                "Get-Content -LiteralPath "
                "'C:\\ProgramData\\CloudGamingV2\\pearl-seat-fence.json' -Raw",
            ], timeout=30)
        fence = json.loads(raw.lstrip("\ufeff").strip())
        command = (
            "& 'C:\\ProgramData\\CloudGamingV2\\Control-QAPearlSeat.ps1' "
            "-Action CheckShare "
            f"-Session '{fence['session']}' -Revision {int(fence['revision'])} "
            f"-GpuUuid '{gpu}' -IdleMemoryMaxMiB 512 "
            f"-IdleUser '{idle_user}'"
        )
        with ready_agent(agent, timeout=60) as send:
            raw = powershell(send, [
                "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                "-Command", command,
            ], timeout=60)
        last = json.loads(raw.strip())
        if last.get("outcome") != "MINER_SHARE_PENDING":
            return last
        if monotonic() >= deadline:
            return last
        sleep(5)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("config", nargs="+", help="Windows catalog configuration")
    parser.add_argument("--wait", type=int, default=45)
    arguments = parser.parse_args()

    results = []
    seen = set()
    for pattern in arguments.config:
        for name in sorted(glob(pattern)):
            row = {"config": name}
            try:
                config = json.loads(Path(name).read_text())
                identity = (config["rig"], config["bdf"])
                workspace = Path(config["workspace"])
                if identity in seen:
                    row.update(rig=config["rig"], bdf=config["bdf"],
                               result="SKIPPED_DUPLICATE_CONFIG")
                    results.append(row)
                    print(json.dumps(row, separators=(",", ":")), flush=True)
                    continue
                seen.add(identity)
                state = handoff(workspace)
                row.update(rig=config["rig"], bdf=config["bdf"],
                           phase=state.get("phase"), revision=state.get("revision"))
                if state.get("phase") not in ("idle", "mining"):
                    row["result"] = "SKIPPED_ACTIVE_LEASE"
                else:
                    gpu = RIG_SLOTS[config["rig"]][config["bdf"]].uuid
                    row["mining"] = share_state(
                        active_agent(workspace), gpu,
                        config["permanent"]["idle_user"], arguments.wait)
                    row["result"] = (
                        "MINER_SHARE_ACCEPTED"
                        if row["mining"].get("outcome") == "MINER_SHARE_ACCEPTED"
                        else "MINER_SHARE_NOT_ACCEPTED"
                    )
            except Exception as error:
                row.update(result="ERROR", error=f"{type(error).__name__}: {error}")
            results.append(row)
            print(json.dumps(row, separators=(",", ":")), flush=True)

    accepted = sum(row.get("result") == "MINER_SHARE_ACCEPTED" for row in results)
    skipped = sum(row.get("result") == "SKIPPED_ACTIVE_LEASE" for row in results)
    duplicates = sum(row.get("result") == "SKIPPED_DUPLICATE_CONFIG" for row in results)
    failed = len(results) - accepted - skipped - duplicates
    print(json.dumps({"accepted": accepted, "skipped": skipped,
                      "duplicates": duplicates, "failed": failed},
                     separators=(",", ":")))
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
