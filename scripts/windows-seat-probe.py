"""Check the single Windows QA guest over its private QEMU agent channel."""
import argparse
import base64
import json
from pathlib import Path
import re
import socket
import time

WORKSPACE = Path(__file__).resolve().parents[1] / "runtime/windows-installer"
DEVICE = WORKSPACE / "guest-agent.sock"
POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
CSCRIPT = r"C:\Windows\System32\cscript.exe"
SLMGR = r"C:\Windows\System32\slmgr.vbs"


def channel():
    if WORKSPACE.stat().st_mode & 0o077 or not DEVICE.is_socket():
        raise RuntimeError("Expected the private Windows QA agent socket")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(4)
        client.connect(str(DEVICE))
        with client.makefile("rwb", buffering=0) as stream:
            snapshot = time.monotonic_ns() % (2**53)
            stream.write(b"\xff" + json.dumps({
                "execute": "guest-sync-delimited", "arguments": {"id": snapshot},
            }).encode() + b"\n")
            for response in stream:
                if response.startswith(b"\xff") and json.loads(response[1:]).get("return") == snapshot:
                    yield stream
                    return
    raise RuntimeError("Unable to synchronize with Windows QEMU agent")


def call(stream, operation, args=None):
    stream.write(json.dumps({"execute":operation,"arguments":args or {}}).encode()+b"\n")
    result = json.loads(stream.readline())
    if "return" not in result:
        raise RuntimeError(f"Windows guest agent rejected {operation}")
    return result["return"]


def run(stream, path, *args):
    pid = call(stream,"guest-exec",{"path":path,"arg":args,"capture-output":True})["pid"]
    for _ in range(60):
        record = call(stream,"guest-exec-status",{"pid":pid})
        if record.get("exited"):
            result = base64.b64decode(record.get("out-data","")).decode("utf-8",errors="replace")
            return record.get("exitcode"), result.strip()
        time.sleep(1)
    raise TimeoutError("Windows guest probe exceeded 60 seconds")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status","activate"))
    args = parser.parse_args()
    stream = channel()
    try:
        io = next(stream)
        if args.action == "activate":
            exitcode, _ = run(io,POWERSHELL,"-NoProfile","-NonInteractive","-Command",
                "$a=@(Get-NetAdapter | Where-Object Status -eq Up); "
                "if ($a.Count -ne 1) { exit 2 }; "
                "Set-DnsClientServerAddress -InterfaceIndex $a[0].ifIndex -ServerAddresses '1.1.1.1' "
                "-ErrorAction Stop")
            if exitcode:
                raise RuntimeError("QA network adapter did not accept the DNS configuration")
            _code, output = run(io,CSCRIPT,"//NoLogo",SLMGR,"/ato")
            errors = re.findall(r"\b0x[0-9a-fA-F]{8}\b",output)
            print(json.dumps({"activation_error_codes":errors}))
        info = call(io,"guest-get-osinfo")
        status, license_status = run(io,CSCRIPT,"//NoLogo",SLMGR,"/xpr")
        _code, task = run(io,POWERSHELL,"-NoProfile","-NonInteractive","-Command",
                         r"(Get-ScheduledTask -TaskPath '\CloudGamingV2\' -TaskName 'Pearl-QA').State")
        print(json.dumps({"windows":info.get("pretty-name"),"build":info.get("build-id"),
                          "license_exit":status,"license_status":license_status,
                          "pearl_task_state":task if task in {"Disabled","Ready","Running"} else None}))
    finally:
        stream.close()


if __name__ == "__main__":
    main()
