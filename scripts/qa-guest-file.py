#!/usr/bin/env python3
"""Read a file from a live catalog slot's Windows guest through its QEMU agent.

Finds the active QGA socket by scanning /proc for the running qemu process that
owns the slot directory, then performs guest-file-open/read/close.
"""
from argparse import ArgumentParser
import base64
import json
import socket
import sys
from pathlib import Path
from uuid import uuid4


SLOT_ROOT = Path("/var/lib/pcg-windows-catalog")


def active_agent_socket(slot):
    slot_dir = SLOT_ROOT / slot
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
                if not full.is_absolute():
                    full = Path("/") / full
                return full
    raise RuntimeError(f"No live QGA socket for slot {slot}")


def read_file(sock_path, guest_path, max_chunks=256, chunk_size=65536):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(20)
        connection.connect(str(sock_path))
        with connection.makefile("rwb", buffering=0) as wire:
            nonce = uuid4().int % (2**53)
            wire.write(b"\xff" + json.dumps({"execute": "guest-sync-delimited",
                                             "arguments": {"id": nonce}}).encode() + b"\n")
            for line in wire:
                if line.startswith(b"\xff") and json.loads(line[1:]).get("return") == nonce:
                    break
            else:
                raise RuntimeError("guest agent did not synchronize")

            def call(operation, args):
                request_id = uuid4().hex
                connection.sendall(json.dumps({"execute": operation, "arguments": args,
                                               "id": request_id}).encode() + b"\n")
                for line in wire:
                    if line.startswith(b"\xff"):
                        continue
                    reply = json.loads(line)
                    if reply.get("id") != request_id:
                        continue
                    if "return" not in reply:
                        raise RuntimeError(f"guest agent rejected {operation}")
                    return reply["return"]
                raise RuntimeError("guest agent disconnected")

            handle = call("guest-file-open", {"path": guest_path, "mode": "rb"})
            chunks = []
            try:
                for _ in range(max_chunks):
                    row = call("guest-file-read", {"handle": handle, "count": chunk_size})
                    chunks.append(base64.b64decode(row.get("buf-b64", "")))
                    if row.get("eof"):
                        return b"".join(chunks).decode("utf-8-sig", "replace")
                raise RuntimeError("file exceeded the read limit")
            finally:
                call("guest-file-close", {"handle": handle})


def main():
    parser = ArgumentParser()
    parser.add_argument("slot", help="catalog slot directory, e.g. slot-01")
    parser.add_argument("guest_path", help="absolute Windows guest path")
    parser.add_argument("-o", "--output", type=Path, help="write to this file instead of stdout")
    args = parser.parse_args()
    sock = active_agent_socket(args.slot)
    data = read_file(sock, args.guest_path)
    if args.output:
        args.output.write_text(data)
        print(f"wrote {len(data)} bytes to {args.output}")
    else:
        sys.stdout.write(data)


if __name__ == "__main__":
    main()
