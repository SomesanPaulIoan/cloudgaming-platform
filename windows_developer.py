"""Persistent, administrator-only Windows desktop validation mode.

This module is deliberately separate from the game catalog session state
machine. It reuses the verified Windows WebRTC media pipeline but never waits
for Steam, Rockstar, a game window or a commercial reservation.
"""
from __future__ import annotations

from contextlib import ExitStack
from ipaddress import IPv4Address
import json
import logging
from threading import Event, Lock
from time import monotonic
from urllib.error import HTTPError
from uuid import UUID, uuid4

from windows_customer_stream import customer_media_endpoint, public_peer
from windows_pilot_signaling import SignalingConflict

LOG = logging.getLogger(__name__)

ACTIVE = ("REQUESTED", "STARTING", "RUNNING", "RESTARTING", "STOPPING")
STREAMABLE = ("STARTING", "RUNNING")
STOPPABLE = ("REQUESTED", "STARTING", "RUNNING")
METRICS_LIMIT = 64 * 1024


class DeveloperMediaReset(SignalingConflict):
    """The browser asked for a new generation or the VM is restarting."""


def _generation(value):
    if type(value) is not int or not 1 <= value <= 2147483647:
        raise ValueError("Invalid developer media generation")
    return value


def _uuid(value, label="developer machine"):
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"Invalid {label}") from None


def _public_offer(value):
    if (not isinstance(value, str) or len(value.encode("utf-8")) > 65536
            or "\x00" in value):
        raise ValueError("Invalid developer WebRTC offer")
    lines = value.splitlines()
    if (not lines or lines[0] != "v=0"
            or sum(line.startswith("m=video ") for line in lines) != 1):
        raise ValueError("Invalid developer WebRTC media description")
    return value


def _machine(row):
    if row is None:
        return None
    result = dict(row)
    for key in ("id", "lease_id"):
        if result.get(key) is not None:
            result[key] = str(result[key])
    for key in ("started_at", "ready_at", "stopped_at", "metrics_at", "last_seen", "updated_at"):
        if result.get(key) is not None:
            result[key] = result[key].isoformat()
    if result.get("candidate_ipv4") is not None:
        result["candidate_ipv4"] = str(result["candidate_ipv4"])
    result["metrics"] = result.get("metrics") or {}
    return result


def serialize(row):
    return _machine(row)


def read(conn, *, rig=None, gpu=None, machine_id=None, account=None, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    if machine_id is not None:
        row = conn.execute(
            "SELECT * FROM developer_vms WHERE id=%s" + suffix,
            (_uuid(machine_id),),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM developer_vms WHERE rig=%s AND gpu=%s" + suffix,
            (rig, gpu),
        ).fetchone()
    if row is None or (account is not None and row["owner_account_id"] != account):
        return None
    return row


def public(conn, *, rig, gpu, account=None):
    row = read(conn, rig=rig, gpu=gpu, account=account)
    return _machine(row)


def start(conn, *, rig, gpu, account):
    """Request the configured developer slot without a reservation or debit."""
    slot = conn.execute("""SELECT state,policy,last_seen
        FROM windows_catalog_slots WHERE rig=%s AND gpu=%s FOR UPDATE""",
        (rig, gpu)).fetchone()
    if not slot or slot["policy"] != "DEVELOPER":
        raise RuntimeError("Slotul Developer Full Access nu este configurat.")
    fresh = conn.execute("""SELECT last_seen > clock_timestamp()-interval '45 seconds' AS fresh
        FROM windows_catalog_slots WHERE rig=%s AND gpu=%s""", (rig, gpu)).fetchone()
    if not fresh or not fresh["fresh"]:
        raise RuntimeError("Workerul slotului Developer nu are semnal recent.")
    active_game = conn.execute("""SELECT id,state FROM sessions
        WHERE rig=%s AND gpu=%s AND state NOT IN ('COMPLETED','FAILED')
        FOR UPDATE""", (rig, gpu)).fetchone()
    if active_game:
        raise RuntimeError("Placa video are o sesiune comercială activă.")
    row = read(conn, rig=rig, gpu=gpu, lock=True)
    if row is not None and row["owner_account_id"] != account:
        raise LookupError("Această mașină virtuală aparține altui administrator.")
    if row is not None and row["state"] in ("REQUESTED", "STARTING", "RUNNING", "RESTARTING"):
        return row
    if row is not None and row["state"] == "STOPPING":
        raise RuntimeError("Mașina virtuală se oprește. Reîncearcă după finalizare.")
    machine_id = row["id"] if row is not None else uuid4()
    lease_id = uuid4()
    if row is None:
        row = conn.execute("""INSERT INTO developer_vms(
              id,rig,gpu,owner_account_id,state,lease_id,generation,detail)
            VALUES (%s,%s,%s,%s,'REQUESTED',%s,1,'Start solicitat')
            RETURNING *""", (machine_id, rig, gpu, account, lease_id)).fetchone()
    else:
        row = conn.execute("""UPDATE developer_vms SET state='REQUESTED',lease_id=%s,
              generation=1,candidate_ipv4=NULL,lan=false,offer=NULL,answer=NULL,
              observed_frame=false,retry_requested=false,restart_requested=false,
              stop_requested=false,detail='Start solicitat',last_error=NULL,
              metrics='{}'::jsonb,metrics_at=NULL,started_at=clock_timestamp(),
              ready_at=NULL,stopped_at=NULL,updated_at=clock_timestamp()
            WHERE id=%s RETURNING *""", (lease_id, machine_id)).fetchone()
    return row


def stop(conn, *, rig, gpu, account):
    row = read(conn, rig=rig, gpu=gpu, account=account, lock=True)
    if row is None:
        return None
    if row["state"] in ("STOPPED", "FAILED"):
        return row
    if row["state"] == "REQUESTED" and not row["offer"]:
        return conn.execute("""UPDATE developer_vms SET state='STOPPED',
              lease_id=NULL,stop_requested=false,restart_requested=false,
              offer=NULL,answer=NULL,observed_frame=false,retry_requested=false,
              detail='Oprită înainte de pornire',stopped_at=clock_timestamp(),
              updated_at=clock_timestamp() WHERE id=%s RETURNING *""",
            (row["id"],)).fetchone()
    return conn.execute("""UPDATE developer_vms SET
          state='STOPPING',stop_requested=true,restart_requested=false,
          detail='Oprire solicitată',updated_at=clock_timestamp()
        WHERE id=%s RETURNING *""", (row["id"],)).fetchone()


def restart(conn, *, rig, gpu, account):
    row = read(conn, rig=rig, gpu=gpu, account=account, lock=True)
    if row is None:
        raise LookupError("Mașina virtuală nu există.")
    if row["state"] not in STREAMABLE:
        raise RuntimeError("Mașina virtuală nu poate fi repornită în starea curentă.")
    if row["restart_requested"]:
        return row
    return conn.execute("""UPDATE developer_vms SET restart_requested=true,
          detail='Repornire solicitată',updated_at=clock_timestamp()
        WHERE id=%s RETURNING *""", (row["id"],)).fetchone()


def prepare_browser(conn, *, machine_id, account, peer):
    """Bind a public browser IPv4 after the signed IPv4 proof succeeds."""
    row = read(conn, machine_id=machine_id, account=account, lock=True)
    if row is None:
        raise LookupError("Mașina virtuală nu există pentru acest administrator.")
    if row["state"] not in STREAMABLE:
        raise RuntimeError("Mașina virtuală nu este disponibilă pentru conectare.")
    address = public_peer(peer)
    if address is None:
        raise ValueError("Adresa IPv4 publică a browserului nu este validă.")
    current = str(row["candidate_ipv4"]) if row["candidate_ipv4"] else None
    changed = current != address
    if changed and row["answer"]:
        conn.execute("""UPDATE developer_vms SET candidate_ipv4=%s,
              answer=NULL,observed_frame=false,retry_requested=true,
              detail='Reconectare din altă rețea',updated_at=clock_timestamp()
            WHERE id=%s""", (address, row["id"]))
    else:
        conn.execute("""UPDATE developer_vms SET candidate_ipv4=%s,
              updated_at=clock_timestamp() WHERE id=%s""", (address, row["id"]))
    return read(conn, machine_id=machine_id)


def browser(conn, *, machine_id, account, submit=None):
    """Read the browser offer or accept answer/retry/frame operations."""
    row = read(conn, machine_id=machine_id, account=account, lock=True)
    if row is None:
        raise LookupError("Mașina virtuală nu există pentru acest administrator.")
    if row["state"] not in STREAMABLE:
        return None
    if submit is None:
        if not row["offer"] or row["candidate_ipv4"] is None:
            return None
        return {
            "machine_id": str(row["id"]),
            "state": row["state"],
            "phase": "desktop",
            "generation": row["generation"],
            "offer": row["offer"],
            "answered": row["answer"] is not None,
            "candidate_ipv4": str(row["candidate_ipv4"]),
            "lan": row["lan"],
            "restart_requested": row["restart_requested"],
            "stop_requested": row["stop_requested"],
        }
    if not isinstance(submit, dict):
        raise ValueError("Invalid developer signaling request")
    generation = _generation(submit.get("generation"))
    if generation != row["generation"]:
        return None
    operation = submit.get("operation")
    if operation == "retry":
        conn.execute("""UPDATE developer_vms SET retry_requested=true,answer=NULL,
              observed_frame=false,detail='Reconectare browser',updated_at=clock_timestamp()
            WHERE id=%s""", (row["id"],))
        return {}
    if operation == "frame":
        if not row["answer"]:
            return None
        conn.execute("""UPDATE developer_vms SET observed_frame=true,
              state=CASE WHEN state='STARTING' THEN 'RUNNING' ELSE state END,
              ready_at=coalesce(ready_at,clock_timestamp()),
              detail='Desktop activ',updated_at=clock_timestamp()
            WHERE id=%s""", (row["id"],))
        return {}
    value = _public_offer(submit.get("answer"))
    if not row["offer"] or row["candidate_ipv4"] is None:
        return None
    if row["answer"] not in (None, value):
        return None
    customer_media_endpoint(value, str(row["candidate_ipv4"]), lan=row["lan"])
    conn.execute("""UPDATE developer_vms SET answer=%s,retry_requested=false,
          last_error=NULL,updated_at=clock_timestamp() WHERE id=%s""",
        (value, row["id"]))
    return {}


def pending(conn, *, rig, gpu):
    """Return the active developer machine to its dedicated warm worker."""
    row = read(conn, rig=rig, gpu=gpu, lock=True)
    if row is None or row["state"] not in ACTIVE:
        return None
    if row["state"] == "STOPPING":
        conn.execute("""UPDATE developer_vms SET state='STOPPED',lease_id=NULL,
              offer=NULL,answer=NULL,observed_frame=false,retry_requested=false,
              restart_requested=false,stop_requested=false,detail='Oprită',
              stopped_at=clock_timestamp(),updated_at=clock_timestamp()
            WHERE id=%s""", (row["id"],))
        return None
    if row["state"] == "REQUESTED":
        row = conn.execute("""UPDATE developer_vms SET state='STARTING',
              detail='Workerul pregătește mașina virtuală',
              last_seen=clock_timestamp(),updated_at=clock_timestamp()
            WHERE id=%s RETURNING *""", (row["id"],)).fetchone()
    return {
        "id": str(row["id"]),
        "lease_id": str(row["lease_id"]),
        "account_id": row["owner_account_id"],
        "state": row["state"],
        "generation": row["generation"],
        "stop_requested": row["stop_requested"],
        "restart_requested": row["restart_requested"],
    }


def worker(conn, *, rig, gpu, lease, payload):
    """Worker-side developer media/control protocol."""
    lease_id = _uuid(lease, "developer lease")
    row = conn.execute("""SELECT * FROM developer_vms
        WHERE rig=%s AND gpu=%s AND lease_id=%s FOR UPDATE""",
        (rig, gpu, lease_id)).fetchone()
    if row is None:
        raise LookupError("No developer machine assigned to this worker")
    operation = payload.get("operation")
    if operation not in (
            "claim", "new-generation", "publish", "poll", "ready",
            "metrics", "restarting", "running", "stopped", "failed"):
        raise ValueError("Invalid developer media operation")
    generation = _generation(payload.get("generation"))
    if operation == "claim":
        if row["state"] == "STOPPING":
            return {
                "generation": row["generation"],
                "restart_requested": False,
                "stop_requested": True,
            }
        if row["state"] not in ("STARTING", "RUNNING", "RESTARTING"):
            return None
        updated = conn.execute("""UPDATE developer_vms SET state='STARTING',
              offer=NULL,answer=NULL,observed_frame=false,retry_requested=false,
              last_seen=clock_timestamp(),updated_at=clock_timestamp()
            WHERE id=%s RETURNING generation,restart_requested,stop_requested""",
            (row["id"],)).fetchone()
        return dict(updated)
    if operation not in ("stopped", "failed") and generation != row["generation"]:
        return None
    if operation == "new-generation":
        updated = conn.execute("""UPDATE developer_vms SET generation=generation+1,
              offer=NULL,answer=NULL,observed_frame=false,retry_requested=false,
              last_seen=clock_timestamp(),updated_at=clock_timestamp()
            WHERE id=%s RETURNING generation""", (row["id"],)).fetchone()
        return {"generation": updated["generation"]}
    if operation == "publish":
        if row["state"] not in STREAMABLE:
            return None
        offer = _public_offer(payload.get("offer"))
        if row["offer"] not in (None, offer):
            return None
        conn.execute("""UPDATE developer_vms SET offer=%s,last_seen=clock_timestamp(),
              updated_at=clock_timestamp() WHERE id=%s""", (offer, row["id"]))
        return {}
    if operation == "poll":
        if row["state"] not in STREAMABLE and row["state"] not in ("RESTARTING", "STOPPING"):
            return None
        endpoints = []
        if row["state"] in STREAMABLE and row["answer"] and row["candidate_ipv4"]:
            endpoints = customer_media_endpoint(
                row["answer"], str(row["candidate_ipv4"]), lan=row["lan"])
        conn.execute("UPDATE developer_vms SET last_seen=clock_timestamp() WHERE id=%s",
                     (row["id"],))
        return {
            "generation": row["generation"],
            "state": row["state"],
            "answer": row["answer"],
            "candidate_ipv4": str(row["candidate_ipv4"]) if row["candidate_ipv4"] else None,
            "lan": row["lan"],
            "media_endpoints": [{"ip": ip, "port": port} for ip, port in endpoints],
            "observed_frame": row["observed_frame"],
            "retry_requested": row["retry_requested"],
            "restart_requested": row["restart_requested"],
            "stop_requested": row["stop_requested"],
        }
    if operation == "ready":
        if not row["answer"] or row["state"] not in STREAMABLE:
            return None
        conn.execute("""UPDATE developer_vms SET observed_frame=true,
              state=CASE WHEN state='STARTING' THEN 'RUNNING' ELSE state END,
              ready_at=coalesce(ready_at,clock_timestamp()),
              detail='Desktop activ',last_seen=clock_timestamp(),
              updated_at=clock_timestamp() WHERE id=%s""", (row["id"],))
        return {}
    if operation == "metrics":
        metrics = payload.get("metrics")
        if not isinstance(metrics, dict):
            return None
        encoded = json.dumps(metrics, separators=(",", ":"), ensure_ascii=True)
        if len(encoded.encode("ascii")) > METRICS_LIMIT:
            return None
        conn.execute("""UPDATE developer_vms SET metrics=%s::jsonb,
              metrics_at=clock_timestamp(),last_seen=clock_timestamp()
            WHERE id=%s""", (encoded, row["id"]))
        return {}
    if operation == "restarting":
        conn.execute("""UPDATE developer_vms SET state='RESTARTING',
              restart_requested=false,offer=NULL,answer=NULL,observed_frame=false,
              retry_requested=false,detail='Repornim Windows',
              last_seen=clock_timestamp(),updated_at=clock_timestamp()
            WHERE id=%s""", (row["id"],))
        return {}
    if operation == "running":
        conn.execute("""UPDATE developer_vms SET state='STARTING',
              restart_requested=false,detail='Windows repornit; pregătim desktopul',
              last_seen=clock_timestamp(),updated_at=clock_timestamp()
            WHERE id=%s""", (row["id"],))
        return {}
    if operation == "stopped":
        conn.execute("""UPDATE developer_vms SET state='STOPPED',lease_id=NULL,
              stop_requested=false,restart_requested=false,offer=NULL,answer=NULL,
              observed_frame=false,retry_requested=false,detail=%s,
              stopped_at=clock_timestamp(),updated_at=clock_timestamp()
            WHERE id=%s""", (str(payload.get("detail") or "Oprită")[:200], row["id"]))
        return {}
    if operation == "failed":
        conn.execute("""UPDATE developer_vms SET state='FAILED',
              stop_requested=false,restart_requested=false,offer=NULL,answer=NULL,
              observed_frame=false,retry_requested=false,last_error=%s,
              detail='Pornirea desktopului a eșuat',updated_at=clock_timestamp()
            WHERE id=%s""", (str(payload.get("error") or "Eroare necunoscută")[:1000], row["id"]))
        return {}
    raise ValueError("Unhandled developer media operation")


def store_metrics(conn, *, machine_id, account, metrics):
    """Persist browser+server diagnostics for the admin panel without blocking UI."""
    if not isinstance(metrics, dict):
        raise ValueError("Invalid developer metrics")
    encoded = json.dumps(metrics, separators=(",", ":"), ensure_ascii=True)
    if len(encoded.encode("ascii")) > METRICS_LIMIT:
        raise ValueError("Developer metrics are too large")
    row = conn.execute("""UPDATE developer_vms SET metrics=%s::jsonb,
          metrics_at=clock_timestamp(),updated_at=clock_timestamp()
        WHERE id=%s AND owner_account_id=%s RETURNING id""",
        (encoded, _uuid(machine_id), account)).fetchone()
    if row is None:
        raise LookupError("Mașina virtuală nu există pentru acest administrator.")
    return {"metrics_at": conn.execute("SELECT metrics_at FROM developer_vms WHERE id=%s",
                                       (row["id"],)).fetchone()["metrics_at"].isoformat()}


class DeveloperMediaExchange:
    """Host-side data exchange used by the existing WHIP signaling server."""

    def __init__(self, call, generation, permit_media_endpoints, permit_media_addresses):
        self.call = call
        self.generation = generation
        self.permit_media_endpoints = permit_media_endpoints
        self.permit_media_addresses = permit_media_addresses
        self.closed = Event()
        self.media_permitted = Event()
        self.media = ExitStack()
        self.lock = Lock()

    def request(self, operation, **payload):
        try:
            return self.call(operation=operation, generation=self.generation, **payload)
        except HTTPError as error:
            if error.code in (404, 409):
                raise SignalingConflict("Developer media lease is inactive") from error
            raise

    def exchange(self, offer, timeout=None):
        self.request("publish", offer=offer)
        browser_address = None
        deadline = None if timeout is None else monotonic() + timeout
        while not self.closed.is_set() and (deadline is None or monotonic() < deadline):
            row = self.request("poll")
            candidate = row.get("candidate_ipv4")
            if candidate and candidate != browser_address:
                with self.lock:
                    if self.closed.is_set():
                        raise SignalingConflict("Developer media is closed")
                    if browser_address is not None:
                        self.media.close()
                        self.media = ExitStack()
                    self.media.enter_context(self.permit_media_addresses((candidate,)))
                    browser_address = candidate
            if row.get("stop_requested"):
                raise DeveloperMediaReset("Stop requested")
            if row.get("restart_requested"):
                raise DeveloperMediaReset("Restart requested")
            if row.get("retry_requested"):
                raise DeveloperMediaReset("Browser requested reconnect")
            if row.get("answer"):
                endpoints = set()
                for item in row.get("media_endpoints") or ():
                    try:
                        address = IPv4Address(item["ip"])
                        port = item["port"]
                    except (KeyError, TypeError, ValueError):
                        raise RuntimeError("Invalid developer media endpoint") from None
                    if ((not row.get("lan") and not address.is_global)
                            or address.is_multicast
                            or type(port) is not int or not 1024 <= port <= 65535):
                        raise RuntimeError("Invalid developer media endpoint")
                    endpoints.add((str(address), port))
                if not endpoints:
                    raise RuntimeError("No authorized developer media endpoint")
                with self.lock:
                    if self.closed.is_set():
                        raise SignalingConflict("Developer media is closed")
                    self.media.enter_context(self.permit_media_endpoints(
                        endpoints, include_addresses=browser_address is None))
                    self.media_permitted.set()
                return row["answer"]
            self.closed.wait(0.25)
        raise SignalingConflict("Developer media exchange ended")

    def close(self):
        self.closed.set()
        with self.lock:
            self.media_permitted.clear()
            self.media.close()
