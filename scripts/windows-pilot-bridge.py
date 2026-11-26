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
from time import sleep
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from windows_pilot_controller import PilotController, PilotGeneration
from windows_pilot_signaling import confirm_release, revoke

# The existing diagnostic module is shared with the standalone QA probe.
from importlib.util import module_from_spec, spec_from_file_location

spec = spec_from_file_location("windows_webrtc_probe", ROOT / "scripts/windows-webrtc-probe.py")
broker = module_from_spec(spec)
spec.loader.exec_module(broker)


def terminate(*_):
    raise SystemExit(0)


def main():
    signal.signal(signal.SIGTERM, terminate)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("namespace", type=UUID)
    parser.add_argument("account", type=int)
    parser.add_argument("session", type=UUID)
    parser.add_argument("generation", type=int)
    args = parser.parse_args()
    namespace = f"pcg-staging-{args.namespace}"
    expected = subprocess.check_output(["ip", "netns", "identify", str(os.getpid())],
                                       text=True, timeout=5).splitlines()
    if expected != [namespace]:
        parser.error("The bridge must run inside the specified Windows QA network.")
    dsn = os.environ["PCG_WINDOWS_PILOT_DATABASE_URL"]
    peer = os.environ["PCG_V2_WINDOWS_PILOT_PEER_IPV4"]

    def db():
        return psycopg.connect(dsn, row_factory=dict_row, connect_timeout=3)

    @contextmanager
    def permit(ip, port):
        unit = f"pcg-windows-media-{args.session.hex}-{args.generation}"
        helper = str(ROOT / "scripts/windows-webrtc-peer-egress.py")
        command = ["sudo", "-n", "systemd-run", "--quiet", "--pipe", "--wait",
                   "--property=RuntimeMaxSec=605", "--unit=" + unit, "/usr/bin/python3",
                   helper, namespace, str(port), "--peer", ip, "--seconds", "600"]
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

    controller = PilotController(db, PilotGeneration(args.account, args.session, args.generation, peer), permit)
    if controller.current() is None:
        parser.error("The requested signaling generation is inactive.")
    seat_probe = str(ROOT / "scripts/windows-seat-probe.py")
    status = subprocess.check_output(["/usr/bin/python3", seat_probe, "gta-running"],
                                     text=True, cwd=ROOT, timeout=45).strip()
    if status == "GTA_STOPPED":
        subprocess.run(["/usr/bin/python3", seat_probe, "gta-launch"],
                       check=True, cwd=ROOT, timeout=350)
    if controller.current() is None:
        return
    ticket = secrets.token_urlsafe(24)
    with TemporaryDirectory(dir=ROOT / "runtime", prefix="windows-generation.") as directory:
        path = Path(directory) / "ticket"
        path.write_text(ticket + "\n", encoding="ascii")
        with broker.Probe(18751, ticket, pilot=controller) as service:
            receiver = Thread(target=service.serve_forever, daemon=True)
            receiver.start()
            sender = None
            try:
                command = ["/usr/bin/python3", seat_probe, "gta", "--ticket", str(path)]
                if os.environ.get("PCG_V2_WINDOWS_PILOT_INPUT") == "1":
                    command.append("--pilot-input")
                    if os.environ.get("PCG_V2_WINDOWS_PILOT_STUN_SENDER") == "1":
                        command.append("--pilot-stun")
                sender = subprocess.Popen(command, cwd=ROOT)
                controller.monitor(sender_alive=lambda: sender.poll() is None)
            finally:
                controller.close()
                if os.environ.get("PCG_V2_WINDOWS_PILOT_INPUT") == "1":
                    # Let the interactive receiver observe HTTP 410 before stopping it.
                    sleep(.8)
                service.shutdown()
                receiver.join()
                if sender is not None and sender.poll() is None:
                    sender.terminate()
                    sender.wait(timeout=5)
                    subprocess.run(["/usr/bin/python3", seat_probe, "gta-media-stop", "--ticket", str(path)],
                                   check=True, cwd=ROOT, timeout=50)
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
