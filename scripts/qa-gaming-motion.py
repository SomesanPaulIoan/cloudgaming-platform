"""Repeatable X11 damage pattern for an isolated Ubuntu benchmark VM."""
import base64
import ctypes as c
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import tarfile
import time

duration = int(sys.argv[1])
scene = sys.argv[2] if len(sys.argv) > 2 else "motion"
if os.geteuid() == 0 or not 60 <= duration <= 1650:
    raise SystemExit("Expected an unprivileged QA desktop and a bounded duration")
runtime = f"/run/user/{os.getuid()}"
os.environ.update(XDG_RUNTIME_DIR=runtime, DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime}/bus")
for line in subprocess.check_output(["systemctl", "--user", "show-environment"], text=True).splitlines():
    name, _, value = line.partition("=")
    if name in ("DISPLAY", "XAUTHORITY"):
        os.environ[name] = value

if scene in ("kart", "kart-native"):
    native = scene == "kart-native"
    guard = Path("/run/pcg-qa-native" if native else "/run/browser-seed/qa-direct-port")
    if not guard.is_file() or guard.stat().st_uid != 0:
        raise SystemExit("The game workload requires an isolated QA guest")
    if shutil.disk_usage("/tmp").free < 5 * 1024**3:
        raise SystemExit("Insufficient temporary disk space for the pinned game release")
    with TemporaryDirectory(prefix="pcg-qa-kart.") as directory:
        root = Path(directory)
        cached = Path("/tmp/pcg-qa-stk-package.tar.gz")
        use_cache = native and cached.is_file() and cached.stat().st_uid == 0
        archive = cached if use_cache else root / "game.tar.gz"
        release = ("https://github.com/supertuxkart/stk-code/releases/download/1.5/"
                   "SuperTuxKart-1.5-linux-x86_64.tar.gz")
        if not use_cache:
            subprocess.run(["curl", "-fLsS", "--connect-timeout", "10", "--max-time", "150",
                            "--limit-rate", "12M", "-o", str(archive), release], check=True, timeout=155)
        with archive.open("rb") as bundle:
            if hashlib.file_digest(bundle, "sha256").hexdigest() != (
                "57090b6c2163eb691f20104ae9712204acbb4e8341059dee0a5ff5315efc401b"
            ):
                raise RuntimeError("Unexpected SuperTuxKart archive checksum")
        with tarfile.open(archive) as bundle:
            bundle.extractall(root, filter="data")
        launchers = list(root.rglob("run_game.sh"))
        if len(launchers) != 1:
            raise RuntimeError("Unexpected SuperTuxKart release layout")
        launcher = launchers[0]
        env = dict(os.environ, XDG_CONFIG_HOME=str(root / "config"), XDG_DATA_HOME=str(root / "data"))
        if native and sys.argv[4:] == ["unpaced"]:
            env.update(__GL_SYNC_TO_VBLANK="0", PCG_QA_RELAX_VSYNC="1")
        if len(sys.argv) >= 4:
            library = root / "qa-sdl-frametime.so"
            library.write_bytes(base64.b64decode(sys.argv[3], validate=True))
            env.update(LD_PRELOAD=str(library), PCG_QA_OPENGL_TRACE="/tmp/pcg-qa-sdl-frames.csv")
        options = ["--numkarts=20"] if native else []
        with Path("/tmp/pcg-qa-kart.log").open("x") as evidence:
            with subprocess.Popen([str(launcher), "--fullscreen", "--screensize=1920x1080",
                                   "--track=lighthouse", "--seed=42", f"--profile-time={duration}", *options],
                                  cwd=launcher.parent, env=env, stdout=evidence, stderr=evidence) as game:
                time.sleep(5)
                if game.poll() is not None:
                    raise RuntimeError("SuperTuxKart quit during startup")
                Path("/tmp/pcg-qa-kart-ready").touch(exist_ok=False)
                try:
                    if game.wait(timeout=duration + 40) != 0:
                        raise RuntimeError("SuperTuxKart exited unsuccessfully")
                except subprocess.TimeoutExpired:
                    game.terminate()
                    game.wait(timeout=10)
    raise SystemExit

if scene in ("video", "av"):
    ffmpeg, ffplay, ffprobe = (shutil.which(name) for name in ("ffmpeg", "ffplay", "ffprobe"))
    if not all((ffmpeg, ffplay, ffprobe)):
        raise SystemExit("ffmpeg, ffplay and ffprobe are required for the video scenario")
    with TemporaryDirectory(prefix="pcg-qa-video.") as directory:
        clip = str(Path(directory) / "generated.mp4")
        audio = []
        video_filter = "drawtext=text='Frame %{n}  PTS %{pts}':fontcolor=white:fontsize=42:x=24:y=24:box=1:boxcolor=black"
        if scene == "av":
            video_filter += ",drawbox=c=lime:t=fill:enable='between(mod(t,2),0.5,0.7)'"
            audio = ["-f", "lavfi", "-i",
                     r"aevalsrc=if(between(mod(t\,2)\,0.5\,0.7)\,0.6*sin(2*PI*880*t)\,0):s=48000"]
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi",
                        "-i", "testsrc2=size=1920x1080:rate=60", *audio, "-t", "8",
                        "-vf", video_filter,
                        "-c:v", "libx264", "-preset", "ultrafast", "-threads", "4", clip],
                       check=True, timeout=80)
        timestamps = json.loads(subprocess.check_output([
            ffprobe, "-v", "error", "-select_streams", "v:0", "-show_frames",
            "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", clip,
        ], timeout=25))["frames"]
        pts = [float(frame["best_effort_timestamp_time"]) for frame in timestamps]
        if len(pts) != 480 or any(abs(timestamp - index / 60) > 0.000002
                                   for index, timestamp in enumerate(pts)):
            raise RuntimeError("Generated clip does not carry exactly 480 frames at 60 Hz")
        with Path(f"/tmp/pcg-qa-{scene}-ready").open("x") as evidence:
            json.dump({"generatedFrames": len(pts), "durationSeconds": 8, "sourceFps": 60}, evidence)
        try:
            subprocess.run([ffplay, "-loglevel", "error", "-fs", "-loop", "0", clip],
                           check=True, timeout=duration)
        except subprocess.TimeoutExpired:
            pass
    raise SystemExit
if scene == "3d":
    gears = shutil.which("glxgears")
    if not gears:
        raise SystemExit("glxgears is required for the 3D scenario")
    with Path("/tmp/pcg-qa-3d.log").open("x") as evidence:
        try:
            subprocess.run(["stdbuf", "-oL", gears, "-fullscreen", "-info"], stdout=evidence, stderr=evidence,
                           check=True, timeout=duration)
        except subprocess.TimeoutExpired:
            pass
    raise SystemExit
if scene != "motion":
    raise SystemExit("Unknown QA scene")

x = c.CDLL("libX11.so.6")
ptr, ulong, integer = c.c_void_p, c.c_ulong, c.c_int
for name, result, args in (
    ("XOpenDisplay", ptr, [c.c_char_p]),
    ("XDefaultRootWindow", ulong, [ptr]),
    ("XCreateSimpleWindow", ulong, [ptr, ulong, integer, integer, c.c_uint, c.c_uint, c.c_uint, ulong, ulong]),
    ("XMapRaised", integer, [ptr, ulong]),
    ("XCreateGC", ptr, [ptr, ulong, ulong, ptr]),
    ("XSetForeground", integer, [ptr, ptr, ulong]),
    ("XFillRectangle", integer, [ptr, ulong, ptr, integer, integer, c.c_uint, c.c_uint]),
    ("XFlush", integer, [ptr]),
    ("XSelectInput", integer, [ptr, ulong, c.c_long]),
    ("XCheckWindowEvent", integer, [ptr, ulong, c.c_long, ptr]),
    ("XQueryKeymap", integer, [ptr, ptr]),
    ("XKeysymToKeycode", c.c_uint8, [ptr, ulong]),
    ("XCloseDisplay", integer, [ptr]),
):
    function = getattr(x, name)
    function.restype, function.argtypes = result, args

display = x.XOpenDisplay(None)
if not display:
    raise SystemExit("QA X11 desktop unavailable")
window = x.XCreateSimpleWindow(display, x.XDefaultRootWindow(display), 0, 0, 1920, 1080, 0, 0, 0)
gc = x.XCreateGC(display, window, 0, None)
x.XSelectInput(display, window, 1 << 2)  # ButtonPressMask
x.XMapRaised(display, window)
event = (c.c_long * 24)()
flash_until = 0
probe_path = Path("/tmp/pcg-qa-enable-input-probe")
probe_events = Path("/tmp/pcg-qa-input-events.jsonl")
next_probe_check = 0
probe_active = False
probe_pressed = False
probe_code = x.XKeysymToKeycode(display, 0xffc6)  # F9
keymap = (c.c_ubyte * 32)()
started = time.monotonic()
deadline = started + duration
frames = 0
window_start, window_frames, previous, max_gap = started, 0, None, 0
trace = os.fdopen(os.open("/tmp/pcg-qa-motion-cadence.jsonl", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w")
while time.monotonic() < deadline:
    now = time.monotonic()
    index = int((now - started) * 60)
    for column in range(12):
        x.XSetForeground(display, gc, ((17 * column + index * 3) % 256) << 16 | 0x003050 | (column * 9))
        x.XFillRectangle(display, window, gc, column * 160, 0, 160, 1080)
    x.XSetForeground(display, gc, 0xf1f5ff)
    x.XFillRectangle(display, window, gc, (index * 19) % 1670, (index * 7) % 890, 250, 150)
    if x.XCheckWindowEvent(display, window, 1 << 2, c.byref(event)):
        flash_until = now + 0.35
    if now >= next_probe_check and not probe_active:
        probe_active = probe_path.is_file()
        next_probe_check = now + 0.3
    if probe_active and probe_code:
        x.XQueryKeymap(display, c.byref(keymap))
        held = bool(keymap[probe_code // 8] & (1 << (probe_code % 8)))
        if held and not probe_pressed:
            with probe_events.open("a") as evidence:
                evidence.write(json.dumps({"pulseAtNs": time.monotonic_ns()}) + "\n")
            flash_until = now + 0.35
        probe_pressed = held
    if now < flash_until:
        x.XSetForeground(display, gc, 0x00ff00)
        x.XFillRectangle(display, window, gc, 0, 0, 1920, 1080)
    x.XFlush(display)
    frames += 1
    submitted = time.monotonic()
    if previous is not None:
        max_gap = max(max_gap, submitted - previous)
    previous = submitted
    window_frames += 1
    if submitted - window_start >= 5:
        trace.write(json.dumps({"at":time.time(), "submissionsFps":round(window_frames/(submitted-window_start),2),
                                "largestGapMs":round(max_gap*1000,2)}) + "\n")
        trace.flush()
        window_start, window_frames, max_gap = submitted, 0, 0
    time.sleep(max(0, started + (index + 1) / 60 - time.monotonic()))
trace.close()
x.XCloseDisplay(display)
print(f"X11 draw submissions={frames} elapsed={time.monotonic() - started:.2f}s", flush=True)
