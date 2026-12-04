"""Commit a confirmed pilot snapshot from stdin and verify its stored bytes."""
import argparse
import json
import sys
from uuid import UUID

from app import db
from game_vault import APP_ID, MAX_UPLOAD, PILOT_ACCOUNT, PILOT_BUILD, PILOT_RIG, commit, load


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("session", type=UUID)
    parser.add_argument("parent", type=UUID)
    args = parser.parse_args()

    raw = sys.stdin.buffer.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise SystemExit("The save snapshot exceeds the Vault upload limit")
    files = json.loads(raw)
    with db() as conn:
        owner = conn.execute(
            """SELECT s.account_id FROM sessions s JOIN accounts a ON a.id=s.account_id
            WHERE s.id=%s AND s.game_app_id=%s AND s.rig=%s AND a.username=%s AND s.ready_at IS NOT NULL""",
            (args.session, APP_ID, PILOT_RIG, PILOT_ACCOUNT),
        ).fetchone()
        if not owner:
            raise SystemExit("The session is outside the private GTA pilot")
        if load(conn, owner["account_id"], args.parent) == files:
            raise SystemExit("The snapshot is identical to the previous Vault version")
        receipt = commit(conn, owner["account_id"], files, build=PILOT_BUILD, rig=PILOT_RIG,
                         parent=args.parent, session=args.session)
        if load(conn, owner["account_id"], receipt["id"]) != files:
            raise OSError("Vault payload verification failed")
        checksum = conn.execute("SELECT sha256 FROM game_save_versions WHERE id=%s",
                                (receipt["id"],)).fetchone()["sha256"]
    print(json.dumps({**receipt, "sha256": checksum}, default=str))


if __name__ == "__main__":
    main()
