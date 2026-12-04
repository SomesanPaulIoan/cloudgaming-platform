"""Capture a frame from the private QMP console of an isolated Windows boot."""
import argparse
import json
from pathlib import Path
import socket
import time


def capture(work, press_enter=False):
    sock = socket.socket(socket.AF_UNIX)
    sock.settimeout(8)
    try:
        sock.connect(str(work / "qmp.sock"))
        with sock.makefile("rwb") as stream:
            if "QMP" not in json.loads(stream.readline()):
                raise RuntimeError("Invalid QMP greeting")

            def command(name, arguments=None):
                stream.write(json.dumps({"execute": name, "arguments": arguments or {}}).encode() + b"\n")
                stream.flush()
                while raw := stream.readline():
                    reply = json.loads(raw)
                    if "event" in reply:
                        continue
                    if "error" in reply:
                        raise RuntimeError(reply["error"])
                    return reply["return"]
                raise RuntimeError("QMP closed")

            command("qmp_capabilities")
            if press_enter:
                command("send-key", {"keys": [{"type": "qcode", "data": "ret"}]})
            path = work / f"frame-{time.time_ns()}.ppm"
            command("screendump", {"filename": str(path)})
            print(path)
    finally:
        sock.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--press-enter", action="store_true")
    args = parser.parse_args()
    capture(args.work.resolve(strict=True), args.press_enter)
