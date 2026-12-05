"""Declare bounded maintenance windows for alert suppression and admission."""
from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
import os
import re

import psycopg


SCOPES = re.compile(r"^(?:global|rig:[a-z0-9-]+|slot:[a-z0-9-]+:GPU-[0-9a-f-]{36})$")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "end", "list"))
    parser.add_argument("--dsn", default=os.environ.get("DATABASE_URL"))
    parser.add_argument("--scope", default="global")
    parser.add_argument("--minutes", type=int, default=15)
    parser.add_argument("--reason", default="Mentenanță planificată")
    parser.add_argument("--id", type=int)
    args = parser.parse_args()
    if not args.dsn:
        parser.error("DATABASE_URL or --dsn is required")
    if not SCOPES.fullmatch(args.scope):
        parser.error("Invalid maintenance scope")
    if not 1 <= args.minutes <= 1440 or not 3 <= len(args.reason) <= 500:
        parser.error("Maintenance duration or reason is invalid")
    with psycopg.connect(args.dsn) as conn:
        conn.row_factory = psycopg.rows.dict_row
        if args.action == "start":
            row = conn.execute("""INSERT INTO alert_maintenance_window
                (scope,ends_at,reason) VALUES (%s,%s,%s) RETURNING *""",
                (args.scope, datetime.now(timezone.utc) + timedelta(minutes=args.minutes),
                 args.reason.strip())).fetchone()
            print(dict(row))
        elif args.action == "end":
            if args.id is None:
                parser.error("--id is required for end")
            row = conn.execute("""UPDATE alert_maintenance_window
                SET ends_at=least(ends_at,clock_timestamp())
                WHERE id=%s AND ends_at>clock_timestamp() RETURNING *""", (args.id,)).fetchone()
            if not row:
                raise SystemExit("No active maintenance window with that ID")
            print(dict(row))
        else:
            for row in conn.execute("""SELECT * FROM alert_maintenance_window
                ORDER BY starts_at DESC LIMIT 50"""):
                print(dict(row))


if __name__ == "__main__":
    main()
