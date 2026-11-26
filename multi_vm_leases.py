"""Durable host-local admission for staging. PostgreSQL remains the scheduler.

The launcher must reconcile hardware ownership before acknowledging cleanup.
This module does not call libvirt, bind PCI devices or change the firewall.
"""
from contextlib import contextmanager
from dataclasses import asdict
from ipaddress import IPv4Network
import json
import sqlite3
from uuid import UUID, uuid4

from multi_vm import Request, Slot, plan
from windows_storage import guard_rig


class LeaseConflict(RuntimeError):
    pass


class LocalLeases:
    def __init__(self, path, budget, backing, workspace, *, sysfs, capacity=None, ubuntu_pilot=False, approved_boot_gpu=None):
        guard_rig(ubuntu_pilot=ubuntu_pilot)
        if capacity is not None and (type(capacity) is not int or capacity < 1):
            raise ValueError("Expected positive staging capacity")
        self.path = path
        self.budget = budget
        self.backing = backing
        self.workspace = workspace
        self.sysfs = sysfs
        if approved_boot_gpu and (not ubuntu_pilot or approved_boot_gpu != "0000:65:00.0"):
            raise ValueError("Unexpected staging boot GPU approval")
        self.approved_boot_gpu = approved_boot_gpu
        with self.transaction() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS leases (
                session TEXT PRIMARY KEY, token TEXT NOT NULL UNIQUE,
                request TEXT, state TEXT NOT NULL
                CHECK(state IN ('reserved','running','cleaning','released')))""")

            conn.execute("""CREATE TABLE IF NOT EXISTS admission (
                id INTEGER PRIMARY KEY CHECK(id=1), capacity INTEGER NOT NULL CHECK(capacity>0))""")
            if capacity is not None:
                conn.execute("INSERT OR IGNORE INTO admission VALUES (1, ?)", (capacity,))
                configured = conn.execute("SELECT capacity FROM admission WHERE id=1").fetchone()
                if configured["capacity"] != capacity:
                    raise LeaseConflict("Staging registry already has a different capacity")

    @contextmanager
    def transaction(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("BEGIN IMMEDIATE")
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def decode(payload):
        request = json.loads(payload)
        slot = request.pop("slot")
        for field in ("media", "egress"):
            slot[field] = IPv4Network(slot[field])
        request["session"] = UUID(request["session"])
        return Request(slot=Slot(**slot), **request)

    def reserve(self, request, *, admit=None):
        payload = json.dumps(asdict(request), sort_keys=True, default=str)
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM leases WHERE session=?", (str(request.session),)).fetchone()
            if row:
                if row["state"] not in {"reserved", "running"} or row["request"] != payload:
                    raise LeaseConflict("Session already used")
                return UUID(row["token"])
            rows = conn.execute("SELECT request FROM leases WHERE state <> 'released'").fetchall()
            limit = conn.execute("SELECT capacity FROM admission WHERE id=1").fetchone()
            if limit and len(rows) >= limit["capacity"]:
                raise LeaseConflict("Persistent staging capacity reached")
            existing = [self.decode(row["request"]) for row in rows]
            plan([*existing, request], self.budget, self.backing, self.workspace, sysfs=self.sysfs,
                 approved_boot_gpu=self.approved_boot_gpu)
            if admit is not None:
                admit([*existing, request])
            token = uuid4()
            conn.execute("INSERT INTO leases VALUES (?, ?, ?, 'reserved')",
                         (str(request.session), str(token), payload))
            return token

    def active(self):
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM leases WHERE state <> 'released'").fetchall()
            return [(self.decode(row["request"]), UUID(row["token"]), row["state"]) for row in rows]

    def mark_running(self, session, token):
        self._transition(session, token, {"reserved"}, "running")

    def begin_cleanup(self, session, token):
        return self._transition(session, token, {"reserved", "running"}, "cleaning",
                                allow_released=True)

    def acknowledge_cleanup(self, session, token):
        """Only a trusted launcher may call this after verifying owned resources."""
        self._transition(session, token, {"cleaning"}, "released")

    def _transition(self, session, token, allowed, target, *, allow_released=False):
        with self.transaction() as conn:
            row = conn.execute("SELECT token,state FROM leases WHERE session=?", (str(session),)).fetchone()
            if not row or row["token"] != str(token):
                raise LeaseConflict("Lease ownership or state changed")
            if allow_released and row["state"] == "released":
                return False
            if row["state"] not in {*allowed, target}:
                raise LeaseConflict("Lease ownership or state changed")
            if row["state"] != target:
                conn.execute("UPDATE leases SET state=?, request=CASE WHEN ?='released' THEN NULL ELSE request END WHERE session=?",
                             (target, target, str(session)))
            return True
