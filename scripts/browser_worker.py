"""Rig 2 worker for explicitly validated local GPU slots."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import pwd
import re
import signal
import sys
from uuid import UUID, uuid4

from aiohttp import ClientSession, ClientTimeout, UnixConnector
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT = "paul-ioan-somesan-rig-ai-2"
PYTHON = str(ROOT / ".venv/bin/python")
SOCKETS = Path(f"/run/user/{pwd.getpwnam(ACCOUNT).pw_uid}/pcg-browser")
URI = ["virsh", "-c", "qemu:///system"]
RIG2_HARDWARE = json.loads(Path(__file__).with_name("rig2-hardware.json").read_text())
SAVE_INTERVAL_SECONDS = 180
STAGES = {"STOPPING_MINER", "PREPARING_GPU", "CREATING_VM", "BOOTING_VM"}


async def command(*args, timeout=15, input_bytes=None):
    p = await asyncio.create_subprocess_exec(*args, cwd=ROOT, stdout=asyncio.subprocess.PIPE,
        stdin=asyncio.subprocess.PIPE if input_bytes is not None else None)
    try:
        out, _ = await asyncio.wait_for(p.communicate(input_bytes), timeout)
    except TimeoutError:
        p.kill()
        await p.wait()
        raise
    if p.returncode:
        raise RuntimeError(f"Command failed: {args[0]}")
    return out.decode().strip()


async def db(*args, gpu_slot="c1", input_bytes=None):
    return json.loads(await command("runuser", "-u", ACCOUNT, "--", "env", f"PCG_WORKER_GPU_SLOT={gpu_slot}",
        f"DATABASE_URL=dbname=postgres host={ROOT}/runtime/socket port=55432",
        PYTHON, "-m", "scripts.browser_worker_db", *args, input_bytes=input_bytes))


async def guest(domain, *args, timeout=12):
    return await command(PYTHON, "scripts/guest_exec.py", domain, "--", *args, timeout=timeout)


async def recovered(slot="c1"):
    gpu = RIG2_HARDWARE[slot]["uuid"]
    if await command(*URI, "list", "--name"):
        return False
    for function, driver in ((0, "nvidia"), (1, "snd_hda_intel")):
        if (Path(f"/sys/bus/pci/devices/0000:{slot}:00.{function}/driver").resolve().name != driver):
            return False
    return (await command("nvidia-smi", "-i", gpu, "--query-gpu=uuid", "--format=csv,noheader") == gpu
            and await command("docker", "inspect", "-f", "{{.State.Running}}", f"pearl-gpu-{slot}") == "true")


async def run_session(session, origin, diagnostic, halted, *, game_build=None, game_app_id=3240220, gpu_slot="c1"):
    domain = f"gaming-{UUID(session)}"
    sock = SOCKETS / f"{session}.sock"
    relay = launcher = None
    seed = None
    restore = None
    usable = False
    stop_requested = False
    save_parent = ""
    save_cmd = ("/usr/sbin/runuser", "-u", "gaming", "--", "/usr/bin/env", "HOME=/home/gaming",
                "/usr/bin/python3", "/run/browser-seed/gta-save-files.py")

    async def session_db(*args, input_bytes=None):
        return await db(*args, gpu_slot=gpu_slot, input_bytes=input_bytes)

    async def save_checkpoint(action):
        nonlocal save_parent
        try:
            snapshot = await guest(domain, *save_cmd, action, timeout=30)
            receipt = await session_db("commit-save", session, save_parent, input_bytes=snapshot.encode())
            if receipt["status"] == "COMMITTED":
                save_parent = receipt["id"]
            if receipt["status"] not in {"EMPTY", "UNCHANGED"}:
                print(f"Enhanced save Vault status: {receipt['status']}", flush=True)
        except (RuntimeError, TimeoutError):
            print("Enhanced save pending; preserving private session disks", flush=True)

    async def stage(state):
        if not diagnostic and await session_db("state", session) not in {"STOPPING", "CLEANING"}:
            await session_db("advance", session, state)

    try:
        machine = await session_db("machine", session) if not diagnostic else None
        if machine and machine.get("expired_booking"):
            await session_db("stop", session)
            return
        if machine and machine.get("game_app_id") == 3240220 and await session_db("state", session) == "ALLOCATING":
            restore = await session_db("restore-seed", session)
            if restore:
                save_parent = restore["version"]
        seed_env = ["env", "PCG_GTA_RESTORE_STDIN=1"] if restore else []
        direct = bool((game_build or (machine and machine.get("game_build"))) and os.environ.get("PCG_RIG2_WEBRTC") == "1")
        options = []
        if direct:
            if not seed_env:
                seed_env = ["env"]
            seed_env.append("PCG_RIG3_STEAM_EGRESS=1")
            options.append("--webrtc-rig2-internet")
        seed = await command("runuser", "-u", ACCOUNT, "--", *seed_env, "bash", "scripts/build-browser-seed.sh",
                             *options, session, origin, timeout=60,
                             input_bytes=json.dumps(restore["files"]).encode() if restore else None)
        if halted.is_set() or (not diagnostic and await session_db("state", session) == "STOPPING"):
            return
        settings = ("--persistent", str(machine["account_id"]), machine["compute_profile"]) if machine else ()
        if machine:
            game_build = machine.get("game_build")
            game_app_id = machine.get("game_app_id", game_app_id)
        if game_build:
            settings = ("--library", game_build, str(game_app_id))
        launcher = await asyncio.create_subprocess_exec("bash", "scripts/rig2-network-smoke.sh",
            "--browser", seed, session, *settings, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, cwd=ROOT,
            env={**os.environ, "PCG_RIG2_WEBRTC": str(int(direct)), "PCG_GPU_SLOT": gpu_slot, "PCG_REQUIRE_ACCEPTED_SHARES": "1" if diagnostic else "0"})

        async def read_events():
            async for line in launcher.stdout:
                value = line.decode(errors="replace").strip()
                print(value, flush=True)
                if value.startswith("PCG_STAGE=") and value.split("=", 1)[1] in STAGES:
                    await stage(value.split("=", 1)[1])
                failure = re.fullmatch(r"GAMING_STREAM_BOOTSTRAP_FAILED phase=([a-z-]+) exit=[0-9]+", value)
                if failure and not diagnostic:
                    await session_db("startup-failure", session, failure[1])
                if value.startswith("Streaming guest bootstrapped:"):
                    await stage("PREPARING_STREAM")
                    return True
            return False

        try:
            if not await asyncio.wait_for(read_events(), 330):
                raise RuntimeError("Guest bootstrap did not complete")
        except TimeoutError:
            if not diagnostic:
                await session_db("startup-failure", session, "boot-timeout")
            raise
        xml = ET.fromstring(await command(*URI, "dumpxml", domain))
        cid = xml.find("devices/vsock/cid").attrib["address"]
        relay = await asyncio.create_subprocess_exec(PYTHON, "stream_relay.py", str(SOCKETS), session, cid,
            "--owner", str(pwd.getpwnam(ACCOUNT).pw_uid), cwd=ROOT)
        for _ in range(20):
            if sock.is_socket():
                break
            await asyncio.sleep(0.25)
        try:
            if direct:
                async with ClientSession(connector=UnixConnector(path=str(sock)), timeout=ClientTimeout(total=8)) as client:
                    async with client.get(f"http://localhost/s/{session}/api/health",
                                          headers={"Host": origin.removeprefix("https://")}) as result:
                        if result.status != 200 or (await result.text()).strip() != "OK":
                            raise RuntimeError("WebRTC signaling is unavailable")
                bound = await guest(domain, "/usr/bin/ss", "-H", "-lun", "sport = :51000")
                if "172.29.253.2:51000" not in bound:
                    raise RuntimeError("The guest has no scoped WebRTC media listener")
                receiver = os.environ.get("PCG_RIG2_MEDIA_PROBE")
                if receiver:
                    print(await command("runuser", "-u", ACCOUNT, "--", PYTHON, "-m",
                                        "scripts.bridge-public-selkies-probe", session, receiver, "rig2",
                                        timeout=60), flush=True)
            else:
                print(await command(PYTHON, "scripts/browser_probe.py", str(sock), session, origin, domain, timeout=32), flush=True)
            await guest(domain, "/usr/bin/pgrep", "-u", "gaming", "-x", "gnome-shell")
        except (RuntimeError, TimeoutError, OSError):
            if not diagnostic:
                await session_db("startup-failure", session, "video-probe")
            raise
        if game_build:
            await guest(domain, "/usr/bin/findmnt", "--mountpoint", "/mnt/pcg-games", "--types", "ext4")
            await guest(domain, "/usr/bin/test", "-s", f"/mnt/pcg-games/steamapps/appmanifest_{game_app_id}.acf")
            print("Game build mounted in Ubuntu VM:", game_build, flush=True)
            print(await guest(domain, "/usr/bin/nvidia-smi", "--query-gpu=name", "--format=csv,noheader"), flush=True)
        if machine and not game_build:
            usage = await guest(domain, "/usr/bin/df", "-B1", "--output=avail", "/")
            await session_db("guest-disk", session, usage.splitlines()[-1].strip())
        await guest(domain, "/bin/sh", "-c", "echo GAMING_STREAM_PUBLISHED >/dev/ttyS0")
        if direct and not diagnostic:
            await session_db("webrtc-ready", session)
        else:
            await stage("READY")
        usable = True
        print(f"READY {session}", flush=True)
        if not diagnostic:
            clock = asyncio.get_running_loop()
            next_save = clock.time() + SAVE_INTERVAL_SECONDS
            while not halted.is_set() and launcher.returncode is None:
                await session_db("reap")
                state = await session_db("state", session)
                if state == "STOPPING":
                    stop_requested = True
                    break
                if game_build and game_app_id == 3240220 and state in {"READY", "DISCONNECTED"} and clock.time() >= next_save:
                    await save_checkpoint("snapshot")
                    next_save = clock.time() + SAVE_INTERVAL_SECONDS
                await asyncio.sleep(3)
        if not diagnostic and usable and not stop_requested:
            await session_db("stop", session)
    except Exception:
        if not diagnostic:
            try:
                await session_db("stop", session)
            except (RuntimeError, TimeoutError):
                print("Could not record cutoff before cleanup", file=sys.stderr, flush=True)
        raise
    finally:
        if relay and relay.returncode is None:
            relay.terminate()
            await relay.wait()
        if launcher and launcher.returncode is None:
            if domain in (await command(*URI, "list", "--name")).splitlines():
                if not diagnostic and usable:
                    enhanced = game_build and game_app_id == 3240220
                    try:
                        if enhanced:
                            await guest(domain, *save_cmd, "check-closed")
                        await guest(domain, "/usr/sbin/runuser", "-u", "gaming", "--", "/usr/bin/env",
                                    "HOME=/home/gaming", "/usr/games/steam", "-shutdown")
                        await asyncio.sleep(5)
                        if enhanced:
                            await save_checkpoint("snapshot-closed")
                    except (RuntimeError, TimeoutError):
                        if enhanced:
                            await save_checkpoint("snapshot")
                    if direct:
                        try:
                            await guest(domain, "/usr/bin/systemctl", "stop", "pcg-browser-desktop.service",
                                        "gdm.service", "nvidia-persistenced.service", timeout=40)
                        except (RuntimeError, TimeoutError):
                            print("Guest graphical shutdown not confirmed", flush=True)
                await command(*URI, "shutdown", domain)
            try:
                output, _ = await asyncio.wait_for(launcher.communicate(), 480)
                print(output.decode(errors="replace"), end="", flush=True)
            except TimeoutError:
                print("Pilot cleanup unresolved; automatic allocation disabled", flush=True)
                raise
        if seed and restore:
            seed_path = Path(seed)
            if (seed_path.parent.parent == ROOT / "runtime" and
                    seed_path.parent.name.startswith("browser-seed.") and seed_path.name == "browser.iso"):
                seed_path.unlink(missing_ok=True)
        if not await recovered(gpu_slot):
            raise RuntimeError("GPU state unverified; automatic allocation disabled")
        if not diagnostic:
            await session_db("finalize", session, "COMPLETED" if usable and stop_requested else "FAILED")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("origin")
    parser.add_argument("--diagnostic", action="store_true")
    parser.add_argument("--game-build", help="Local GTA V Enhanced build for the disposable hardware diagnostic")
    parser.add_argument("--game-app-id", type=int, choices=(3240220, 271590), default=3240220)
    parser.add_argument("--diagnostic-gpu", choices=tuple(RIG2_HARDWARE), default="c1")
    parser.add_argument("--gpu-slots", nargs="+", choices=tuple(RIG2_HARDWARE), default=["c1"])
    args = parser.parse_args()
    if os.geteuid() != 0 or not re.fullmatch(r"https://[a-z0-9.-]+\.ts\.net", args.origin):
        parser.error("Run as operator on the rig with a private ts.net origin")
    if args.game_build and (not args.diagnostic or not re.fullmatch(r"[0-9]{1,15}", args.game_build)):
        parser.error("--game-build requires --diagnostic and a numeric build ID")
    halted = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, halted.set)
    if args.diagnostic_gpu != "c1" and not args.diagnostic:
        parser.error("--diagnostic-gpu requires --diagnostic")
    if args.diagnostic:
        if not await recovered(args.diagnostic_gpu):
            raise RuntimeError("No healthy, mining GPU available")
        await run_session(str(uuid4()), args.origin, True, halted, game_build=args.game_build, game_app_id=args.game_app_id, gpu_slot=args.diagnostic_gpu)
        return
    await command("curl", "-fsS", "--max-time", "10", args.origin + "/health")
    # A dead worker can leave an assigned DB row even when the launcher cleaned up.
    # Never settle it here if any scoped infrastructure may still be active.
    try:
        pwd.getpwnam("pcgaming-sbox")
    except KeyError:
        pass
    else:
        raise RuntimeError("Isolated launcher account still present; inspect before recovery")
    await command("flock", "-n", "/run/lock/private-cloud-gaming-network.lock", "/usr/bin/true")
    slots = tuple(dict.fromkeys(args.gpu_slots))
    for slot in slots:
        if not await recovered(slot):
            raise RuntimeError(f"GPU {slot} is not safely on the host")
        repaired = await db("recover-idle", gpu_slot=slot)
        if repaired:
            print(f"Recovered {repaired} abandoned session(s) for GPU {slot}", flush=True)

    async def advertise(availability):
        for slot in slots:
            await db("advertise", availability, "performance", gpu_slot=slot)

    try:
        while not halted.is_set():
            await advertise("on")
            for slot in slots:
                session = await db("claim", gpu_slot=slot)
                if not session:
                    continue
                await advertise("off")
                try:
                    await run_session(session["id"], args.origin, False, halted, gpu_slot=slot)
                except Exception:
                    if not await recovered(slot):
                        raise
                    print(f"Session failed; {slot} recovered", file=sys.stderr, flush=True)
                break
            await asyncio.sleep(2)
    finally:
        await advertise("off")


if __name__ == "__main__":
    asyncio.run(main())
