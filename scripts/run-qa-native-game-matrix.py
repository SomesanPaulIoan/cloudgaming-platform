"""Measure game-side frame times on zero-debit Rig 2 QA VMs without a browser peer."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import time
import traceback
from statistics import mean
from uuid import UUID, uuid4

import requests
from staging_topology import RIG_SLOTS, QA_VM_PROFILES

ROOT = Path(__file__).resolve().parents[1]
API = runpy.run_path(str(ROOT / "scripts/run-qa-nvenc-vfio.py"))
IDENTITY = runpy.run_path(str(ROOT / "scripts/run-qa-gaming-benchmark.py"))["qa_identity"]
ORIGIN = API["ORIGIN"]
RIG = "rig2"
BULK_RELAY = r"""
import base64, json, socket, sys
from uuid import UUID

session, destination = str(UUID(sys.argv[1])), sys.argv[2]
if destination not in ("/tmp/pcg-qa-stk-package.tar.gz", "/tmp/pcg-qa-moonlight.AppImage"):
    raise RuntimeError("Unexpected QA artifact destination")
with socket.socket(socket.AF_UNIX) as sock:
    sock.settimeout(10)
    sock.connect(f"/var/lib/pcg-vm/{session}/qemu/agent.sock")
    response = sock.makefile("rb")

    def rpc(command, **args):
        sock.sendall(json.dumps({"execute": command, "arguments": args}).encode() + bytes([10]))
        reply = json.loads(response.readline())
        if "error" in reply:
            raise RuntimeError(reply["error"]["desc"])
        return reply["return"]

    handle = rpc("guest-file-open", path=destination, mode="wb")
    try:
        while data := sys.stdin.buffer.read(512 * 1024):
            chunk = base64.b64encode(data).decode()
            if rpc("guest-file-write", handle=handle, **{"buf-b64": chunk})["count"] != len(data):
                raise RuntimeError("Partial guest file write")
    finally:
        rpc("guest-file-close", handle=handle)
"""


def run(profile, output, library, placement=None, sunshine=False, unpaced=False, architecture=False):
    gpu = RIG_SLOTS[RIG]["0000:01:00.0"].uuid
    vcpus, ram = QA_VM_PROFILES[profile]
    with IDENTITY(RIG, gpu, media_acl=False) as qa, requests.Session() as browser:
        browser.headers["Origin"] = ORIGIN

        def call(method, route, **kwargs):
            response = browser.request(method, ORIGIN + route, timeout=12, **kwargs)
            if not response.ok:
                raise RuntimeError(f"{route}: HTTP {response.status_code}")
            return response.json()

        call("POST", "/api/login", json={key: qa[key] for key in ("email", "password")})
        sid = str(UUID(call("POST", "/api/sessions", json={
            "qa": True, "rig": RIG, "gpu": gpu, "game_app_id": 271590, "qa_hardware": profile,
            "duration_seconds": 1800, "request_id": str(uuid4()),
            **({"qa_architecture": "B"} if architecture else {}),
        })["id"]))
        route = "/api/sessions/" + sid

        def rpc(command, **arguments):
            return API["rpc"](RIG, sid, command, **arguments)

        def spawn(path, args):
            return rpc("guest-exec", path=path, arg=args, **{"capture-output": True})["pid"]

        def wait(pid, seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                status = rpc("guest-exec-status", pid=pid)
                if status["exited"]:
                    if status["exitcode"] or status.get("out-truncated"):
                        raise RuntimeError(base64.b64decode(status.get("err-data", "")).decode(errors="replace")[-1200:])
                    return base64.b64decode(status.get("out-data", "")).decode()
                time.sleep(2)
            raise TimeoutError("QA guest probe deadline")

        def stage_artifact(source, destination):
            with source.open("rb") as artifact:
                subprocess.run(["sudo", "-n", "python3", "-c", BULK_RELAY, sid, destination],
                               stdin=artifact, timeout=85, check=True)
            wait(spawn("/bin/chmod", ["0444", destination]), 8)

        try:
            for _ in range(165):
                state = call("GET", route)["state"]
                if state == "READY":
                    break
                if state in ("COMPLETED", "FAILED", "STOPPING", "CLEANING"):
                    raise RuntimeError(f"{profile} stopped before READY ({state})")
                time.sleep(2)
            else:
                raise TimeoutError(f"{profile} did not reach READY")
            info = wait(spawn("/usr/bin/python3", ["-c", """
import os,json,subprocess
ram = int(next(x for x in open('/proc/meminfo') if x.startswith('MemTotal:')).split()[1]) // 1024
gpu = subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version,pci.bus_id','--format=csv,noheader'], text=True).strip()
print(json.dumps(dict(vcpus=os.cpu_count(),ramMiB=ram,gpu=gpu,
    topology=subprocess.check_output(['lscpu','-p=CPU,CORE,SOCKET,NODE'],text=True).splitlines())))
"""]), 10)
            actual = json.loads(info)
            if actual["vcpus"] != vcpus or not ram - 2048 < actual["ramMiB"] <= ram or "RTX 4090" not in actual["gpu"]:
                raise RuntimeError(f"Unexpected QA hardware: {actual}")
            if placement:
                mapping = subprocess.check_output(["sudo","-n","python3",str(ROOT/"scripts/qa-pin-rig4-vcpu.py"),
                    sid,"--rig","rig2","--placement",placement], text=True, timeout=10)
                actual["placement"] = json.loads(mapping)
            wait(spawn("/usr/bin/install", ["-m","0644","/dev/null","/run/pcg-qa-native"]),10)
            if sunshine:
                moonlight_cache = ROOT / "runtime/phase13/Moonlight.AppImage"
                if moonlight_cache.is_file():
                    stage_artifact(moonlight_cache, "/tmp/pcg-qa-moonlight.AppImage")
                source = (ROOT / "scripts/qa-sunshine-loopback.py").read_text()
                print("8x16 READY, starting Sunshine with hardware Moonlight on NVIDIA Xorg", flush=True)
                probe = spawn("/usr/sbin/runuser", ["-u", "gaming", "--", "/usr/bin/python3",
                              "-c", source, "75", "hardware-xorg"])
                try:
                    result = wait(probe, 275)
                except RuntimeError:
                    status = rpc("guest-exec-status", pid=probe)
                    print(base64.b64decode(status.get("out-data", "")).decode(errors="replace"), flush=True)
                    raise
                (output / "sunshine.log").write_text(result)
                print(result, flush=True)
                return
            source = (ROOT / "scripts/qa-gaming-motion.py").read_text()
            fixture = "/dev/disk/by-id/virtio-pcg-qa-stk"
            print(f"{profile} verifying read-only SuperTuxKart fixture", flush=True)
            wait(spawn("/bin/sh", ["-ec",
                'test -b "$1" && test "$(blockdev --getro "$1")" = 1 && '
                'umask 022 && head -c 735211939 "$1" > /tmp/pcg-qa-stk-package.tar.gz',
                "qa-fixture", fixture]), 30)
            scene = "kart-native"
            print(f"{profile} READY, starting {scene}", flush=True)
            run_id=spawn("/usr/sbin/runuser",["-u","gaming","--","/usr/bin/python3","-c",source,
                "120",scene,base64.b64encode(library).decode(),
                *(["unpaced"] if unpaced else [])])
            for _ in range(105):
                if wait(spawn("/bin/sh",["-c","test ! -e /tmp/pcg-qa-kart-ready || echo ready"]), 8).strip():
                    break
                done=rpc("guest-exec-status",pid=run_id)
                if done["exited"]:
                    raise RuntimeError(base64.b64decode(done.get("err-data","")).decode(errors="replace")[-1200:])
                time.sleep(1)
            else:
                raise TimeoutError("3D workload did not start")
            sampler=spawn("/usr/bin/python3",["-c",(ROOT/"scripts/qa-guest-resources.py").read_text(),"120"])
            wait(run_id, 170)
            wait(sampler, 25)
            API["transfer"](RIG,sid,"/tmp/pcg-qa-sdl-frames.csv",output=output/f"{profile}-frames.csv")
            API["transfer"](RIG,sid,"/tmp/pcg-qa-resources.jsonl",output=output/f"{profile}-resources.jsonl")
            log=wait(spawn("/usr/bin/tail",["-c","16000","/tmp/pcg-qa-kart.log"]),10)
            frames=[]
            for line in (output/f"{profile}-frames.csv").read_text().splitlines():
                ts, ms = map(int,line.split(","))
                frames.append((ts,ms/1e6))
            if not frames:
                raise RuntimeError("Missing OpenGL swap trace")
            origin=frames[0][0]
            samples=sorted(v for ts,v in frames if 10 <= (ts-origin)/1e9 <= 110)
            if len(samples)<1000:
                raise RuntimeError("Missing game-side frame intervals")
            percentiles={str(p):round(samples[round((len(samples)-1)*p/100)],3) for p in (50,95,99,99.9)}
            average=re.search(r"Average FPS: ([\d.]+)",log)
            evidence={"profile":profile,"scene":scene,"vsyncRelaxed":unpaced,"guest":actual,"frames":len(samples),"meanSwapFps":round(1000/mean(samples),2),
                      "nativeFrametimeMs":percentiles,"nativeMaxMs":round(samples[-1],3),
                      "overMs": {str(t): sum(sample > t for sample in samples) for t in (33,50,100)},
                      "gameReportedFps":float(average[1]) if average else None}
            (output/f"{profile}.json").write_text(json.dumps(evidence,indent=2))
            print(json.dumps({k:v for k,v in evidence.items() if k!="guest"}),flush=True)
        finally:
            call("POST", route + "/stop", json={})
            for _ in range(65):
                state = call("GET", route)["state"]
                if state in ("COMPLETED", "FAILED"):
                    print(f"{profile} cleanup {state}", flush=True)
                    break
                time.sleep(2)
            else:
                raise TimeoutError("No QA cleanup confirmation")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("profile",nargs="+",choices=("8x16","12x16","12x32","16x32","16x48","24x48"))
    parser.add_argument("--placement", choices=("physical","siblings"))
    parser.add_argument("--sunshine", action="store_true")
    parser.add_argument("--unpaced", action="store_true")
    parser.add_argument("--architecture-b", action="store_true")
    args=parser.parse_args()
    if args.architecture_b and (args.profile != ["8x16"] or args.placement or args.sunshine or args.unpaced):
        parser.error("Architecture B uses the unmodified 8x16 game scenario")
    if (args.placement or args.sunshine) and args.profile != ["8x16"]:
        parser.error("The placement comparison uses only the reference hardware")
    args.output.mkdir(mode=0o700)
    lib=args.output/"qa-frames.so"
    subprocess.run(["cc","-shared","-fPIC","-O2","-Wall","-Wextra","-Werror","-o",str(lib),
                    str(ROOT/"scripts/qa-sdl-frametime.c"),"-ldl"],check=True)
    library = lib.read_bytes()
    failed = []
    for profile in args.profile:
        try:
            run(profile, args.output, library, args.placement, args.sunshine, args.unpaced, args.architecture_b)
        except (RuntimeError, TimeoutError, OSError, subprocess.SubprocessError):
            failed.append(profile)
            traceback.print_exc()
    if failed:
        raise SystemExit("QA profiles without a complete result: " + ", ".join(failed))
