"""Authorize a temporary Rig 4 Pearl pause only during an empty scheduling window."""
import argparse
from pathlib import Path
import re
import runpy
import selectors
import shlex
import subprocess

import psycopg

from scheduling import SCHEDULE_LOCK
from staging_topology import RIG_SLOTS


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", choices=("target", "all"))
    parser.add_argument("codec", choices=("h264", "hevc", "av1"))
    args = parser.parse_args()
    runtime = ROOT / "runtime/phase9"
    directory = (runtime / "remote-directory").read_text().strip()
    if not re.fullmatch(r"/var/tmp/pcg-phase9\.[a-zA-Z0-9]{8}", directory):
        raise ValueError("Unexpected remote diagnostic directory")
    ssh = runpy.run_path(str(ROOT / "scripts/run-qa-nvenc-vfio.py"))["RIG4_SSH"]
    remote = [*ssh, shlex.join(["sudo", "-n", "bash", directory + "/qa-rig4-native-nvenc.sh",
                               directory, args.scope, args.codec])]
    name = f"5080-native-{args.scope}-{args.codec}"
    with (runtime / (name + ".log")).open("xb") as log, (runtime / (name + ".csv")).open("xb") as output:
        with subprocess.Popen(remote, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log) as process:
            try:
                with psycopg.connect(f"dbname=postgres host={ROOT}/runtime/socket port=55432 connect_timeout=4") as conn:
                    if not conn.execute("SELECT pg_try_advisory_xact_lock(%s)", (SCHEDULE_LOCK,)).fetchone()[0]:
                        raise RuntimeError("Scheduler is busy")
                    busy = conn.execute("""SELECT EXISTS(SELECT 1 FROM sessions
                        WHERE rig='rig4' AND state NOT IN ('COMPLETED','FAILED')) OR EXISTS(
                        SELECT 1 FROM gpu_bookings WHERE rig='rig4' AND released_at IS NULL
                        AND ends_at>now() AND starts_at<now()+interval '40 minutes')""").fetchone()[0]
                    if busy:
                        raise RuntimeError("Rig 4 has a session or nearby booking")
                    process.stdin.write(b"RUN\n")
                    process.stdin.flush()
                    with selectors.DefaultSelector() as selector:
                        selector.register(process.stdout, selectors.EVENT_READ)
                        if not selector.select(10) or process.stdout.readline() != b"PAUSED\n":
                            raise RuntimeError("Pearl pause did not acknowledge in time")
                    devices = RIG_SLOTS["rig4"]
                    ids = [slot.uuid for slot in devices.values()] if args.scope == "all" else [
                        devices["0000:41:00.0"].uuid]
                    conn.execute("UPDATE browser_rigs SET available=false WHERE rig='rig4' AND gpu=ANY(%s)", (ids,))
                csv, _ = process.communicate(timeout=180)
                output.write(csv)
                if process.returncode:
                    raise RuntimeError(f"Native probe exited ({process.returncode}); see {log.name}")
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=15)


if __name__ == "__main__":
    main()
