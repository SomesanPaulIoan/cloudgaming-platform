"""Run an explicitly requested localhost-only command through the pilot QEMU guest agent."""
import argparse
import base64
import json
import re
import subprocess
import sys
import time


def call(domain, name, arguments, *, uri="qemu:///system"):
    response = subprocess.check_output(
        ["virsh", "-c", uri, "qemu-agent-command", domain, "--timeout", "5",
         json.dumps({"execute": name, "arguments": arguments})],
        timeout=9,
    )
    return json.loads(response)["return"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--diagnostic-socket")
    parser.add_argument("domain")
    parser.add_argument("argv", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    uri = "qemu:///system"
    if options.diagnostic_socket:
        match = re.fullmatch(r"/var/tmp/pcg-remote-pci\.([a-zA-Z0-9]{8})/libvirt-sock", options.diagnostic_socket)
        if not match or options.domain != f"pcg-remote-pci-{match[1]}":
            parser.error("Expected the socket and domain of an isolated diagnostic")
        uri += f"?socket={options.diagnostic_socket}"
    elif not re.fullmatch(r"gaming-[0-9a-f-]{36}", options.domain):
        parser.error("Expected a gaming pilot domain")
    if not options.argv or not options.argv[0].startswith("/"):
        parser.error("Executable must have an absolute path")
    remote = call(options.domain, "guest-exec", {
        "path": options.argv[0], "arg": options.argv[1:], "capture-output": True,
    }, uri=uri)
    for _ in range(120):
        status = call(options.domain, "guest-exec-status", {"pid": remote["pid"]}, uri=uri)
        if status.get("exited"):
            sys.stdout.buffer.write(base64.b64decode(status.get("out-data", "")))
            sys.stderr.buffer.write(base64.b64decode(status.get("err-data", "")))
            return status.get("exitcode", 1)
        time.sleep(1)
    raise TimeoutError("Guest command still running")


if __name__ == "__main__":
    sys.exit(main())
