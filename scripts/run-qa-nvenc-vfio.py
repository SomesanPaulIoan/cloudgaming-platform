"""Run the standalone NVENC probe through QGA on a zero-debit disposable VM."""
import argparse
import base64
import json
import os
from pathlib import Path
import runpy
import shlex
import subprocess
import time
from uuid import UUID, uuid4

import requests

from staging_topology import RIG_SLOTS


ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://cloudgaming.ro"
RIG_BDF = {"rig1": "0000:17:00.0", "rig2": "0000:c1:00.0", "rig3": "0000:01:00.0", "rig4": "0000:41:00.0"}
RIG4_SSH = ("ssh", "-i", str(Path.home() / ".ssh/pcg-rig-audit-ed25519"),
            "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=5",
            "paul-ioan-somesan-rig-ai-4@100.80.13.40")
AGENT_RELAY = """
import json, socket, sys
with socket.socket(socket.AF_UNIX) as s:
    s.settimeout(6)
    s.connect(f"/var/lib/pcg-vm/{sys.argv[1]}/qemu/agent.sock")
    s.sendall(sys.stdin.buffer.read().strip() + b"\\n")
    response = s.makefile("rb").readline()
    sys.stdout.buffer.write(response)
"""
GUEST = """
import json, os, pathlib, re, shutil, subprocess, sys, time
dst = pathlib.Path(sys.argv[1])
inventory = subprocess.check_output(
    ["nvidia-smi", "--query-gpu=pci.bus_id,name,driver_version,pstate", "--format=csv,noheader"], text=True)
bdf = inventory.strip().split(",", 1)[0].strip()
if len(inventory.splitlines()) != 1 or not re.fullmatch(r"00000000:[a-fA-F0-9]{2}:[01][a-fA-F0-9]\\.0", bdf):
    raise SystemExit("Expected one assigned NVIDIA GPU: " + inventory.strip())
print(os.uname().release, inventory.strip(), flush=True)
env = dict(os.environ)
env.pop("LD_LIBRARY_PATH", None)
with (dst / "samples.csv").open("xb") as samples:
    subprocess.run([str(dst / "nvenc"), bdf[4:], sys.argv[2], "h264"], stdout=samples,
                   env=env, timeout=150, check=True)

# A native Vulkan render smoke on the assigned adapter. The native-game
# benchmark and per-frame render timing are separate qualification gates.
cube = shutil.which("vkcube")
if cube:
    runtime = f"/run/user/{os.getuid()}"
    env.update(XDG_RUNTIME_DIR=runtime, DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime}/bus")
    try:
        session_env = subprocess.check_output(["systemctl", "--user", "show-environment"],
                                              env=env, text=True, timeout=3)
        for line in session_env.splitlines():
            name, _, value = line.partition("=")
            if name in ("DISPLAY", "XAUTHORITY"):
                env[name] = value
        start = time.monotonic()
        check = subprocess.run([cube, "--c", "300", "--suppress_popups"], env=env,
                               capture_output=True, text=True, timeout=13)
        output = check.stdout + check.stderr
        print("VULKAN_SMOKE", json.dumps({"frames_requested": 300,
            "elapsed_seconds": round(time.monotonic() - start, 3),
            "nvidia_confirmed": check.returncode == 0 and "NVIDIA" in output,
            "exit": check.returncode, "device_line": next((l for l in output.splitlines() if "NVIDIA" in l), None)}))
    except subprocess.SubprocessError as error:
        print("VULKAN_SMOKE", json.dumps({"nvidia_confirmed": False, "error": type(error).__name__}))
else:
    print("VULKAN_SMOKE", json.dumps({"nvidia_confirmed": False, "reason": "vkcube unavailable"}))
"""


def rpc(rig, session, command, **arguments):
    argv = ["sudo", "-n", "python3", "-c", AGENT_RELAY, session]
    if rig != "rig2":
        endpoint = {
            "rig1": "paul-ioan-somesan-rig-ai-1@100.121.132.6",
            "rig3": "paul-ioan-somesan-rig-ai-3@100.123.210.104",
            "rig4": RIG4_SSH[-1],
        }[rig]
        argv = [*RIG4_SSH[:-1], endpoint, shlex.join(argv)]
    wire = json.dumps({"execute": command, "arguments": arguments})
    answer = json.loads(subprocess.check_output(argv, input=wire, text=True, timeout=18))
    if "error" in answer:
        raise RuntimeError(answer["error"]["desc"])
    return answer["return"]


def transfer(rig, session, guest_path, *, data=None, output=None):
    handle = rpc(rig, session, "guest-file-open", path=guest_path, mode="wb" if data else "rb")
    try:
        if data:
            count = rpc(rig, session, "guest-file-write", handle=handle,
                        **{"buf-b64": base64.b64encode(data).decode()})["count"]
            if count != len(data):
                raise IOError("Incomplete binary upload")
            return
        with output.open("xb") as target:
            for _ in range(48):
                chunk = rpc(rig, session, "guest-file-read", handle=handle, count=65536)
                target.write(base64.b64decode(chunk.get("buf-b64", "")))
                if chunk["eof"]:
                    return
            raise IOError("Guest result exceeded output limit")
    finally:
        rpc(rig, session, "guest-file-close", handle=handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rig", choices=RIG_BDF)
    parser.add_argument("output", type=Path)
    parser.add_argument("--bdf", help="Reviewed physical BDF from the rig inventory")
    parser.add_argument("--seconds", type=int, default=120, choices=(30, 60, 120))
    parser.add_argument("--webrtc-smoke", action="store_true", help="Use the existing peer-scoped QA ingress")
    args = parser.parse_args()
    rig = args.rig
    bdf = args.bdf or RIG_BDF[rig]
    if bdf not in RIG_SLOTS[rig]:
        parser.error("The selected BDF is absent from the reviewed topology")
    gpu = RIG_SLOTS[rig][bdf].uuid
    args.output.mkdir(mode=0o700)
    binary = (ROOT / "runtime/phase9/nvenc-isolation").read_bytes()
    if not binary.startswith(b"\x7fELF") or len(binary) > 65536:
        raise ValueError("Expected the local isolation ELF")
    qa_identity = runpy.run_path(str(ROOT / "scripts/run-qa-gaming-benchmark.py"))["qa_identity"]
    with qa_identity(rig, gpu, media_acl=False) as qa, requests.Session() as web:
        web.headers["Origin"] = ORIGIN

        def call(method, route, **kwargs):
            response = web.request(method, ORIGIN + route, timeout=12, **kwargs)
            if not response.ok:
                raise RuntimeError(f"{route}: {response.status_code} {response.text[:240]}")
            return response.json()

        call("POST", "/api/login", json={key: qa[key] for key in ("email", "password")})
        session = str(UUID(call("POST", "/api/sessions", json={
            "qa": True, "rig": rig, "gpu": gpu, "game_app_id": 271590,
            "duration_seconds": 1800, "request_id": str(uuid4()),
            **({"qa_transport": "webrtc"} if args.webrtc_smoke else {}),
        })["id"]))
        route = "/api/sessions/" + session
        try:
            for _ in range(160):
                state = call("GET", route)["state"]
                if state == "READY":
                    break
                if state in ("COMPLETED", "FAILED", "STOPPING", "CLEANING"):
                    raise RuntimeError(f"VM: {state}")
                time.sleep(2)
            else:
                raise TimeoutError("VM readiness")
            ready = call("GET", route)
            if args.webrtc_smoke and ready.get("transport") != "webrtc":
                raise RuntimeError("QA worker did not report WebRTC READY")
            print(f"{rig} VFIO QA ready; transport={ready.get('transport')}; no external player connected", flush=True)
            guest_dir = "/tmp/pcg-nvenc-" + session
            guest_binary = guest_dir + "/nvenc"
            setup = rpc(rig, session, "guest-exec", path="/usr/bin/install",
                        arg=["-d", "-m", "700", "-o", "gaming", "-g", "gaming", guest_dir])["pid"]

            def finish(pid, timeout):
                end = time.monotonic() + timeout
                while time.monotonic() < end:
                    status = rpc(rig, session, "guest-exec-status", pid=pid)
                    if status["exited"]:
                        output = base64.b64decode(status.get("out-data", "")).decode()
                        error = base64.b64decode(status.get("err-data", "")).decode()
                        if status.get("exitcode") != 0:
                            raise RuntimeError(error or str(status.get("exitcode")))
                        return output, error
                    time.sleep(2)
                raise TimeoutError("Guest probe deadline")

            finish(setup, 8)
            transfer(rig, session, guest_binary, data=binary)
            pid = rpc(rig, session, "guest-exec", path="/usr/bin/chmod",
                      arg=["755", guest_binary])["pid"]
            finish(pid, 8)
            pid = rpc(rig, session, "guest-exec", path="/usr/sbin/runuser",
                      arg=["-u", "gaming", "--", "/usr/bin/python3", "-c", GUEST, guest_dir, str(args.seconds)],
                      **{"capture-output": True})["pid"]
            inventory, sdk = finish(pid, args.seconds + 35)
            (args.output / "guest.txt").write_text(inventory + sdk)
            transfer(rig, session, guest_dir + "/samples.csv", output=args.output / "samples.csv")
        finally:
            for attempt in range(8):
                try:
                    response = web.post(ORIGIN + route + "/stop", json={}, timeout=6)
                except (requests.ConnectionError, requests.Timeout):
                    if attempt == 7:
                        raise
                else:
                    if response.ok:
                        break
                    if response.status_code not in (502, 503, 504) or attempt == 7:
                        response.raise_for_status()
                time.sleep(2)
            for _ in range(65):
                state = call("GET", route)["state"]
                if state in ("COMPLETED", "FAILED"):
                    print(f"QA cleanup {state}", flush=True)
                    break
                time.sleep(2)
            else:
                raise TimeoutError("No QA cleanup confirmation")


if __name__ == "__main__":
    os.umask(0o077)
    main()
