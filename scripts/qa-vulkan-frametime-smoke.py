"""Validate the native logger on a Vulkan workload in the authorized QA guest."""
from pathlib import Path
import os
import subprocess


seed = Path("/run/browser-seed")
if os.geteuid() != 0 or not all((seed / name).is_file() for name in ("qa-direct-port", "qa-selkies-rust.deb")):
    raise SystemExit("Expected a disposable Rust QA guest")
subprocess.run(["apt-get", "-y", "--no-install-recommends", "-o", "Acquire::Retries=1",
                "-o", "Acquire::http::Timeout=12", "install", "mangohud", "vulkan-tools"],
               check=True, timeout=100, stdout=subprocess.DEVNULL)
program = r'''
from pathlib import Path
from tempfile import TemporaryDirectory
import json, os, resource, subprocess, time
for line in subprocess.check_output(["systemctl", "--user", "show-environment"], text=True).splitlines():
    key, _, value = line.partition("=")
    if key in ("DISPLAY", "XAUTHORITY"):
        os.environ[key] = value
with TemporaryDirectory(dir=os.environ["XDG_RUNTIME_DIR"], prefix="pcg-vulkan-timing.") as path:
    manifest = next((candidate for candidate in (
        Path("/usr/share/vulkan/icd.d/nvidia_icd.json"), Path("/etc/vulkan/icd.d/nvidia_icd.json"))
        if candidate.is_file()), None)
    if not manifest:
        raise SystemExit("The QA guest has no NVIDIA Vulkan ICD manifest")
    base = dict(os.environ, VK_DRIVER_FILES=str(manifest))
    env = dict(base, MANGOHUD="1",
               MANGOHUD_CONFIG=f"autostart_log=1,log_interval=0,log_duration=8,output_folder={path},alpha=0.0,background_alpha=0.0,permit_upload=0")
    report = {}
    for label, config in (("plain", dict(base, MANGOHUD="0")), ("logger", env)):
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        start = time.monotonic()
        probe = subprocess.run(["vkcube", "--c", "600", "--suppress_popups"], env=config,
                               timeout=18, capture_output=True, text=True)
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        report[label] = {"wallSec": time.monotonic() - start, "frames": 600,
                         "cpuSec": after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime}
        evidence = probe.stdout + probe.stderr
        if probe.returncode != 0 or "NVIDIA" not in evidence:
            raise SystemExit(f"Vulkan {label} failed to confirm NVIDIA ({probe.returncode}): {evidence[:700]}")
    files = [file for file in Path(path).glob("vkcube_*.csv") if not file.name.endswith("_summary.csv")]
    if len(files)!=1:
        raise SystemExit("Vulkan layer did not produce one frame log")
    rows=files[0].read_text().splitlines()
    print("PCG_VULKAN_CPU " + json.dumps(report))
    print("\n".join(rows[:850]))
'''
uid = subprocess.check_output(["id", "-u", "gaming"], text=True).strip()
runtime = f"/run/user/{uid}"
run = subprocess.run(["runuser", "-u", "gaming", "--", "env", f"XDG_RUNTIME_DIR={runtime}",
                      f"DBUS_SESSION_BUS_ADDRESS=unix:path={runtime}/bus",
                      "/usr/bin/python3", "-c", program], timeout=45)
raise SystemExit(run.returncode)
