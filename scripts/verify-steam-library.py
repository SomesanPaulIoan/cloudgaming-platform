#!/usr/bin/env python3
"""Wait for and verify selected Steam installs through the Windows guest agent."""
from argparse import ArgumentParser
import base64
from datetime import datetime, timezone
import json
from pathlib import Path, PureWindowsPath
import re
import sys
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windows_save_qga import ready_agent
from windows_games import GAMES as WINDOWS_GAMES


NEW_APP_IDS = (570, 2357570, 578080, 236390, 230410)
DEFAULT_AGENT = Path(
    "/var/tmp/pcg-steam-download-20261205-expanded/agent.sock"
)


def guest_exec(send, script, timeout):
    process = send("guest-exec", {
        "path": r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
        "arg": ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-Command", script],
        "capture-output": True,
    })
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        record = send("guest-exec-status", {"pid": process["pid"]})
        if record.get("exited"):
            stdout = base64.b64decode(
                record.get("out-data", ""), validate=True
            ).decode("utf-8", "replace")
            stderr = base64.b64decode(
                record.get("err-data", ""), validate=True
            ).decode("utf-8", "replace")
            if record.get("exitcode") != 0 or record.get("out-truncated"):
                raise RuntimeError(
                    f"Windows verification failed ({record.get('exitcode')}): "
                    f"{(stderr or stdout).strip()[-1200:]}"
                )
            return stdout.strip()
        sleep(0.2)
    raise TimeoutError("Windows verification command timed out")


def manifest_record(send, app_id):
    script = rf"""
$ErrorActionPreference = 'Stop'
function Field([string]$Text, [string]$Name) {{
    $match = [regex]::Match(
        $Text,
        '(?m)^\s*"' + [regex]::Escape($Name) + '"\s+"([^"]*)"')
    if ($match.Success) {{ return $match.Groups[1].Value }}
    return $null
}}
$manifest = 'G:\SteamLibrary\steamapps\appmanifest_{int(app_id)}.acf'
if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) {{
    [pscustomobject]@{{present=$false; appid={int(app_id)}}} | ConvertTo-Json -Compress
    return
}}
$text = [IO.File]::ReadAllText($manifest)
[pscustomobject]@{{
    present = $true
    appid = {int(app_id)}
    StateFlags = Field $text 'StateFlags'
    buildid = Field $text 'buildid'
    SizeOnDisk = Field $text 'SizeOnDisk'
    BytesDownloaded = Field $text 'BytesDownloaded'
    BytesToDownload = Field $text 'BytesToDownload'
    StagingSize = Field $text 'StagingSize'
    UpdateResult = Field $text 'UpdateResult'
    installdir = Field $text 'installdir'
    manifest_mtime_utc = (Get-Item -LiteralPath $manifest).LastWriteTimeUtc.ToString('o')
}} | ConvertTo-Json -Compress
"""
    return json.loads(guest_exec(send, script, 90))


def verify_game(send, app_id):
    script = rf"""
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
$manifest = 'G:\SteamLibrary\steamapps\appmanifest_{int(app_id)}.acf'
function Field([string]$Text, [string]$Name) {{
    $match = [regex]::Match(
        $Text,
        '(?m)^\s*"' + [regex]::Escape($Name) + '"\s+"([^"]*)"')
    if ($match.Success) {{ return $match.Groups[1].Value }}
    return $null
}}
if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) {{
    throw 'Steam manifest is missing.'
}}
$text = [IO.File]::ReadAllText($manifest)
$installDir = Field $text 'installdir'
if (!$installDir -or $installDir -match '[\\/]') {{
    throw 'Steam install directory is invalid.'
}}
$root = Join-Path 'G:\SteamLibrary\steamapps\common' $installDir
if (!(Test-Path -LiteralPath $root -PathType Container)) {{
    throw 'Steam install directory does not exist.'
}}
$files = @(Get-ChildItem -LiteralPath $root -File -Recurse -Force)
$payloadBytes = ($files | Measure-Object -Property Length -Sum).Sum
if ($null -eq $payloadBytes) {{ $payloadBytes = 0 }}
[pscustomobject]@{{
    appid = {int(app_id)}
    StateFlags = Field $text 'StateFlags'
    buildid = Field $text 'buildid'
    SizeOnDisk = [int64](Field $text 'SizeOnDisk')
    BytesDownloaded = [int64](Field $text 'BytesDownloaded')
    BytesToDownload = [int64](Field $text 'BytesToDownload')
    StagingSize = [int64](Field $text 'StagingSize')
    UpdateResult = [int64](Field $text 'UpdateResult')
    install_dir = $installDir
    file_count = $files.Count
    payload_bytes = [int64]$payloadBytes
    manifest_sha256 = (Get-FileHash -LiteralPath $manifest -Algorithm SHA256).Hash.ToLowerInvariant()
    manifest_mtime_utc = (Get-Item -LiteralPath $manifest).LastWriteTimeUtc.ToString('o')
}} | ConvertTo-Json -Compress
"""
    record = json.loads(guest_exec(send, script, 900))
    spec = WINDOWS_GAMES[app_id]
    executable = PureWindowsPath("G:/SteamLibrary/steamapps/common") / spec.install_dir / spec.executable
    exe_script = rf"""
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
        $path = '{str(executable).replace("'", "''")}'
if (!(Test-Path -LiteralPath $path -PathType Leaf)) {{
    throw 'Game executable is missing.'
}}
$item = Get-Item -LiteralPath $path
$signature = Get-AuthenticodeSignature -LiteralPath $path
[pscustomobject]@{{
    path = $path
    length = $item.Length
    sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    signature_status = [string]$signature.Status
    signer = if ($signature.SignerCertificate) {{
        $signature.SignerCertificate.Subject
    }} else {{ $null }}
}} | ConvertTo-Json -Compress
"""
    executable_record = json.loads(guest_exec(send, exe_script, 240))
    record["executable"] = executable_record
    record["verified_at"] = datetime.now(timezone.utc).isoformat()
    errors = []
    if record["StateFlags"] != "4":
        errors.append("StateFlags is not 4")
    if not re.fullmatch(r"[1-9][0-9]{0,14}", record["buildid"] or ""):
        errors.append("buildid is not complete")
    if record["SizeOnDisk"] <= 0:
        errors.append("SizeOnDisk is empty")
    if record["BytesDownloaded"] != record["BytesToDownload"]:
        errors.append("download byte count is incomplete")
    # Steam leaves UpdateResult=2 after resuming a paused update that reached
    # Fully Installed (StateFlags=4). Completion bytes and the payload manifest
    # below remain the authoritative checks.
    if record["StagingSize"] != 0 or record["UpdateResult"] not in (0, 2):
        errors.append("Steam staging/update did not finish cleanly")
    if record["file_count"] <= 0 or record["payload_bytes"] != record["SizeOnDisk"]:
        errors.append("payload file count/size does not match Steam")
    if record["install_dir"] != spec.install_dir:
        errors.append("Steam install directory changed")
    if not re.fullmatch(r"[0-9a-f]{64}", executable_record["sha256"] or ""):
        errors.append("executable SHA-256 is invalid")
    if executable_record["signature_status"] != "Valid":
        errors.append("executable Authenticode signature is not valid")
    if errors:
        raise RuntimeError(f"Steam AppID {app_id} failed verification: {', '.join(errors)}")
    return record


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--agent", type=Path, default=DEFAULT_AGENT)
    parser.add_argument("--app-id", type=int, action="append", default=[])
    parser.add_argument("--wait-seconds", type=int, default=0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    app_ids = tuple(args.app_id or NEW_APP_IDS)
    unknown = set(app_ids) - set(NEW_APP_IDS)
    if unknown:
        parser.error(f"Unsupported AppIDs: {sorted(unknown)}")
    deadline = monotonic() + args.wait_seconds
    while True:
        with ready_agent(args.agent, timeout=120) as send:
            manifests = [manifest_record(send, app_id) for app_id in app_ids]
        pending = [
            row["appid"] for row in manifests
            if not row.get("present") or row.get("StateFlags") != "4"
        ]
        if not pending:
            break
        if monotonic() >= deadline:
            raise SystemExit(f"Steam installs are not complete: {pending}")
        print(json.dumps({
            "result": "WAITING",
            "manifests": manifests,
        }, separators=(",", ":")), flush=True)
        sleep(min(60, max(1, deadline - monotonic())))
    with ready_agent(args.agent, timeout=120) as send:
        records = [verify_game(send, app_id) for app_id in app_ids]
    result = {
        "result": "VERIFIED",
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "games": records,
    }
    rendered = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
