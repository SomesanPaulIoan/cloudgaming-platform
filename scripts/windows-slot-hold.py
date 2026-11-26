"""Acquire or verify the durable commercial hold for the Windows QA GPU."""
import argparse
import os
from pathlib import Path
from uuid import UUID, uuid4

import psycopg

ROOT = Path(__file__).resolve().parents[1]
TOKEN = ROOT / "runtime/windows-installer/slot-01-owner"
HOST = ROOT.parent / "private-cloud-gaming/runtime/socket"
GPU = "GPU-1ec8e934-9f53-ad06-d20c-20b151963b46"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("acquire", "verify", "release"))
    action = parser.parse_args().action
    if action == "acquire" and not TOKEN.exists():
        with open(TOKEN, "x", opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
            file.write(str(uuid4()) + "\n")
            file.flush()
            os.fsync(file.fileno())
    owner = UUID(TOKEN.read_text().strip())
    with psycopg.connect(dbname="postgres", host=HOST, port=55432, connect_timeout=4) as conn:
        conn.execute("SET LOCAL lock_timeout = '3s'")
        if action == "acquire":
            query = "SELECT acquire_gpu_maintenance('rig2',%s,%s)"
        elif action == "release":
            query = "SELECT release_gpu_maintenance('rig2',%s,%s)"
        else:
            query = "SELECT NOT available AND maintenance_owner = %s FROM browser_rigs WHERE rig='rig2' AND gpu=%s"
        params = (GPU, owner) if action != "verify" else (owner, GPU)
        row = conn.execute(query, params).fetchone()
        if not row or row[0] is not True:
            raise RuntimeError("Slot 01 has no exclusive QA hold")
    if action == "release":
        TOKEN.unlink()
    print("Rig 2 slot 01 returned to commercial admission" if action == "release"
          else "Rig 2 slot 01 is held for QA")


if __name__ == "__main__":
    main()
