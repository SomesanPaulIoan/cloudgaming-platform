"""Run a bounded raw-frame queue and native NVENC on a disposable QA display."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

seed = Path("/run/browser-seed")
archive = seed / "qa-gstreamer-nvenc.tar.gz"
checksum = "8d021baca232e039e42bfb0135ce74ae6287d4a8d3c4ac2b66ec71042dc8d019"
if (os.geteuid() == 0 or sys.argv[1] != "120" or not (seed / "qa-direct-port").is_file()
        or hashlib.sha256(archive.read_bytes()).hexdigest() != checksum):
    raise SystemExit("Expected the pinned plug-in in an isolated QA guest")

with TemporaryDirectory(prefix="pcg-gst-nvenc.") as work:
    root = Path(work)
    with tarfile.open(archive) as bundle:
        bundle.extractall(root, filter="data")
    runtime = f"/run/user/{os.getuid()}"
    env = dict(os.environ, XDG_RUNTIME_DIR=runtime, DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime}/bus",
               GST_PLUGIN_PATH=str(root / "plugin"), GST_REGISTRY=str(root / "registry.bin"),
               LD_LIBRARY_PATH="/opt/pcg-qa-nvenc:" + str(root / "lib"))
    settings = subprocess.check_output(["systemctl", "--user", "show-environment"],
                                       text=True, env=env, timeout=8)
    for line in settings.splitlines():
        key, _, value = line.partition("=")
        if key in ("DISPLAY", "XAUTHORITY"):
            env[key] = value
    # Load private runtime libraries in this fresh process, before Python imports GI.
    probe = r'''
import json
import math
import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib

Gst.init(None)
assert Gst.ElementFactory.find("nvcudah264enc"), "GStreamer NVENC plug-in unavailable"
pipe = Gst.parse_launch(
    "ximagesrc use-damage=false show-pointer=false ! video/x-raw,width=1920,height=1080,framerate=60/1 ! "
    "queue name=raw max-size-buffers=2 max-size-bytes=0 max-size-time=0 leaky=downstream ! "
    "videoconvert ! video/x-raw,format=NV12 ! nvcudah264enc bitrate=15000 preset=p1 "
    "tune=ultra-low-latency rate-control=cbr b-frames=0 zero-reorder-delay=true ! "
    "fakesink name=output sync=false signal-handoffs=true")
loop = GLib.MainLoop()
state = {"frames": 0, "rawQueueOverruns": 0, "rawQueueSampledMax": 0}
gaps = []
last = None

def frame(sink, buffer, pad):
    global last
    now = time.monotonic()
    state["frames"] += 1
    if last is not None:
        gaps.append((now - last) * 1000)
    last = now

def overrun(queue):
    state["rawQueueOverruns"] += 1

def sample():
    state["rawQueueSampledMax"] = max(state["rawQueueSampledMax"], raw.get_property("current-level-buffers"))
    return True

def error(bus, message):
    state["error"] = str(message.parse_error()[0])
    loop.quit()

def stop():
    loop.quit()
    return False

raw = pipe.get_by_name("raw")
raw.connect("overrun", overrun)
pipe.get_by_name("output").connect("handoff", frame)
bus = pipe.get_bus()
bus.add_signal_watch()
bus.connect("message::error", error)
GLib.timeout_add(100, sample)
GLib.timeout_add_seconds(120, stop)
started = time.monotonic()
try:
    pipe.set_state(Gst.State.PLAYING)
    loop.run()
finally:
    pipe.set_state(Gst.State.NULL)
state["duration"] = round(time.monotonic() - started, 2)
if gaps:
    ordered = sorted(gaps)
    state["outputGapMs"] = {f"p{p}": round(ordered[math.ceil(len(gaps) * p / 100) - 1], 2)
                            for p in (50, 95, 99, 99.9, 100)}
print(json.dumps(state), flush=True)
if "error" in state or state["frames"] < 100:
    raise SystemExit(1)
'''
    run = subprocess.run(["/usr/bin/python3", "-c", probe], env=env, text=True,
                         capture_output=True, timeout=155)
    result = json.loads(run.stdout.strip()) if run.stdout.strip().startswith("{") else {}
    result["exitCode"] = run.returncode
    result["nvencEvents"] = [line for line in run.stderr.splitlines()
                             if line.startswith("PCG_QA_NVENC_TIMING ")]
    print(json.dumps(result), flush=True)
    if run.returncode:
        print(run.stderr[-1800:], file=sys.stderr)
        raise SystemExit(run.returncode)
