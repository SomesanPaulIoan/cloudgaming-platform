#!/usr/bin/env python3
"""Capture and OCR the customer seat screen in a live warm slot."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windows_interactive import SCRIPTS
from windows_save_qga import WindowsSaveQga, powershell, ready_agent


def active_agent_socket(slot):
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
    script = Path(__file__).resolve().parents[1] / "guest" / "windows" / "Ocr-CustomerScreen.ps1"
    pwsh = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    with ready_agent(active_agent_socket(slot)) as send:
        WindowsSaveQga._write(send, SCRIPTS / "Ocr-CustomerScreen.ps1", script.read_bytes())
        receipt = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "RemoteSigned", "-Command", rf"""
$ErrorActionPreference='Stop'
Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
$principal = Get-LocalUser -Name 'pcg-client'
$result = [CustomerConsole]::Run($principal.SID.Value, '{pwsh}',
    '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "{SCRIPTS}\Ocr-CustomerScreen.ps1"', 60000)
"OCR_RUN:" + $result
"""], timeout=90)
        print(receipt[-300:])
        time.sleep(1)
        text = powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
            "Get-Content 'P:\\Profile\\screen-ocr.txt' -Raw -ErrorAction SilentlyContinue"],
            timeout=30)
        print("---OCR TEXT---")
        print(text)


if __name__ == "__main__":
    sys.exit(main())
