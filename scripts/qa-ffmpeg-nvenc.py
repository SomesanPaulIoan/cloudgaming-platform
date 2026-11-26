"""Measure FFmpeg's NVENC path on the isolated QA display, with browser media paused."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

seconds = int(sys.argv[1])
if os.geteuid() == 0 or seconds != 120 or not Path("/run/browser-seed/qa-direct-port").is_file():
    raise SystemExit("Expected a short unprivileged QA session")
runtime = f"/run/user/{os.getuid()}"
env = dict(os.environ, XDG_RUNTIME_DIR=runtime, DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime}/bus")
settings = subprocess.check_output(["systemctl", "--user", "show-environment"],
                                   text=True, env=env, timeout=8)
for line in settings.splitlines():
    key, _, value = line.partition("=")
    if key in ("DISPLAY", "XAUTHORITY"):
        env[key] = value
env["LD_LIBRARY_PATH"] = "/opt/pcg-qa-nvenc"
started = time.monotonic()
run = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-loglevel", "warning",
                      "-thread_queue_size", "2", "-f", "x11grab", "-framerate", "60", "-video_size", "1920x1080",
                      "-i", env["DISPLAY"], "-map", "0:v", "-an", "-t", str(seconds),
                      "-c:v", "h264_nvenc", "-preset", "p1", "-tune", "ull", "-bf", "0",
                      "-rc", "cbr", "-b:v", "15M", "-bufsize", "250k", "-surfaces", "4", "-delay", "0",
                      "-progress", "pipe:1", "-f", "null", "-"],
                     env=env, capture_output=True, text=True, timeout=seconds+35)
frames = re.findall(r"^frame=(\d+)$", run.stdout, re.M)
events = [line for line in run.stderr.splitlines() if line.startswith("PCG_QA_NVENC_TIMING ")]
print(json.dumps({"duration": round(time.monotonic()-started, 2),
                  "frames": int(frames[-1]) if frames else 0, "nvencEvents": events,
                  "exitCode": run.returncode}))
if run.returncode:
    print(run.stderr[-1100:], file=sys.stderr)
    raise SystemExit(run.returncode)
