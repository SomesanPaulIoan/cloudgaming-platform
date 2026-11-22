"""Seed the vault from the audited allowlisted staging directory, via stdin."""
import argparse
import json
import sys

from app import db
from game_vault import commit

parser = argparse.ArgumentParser()
parser.add_argument("username")
parser.add_argument("build")
args = parser.parse_args()
with db() as conn:
    owner = conn.execute("SELECT id FROM accounts WHERE username=%s", (args.username,)).fetchone()
    if not owner:
        raise SystemExit("Account not found")
    result = commit(conn, owner["id"], json.load(sys.stdin), build=args.build, rig="rig2")
    print(json.dumps(result, default=str))
