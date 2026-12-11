#!/usr/bin/env python3
"""Accept the official Steam/Rockstar EULA in a live warm slot.

Usage: accept-customer-eula.py <slot-name> [attempts]

Runs the reviewed Accept-CustomerEula.ps1 in the limited customer session
through the existing CustomerConsole controller. It never runs as SYSTEM and
never touches credentials.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windows_interactive import SCRIPTS
from windows_save_qga import WindowsSaveQga, powershell, ready_agent


def active_agent_socket(slot):
    from pathlib import Path
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            cmdline = (proc / "cmdline").read_bytes().replace(b"\0", b" ")
        except (OSError, PermissionError):
            continue
        text = cmdline.decode("utf-8", "replace")
        if "-name pcg-windows-" not in text or f"pcg-windows-catalog/{slot}/" not in text:
            continue
        for part in text.split("path=")[1:]:
            path = part.split(" ")[0].split(",")[0]
            if path.endswith("/agent.sock") and f"pcg-windows-catalog/{slot}/" in path:
                full = Path(path)
                return str(full if full.is_absolute() else Path("/") / full)
    raise RuntimeError(f"No live QGA socket for slot {slot}")


def main():
    slot = sys.argv[1]
    attempts = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    script = __import__("pathlib").Path(__file__).resolve().parents[1] / "guest" / "windows" / "Accept-CustomerEula.ps1"
    from windows_save_qga import WindowsSaveQga
    with ready_agent(active_agent_socket(slot)) as send:
        WindowsSaveQga._write(send, SCRIPTS / "Accept-CustomerEula.ps1", script.read_bytes())
        seat = powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
            "(Get-LocalUser -Name 'pcg-client').SID.Value"], timeout=20)
        if not seat.startswith("S-1-5-21-"):
            raise RuntimeError(f"Unexpected seat SID: {seat}")
        for attempt in range(attempts):
            pwsh = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
            receipt = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                "RemoteSigned", "-Command", rf"""
$ErrorActionPreference='Stop'
Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
$principal = Get-LocalUser -Name 'pcg-client'
$result = [CustomerConsole]::Run($principal.SID.Value, '{pwsh}',
    '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "{SCRIPTS}\Accept-CustomerEula.ps1"', 60000)
"EULA_RESULT:" + $result
"""], timeout=90)
            print(f"attempt {attempt + 1}: {receipt[-200:]}")
            if "CUSTOMER_EULA_ACCEPTED" in receipt:
                return 0
            time.sleep(2)
    return 1


if __name__ == "__main__":
    sys.exit(main())
