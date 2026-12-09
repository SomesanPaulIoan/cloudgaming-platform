#!/usr/bin/env python3
"""Run a PowerShell command in a live catalog slot's guest through QGA."""
import base64
import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4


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
    slot, command = sys.argv[1], sys.argv[2]
    sockpath = active_agent_socket(slot)
    c = socket.socket(socket.AF_UNIX)
    c.settimeout(30)
    c.connect(sockpath)
    w = c.makefile("rwb", buffering=0)
    nonce = uuid4().int % (2**53)
    w.write(b"\xff" + json.dumps({"execute": "guest-sync-delimited",
                                  "arguments": {"id": nonce}}).encode() + b"\n")
    for line in w:
        if line.startswith(b"\xff") and json.loads(line[1:]).get("return") == nonce:
            break

    def call(op, args):
        rid = uuid4().hex
        c.sendall(json.dumps({"execute": op, "arguments": args, "id": rid}).encode() + b"\n")
        for line in w:
            if line.startswith(b"\xff"):
                continue
            r = json.loads(line)
            if r.get("id") == rid:
                if "return" not in r:
                    raise RuntimeError(f"{op}: {r.get('error')}")
                return r["return"]
        raise RuntimeError("disconnect")

    ps = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    pid = call("guest-exec", {"path": ps, "arg": ["-NoProfile", "-NonInteractive",
                              "-ExecutionPolicy", "RemoteSigned", "-Command", command],
                              "capture-output": True})["pid"]
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        st = call("guest-exec-status", {"pid": pid})
        if st.get("exited"):
            sys.stdout.write(base64.b64decode(st.get("out-data", "")).decode("utf-8", "replace"))
            err = base64.b64decode(st.get("err-data", "")).decode("utf-8", "replace")
            if err:
                sys.stderr.write(err)
            sys.exit(0)
        time.sleep(1)
    raise TimeoutError("guest command timed out")


if __name__ == "__main__":
    main()
