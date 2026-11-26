"""Supervise the single-owner Windows pilot. Run inside the existing pilot network."""
import argparse
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
from threading import Event
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]


def requested_generation(conn, owner):
    return conn.execute("""
        SELECT p.account_id,p.session_id,p.generation
        FROM v2_windows_pilot_signal p JOIN accounts a ON a.id=p.account_id
        WHERE p.seat=1 AND a.username=%s AND a.admin AND p.revoked_at IS NULL
          AND p.released_at IS NULL AND p.expires_at>clock_timestamp()
    """, (owner,)).fetchone()


def pending_cleanup(conn, owner):
    return conn.execute("""
        SELECT p.session_id FROM v2_windows_pilot_signal p JOIN accounts a ON a.id=p.account_id
        WHERE p.seat=1 AND a.username=%s AND a.admin AND p.released_at IS NULL
          AND (p.revoked_at IS NOT NULL OR p.expires_at<=clock_timestamp())
    """, (owner,)).fetchone()


@contextmanager
def exclusive():
    fd = os.open(ROOT / "runtime/windows-pilot-supervisor.lock",
                 os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def supervise(namespace, dsn, owner, stopping):
    current = None
    attempted = None
    cleaned = None
    try:
        while not stopping.wait(.3):
            with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=3) as conn:
                row = requested_generation(conn, owner)
                cleanup = None if row else pending_cleanup(conn, owner)
            if current is not None:
                if current.poll() is None:
                    continue  # The bridge detects revocation and closes media itself.
                current = None
            if row is None:
                if cleanup is not None and cleanup["session_id"] != cleaned:
                    cleaned = cleanup["session_id"]
                    if os.environ.get("PCG_V2_WINDOWS_PILOT_KEEP_WARM") == "1":
                        continue
                    result = subprocess.run([
                        "/usr/bin/python3", str(ROOT / "scripts/windows-seat-probe.py"), "gta-stop",
                    ], cwd=ROOT, capture_output=True, timeout=55)
                    if result.returncode:
                        print("Windows did not confirm GTA shutdown. The pilot slot is retained.",
                              file=sys.stderr, flush=True)
                continue
            key = row["session_id"], row["generation"]
            if key == attempted:
                continue
            attempted = key
            current = subprocess.Popen([
                sys.executable, str(ROOT / "scripts/windows-pilot-bridge.py"),
                str(namespace), str(row["account_id"]), str(row["session_id"]),
                str(row["generation"]),
            ], cwd=ROOT)
    finally:
        if current is not None and current.poll() is None:
            current.terminate()
            current.wait(timeout=20)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("namespace", type=UUID)
    args = parser.parse_args()
    stopping = Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    with exclusive():
        supervise(args.namespace, os.environ["PCG_WINDOWS_PILOT_DATABASE_URL"],
                  os.environ["PCG_V2_WINDOWS_PILOT_OWNER"], stopping)


if __name__ == "__main__":
    main()
