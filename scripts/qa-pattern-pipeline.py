#!/usr/bin/env python3
"""Run the native 1440p dynamic pattern/capture/encode probe over QGA."""
from argparse import ArgumentParser
import importlib.util
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from windows_save_qga import WindowsSaveQga, powershell, ready_agent

vdd_spec = importlib.util.spec_from_file_location(
    "windows_vdd_canary", ROOT / "scripts" / "windows-vdd-canary.py")
if vdd_spec is None or vdd_spec.loader is None:
    raise RuntimeError("Could not load the reviewed VDD control helper")
vdd = importlib.util.module_from_spec(vdd_spec)
vdd_spec.loader.exec_module(vdd)
create_device = vdd.create_device
remove_device = vdd.remove_device
set_mode = vdd.set_mode


POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
QA_ROOT = r"C:\ProgramData\CloudGamingPatternQA"
REPORT = QA_ROOT + r"\report.json"


def socket_in_workspace(workspace, name):
    matches = sorted(Path(workspace).glob(f"*/qemu/{name}"), key=lambda path: path.stat().st_mtime)
    if not matches:
        raise RuntimeError(f"No {name} found under the Windows workspace")
    return matches[-1]


def run_as_seat(agent, username, script, arguments, timeout=150):
    command = rf"""
$ErrorActionPreference='Stop'
Add-Type -Path '{QA_ROOT}\CustomerConsole.cs'
$user = Get-LocalUser -Name '{username}'
if (!$user -or !$user.Enabled) {{ throw 'The limited QA seat is unavailable.' }}
$arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "{script}" {arguments}'
$exitCode = [CustomerConsole]::Run($user.SID.Value, '{POWERSHELL}', $arguments, {timeout * 1000})
"PCG_SEAT_EXIT=$exitCode"
"""
    with ready_agent(agent, timeout=30) as send:
        output = powershell(send, [
            "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
            "-Command", command,
        ], timeout=timeout + 30)
    matches = re.findall(r"^PCG_SEAT_EXIT=(\d+)$", output, flags=re.MULTILINE)
    if not matches:
        raise RuntimeError("The seat benchmark did not report an exit code")
    return int(matches[-1])


def read_report(agent):
    with ready_agent(agent, timeout=30) as send:
        handle = send("guest-file-open", {"path": REPORT, "mode": "rb"})
        try:
            chunks = []
            while True:
                row = send("guest-file-read", {"handle": handle, "count": 65536})
                import base64
                chunks.append(base64.b64decode(row.get("buf-b64", "")))
                if row["eof"]:
                    break
        finally:
            send("guest-file-close", {"handle": handle})
    return json.loads(b"".join(chunks).decode("utf-8-sig"))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--seat-user", default="pcg-idle")
    parser.add_argument("--width", type=int, choices=(1920, 2560), default=2560)
    parser.add_argument("--height", type=int, choices=(1080, 1440), default=1440)
    parser.add_argument("--seconds", type=int, choices=range(15, 91), default=45)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if (args.width, args.height) not in ((1920, 1080), (2560, 1440)):
        parser.error("Unsupported display mode")
    if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", args.seat_user):
        parser.error("Invalid limited Windows seat")

    agent = socket_in_workspace(args.workspace, "agent.sock")
    customer_console = ROOT / "guest/windows/CustomerConsole.cs"
    graphics_probe = ROOT / "guest/windows/Test-QAGraphics.ps1"
    pattern_probe = ROOT / "guest/windows/Measure-QAPatternPipeline.ps1"
    for asset in (customer_console, graphics_probe, pattern_probe):
        if not asset.is_file():
            raise RuntimeError(f"Missing benchmark asset {asset.name}")

    created = False
    try:
        created = create_device(agent)
        mode = set_mode(agent, args.width, args.height)
        if not mode.endswith(":0"):
            raise RuntimeError(f"VDD rejected the native mode: {mode}")
        with ready_agent(agent, timeout=30) as send:
            powershell(send, [
                "-NoProfile", "-NonInteractive", "-Command",
                rf"""
$ErrorActionPreference='Stop'
$path='{QA_ROOT}'
$null = [IO.Directory]::CreateDirectory($path)
& icacls.exe $path '/inheritance:r' '/grant:r' '*S-1-5-18:(OI)(CI)F' `
    '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)M' | Out-Null
if ($LASTEXITCODE) {{ throw 'Could not secure the QA benchmark directory.' }}
'QA_DIRECTORY_READY'
""",
            ], timeout=30)
            WindowsSaveQga._write(send, Path(QA_ROOT + r"\CustomerConsole.cs"), customer_console.read_bytes())
            WindowsSaveQga._write(send, Path(QA_ROOT + r"\Test-QAGraphics.ps1"), graphics_probe.read_bytes())
            WindowsSaveQga._write(send, Path(QA_ROOT + r"\Measure-QAPatternPipeline.ps1"), pattern_probe.read_bytes())
        exit_code = run_as_seat(
            agent,
            args.seat_user,
            QA_ROOT + r"\Measure-QAPatternPipeline.ps1",
            f"-Width {args.width} -Height {args.height} -DurationSeconds {args.seconds}",
            timeout=args.seconds + 90,
        )
        report = read_report(agent)
        report["seat_exit_code"] = exit_code
        report["vdd_create"] = str(created)
        report["vdd_mode"] = str(mode)
        if exit_code != 0:
            raise RuntimeError(report.get("error", "Dynamic pattern pipeline failed"))
    finally:
        try:
            removed = remove_device(agent)
        except Exception as error:
            removed = f"cleanup-error:{type(error).__name__}:{error}"
        if "report" in locals():
            report["vdd_remove"] = str(removed)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
