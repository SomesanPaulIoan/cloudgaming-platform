"""Run one Windows pilot signaling generation inside its existing QA network."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import select
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from windows_pilot_controller import PilotController, PilotGeneration
from windows_pilot_signaling import GOLDEN_PROFILE, confirm_release, revoke

# The existing diagnostic module is shared with the standalone QA probe.
from importlib.util import module_from_spec, spec_from_file_location

spec = spec_from_file_location("windows_webrtc_probe", ROOT / "scripts/windows-webrtc-probe.py")
broker = module_from_spec(spec)
spec.loader.exec_module(broker)


def terminate(*_):
    raise SystemExit(0)


def main():
    started = monotonic()
    signal.signal(signal.SIGTERM, terminate)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("namespace", type=UUID)
    parser.add_argument("account", type=int)
    parser.add_argument("session", type=UUID)
    parser.add_argument("generation", type=int)
    parser.add_argument("--lan", action="store_true")
    parser.add_argument("--lan-mac")
    parser.add_argument("--lan-game-only", choices=("video", "audio"))
    args = parser.parse_args()
    if args.lan_game_only and not args.lan:
        parser.error("Game-Only qualification requires the isolated LAN fixture.")
    namespace = f"pcg-staging-{args.namespace}"
    expected = subprocess.check_output(["ip", "netns", "identify", str(os.getpid())],
                                       text=True, timeout=5).splitlines()
    if expected != [namespace]:
        parser.error("The bridge must run inside the specified Windows QA network.")
    dsn = os.environ["PCG_WINDOWS_PILOT_DATABASE_URL"]
    peer = os.environ["PCG_V2_WINDOWS_PILOT_PEER_IPV4"]
    if args.lan and (os.environ.get("PCG_V2_WINDOWS_PILOT_RELAY") == "1" or
                     os.environ.get("PCG_V2_WINDOWS_PILOT_STUN_SENDER") == "1"):
        parser.error("LAN QA requires local ICE candidates and no relay")
    if args.lan and not args.lan_mac:
        parser.error("LAN QA requires a verified receiver MAC")

    def db():
        return psycopg.connect(dsn, row_factory=dict_row, connect_timeout=3)

    @contextmanager
    def permit(ip, port):
        unit = f"pcg-windows-media-{args.session.hex}-{args.generation}"
        helper = str(ROOT / "scripts/windows-webrtc-peer-egress.py")
        command = ["sudo", "-n", "systemd-run", "--quiet", "--pipe", "--wait",
                   f"--property=RuntimeMaxSec={media_seconds + 5}", "--unit=" + unit, "/usr/bin/python3",
                   helper, namespace, str(port), "--peer", ip, "--seconds", str(media_seconds)]
        if args.lan:
            command.extend(("--lan", "--lan-mac", args.lan_mac))
        # Readiness comes from the privileged helper after its atomic nft transaction.
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            readable, _, _ = select.select([proc.stdout], [], [], 8)
            if not readable or proc.stdout.readline().strip() != b"Scoped UDP peer allowance active":
                raise RuntimeError("Temporary media permission was not installed.")
            yield
        finally:
            subprocess.run(["sudo", "-n", "systemctl", "stop", unit],
                           capture_output=True, timeout=10, check=False)
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=5)
            proc.stdout.close()

    relay = os.environ.get("PCG_V2_WINDOWS_PILOT_RELAY") == "1"
    direct_peer = os.environ.get("PCG_V2_WINDOWS_PILOT_DIRECT_IPV4")
    job = PilotGeneration(args.account, args.session, args.generation, peer, relay, direct_peer, lan=args.lan)
    controller = PilotController(db, job, permit)
    current = controller.current()
    if current is None:
        parser.error("The requested signaling generation is inactive.")
    profile = current["media_profile"]
    if args.lan_game_only:
        expected_profile = "separate" if args.lan_game_only == "audio" else GOLDEN_PROFILE
        if profile != expected_profile:
            parser.error("The signaling profile does not match the isolated Game-Only fixture.")
    golden = profile == GOLDEN_PROFILE or args.lan_game_only == "audio"
    if golden:
        if not args.lan and os.environ.get("PCG_V2_WINDOWS_PILOT_STUN_SENDER") != "1":
            parser.error("Golden Performance WAN requires sender STUN.")
        if relay and not direct_peer:
            parser.error("Golden Performance requires an authorized direct peer.")
        job = PilotGeneration(args.account, args.session, args.generation,
                              direct_peer if relay else peer, False, lan=args.lan)
        controller = PilotController(db, job, permit)
    profiled = profile != "synchronized"
    required = ["PCG_V2_WINDOWS_PILOT_INPUT", "PCG_V2_WINDOWS_PILOT_DATA_CHANNEL"]
    if not args.lan_game_only:
        required.append("PCG_V2_WINDOWS_PILOT_DXGI")
    if (profiled or args.lan) and any(os.environ.get(flag) != "1" for flag in required):
        parser.error("Media profiles require the private GTA DataChannel pilot.")
    trace = profiled or args.lan or os.environ.get("PCG_V2_WINDOWS_PILOT_TRACE") == "1"
    if trace:
        controller.startup_since = started
    media_seconds = 750 if trace else 600
    seat_probe = str(ROOT / "scripts/windows-seat-probe.py")
    status = subprocess.check_output(["/usr/bin/python3", seat_probe, "gta-running"],
                                     text=True, cwd=ROOT, timeout=45).strip()
    if status == "GTA_STOPPED":
        subprocess.run(["/usr/bin/python3", seat_probe, "gta-launch"],
                       check=True, cwd=ROOT, timeout=350)
    if controller.current() is None:
        return
    if trace:
        print(f"QA_STARTUP game-verified {1000 * (monotonic() - started):.1f}", flush=True)
    def run_sender(controller):
        ticket = secrets.token_urlsafe(24)
        with TemporaryDirectory(dir=ROOT / "runtime", prefix="windows-generation.") as directory:
            path = Path(directory) / "ticket"
            path.write_text(ticket + "\n", encoding="ascii")
            with broker.Probe(18751, ticket, pilot=controller) as service:
                receiver = Thread(target=service.serve_forever, daemon=True)
                receiver.start()
                sender = None
                exited_before_offer = False
                try:
                    command = ["/usr/bin/python3", seat_probe, "gta", "--ticket", str(path)]
                    if os.environ.get("PCG_V2_WINDOWS_PILOT_INPUT") == "1":
                        command.append("--pilot-input")
                        if args.lan:
                            command.append("--pilot-lan")
                        if trace:
                            command.append("--pilot-trace")
                            if golden:
                                track = "--pilot-direct-audio" if args.lan_game_only == "audio" else "--pilot-video-only"
                                command.extend((track, "--pilot-direct-sender",
                                                "--pilot-video-kbps", "5000", "--pilot-fec-percent", "10"))
                            elif profile == "video-only":
                                command.append("--pilot-video-only")
                                if (os.environ.get("PCG_V2_WINDOWS_PILOT_DIRECT_SENDER") == "1"
                                        and (args.lan or (not relay and os.environ.get("PCG_V2_WINDOWS_PILOT_STUN_SENDER") == "1"))):
                                    command.append("--pilot-direct-sender")
                                    if os.environ.get("PCG_V2_WINDOWS_PILOT_GCC_1MS") == "1":
                                        command.append("--pilot-gcc-1ms")
                                bitrate = os.environ.get("PCG_V2_WINDOWS_PILOT_VIDEO_KBPS")
                                if bitrate in {"5000", "8000", "12000", "15000"}:
                                    command.extend(("--pilot-video-kbps", bitrate))
                                fec = os.environ.get("PCG_V2_WINDOWS_PILOT_FEC_PERCENT")
                                if fec in {"0", "10", "20"}:
                                    command.extend(("--pilot-fec-percent", fec))
                                if os.environ.get("PCG_V2_WINDOWS_PILOT_GCC_FOLLOW") == "1":
                                    command.append("--pilot-gcc-follow")
                            if profile == "audio-10ms":
                                command.append("--pilot-opus-10ms")
                            if not golden and (profiled or os.environ.get("PCG_V2_WINDOWS_PILOT_WHIP_VIDEO_UNSYNCED") == "1"):
                                command.append("--pilot-whip-video-unsynced")
                        if args.lan_game_only:
                            command.append("--pilot-game-only")
                        elif os.environ.get("PCG_V2_WINDOWS_PILOT_DXGI") == "1":
                            command.append("--pilot-dxgi")
                        if os.environ.get("PCG_V2_WINDOWS_PILOT_STUN_SENDER") == "1":
                            command.append("--pilot-stun")
                        if os.environ.get("PCG_V2_WINDOWS_PILOT_DATA_CHANNEL") == "1":
                            command.append("--pilot-data-channel")
                    sender = subprocess.Popen(command, cwd=ROOT)
                    if trace:
                        print(f"QA_STARTUP guest-probe-started {1000 * (monotonic() - started):.1f}", flush=True)
                    controller.monitor(sender_alive=lambda: sender.poll() is None)
                    active = controller.current()
                    exited_before_offer = sender.poll() is not None and active is not None and not active["offer"]
                finally:
                    controller.close()
                    if sender is not None and os.environ.get("PCG_V2_WINDOWS_PILOT_INPUT") == "1":
                        # Keep the revocation endpoint available while Windows releases input
                        # and its Task Scheduler wrapper unregisters the old generation.
                        try:
                            sender.wait(timeout=4)
                        except subprocess.TimeoutExpired:
                            pass
                    service.shutdown()
                    receiver.join()
                    if sender is not None and sender.poll() is None:
                        sender.terminate()
                        sender.wait(timeout=5)
                    if sender is not None and (exited_before_offer or sender.returncode != 0):
                        try:
                            subprocess.run(["/usr/bin/python3", seat_probe, "gta-media-stop", "--ticket", str(path)],
                                           check=True, cwd=ROOT, timeout=80)
                        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                            # Revoke old signaling even when Windows could not prove the task stopped.
                            # Keep the seat fenced until cleanup can be verified.
                            with db() as conn:
                                revoke(conn, args.account, args.session, args.generation)
                            raise
        return exited_before_offer

    # Retry a failed startup once with a fresh WHIP capability. A published
    # offer must remain bound to its original transport and generation.
    if run_sender(controller):
        controller = PilotController(db, job, permit)
        if trace:
            controller.startup_since = started
        active = controller.current()
        if active is not None and not active["offer"]:
            print("Retrying private WHIP startup after sender exit.", file=sys.stderr)
            run_sender(controller)
    with db() as conn:
        closed = revoke(conn, args.account, args.session, args.generation)
        if not closed:
            closed = conn.execute("""
                SELECT 1 FROM v2_windows_pilot_signal
                WHERE session_id=%s AND account_id=%s AND generation=%s AND revoked_at IS NOT NULL
                FOR UPDATE
            """, (args.session, args.account, args.generation)).fetchone()
        if closed and os.environ.get("PCG_V2_WINDOWS_PILOT_KEEP_WARM") == "1":
            # The sole Windows profile remains assigned to this same QA owner.
            # Release the browser lease only after the bridge's media cleanup.
            confirm_release(conn, args.session)


if __name__ == "__main__":
    main()
