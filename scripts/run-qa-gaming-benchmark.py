"""Launch the Chrome QA benchmark from the approved external controller.

Requires Stage 2 deployment, working Playwright and an H.264-capable Chrome.
Never invoke this against a different database or on the game rig.
"""
from contextlib import contextmanager
from pathlib import Path
import argparse
import json
import os
import secrets
import subprocess
import time
from tempfile import NamedTemporaryFile, mkdtemp
from uuid import uuid4

import psycopg
from werkzeug.security import generate_password_hash

from scheduling import SCHEDULE_LOCK
from staging_topology import QA_NETEM_PROFILES, QA_STREAM_TARGETS, QA_VM_PROFILES, RIG_SLOTS


ROOT = Path(__file__).resolve().parents[1]
DSN = f"dbname=postgres host={ROOT}/runtime/socket port=55432 connect_timeout=4"
ACL = ROOT / "runtime/qa-webrtc-client"
PROBE_IP = b"86.125.131.3\n"
GPU = RIG_SLOTS["rig4"]["0000:41:00.0"].uuid


def write_acl(value):
    with NamedTemporaryFile(dir=ACL.parent, delete=False) as pending:
        pending.write(value)
        pending.flush()
        os.fsync(pending.fileno())
    Path(pending.name).replace(ACL)


def wait_gpu_available(rig="rig4", gpu=GPU):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        with psycopg.connect(DSN) as conn:
            healthy = conn.execute("""SELECT 1 FROM browser_rigs
                WHERE rig=%s AND gpu=%s AND available
                  AND heartbeat>clock_timestamp()-interval '20 seconds'""", (rig, gpu)).fetchone()
        if healthy:
            return
        time.sleep(2)
    raise RuntimeError(f"The selected {rig} QA GPU did not return to availability")


@contextmanager
def qa_identity(rig="rig4", gpu=GPU, *, media_acl=True):
    wait_gpu_available(rig, gpu)
    original = ACL.read_bytes() if media_acl and ACL.is_file() else None
    email = "perf-qa-" + uuid4().hex + "@example.test"
    password = secrets.token_urlsafe(24)
    with psycopg.connect(DSN) as conn:
        for _ in range(20):
            if conn.execute("SELECT pg_try_advisory_xact_lock(%s)", (SCHEDULE_LOCK,)).fetchone()[0]:
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("Scheduler busy")
        busy = conn.execute("""SELECT EXISTS(SELECT 1 FROM sessions WHERE rig=%s
          AND state NOT IN ('COMPLETED','FAILED')) OR EXISTS(SELECT 1 FROM gpu_bookings
          WHERE rig=%s AND released_at IS NULL AND ends_at>now()
            AND starts_at<now()+interval '40 minutes')""", (rig, rig)).fetchone()[0]
        if busy:
            raise RuntimeError(f"{rig} has an active session or a nearby reservation")
        account = conn.execute("""INSERT INTO accounts(username,email,password,email_verified_at)
            VALUES (%s,%s,%s,now()) RETURNING id""",
            (email, email, generate_password_hash(password))).fetchone()[0]
        conn.execute("""INSERT INTO qa_session_entitlements(account_id,expires_at,remaining_starts)
            VALUES (%s,now()+interval '90 minutes',1)""", (account,))
    try:
        probe_ip = PROBE_IP if rig == "rig4" else b"86.124.100.90\n"
        if media_acl:
            write_acl(probe_ip)
        yield {"email": email, "password": password,
               "gpu": gpu}
    finally:
        # If an operator changed or expired the ACL during the suite, keep that change.
        if media_acl and ACL.is_file() and ACL.read_bytes() == probe_ip:
            with psycopg.connect(DSN) as conn:
                owner_grant = conn.execute("""SELECT 1 FROM qa_session_entitlements q
                    JOIN accounts a ON a.id=q.account_id
                    WHERE a.admin AND q.disabled_at IS NULL AND q.expires_at>now()""").fetchone()
            if owner_grant and original is not None:
                write_acl(original)
            else:
                ACL.unlink()
        with psycopg.connect(DSN) as conn:
            conn.execute("""UPDATE qa_session_entitlements SET disabled_at=now(),remaining_starts=0
                WHERE account_id=%s""", (account,))
            conn.execute("DELETE FROM login_tokens WHERE account_id=%s", (account,))
        print("Temporary entitlement disabled and login tokens revoked", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rig", choices=("rig2", "rig3", "rig4"), default="rig4")
    parser.add_argument("--scene", choices=("motion", "video", "3d", "kart", "av"), default="motion")
    parser.add_argument("--profile", choices=("both", "auto-22", "50ms-10", "50ms-12", "50ms-15", "50ms-18", "50ms-22", "auto-15", "20ms-15"), default="both")
    parser.add_argument("--pin-vcpu", action="store_true")
    parser.add_argument("--receiver-playout", action="store_true")
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--sunshine-loopback", action="store_true",
                        help="Run the local Sunshine/Moonlight reference instead of WebRTC")
    parser.add_argument("--screen", action="store_true", help="Short 120-second screening run")
    parser.add_argument("--engine-resources", action="store_true", help="Sample QA guest CPU, GPU and memory")
    local_encoder = parser.add_mutually_exclusive_group()
    local_encoder.add_argument("--ffmpeg-reference", action="store_true", help="Isolated local FFmpeg NVENC probe")
    local_encoder.add_argument("--gstreamer-reference", action="store_true", help="Isolated local GStreamer NVENC probe")
    parser.add_argument("--hardware", choices=QA_VM_PROFILES)
    parser.add_argument("--network", choices=QA_NETEM_PROFILES)
    parser.add_argument("--ordered-jitter", action="store_true",
                        help="Preserve order with 1 Gbit/s netem serialization")
    args = parser.parse_args()
    if args.engine_resources and (args.profile == "both" or args.sunshine_loopback):
        parser.error("--engine-resources needs a single browser profile")
    if args.sunshine_loopback and (args.scene != "video" or args.profile != "50ms-15"
                                  or args.network or args.trace):
        parser.error("Sunshine reference requires --scene video --profile 50ms-15 on the natural QA route")
    delayed_impairment = (
        args.rig == "rig2" and args.network == "add17" and (
            os.environ.get("PCG_QA_CLIENT_TAIL") == "1"
            or os.environ.get("PCG_QA_CAPACITY_STEP") == "1"
        )
    )
    if args.ordered_jitter and args.network != "variable" and not delayed_impairment:
        parser.error("--ordered-jitter requires a variable or deferred QA profile")
    if args.rig != "rig4" and (not os.environ.get("PCG_QA_CDP") or args.hardware
                                or args.pin_vcpu or args.receiver_playout or args.sunshine_loopback
                                or args.ffmpeg_reference or args.gstreamer_reference):
        parser.error("Alternate rigs require an external Chrome CDP and the fixed QA VM profile")
    if not (os.environ.get("PCG_QA_CHROME") or os.environ.get("PCG_QA_CDP")):
        parser.error("set PCG_QA_CHROME to an H.264-capable Chrome executable")
    output = mkdtemp(prefix="pcg-phase4-e2e.")
    print("Output directory:", output, flush=True)
    rust_engine = (ROOT / f"runtime/qa-{args.rig}-rust-selkies").is_file()
    nvenc_timing = (ROOT / "runtime/qa-rig4-nvenc-timing").is_file()
    variant_path = ROOT / "runtime/qa-rig4-nvenc-variant"
    nvenc_variant = variant_path.read_text().strip() if variant_path.is_file() else "reference"
    if nvenc_variant not in ("reference", "copy-input", "capture-50", "preset-p1") or (
        nvenc_variant != "reference" and not rust_engine
    ):
        parser.error("Unsupported Rust QA NVENC variant")
    if rust_engine and (not args.trace or args.receiver_playout or args.sunshine_loopback):
        parser.error("The Rust QA seed requires --trace, without Python playout or Sunshine")
    if nvenc_timing and (not rust_engine or not args.screen):
        parser.error("The NVENC timing adapter is reserved for a short Rust diagnostic")
    if nvenc_variant == "preset-p1" and not nvenc_timing:
        parser.error("The P1 probe needs the QA NVENC adapter")
    if (args.ffmpeg_reference or args.gstreamer_reference) and (
        not nvenc_timing or args.scene != "video" or args.network or args.sunshine_loopback
    ):
        parser.error("Local encoder probes need Rust QA, NVENC diagnostics and the video scene")
    rig = args.rig
    gpu = GPU if rig == "rig4" else RIG_SLOTS[rig][f"0000:{QA_STREAM_TARGETS[rig][0]}:00.0"].uuid
    if rig != "rig4" and not rust_engine:
        parser.error("Alternate rigs require the Rust QA seed")
    with qa_identity(rig, gpu) as credentials:
        credentials.update(rig=rig, hardware=args.hardware, network=args.network, trace=args.trace,
                           orderedJitter=args.ordered_jitter, sunshineLoopback=args.sunshine_loopback,
                           measureSeconds=120 if args.screen else 620,
                           expectedShape=QA_VM_PROFILES[args.hardware or "8x16"],
                           rustEngine=rust_engine, engineResources=args.engine_resources,
                           nvencTiming=nvenc_timing, nvencVariant=nvenc_variant,
                           ffmpegReference=args.ffmpeg_reference, gstreamerReference=args.gstreamer_reference)
        command = ["node", "scripts/qa-gaming-benchmark.cjs", output, args.scene, args.profile]
        if args.pin_vcpu:
            command.append("--pin-vcpu")
        if args.receiver_playout:
            command.append("--receiver-playout")
        result = subprocess.run(command,
                                input=json.dumps(credentials), text=True, cwd=ROOT, timeout=1900)
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
