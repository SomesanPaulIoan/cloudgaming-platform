"""Acquire or verify a durable maintenance hold for a Windows QA GPU."""
import argparse
import os
from pathlib import Path
import re
import sys
from uuid import UUID, uuid4

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from staging_topology import RIG_SLOTS

HOST = ROOT.parent / "private-cloud-gaming/runtime/socket"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("acquire", "verify", "release"))
    parser.add_argument("--gpu-slot", default="01")
    args = parser.parse_args()
    action, slot = args.action, args.gpu_slot
    gpu = RIG_SLOTS["rig2"].get(f"0000:{slot}:00.0") if re.fullmatch(r"[a-f0-9]{2}", slot) else None
    if not gpu or gpu.quarantine_reason:
        raise ValueError("Expected an eligible Rig 2 slot")
    token_file = ROOT / "runtime/windows-installer" / f"slot-{slot}-owner"
    if action == "acquire" and not token_file.exists():
        with open(token_file, "x", opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
            file.write(str(uuid4()) + "\n")
            file.flush()
            os.fsync(file.fileno())
    owner = UUID(token_file.read_text().strip())
    with psycopg.connect(dbname="postgres", host=HOST, port=55432, connect_timeout=4) as conn:
        conn.execute("SET LOCAL lock_timeout = '3s'")
        if action == "acquire":
            query = "SELECT acquire_gpu_maintenance('rig2',%s,%s)"
        elif action == "release":
            query = "SELECT release_gpu_maintenance('rig2',%s,%s)"
        else:
            query = "SELECT NOT available AND maintenance_owner = %s FROM browser_rigs WHERE rig='rig2' AND gpu=%s"
        params = (gpu.uuid, owner) if action != "verify" else (owner, gpu.uuid)
        row = conn.execute(query, params).fetchone()
        if not row or row[0] is not True:
            raise RuntimeError(f"Slot {slot} has no exclusive QA hold")
    if action == "release":
        token_file.unlink()
    print(f"Rig 2 slot {slot} returned to commercial admission" if action == "release"
          else f"Rig 2 slot {slot} is held for QA")


if __name__ == "__main__":
    main()
