#!/usr/bin/env python3
"""Read-only check that each passthrough Windows VM has its guest miner."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys


def qemu_slots():
    slots = []
    for process in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            arguments = process.read_bytes().split(b"\0")
        except OSError:
            continue
        if not arguments or not arguments[0].endswith(b"qemu-system-x86_64"):
            continue
        command = b" ".join(arguments).decode("utf-8", "replace")
        if "pcg-windows-" not in command:
            continue
        bdf = re.search(r"vfio-pci,host=([0-9a-fA-F:.]+)", command)
        socket_path = re.search(
            r"id=qga,path=([^,]+)", command
        )
        if bdf and socket_path:
            slots.append((bdf.group(1), socket_path.group(1)))
    return sorted(set(slots))


def query(socket_path):
    sys.path.insert(0, os.getcwd())
    from windows_save_qga import agent, powershell

    command = r"""
$miners = @(Get-Process -Name miner -ErrorAction SilentlyContinue |
    Where-Object SessionId -ne 0)
$gpuRaw = & nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total `
    --format=csv,noheader,nounits 2>$null | Select-Object -First 1
$gpuParts = @()
if ($gpuRaw) {
    $gpuParts = @($gpuRaw -split ',' | ForEach-Object { $_.Trim() })
}
[pscustomobject]@{
    count = $miners.Count
    gpu_utilization_percent = if ($gpuParts.Count -ge 3) { [int]$gpuParts[0] } else { $null }
    vram_used_mib = if ($gpuParts.Count -ge 3) { [int]$gpuParts[1] } else { $null }
    vram_total_mib = if ($gpuParts.Count -ge 3) { [int]$gpuParts[2] } else { $null }
    processes = @($miners | ForEach-Object {
        [pscustomobject]@{
            pid = $_.Id
            session = $_.SessionId
            cpu_seconds = [math]::Round($_.CPU, 1)
        }
    })
} | ConvertTo-Json -Compress -Depth 4
"""
    with agent(socket_path) as send:
        return json.loads(
            powershell(
                send,
                ["-NoProfile", "-NonInteractive", "-Command", command],
                timeout=8,
            )
        )


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--query":
        print(json.dumps(query(sys.argv[2]), separators=(",", ":")))
        return

    results = []
    for bdf, socket_path in qemu_slots():
        try:
            completed = subprocess.run(
                [sys.executable, __file__, "--query", socket_path],
                check=False,
                capture_output=True,
                text=True,
                timeout=12,
            )
            if completed.returncode == 0:
                result = json.loads(completed.stdout)
            else:
                result = {"error": completed.stderr.strip()[-200:] or "query failed"}
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            result = {"error": f"{type(error).__name__}: {error}"}
        results.append({"bdf": bdf, "miner": result})
    print(json.dumps(results, indent=2, sort_keys=True))
    if any(item["miner"].get("count") != 1 for item in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
