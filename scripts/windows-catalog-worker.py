"""Dedicated Windows pilot service for an idle, pre-bound VFIO slot."""
from argparse import ArgumentParser
from contextlib import ExitStack, contextmanager, nullcontext
import fcntl
import grp
import hashlib
from ipaddress import IPv4Network
import json
import logging
import os
from pathlib import Path
import pwd
import re
import signal
import stat
import subprocess
import sys
from threading import Event
from time import monotonic, sleep
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import Request as HttpRequest, build_opener
from uuid import UUID, uuid4, uuid5

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game_vault import PILOT_BUILD
from multi_vm import Budget, Request, Slot
from multi_vm_leases import LocalLeases
from staging_topology import RIG_SLOTS, WEBRTC_UDP_PORT_RANGES, session_media_port, session_subnet
from staging_vfio import PilotGPU
from windows_catalog_worker import WindowsCatalogWorker, prepare_catalog_guest, prepare_cs2_guest
from windows_golden import inspect
from windows_interactive import WindowsInteractiveSeat
from windows_lease_network import GUEST_SAVE_ENDPOINT, MEDIA_MAC, NoRedirect
from windows_display import prepare_display
from windows_profile_volume import WindowsPortableProfiles
from windows_profile_sync import ReplicatedPortableProfiles
from windows_qemu import WindowsQemuLauncher, WindowsResources, windows_worker
from windows_save_qga import WindowsSaveQga, powershell, ready_agent
from windows_sender import WindowsSender, run_pattern
from windows_warm_runtime import WindowsWarmLibrary
from windows_warm_bootstrap import (
    WindowsWarmBootstrap,
    configure_dwm_frame_rate,
    install_idle_miner,
    install_steam_client_service,
    bootstrap_native_steam,
    install_windows_prerequisites,
)
from windows_warm_guest import WindowsWarmGuest
from windows_warm_runtime import WindowsWarmRuntime
from windows_warm_seat import WindowsWarmSeat
from windows_worker import WindowsWorker
from windows_games import CATALOG_APP_IDS, game as windows_game


class Controller:
    def __init__(self, origin, rig, token):
        url = urlsplit(origin)
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.path or url.query or url.fragment or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token)):
            raise ValueError("A private HTTPS controller and scoped worker secret are required")
        self.endpoint = f"{origin}/internal/rig-worker/{rig}"
        self.token = token

    def request(self, gpu, action, args, **extra):
        body = json.dumps(dict(gpu=gpu, action=action, args=args, **extra)).encode()
        req = HttpRequest(self.endpoint, method="POST", data=body,
                          headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with build_opener(NoRedirect()).open(req, timeout=12) as response:
                return json.load(response)
        except HTTPError as error:
            if action == "windows-pending" and error.code == 409:
                error.close()
                return None
            raise

    def windows_media(self, gpu, session, **payload):
        return self.request(gpu, "windows-media", [str(session)], windows=payload)


def trusted_file(path, *, secret=False):
    path = Path(path)
    metadata = path.lstat()
    if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0
            or metadata.st_mode & (0o077 if secret else 0o022)):
        raise RuntimeError("Expected a root-owned Windows worker asset")
    return path


def trusted_catalog_asset(path, expected_sha256):
    """Verify a root-managed asset using its transfer-time hash sidecar."""
    path = trusted_file(path)
    sidecar = path.with_name(path.name + ".sha256")
    if not sidecar.is_file() or sidecar.is_symlink():
        raise RuntimeError("Expected a catalog asset hash sidecar")
    expected = expected_sha256.lower()
    fields = sidecar.read_text().strip().split()
    if (len(fields) != 2 or fields[0].lower() != expected
            or fields[1].removeprefix("*") != path.name):
        raise RuntimeError("Catalog asset hash sidecar does not match")
    result = subprocess.run(
        ["qemu-img", "info", "-f", "qcow2", "--output=json", str(path)],
        check=True, capture_output=True, timeout=20)
    info = json.loads(result.stdout)
    specific = info.get("format-specific", {}).get("data", {})
    if (info.get("format") != "qcow2" or info.get("backing-filename")
            or specific.get("data-file") or info.get("encrypted")
            or info.get("snapshots") or specific.get("corrupt")):
        raise RuntimeError("Expected a standalone immutable catalog QCOW2")
    return info


def trusted_catalog_delta_asset(path, expected_sha256, backing, backing_sha256):
    """Verify one immutable QCOW2 delta and its approved read-only backing."""
    path = trusted_file(path)
    backing = trusted_file(backing)
    sidecar = path.with_name(path.name + ".sha256")
    if not sidecar.is_file() or sidecar.is_symlink():
        raise RuntimeError("Expected a catalog delta hash sidecar")
    fields = sidecar.read_text().strip().split()
    expected = expected_sha256.lower()
    if (len(fields) != 2 or fields[0].lower() != expected
            or fields[1].removeprefix("*") != path.name):
        raise RuntimeError("Catalog delta hash sidecar does not match")
    base_info = trusted_catalog_asset(backing, backing_sha256)
    result = subprocess.run(
        ["qemu-img", "info", "-f", "qcow2", "--output=json", str(path)],
        check=True, capture_output=True, timeout=20)
    info = json.loads(result.stdout)
    specific = info.get("format-specific", {}).get("data", {})
    backing_name = info.get("backing-filename")
    if (info.get("format") != "qcow2" or not backing_name
            or Path(backing_name).resolve(strict=True) != backing.resolve(strict=True)
            or info.get("backing-filename-format") != "qcow2"
            or info.get("virtual-size") != base_info.get("virtual-size")
            or specific.get("data-file") or info.get("encrypted")
            or info.get("snapshots") or specific.get("corrupt")):
        raise RuntimeError("Expected an immutable catalog delta on the approved base")
    return info


def install_game_only_capture(runtime, spec):
    """Install the reviewed WGC plugin into the permanent system overlay."""
    source = trusted_file(spec["plugin"])
    compiler_source = trusted_file(spec["compiler_source"])
    expected = spec["sha256"].lower()
    content = source.read_bytes()
    compiler_content = compiler_source.read_bytes()
    compiler_hash = hashlib.sha256(compiler_content).hexdigest()
    if hashlib.sha256(content).hexdigest() != expected:
        raise RuntimeError("The reviewed Game-Only capture plugin digest changed")
    root = r"C:\Program Files\CloudGaming Game-Only Capture"
    with ready_agent(runtime.sockets / "agent.sock", timeout=60) as send:
        powershell(send, [
            "-NoProfile", "-NonInteractive", "-Command",
            f"$null=[IO.Directory]::CreateDirectory('{root}')",
        ], timeout=30)
        WindowsSaveQga._write(send, root + r"\gstd3d11.dll", content)
        WindowsSaveQga._write(
            send, root + r"\gstd3d11.sha256",
            (expected + "\n").encode("ascii"),
        )
        customer = r"C:\Program Files\CloudGaming\Customer"
        compiler_path = customer + r"\PilotGst.cs"
        assembly_path = customer + rf"\PilotGst-{compiler_hash}.dll"
        powershell(send, [
            "-NoProfile", "-NonInteractive", "-Command",
            f"$null=[IO.Directory]::CreateDirectory('{customer}')",
        ], timeout=30)
        WindowsSaveQga._write(send, compiler_path, compiler_content)
        compiled = powershell(send, [
            "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
            "-Command",
            f"$assembly='{assembly_path}'; "
            f"if (!(Test-Path -LiteralPath $assembly -PathType Leaf)) {{ "
            f"Add-Type -Path '{compiler_path}' -OutputAssembly $assembly -OutputType Library "
            f"}}; if (!(Test-Path -LiteralPath $assembly -PathType Leaf)) {{ "
            f"throw 'Assembly missing' }}; 'CAPTURE_ASSEMBLY_READY'",
        ], timeout=300)
        actual = powershell(send, [
            "-NoProfile", "-NonInteractive", "-Command",
            f"(Get-FileHash -LiteralPath '{root}\\gstd3d11.dll' "
            "-Algorithm SHA256).Hash",
        ], timeout=30).strip().lower()
    if actual != expected:
        raise RuntimeError("Windows did not install the reviewed Game-Only capture plugin")
    if compiled != "CAPTURE_ASSEMBLY_READY":
        raise RuntimeError("Windows did not compile the Game-Only capture assembly")


def install_qa_security_disable(runtime):
    """Disable Defender and Windows Update on the ephemeral gaming VMs."""
    source = (Path(__file__).resolve().parents[1] / "guest" / "windows" /
              "Disable-QASecurity.ps1")
    root = r"C:\Program Files\CloudGaming\Customer"
    with ready_agent(runtime.sockets / "agent.sock", timeout=60) as send:
        WindowsSaveQga._write(send, root + r"\Disable-QASecurity.ps1",
                              source.read_bytes())
        result = powershell(send, [
            "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
            "-File", root + r"\Disable-QASecurity.ps1",
        ], timeout=120)
    if "QA_SECURITY_DISABLED" not in result:
        raise RuntimeError("Windows did not confirm the security-disable profile")


WGC_4MS_SHA256 = "13c9ada5fec2d8ad2f17adba3f6a1c3de047aa703ea8ef3d21b410b86eed8dc9"
WGC_STOCK_SHA256 = "178489dbccb3e9dcc92db20875176dca1df71892a9b1787ab4342f0465250b96"


def install_wgc_4ms_plugin(runtime):
    """Install the reviewed WGC plugin with a stock rollback copy."""
    source = (Path(__file__).resolve().parents[1] / "guest" / "windows" /
              "assets" / "gstd3d11-wgc-1.28.9-4ms.dll")
    content = trusted_file(source).read_bytes()
    if hashlib.sha256(content).hexdigest() != WGC_4MS_SHA256:
        raise RuntimeError("The reviewed WGC 4 ms plugin digest changed")
    staging = r"C:\ProgramData\CloudGamingState\Wgc\gstd3d11.dll.next"
    with ready_agent(runtime.sockets / "agent.sock", timeout=60) as send:
        powershell(send, [
            "-NoProfile", "-NonInteractive", "-Command",
            r"$null=[IO.Directory]::CreateDirectory('C:\ProgramData\CloudGamingState\Wgc')",
        ], timeout=30)
        WindowsSaveQga._write(send, staging, content)
        result = powershell(send, [
            "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
            "-Command", rf"""
$ErrorActionPreference = 'Stop'
$root = [Environment]::GetEnvironmentVariable(
    'GSTREAMER_1_0_ROOT_MSVC_X86_64', 'Machine')
if (!$root) {{ $root = 'C:\Program Files\gstreamer\1.0\msvc_x86_64' }}
$plugin = Join-Path $root 'lib\gstreamer-1.0\gstd3d11.dll'
$backup = $plugin + '.stock-1.28.9'
$staging = '{staging}'
$expected = '{WGC_4MS_SHA256}'
$stock = '{WGC_STOCK_SHA256}'
if (!(Test-Path -LiteralPath $plugin -PathType Leaf)) {{
    throw 'The installed GStreamer D3D11 plugin is missing.'
}}
$targetHash = (Get-FileHash -LiteralPath $plugin -Algorithm SHA256).Hash.ToLowerInvariant()
if ($targetHash -eq $expected -and
        (Test-Path -LiteralPath $backup -PathType Leaf)) {{
    Remove-Item -LiteralPath $staging -Force -ErrorAction SilentlyContinue
    'WGC_4MS_READY'
    return
}}
if ($targetHash -ne $stock) {{
    throw "Unexpected existing GStreamer D3D11 plugin: $targetHash"
}}
$stagedHash = (Get-FileHash -LiteralPath $staging -Algorithm SHA256).Hash.ToLowerInvariant()
if ($stagedHash -ne $expected) {{ throw 'The staged WGC plugin digest changed.' }}
if (!(Test-Path -LiteralPath $backup -PathType Leaf)) {{
    Copy-Item -LiteralPath $plugin -Destination $backup
}}
$backupHash = (Get-FileHash -LiteralPath $backup -Algorithm SHA256).Hash.ToLowerInvariant()
if ($backupHash -ne $stock) {{ throw 'The stock WGC rollback digest changed.' }}
Copy-Item -LiteralPath $staging -Destination $plugin -Force
Unblock-File -LiteralPath $plugin
$installed = (Get-FileHash -LiteralPath $plugin -Algorithm SHA256).Hash.ToLowerInvariant()
if ($installed -ne $expected) {{ throw 'Windows did not install the reviewed WGC plugin.' }}
$inspect = @(& (Join-Path $root 'bin\gst-inspect-1.0.exe') d3d11screencapturesrc 2>$null)
if ($LASTEXITCODE -ne 0 -or
        !($inspect -match ('^\s*Filename\s+' + [regex]::Escape($plugin) + '\s*$'))) {{
    throw 'GStreamer did not load the reviewed WGC plugin.'
}}
Remove-Item -LiteralPath $staging -Force -ErrorAction SilentlyContinue
'WGC_4MS_READY'
"""], timeout=180)
    if result != "WGC_4MS_READY":
        raise RuntimeError(result or "Windows did not install the WGC 4 ms plugin")


def invoke_canary_vdd(runtime, action, *arguments):
    helper = Path(__file__).with_name("windows-vdd-canary.py")
    result = subprocess.run(
        [sys.executable, "-B", str(helper), str(runtime.sockets / "agent.sock"),
         action, *map(str, arguments)],
        check=False, capture_output=True, text=True, timeout=240,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-3000:]
        raise RuntimeError(f"Windows VDD {action} failed: {detail}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return result.stdout.strip()


def install_canary_virtual_display(runtime, spec):
    """Install the signed VDD package while leaving it dormant between leases."""
    if (not isinstance(spec, dict)
            or set(spec) != {"driver", "width", "height"}
            or type(spec["width"]) is not int or type(spec["height"]) is not int
            or (spec["width"], spec["height"]) not in ((1920, 1080), (2560, 1440))):
        raise RuntimeError("The canary virtual display specification is invalid")
    archive = trusted_file(spec["driver"])
    agent = runtime.sockets / "agent.sock"

    def invoke(action, *arguments):
        return invoke_canary_vdd(runtime, action, *arguments)

    installed = invoke("install", archive, "--width", str(spec["width"]),
                       "--height", str(spec["height"]))
    if "REBOOT" in installed["device"]:
        with ready_agent(agent, timeout=30) as send:
            boot = powershell(send, [
                "-NoProfile", "-NonInteractive", "-Command",
                "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToFileTimeUtc()",
            ], timeout=20).strip()
            send("guest-exec", {
                "path": r"C:\Windows\System32\shutdown.exe",
                "arg": ["/r", "/f", "/t", "0"],
                "capture-output": False,
            })
        deadline = monotonic() + 300
        while monotonic() < deadline:
            sleep(4)
            try:
                with ready_agent(agent, timeout=10) as send:
                    current = powershell(send, [
                        "-NoProfile", "-NonInteractive", "-Command",
                        "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToFileTimeUtc()",
                    ], timeout=20).strip()
                    if current != boot:
                        break
            except (OSError, TimeoutError, RuntimeError):
                continue
        else:
            raise RuntimeError("The canary virtual display reboot did not complete")

    if invoke("remove-vdd") != "VDD_DEVICE_ABSENT":
        raise RuntimeError("The startup VDD device instance remained attached")
    return {"mode": "deferred-after-customer-logon"}


def set_canary_virtual_display(runtime, spec, enabled):
    """Attach VDD only after logon; remove it before any console transition."""
    if (not isinstance(spec, dict)
            or set(spec) != {"driver", "width", "height"}
            or type(spec["width"]) is not int or type(spec["height"]) is not int
            or (spec["width"], spec["height"]) not in ((1920, 1080), (2560, 1440))):
        raise RuntimeError("The canary virtual display specification is invalid")
    if enabled:
        created = invoke_canary_vdd(runtime, "create-vdd")
        logging.info("VDD device attach result: %s", created)
        if not str(created).startswith("VDD_DEVICE_"):
            raise RuntimeError("The VDD device instance did not attach")
        last_error = None
        deadline = monotonic() + 75
        while monotonic() < deadline:
            try:
                selected = invoke_canary_vdd(
                    runtime, "mode", "--width", str(spec["width"]),
                    "--height", str(spec["height"]))
                if selected.get("mode", "").endswith(":0"):
                    return selected
                last_error = RuntimeError(
                    f"The VDD {spec['width']}x{spec['height']} mode was rejected")
            except (RuntimeError, json.JSONDecodeError, OSError) as error:
                last_error = error
            sleep(0.5)
        raise RuntimeError(
            f"The VDD {spec['width']}x{spec['height']} mode did not activate"
        ) from last_error
    if invoke_canary_vdd(runtime, "remove-vdd") != "VDD_DEVICE_ABSENT":
        raise RuntimeError("The VDD device instance did not detach")
    return "VDD_DEVICE_ABSENT"


def qemu_owns_workspace(workspace):
    marker = str(Path(workspace).resolve()).encode()
    for process in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            arguments = process.read_bytes().split(b"\0")
        except OSError:
            continue
        if arguments and arguments[0].endswith(b"qemu-system-x86_64") and marker in b" ".join(arguments):
            return True
    return False


@contextmanager
def parked_gpu(gpu, registry, gid, *, host_mining=False):
    """Own only the dedicated idle GPU. Keep the recovery journal on failures."""
    node = Path("/dev/vfio") / str(gpu.group)

    def restart_miner(bdf):
        helper = trusted_file(Path(__file__).with_name("rig4-repair-pearl-cdi.py"))
        subprocess.run(["nvidia-ctk", "cdi", "generate",
                        "--output=/var/run/cdi/nvidia.yaml"],
                       check=True, timeout=60)
        subprocess.run([sys.executable, "-B", str(helper), "--rig", gpu.rig, "--multi-vm", bdf],
                       env={**os.environ, "PYTHONPATH": str(helper.parent.parent)},
                       check=True, timeout=90)
        if gpu.rig in ("rig1", "rig3", "rig4"):
            subprocess.run(["nvidia-smi", "-i", bdf, "-pl", "320"],
                           check=True, stdout=subprocess.DEVNULL, timeout=10)

    with open("/run/lock/pcg-ubuntu-pci-transition.lock", "ab") as transition:
        fcntl.flock(transition, fcntl.LOCK_EX)
        # A normal stop can finish the QEMU cleanup but fail while restoring
        # the host miner. Reconcile that durable journal automatically only
        # after proving that no process still owns the VFIO node.
        if gpu.journal.exists():
            if qemu_owns_workspace(registry.workspace) or (node.exists() and subprocess.run(
                    ["fuser", "-s", str(node)], timeout=5).returncode != 1):
                raise RuntimeError("The previous GPU owner is still active")
            for item, token, _state in registry.active():
                registry.begin_cleanup(item.session, token)
                registry.acknowledge_cleanup(item.session, token)
                namespace = f"pcg-staging-{item.session}"
                if namespace in subprocess.check_output(["ip", "netns", "list"], text=True):
                    subprocess.run(["ip", "netns", "delete", namespace], timeout=20)
            gpu = PilotGPU.recover(gpu.journal, rig=gpu.rig,
                                   approved_boot=gpu.approved_boot)
            gpu.restore(restart_miner if host_mining else None)
            for attempt in range(60 if host_mining else 1):
                try:
                    gpu.preflight_miner(running=host_mining)
                    break
                except (RuntimeError, FileNotFoundError):
                    if not host_mining or attempt == 59:
                        raise
                    sleep(1)
            gpu.journal.unlink()
        gpu.preflight_miner(running=host_mining)
        gpu.persist()
        try:
            subprocess.run(["modprobe", "vfio-pci"], check=True, timeout=10)
            gpu.detach(parked=not host_mining)
            metadata = node.stat()
            gpu.node_mode = (metadata.st_uid, metadata.st_gid, stat.S_IMODE(metadata.st_mode))
            gpu.persist()
            os.chown(node, 0, gid)
            node.chmod(0o660)
            fcntl.flock(transition, fcntl.LOCK_UN)
            yield
        finally:
            fcntl.flock(transition, fcntl.LOCK_EX)
            if registry.active() or (node.exists() and
                    subprocess.run(["fuser", "-s", str(node)], timeout=5).returncode != 1):
                raise RuntimeError("The Windows slot remains fenced for recovery")
            if node.exists() and gpu.node_mode:
                owner, group, mode = gpu.node_mode
                os.chown(node, owner, group)
                node.chmod(mode)
            gpu.restore(restart_miner if host_mining else None)
            for attempt in range(20 if host_mining else 1):
                try:
                    gpu.preflight_miner(running=host_mining)
                    break
                except (RuntimeError, FileNotFoundError):
                    if not host_mining or attempt == 19:
                        raise
                    sleep(1)
            gpu.journal.unlink()


def run(configuration):
    if os.geteuid() != 0:
        raise RuntimeError("The Windows broker requires access to its network namespace")
    cfg = json.loads(trusted_file(configuration, secret=True).read_text())
    rig, bdf = cfg["rig"], cfg["bdf"]
    virtual_display = cfg.get("virtual_display")
    if virtual_display is not None:
        if (not isinstance(virtual_display, dict)
                or set(virtual_display) != {"driver", "width", "height"}):
            raise RuntimeError("The canary virtual display specification is invalid")
        os.environ.setdefault("PCG_GTA_WIDTH", str(virtual_display["width"]))
        os.environ.setdefault("PCG_GTA_HEIGHT", str(virtual_display["height"]))
        if cfg.get("gta_video_kbps") is not None:
            os.environ.setdefault("PCG_GTA_VIDEO_KBPS", str(cfg["gta_video_kbps"]))
    slot_data = RIG_SLOTS.get(rig, {}).get(bdf)
    expected_host = {"rig1": "rig-ai-1", "rig2": "rig-ai-2",
                     "rig3": "rig-ai-3", "rig4": "rig-ai-4"}.get(rig)
    if (expected_host is None or expected_host not in os.uname().nodename
            or not slot_data or slot_data.quarantine_reason):
        raise RuntimeError("Expected an eligible Windows slot on its configured host")
    slot_name = bdf[5:7]
    readonly_library = cfg.get("readonly_library") is True
    permanent = cfg.get("permanent")
    developer_raw = cfg.get("developer_access")
    developer_config = None
    if developer_raw is not None:
        if not isinstance(developer_raw, dict):
            raise RuntimeError("The Developer Full Access specification is invalid")
        if developer_raw.get("enabled", True):
            allowed = {
                "enabled", "width", "height", "video_kbps", "fec_percent",
                "audio_kbps", "audio_frame_ms", "playout_max_ms",
                "profile_account", "workspace",
            }
            if set(developer_raw) - allowed:
                raise RuntimeError("Unknown Developer Full Access configuration key")
            developer_config = {
                "width": developer_raw.get("width", 1920),
                "height": developer_raw.get("height", 1080),
                "video_kbps": developer_raw.get("video_kbps", 20000),
                "fec_percent": developer_raw.get("fec_percent", 10),
                "audio_kbps": developer_raw.get("audio_kbps", 128),
                "audio_frame_ms": developer_raw.get("audio_frame_ms", 10),
                "playout_max_ms": developer_raw.get("playout_max_ms", 20),
                "profile_account": developer_raw.get("profile_account", 9999999),
                "workspace": developer_raw.get(
                    "workspace", "/var/lib/pcg-windows-catalog/developer"),
            }
            if ((developer_config["width"], developer_config["height"]) not in
                    ((1920, 1080), (2560, 1440))
                    or developer_config["video_kbps"] not in (12000, 15000, 18000, 20000, 22000, 25000)
                    or developer_config["fec_percent"] not in (0, 10, 20)
                    or developer_config["audio_kbps"] not in (64, 96, 128, 160, 192)
                    or developer_config["audio_frame_ms"] not in (10, 20)
                    or developer_config["playout_max_ms"] not in (0, 10, 20, 30)
                    or type(developer_config["profile_account"]) is not int
                    or developer_config["profile_account"] < 1):
                raise RuntimeError("The Developer Full Access media profile is invalid")
            if permanent is None or virtual_display is None:
                raise RuntimeError("Developer Full Access requires a permanent warm VM and virtual display")
            if (virtual_display["width"], virtual_display["height"]) != (
                    developer_config["width"], developer_config["height"]):
                raise RuntimeError("Developer Full Access must match the configured virtual display")
    steam_local_vdf = cfg.get("steam_local_vdf")
    game_only_capture = cfg.get("game_only_capture")
    cs2 = cfg.get("cs2")
    additional_games = cfg.get("additional_games", {})
    if cs2 is not None and (
            not readonly_library or not isinstance(cs2, dict)
            or set(cs2) != {"library", "library_sha256", "build", "executable_sha256"}):
        raise RuntimeError("CS2 requires a read-only Windows catalog worker")
    if (not isinstance(additional_games, dict)
            or any(not str(app_id).isdecimal()
                   or int(app_id) not in CATALOG_APP_IDS
                   or int(app_id) in (730, 3240220)
                   for app_id in additional_games)):
        raise RuntimeError("The additional Windows game map is invalid")
    if permanent is not None and (
            not isinstance(permanent, dict)
            or set(permanent) != {"machine", "idle_user", "miner_binary", "miner_config"}
            or not readonly_library or cfg.get("host_mining_between_leases") is not True):
        raise RuntimeError("Permanent Windows requires an explicit machine identity and rollback to host mining")
    if steam_local_vdf is not None:
        steam_local_vdf = trusted_file(steam_local_vdf, secret=True)
        if not 1 <= steam_local_vdf.stat().st_size <= 64 * 1024:
            raise RuntimeError("The Steam local state file has an invalid size")
    if game_only_capture is not None:
        if (not isinstance(game_only_capture, dict)
                or set(game_only_capture) != {"plugin", "sha256", "compiler_source"}
                or not isinstance(game_only_capture["sha256"], str)
                or not re.fullmatch(r"[a-fA-F0-9]{64}", game_only_capture["sha256"])):
            raise RuntimeError("The Game-Only capture plugin specification is invalid")
        game_only_capture = {
            "plugin": trusted_file(game_only_capture["plugin"]),
            "sha256": game_only_capture["sha256"].lower(),
            "compiler_source": trusted_file(game_only_capture["compiler_source"]),
        }
    if slot_name != "01" and (cfg.get("qualified") is not True or not readonly_library):
        raise RuntimeError("Additional Windows slots require a qualified read-only library")
    gpu = PilotGPU(bdf, rig=rig, approved_boot=cfg.get("allow_boot_gpu") is True)
    workspace = Path(cfg["workspace"]).resolve(strict=True)
    if workspace.stat().st_uid != 0 or workspace.stat().st_mode & 0o022:
        raise RuntimeError("Expected a protected Windows workspace")
    if slot_name != "01" and workspace.name != f"slot-{slot_name}":
        raise RuntimeError("Expected a dedicated workspace for this GPU")
    os.umask(0o077)
    with ExitStack() as locks:
        for name, mode in (("private-cloud-gaming-network", fcntl.LOCK_SH),
                           (f"private-cloud-gaming-{slot_name}", fcntl.LOCK_EX),
                           (f"pcg-staging-vfio-{gpu.group}", fcntl.LOCK_EX)):
            lease_lock = locks.enter_context(open(f"/run/lock/{name}.lock", "ab"))
            fcntl.flock(lease_lock, mode | fcntl.LOCK_NB)
        golden = trusted_file(cfg["golden"])
        info = inspect(golden, cfg["golden_sha256"])
        library = trusted_file(cfg["library"])
        game_info = inspect(library, cfg["library_sha256"])
        games = {
            3240220: {
                "library": library,
                "build": PILOT_BUILD,
                "executable_sha256": None,
                "writable": False,
            },
        }
        if cs2 is not None:
            cs2_library = trusted_file(cs2["library"])
            inspect(cs2_library, cs2["library_sha256"])
            games[730] = {
                "library": cs2_library,
                "build": cs2["build"],
                "executable_sha256": cs2["executable_sha256"],
                "writable": True,
            }
        for raw_app_id, spec in additional_games.items():
            required = {"library", "library_sha256", "build",
                        "executable_sha256", "writable"}
            optional = {"backing_library", "backing_sha256"}
            has_backing = bool(set(spec) & optional) if isinstance(spec, dict) else False
            expected_keys = required | optional if has_backing else required
            if (not isinstance(spec, dict)
                    or set(spec) != expected_keys
                    or type(spec["writable"]) is not bool
                    or has_backing and any(
                        not isinstance(spec[name], str)
                        or not re.fullmatch(r"[a-fA-F0-9]{64}", spec[name])
                        for name in ("backing_sha256",))):
                raise RuntimeError("Additional Windows game specification is invalid")
            app_id = int(raw_app_id)
            reviewed = windows_game(app_id)
            if not re.fullmatch(r"[0-9]{1,15}", spec["build"]):
                raise RuntimeError("Additional Windows game build is invalid")
            if (not isinstance(spec["executable_sha256"], str)
                    or not re.fullmatch(r"[a-fA-F0-9]{64}", spec["executable_sha256"])):
                raise RuntimeError("Additional Windows executable digest is invalid")
            game_library = trusted_file(spec["library"])
            game_record = {
                "library": game_library,
                "build": spec["build"],
                "executable_sha256": spec["executable_sha256"].lower(),
                "writable": spec["writable"],
                "title": reviewed.title,
            }
            if has_backing:
                backing_library = trusted_file(spec["backing_library"])
                game_info = trusted_catalog_delta_asset(
                    game_library, spec["library_sha256"],
                    backing_library, spec["backing_sha256"])
                game_record.update({
                    "backing_library": backing_library,
                    "backing_sha256": spec["backing_sha256"].lower(),
                })
            else:
                trusted_catalog_asset(game_library, spec["library_sha256"])
            games[app_id] = game_record
        catalog_apps = cfg.get("catalog_apps", list(games))
        if (not isinstance(catalog_apps, list) or not catalog_apps
                or len(set(catalog_apps)) != len(catalog_apps)
                or any(type(app_id) is not int or app_id not in games for app_id in catalog_apps)):
            raise RuntimeError("The Windows catalog application advertisement is invalid")
        games = {app_id: games[app_id] for app_id in catalog_apps}
        identity = pwd.getpwnam(cfg["qemu_user"])
        if identity.pw_uid == 0:
            raise RuntimeError("QEMU must use an unprivileged account")
        qemu_gid = grp.getgrnam("kvm").gr_gid
        warm_storage_ports = None
        if permanent is not None:
            warm_storage_ports = tuple(cfg.get("warm_storage_ports") or (
                ("warm-profile", "warm-library", "warm-library-2", "warm-library-3")
                if developer_config is not None else ("warm-profile", "warm-library")))
            if (len(warm_storage_ports) < (4 if developer_config is not None else 2)
                    or any(not re.fullmatch(r"[a-zA-Z0-9-]{1,15}", port)
                           for port in warm_storage_ports)
                    or len(set(warm_storage_ports)) != len(warm_storage_ports)):
                raise RuntimeError("Invalid warm storage controller list")
        developer_libraries = None
        developer_workspace = None
        if developer_config is not None:
            if 730 not in games or 3240220 not in games:
                raise RuntimeError(
                    "Developer Full Access requires GTA V Enhanced and CS2 libraries")
            common_candidates = []
            for app_id, spec in games.items():
                if app_id in (3240220, 730) or not spec.get("library"):
                    continue
                library_path = Path(spec["library"]).resolve(strict=True)
                if library_path.name == "steam-library-20261206-9games.qcow2":
                    common_candidates.append((app_id, library_path))
            if not common_candidates:
                raise RuntimeError(
                    "Developer Full Access requires the shared 9-game Steam library")
            common_app, common_library = common_candidates[0]
            developer_libraries = (
                {
                    "app_id": 3240220,
                    "bus": warm_storage_ports[1],
                    "node": "pcg-dev-gta",
                    "device": "pcg-dev-gta-ctrl",
                    "serial": "pcg-gta",
                    "library": games[3240220]["library"],
                },
                {
                    "app_id": common_app,
                    "bus": warm_storage_ports[2],
                    "node": "pcg-dev-games",
                    "device": "pcg-dev-games-ctrl",
                    "serial": "pcg-games",
                    "library": common_library,
                },
                {
                    "app_id": 730,
                    "bus": warm_storage_ports[3],
                    "node": "pcg-dev-cs2",
                    "device": "pcg-dev-cs2-ctrl",
                    "serial": "pcg-cs2",
                    "library": games[730]["library"],
                },
            )
            developer_workspace = Path(developer_config["workspace"])
            developer_workspace.mkdir(mode=0o700, exist_ok=True)
            developer_workspace.chmod(0o750)
            if os.geteuid() == 0:
                os.chown(developer_workspace, 0, qemu_gid)
            metadata = developer_workspace.lstat()
            if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != 0
                    or metadata.st_mode & 0o027):
                raise RuntimeError("Unexpected Developer Full Access workspace")
        disk = info["virtual-size"]
        registry = LocalLeases(workspace / "leases.db", Budget(8, 16384, disk, 12),
                            golden, workspace, sysfs=Path("/sys/bus/pci/devices"), capacity=1,
                            approved_boot_gpu=(bdf if cfg.get("allow_boot_gpu") is True else None))
        if registry.active():
            if qemu_owns_workspace(workspace):
                raise RuntimeError("A previous Windows lease is still fenced for recovery")
            for item, token, _state in registry.active():
                registry.begin_cleanup(item.session, token)
                registry.acknowledge_cleanup(item.session, token)
                namespace = f"pcg-staging-{item.session}"
                if namespace in subprocess.check_output(["ip", "netns", "list"], text=True):
                    subprocess.run(["ip", "netns", "delete", namespace], timeout=20)
        backend = Controller(cfg["controller"], rig, cfg["token"])
        subnet = session_subnet(rig, slot_name)
        egress = IPv4Network(f"172.31.{subnet}.0/30")
        slot = Slot(bdf, session_media_port(rig, slot_name), IPv4Network(f"172.29.{subnet}.0/30"), egress)
        username = cfg["seat_user"]
        resources = WindowsResources(workspace, Path(__file__).resolve().parents[1], {},
                    identity.pw_uid, qemu_gid, None if permanent is not None else library,
                    egress=True, tpm_binary=cfg["swtpm"],
                    tpm_libraries=cfg.get("tpm_libraries"),
                    game_overlay_bytes=None if readonly_library else game_info["virtual-size"],
                    profile_root=cfg.get("profile_root") if permanent is None else None,
                    profile_account=cfg.get("profile_account"),
                    profile_accounts=cfg.get("profile_accounts"),
                    warm_storage_ports=warm_storage_ports)
        def issue_grant(session, _token):
            return backend.request(slot_data.uuid, "windows-save-grant", [str(session)])["grant"]
        gpu.journal = workspace / f"slot-{slot_name}-vfio.json"
        gpu_scope = nullcontext
        if cfg.get("host_mining_between_leases") is True:
            gpu_scope = lambda: parked_gpu(gpu, registry, qemu_gid, host_mining=True)
        else:
            locks.enter_context(parked_gpu(gpu, registry, qemu_gid))

        def request(session):
            if not isinstance(session, UUID):
                raise ValueError("Unexpected lease identity")
            resources.gpu_by_session[session] = gpu
            return Request(session, slot, 8, 16384, disk, guest="windows11", media_mbps=12)

        stop = Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        if permanent is not None:
            # The configured slot identity stays fixed. Each system boot
            # needs its own local lease because cleanup retires lease IDs.
            machine = uuid5(UUID(permanent["machine"]), uuid4().hex)
            idle_user = permanent["idle_user"]
            if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", idle_user):
                raise ValueError("Expected a limited idle Windows account")
            profile_class = ReplicatedPortableProfiles if cfg.get("profile_authority") else WindowsPortableProfiles
            profile_options = {}
            if cfg.get("profile_authority"):
                profile_options = {
                    "authority": cfg["profile_authority"],
                    "authority_host": cfg["profile_authority_host"],
                    "authority_user": cfg.get("profile_authority_user", "paul-ioan-somesan-rig-ai-2"),
                    "ssh_key": cfg["profile_sync_key"],
                    "rig": rig,
                }
            profiles = profile_class(cfg["profile_root"], identity.pw_uid, qemu_gid, **profile_options)
            miner_binary = trusted_file(permanent["miner_binary"])
            miner_config = trusted_file(permanent["miner_config"], secret=True)
            launcher = WindowsQemuLauncher(resources, seat=None, save_qga=None)
            worker = WindowsWorker(registry, launcher, library=None)

            def provision(runtime, verify_owner):
                sender = WindowsSender(runtime, idle_user, egress)
                sender.synchronize_clock()
                if cfg.get("evaluation_required") is True:
                    # The first boot enumerates both VirtIO adapters in their final PCI slots.
                    adapters = sender.invoke(r"""
$expected = @('__MEDIA_MAC__', '__EGRESS_MAC__')
for ($attempt = 0; $attempt -lt 60; ++$attempt) {
    $current = @(Get-NetAdapter | Where-Object { $_.MacAddress -in $expected })
    if ($current.Count -eq $expected.Count) { 'C2_ADAPTERS_READY'; break }
    Start-Sleep -Seconds 1
}
""".replace("__MEDIA_MAC__", MEDIA_MAC.replace(":", "-").upper()).replace(
    "__EGRESS_MAC__", runtime.egress_mac.replace(":", "-").upper()), command_timeout=100)
                    if adapters != "C2_ADAPTERS_READY":
                        raise RuntimeError("The permanent Windows network adapters did not initialize")
                if not sender.configure():
                    raise RuntimeError("Could not configure the permanent Windows network")
                logging.info("Permanent Windows network ready on %s", bdf)
                power = sender.invoke(r"""
foreach ($setting in @('standby-timeout-ac', 'standby-timeout-dc',
        'hibernate-timeout-ac', 'hibernate-timeout-dc',
        'monitor-timeout-ac', 'monitor-timeout-dc')) {
    & powercfg.exe /change $setting 0
    if ($LASTEXITCODE -ne 0) { throw "Could not set $setting for the permanent seat." }
}
'C2_POWER_READY'
""")
                if power != "C2_POWER_READY":
                    raise RuntimeError("The permanent Windows power policy was not confirmed")
                install_qa_security_disable(runtime)
                logging.info("Permanent Windows security profile disabled on %s", bdf)
                install_windows_prerequisites(runtime)
                if virtual_display is not None:
                    install_wgc_4ms_plugin(runtime)
                    configure_dwm_frame_rate(runtime)
                install_steam_client_service(runtime)
                if cfg.get("native_steam") is True or developer_config is not None:
                    bootstrap_native_steam(runtime)
                    logging.info("Permanent machine-wide Steam client bootstrapped on %s", bdf)
                if game_only_capture is not None:
                    # Run before developer scripts: the commercial Game-Only
                    # compiler source may pin an older PilotGst.cs, while the
                    # dedicated developer lease requires the current capture
                    # and telemetry implementation.
                    install_game_only_capture(runtime, game_only_capture)
                    logging.info(
                        "Permanent Windows Game-Only capture plugin verified on %s", bdf)
                if developer_config is not None:
                    installer = WindowsSender(
                        runtime, "pcg-dev", egress, developer=True)
                    installer.install_developer_scripts()
                    with ready_agent(runtime.sockets / "agent.sock", timeout=60) as send:
                        output = powershell(send, [
                            "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                            "RemoteSigned", "-File",
                            r"C:\Program Files\CloudGaming\Customer\Provision-DeveloperAdmin.ps1",
                            "-SeatUser", "pcg-dev",
                        ], timeout=120)
                    if not output.startswith("DEVELOPER_ADMIN_READY:"):
                        raise RuntimeError(
                            f"Developer administrator provisioning failed: {output[-500:]}")
                    logging.info(
                        "Permanent Developer Full Access administrator configured on %s: %s",
                        bdf, output)
                if cfg.get("evaluation_required") is True:
                    license_state = sender.invoke(r"""
function Get-TrialLicense {
    Get-CimInstance SoftwareLicensingProduct -Filter "ApplicationID = '55c92734-d682-4d71-983e-d6ec3f16059f'" |
        Where-Object { $_.PartialProductKey -and $_.Name -match 'EnterpriseSEval edition' }
}
$trial = @(Get-TrialLicense)
$active = @($trial | Where-Object { $_.LicenseStatus -eq 1 -and $_.GracePeriodRemaining -ge 120 })
if ($trial.Count -gt 0 -and $active.Count -eq 0) {
    & "$env:SystemRoot\System32\cscript.exe" //NoLogo "$env:SystemRoot\System32\slmgr.vbs" /ato | Out-Null
    $active = @(Get-TrialLicense | Where-Object { $_.LicenseStatus -eq 1 -and $_.GracePeriodRemaining -ge 120 })
}
if ($active.Count -ne 1) {
    throw 'The Windows evaluation is inactive or has less than two hours remaining.'
}
'C2_EVALUATION_ACTIVE:' + $active[0].GracePeriodRemaining
""", command_timeout=100)
                    if not re.fullmatch(r"C2_EVALUATION_ACTIVE:[0-9]+", license_state):
                        raise RuntimeError("The permanent Windows evaluation is unverified")
                    logging.info("Permanent Windows evaluation verified on %s (%s minutes remaining)",
                                 bdf, license_state.rsplit(":", 1)[1])
                prepare_display(runtime, cfg["display_assets"])
                install_idle_miner(runtime, idle_user, miner_binary, miner_config)
                if developer_config is not None:
                    with ready_agent(runtime.sockets / "agent.sock", timeout=60) as send:
                        profile = powershell(send, [
                            "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                            "RemoteSigned", "-File",
                            r"C:\Program Files\CloudGaming\Customer\Initialize-DeveloperProfile.ps1",
                        ], timeout=420)
                    if profile != "DEVELOPER_PROFILE_INITIALIZED":
                        raise RuntimeError(
                            f"Developer profile initialization failed: {profile[-500:]}")
                    logging.info(
                        "Permanent Developer Full Access profile initialized on %s", bdf)
                if virtual_display is not None:
                    install_canary_virtual_display(runtime, virtual_display)
                    logging.info(
                        "Permanent Windows %sx%s virtual display verified on %s",
                        virtual_display["width"], virtual_display["height"], bdf)
                if not sender.configure():
                    raise RuntimeError(
                        "The permanent Windows network was lost during console recovery")
                logging.info("Permanent Windows display and Pearl configured on %s", bdf)
                state_dir = workspace / f"warm-{runtime.token}"
                state_dir.mkdir(mode=0o700)
                mining = WindowsWarmSeat(state_dir, runtime.sockets / "agent.sock", gpu.uuid,
                                         verify_owner, idle_username=idle_user)
                guest = WindowsWarmGuest(runtime, egress, verify_owner, issue_grant,
                                         username, games)
                warm = WindowsWarmRuntime(runtime, mining, profiles, guest, egress, cfg["save_upstream"],
                                          profile_bus="warm-profile",
                                          library_bus="warm-library",
                                          games=games, qemu_uid=identity.pw_uid,
                                          qemu_gid=qemu_gid, verify_owner=verify_owner,
                                          idle_username=idle_user, username=username,
                                          # The router forwards one exact UDP port per
                                          # catalog slot. A broad ICE range can select
                                          # an unreachable port even when STUN succeeds.
                                          ice_port_range=(slot.media_port, slot.media_port),
                                          portable_login_reboot=cfg.get("portable_login_reboot") is True,
                                          repair_portable_profile=cfg.get("repair_portable_profile") is True,
                                          steam_local_vdf=steam_local_vdf,
                                          native_steam=(
                                              cfg.get("native_steam") is True
                                              or developer_config is not None),
                                          developer_libraries=developer_libraries,
                                          developer_workspace=developer_workspace,
                                          developer_profile_account=(
                                              developer_config["profile_account"]
                                              if developer_config is not None else 9999999))
                if developer_config is None:
                    prewarm_started = monotonic()
                    prewarm_sender = WindowsSender(runtime, username, egress, app_id=3240220)
                    gta_spec = games[3240220]
                    prewarm_library = WindowsWarmLibrary(
                        runtime.sockets / "qmp.sock", runtime.sockets / "agent.sock",
                        gta_spec["library"], app_id=3240220, writable=True,
                        workspace=runtime.directory, bus="warm-library",
                        qemu_uid=identity.pw_uid, qemu_gid=qemu_gid,
                        verify_owner=verify_owner)
                    prewarm_library.attach()
                    try:
                        if not prewarm_sender.mount_library(gta_spec["build"]):
                            raise RuntimeError("The prewarm GTA library did not come online")
                        warm.guest.prewarm(prewarm_sender, gta_prerequisites=True)
                    except Exception:
                        prewarm_library.detach()
                        raise
                    # Keep the disposable, verified overlay attached for the first
                    # customer lease. Retiring it immediately after prewarm failed
                    # because Windows keeps a mounted NVMe device from completing
                    # asynchronous PCIe removal.
                    warm.prewarm_library = prewarm_library
                    logging.info(
                        "Permanent Windows customer assets prewarmed in %.2fs on %s",
                        monotonic() - prewarm_started, bdf)
                mining.start_idle(machine, 1)
                return warm

            with WindowsWarmBootstrap(worker, request(machine), gpu_scope, provision).running() as warm:
                service = WindowsCatalogWorker(backend, worker, slot_data.uuid, request, username,
                    stopping=stop.is_set, audio=cfg.get("audio") is True, warm_runtime=warm,
                    virtual_display=virtual_display,
                    configure_dwm=(
                        lambda: configure_dwm_frame_rate(warm.runtime)
                        if virtual_display is not None else None),
                    display_mode=(
                        lambda enabled: set_canary_virtual_display(
                            warm.runtime, virtual_display, enabled)
                        if virtual_display is not None else None),
                    developer=developer_config)
                logging.info(
                    "Permanent Windows %s worker ready for leases",
                    "Developer Full Access" if developer_config is not None else "catalog")
                service.serve(stop)
            return

        seat = WindowsInteractiveSeat(username, lambda session, token, runtime: WindowsSender(runtime, username, egress).stop())
        worker = windows_worker(registry, resources, seat=seat, issue_grant=issue_grant,
            save_endpoint=GUEST_SAVE_ENDPOINT, build=PILOT_BUILD,
            prepare_guest=prepare_catalog_guest(username, cfg["save_upstream"], PILOT_BUILD,
                                                cfg["display_assets"], story_mode=cfg.get("story_mode") is True))
        cs2_worker = None
        if cs2 is not None:
            cs2_library = trusted_file(cs2["library"])
            cs2_bytes = inspect(cs2_library, cs2["library_sha256"])["virtual-size"]
            cs2_resources = WindowsResources(
                workspace, Path(__file__).resolve().parents[1], resources.gpu_by_session,
                identity.pw_uid, qemu_gid, cs2_library, egress=True, tpm_binary=cfg["swtpm"],
                tpm_libraries=cfg.get("tpm_libraries"),
                game_overlay_bytes=cs2_bytes,
                profile_root=cfg["profile_root"], profile_account=cfg.get("profile_account"),
                profile_accounts=cfg.get("profile_accounts"),
            )
            cs2_launcher = WindowsQemuLauncher(
                cs2_resources, seat=seat, save_qga=None,
                prepare_guest=prepare_cs2_guest(username, cs2["build"], cs2["executable_sha256"], cfg["display_assets"]),
                defer_game_disk=True,
            )
            cs2_worker = WindowsWorker(registry, cs2_launcher, library=cs2_library, game_overlay_bytes=cs2_bytes)
        service = WindowsCatalogWorker(backend, worker, slot_data.uuid, request, username,
                                   stopping=stop.is_set, audio=cfg.get("audio") is True, gpu_scope=gpu_scope,
                                   cs2_worker=cs2_worker)
        logging.info("Dedicated Windows catalog worker ready for leases")
        service.serve(stop)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("configuration")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    run(**vars(cli.parse_args()))
