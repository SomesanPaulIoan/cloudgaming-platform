"""Private Sunshine and Moonlight run inside one disposable Ubuntu guest."""
from contextlib import ExitStack
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import time


hardware = sys.argv[2:] == ["hardware-xorg"]
guard = Path("/run/pcg-qa-native" if hardware else "/run/browser-seed/qa-direct-port")
if os.geteuid() == 0 or not guard.is_file() or guard.stat().st_uid != 0:
    raise SystemExit("This probe requires the unprivileged QA desktop")
phase = "startup"
sys.excepthook = lambda kind, error, trace: print(
    f"Sunshine QA failed during {phase}: {kind.__name__}", file=sys.stderr)
duration = int(sys.argv[1])
if not 60 <= duration <= 630:
    raise SystemExit("Invalid Moonlight sampling duration")


def desktop_env():
    env = os.environ.copy()
    env["XDG_RUNTIME_DIR"] = f"/run/user/{os.getuid()}"
    env["DBUS_SESSION_BUS_ADDRESS"] = f'unix:path={env["XDG_RUNTIME_DIR"]}/bus'
    for line in sp.check_output(["systemctl","--user","show-environment"], env=env,text=True).splitlines():
        k, _, v = line.partition("=")
        if k in ("DISPLAY","XAUTHORITY","PULSE_SERVER"):
            env[k] = v
    if not env.get("DISPLAY"):
        raise RuntimeError("QA Xorg display unavailable")
    return env


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(6)
        except sp.TimeoutExpired:
            process.kill()
            process.wait(6)


def wait_socket(url, basic, pid, *, key=None, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and pid.poll() is None:
        tr = sp.run(["curl","--silent","--fail","--insecure","--user",basic,
                    "--max-time","2",url],capture_output=True,text=True)
        if tr.returncode == 0:
            data=json.loads(tr.stdout)
            if key is None or data.get(key):
                return data
        time.sleep(0.35)
    raise RuntimeError("QA Sunshine control endpoint or pairing request unavailable")


def lines(path, match, max_lines=60):
    return [line for line in path.read_text(errors="replace").splitlines()
            if re.search(match,line,re.IGNORECASE)][-max_lines:]


with TemporaryDirectory(prefix="pcg-sunshine-local.") as directory, ExitStack() as stack:
    root=Path(directory)
    server_env=desktop_env()
    client_env=server_env.copy()
    client_env.update(XDG_CONFIG_HOME=str(root/"moonlight-config"))
    server_env["XDG_CONFIG_HOME"]=str(root/"sunshine-config")
    server_log=root/"sunshine.log"
    moon_log=root/"moonlight.log"
    artifact=root/"Moonlight.AppImage"
    cached = Path("/tmp/pcg-qa-moonlight.AppImage")
    if hardware and cached.is_file() and cached.stat().st_uid == 0:
        shutil.copyfile(cached, artifact)
    else:
        sp.run(["curl","-fLsS","--connect-timeout","8","--max-time","90","-o",str(artifact),
                "https://github.com/moonlight-stream/moonlight-qt/releases/download/v6.2.0/Moonlight-6.2.0-x86_64.AppImage"],
               check=True,timeout=100)
    with artifact.open("rb") as packaged:
        assert hashlib.file_digest(packaged,"sha256").hexdigest()=="787b0dcbd42ae90620e76fb8d77d7c441ba6473a91c2d7fc3a0fc2466f992437"
    artifact.chmod(0o700)
    sp.run([str(artifact),"--appimage-extract"],cwd=root,stdout=sp.DEVNULL,check=True,timeout=30)
    phase = "client dependency extraction"
    packages=["xvfb"] if shutil.which("xdotool") else ["xvfb","xdotool","libxdo3"]
    sp.run(["apt-get","-qq","download",*packages],cwd=root,check=True,timeout=60)
    for package in root.glob("*.deb"):
        sp.run(["dpkg-deb","-x",str(package),str(root/"xvfb")],check=True,timeout=15)
    xdotool=shutil.which("xdotool") or str(root/"xvfb/usr/bin/xdotool")
    virtual_env = server_env.copy()
    virtual_env["DISPLAY"] = ":143"
    xenv = (client_env if hardware else virtual_env).copy()
    if not shutil.which("xdotool"):
        xenv["LD_LIBRARY_PATH"]=str(root/"xvfb/usr/lib/x86_64-linux-gnu")
    auth = root / "auth"
    auth.touch(mode=0o600)
    sp.run(["xauth", "-f", str(auth), "add", ":143", ".", secrets.token_hex(16)],
           check=True, timeout=10, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    virtual_env["XAUTHORITY"] = str(auth)
    if hardware:
        server_env.update(DISPLAY=virtual_env["DISPLAY"], XAUTHORITY=virtual_env["XAUTHORITY"])
    else:
        client_env.update(DISPLAY=virtual_env["DISPLAY"], XAUTHORITY=virtual_env["XAUTHORITY"])
        xenv["XAUTHORITY"] = str(auth)
    xb=root/"xvfb/usr/bin/Xvfb"
    xv=sp.Popen([str(xb),":143","-screen","0","1920x1080x24","-nolisten","tcp","-auth",str(root/"auth")],
                cwd=root,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    stack.callback(stop,xv)
    time.sleep(1)
    if xv.poll() is not None:
        raise RuntimeError("QA Moonlight virtual display failed")
    if hardware:
        phase = "deterministic X11 video source"
        source = sp.Popen(["ffplay", "-hide_banner", "-loglevel", "error", "-fs", "-an", "-f", "lavfi",
                           "testsrc2=size=1920x1080:rate=60"], env=virtual_env,
                          stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        stack.callback(stop, source)
        time.sleep(2)
        if source.poll() is not None:
            raise RuntimeError("QA video source unavailable")
    sunshine_cfg=Path(server_env["XDG_CONFIG_HOME"])/"sunshine"
    sunshine_cfg.mkdir(parents=True,mode=0o700)
    host="127.0.0.1:48139"
    admin="https://127.0.0.1:48140"
    config=sunshine_cfg/"sunshine.conf"
    config.write_text("bind_address = 127.0.0.1\nport = 48139\n"
                      "capture = x11\nencoder = nvenc\nupnp = disabled\n"
                      "sunshine_name = CloudGaming-QA\n")
    password=secrets.token_urlsafe(24)
    sp.run(["sunshine","--creds","qa",password],env=server_env,check=True,
           stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=12)
    sunshine=sp.Popen(["sunshine",str(config)],env=server_env,
                      stdout=stack.enter_context(server_log.open("w")),stderr=sp.STDOUT)
    stack.callback(stop,sunshine)
    basic="qa:"+password
    app_runner=str(root/"squashfs-root/AppRun")
    result={"reference":"Sunshine/Moonlight over guest loopback, H264 1080p60 15 Mbps",
            "receiverDisplay":"NVIDIA Xorg" if hardware else "Xvfb",
            "decoderRequested":"hardware" if hardware else "software",
            "captureDisplay":"Xvfb" if hardware else "NVIDIA Xorg",
            "vsync":hardware,"clientFramePacing":hardware}
    try:
        phase = "Sunshine control readiness"
        wait_socket(admin+"/api/apps",basic,sunshine)
        phase = "authorized Moonlight pairing"
        pin=str(secrets.randbelow(10000)).zfill(4)
        pairlog=root/"pair.log"
        pair=sp.Popen([app_runner,"pair",host,"--pin",pin],env=client_env,cwd=root,
                      stdout=stack.enter_context(pairlog.open("w")),stderr=sp.STDOUT)
        stack.callback(stop,pair)
        pending=wait_socket(admin+"/api/pin",basic,pair,key="pairings",timeout=20)["pairings"]
        assert len(pending)==1
        address=ipaddress.ip_address(pending[0]["address"])
        assert address.is_loopback or (getattr(address,"ipv4_mapped",None) is not None and address.ipv4_mapped.is_loopback)
        assert re.fullmatch("[a-fA-F0-9]{32}",pending[0]["id"])
        payload=json.dumps(dict(pairing_id=pending[0]["id"],pin=pin,name="Local QA reference"))
        reply=sp.check_output(["curl","--silent","--fail","--insecure","--user",basic,
                               "--max-time","25","-H","Content-Type: application/json",
                               "--data-binary","@-","-X","POST",admin+"/api/pin"],
                              input=payload,text=True,timeout=30)
        assert json.loads(reply)["status"] is True
        # The client commits the verified server certificate on a background
        # settings flush. A modal success dialog may stay open on Xvfb.
        phase = "client certificate persistence"
        client_config=Path(client_env["XDG_CONFIG_HOME"])
        pinned=False
        for _ in range(40):
            pinned=any("srvcert=" in line and "BEGIN CERTIFICATE" in line
                       for conf in client_config.rglob("*.conf")
                       for line in conf.read_text(errors="replace").splitlines())
            if pinned:
                break
            time.sleep(0.25)
        if not pinned:
            raise RuntimeError("Moonlight did not persist the paired server certificate")
        stop(pair)
        result["paired"]=True
        print("Pairing verified",flush=True)
        phase = "native video session"
        start=time.monotonic()
        stream=sp.Popen([app_runner,"stream",host,"Desktop","--1080","--fps","60","--bitrate","15000",
                         "--video-codec","H.264","--video-decoder",result["decoderRequested"],"--performance-overlay",
                         "--no-game-optimization","--display-mode","fullscreen",
                         *(["--frame-pacing","--vsync"] if hardware else ["--no-frame-pacing","--no-vsync"])],
                        cwd=root,env=client_env,stdout=stack.enter_context(moon_log.open("w")),stderr=sp.STDOUT)
        stack.callback(stop,stream)
        if hardware:
            samples = []
            for _ in range(4):
                if stream.poll() is not None:
                    break
                time.sleep(3)
                probe = sp.run(["nvidia-smi", "--query-gpu=utilization.decoder,utilization.encoder",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3)
                if probe.returncode == 0:
                    samples.append(probe.stdout.strip())
            result["gpuDecoderEncoderPercent"] = samples
        try:
            stream.wait(timeout=max(1, duration - (time.monotonic() - start)))
        except sp.TimeoutExpired:
            if xdotool:
                sp.run([xdotool,"key","--clearmodifiers","Control_L+Alt_L+Shift_L+q"],
                       env=xenv, stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=5)
                try:
                    stream.wait(5)
                except sp.TimeoutExpired:
                    stop(stream)
            else:
                stop(stream)
        result["elapsedSeconds"]=round(time.monotonic()-start,1)
    finally:
        result["sunshine"]=lines(server_log,r"nvenc|capture method|streaming|client connected|encoder|failed|error",20)
        if moon_log.is_file():
            result["moonlight"]=lines(moon_log,r"fps|frame|video stream|decod|connection|packet|lost|error|CUDA|NVDEC|vdpau|renderer|Vulkan|EGL|latency",65)
        print(json.dumps(result),flush=True)
