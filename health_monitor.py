"""Database-backed fleet health convergence used by the mailer supervisor."""
from collections import defaultdict
from datetime import datetime, timezone
import re
from uuid import uuid4


def _remaining_capacity(conn):
    return conn.execute("""SELECT count(*) AS count
        FROM browser_rigs r
        LEFT JOIN windows_catalog_slots w USING (rig,gpu)
        WHERE r.heartbeat>clock_timestamp()-interval '60 seconds'
          AND ((r.windows_catalog AND w.state='idle'
                AND w.last_seen>clock_timestamp()-interval '15 seconds')
               OR (NOT r.windows_catalog AND r.available))""").fetchone()["count"]


def sweep(conn):
    """Open or resolve rig-offline incidents from fresh worker evidence."""
    rows = conn.execute("""SELECT r.rig,r.gpu,r.heartbeat,
               i.rig IS NOT NULL AS inventoried
        FROM browser_rigs r LEFT JOIN gpu_inventory i USING (rig,gpu)""").fetchall()
    rigs = defaultdict(list)
    for row in rows:
        rigs[row["rig"]].append(row)
    now = datetime.now(timezone.utc)
    changed = 0
    for rig, devices in rigs.items():
        match = re.fullmatch(r"rig([0-9]+)", rig)
        label = f"Rig {int(match.group(1)):02d}" if match else rig
        stale = all((now - device["heartbeat"]).total_seconds() > 60 for device in devices)
        fresh = all((now - device["heartbeat"]).total_seconds() <= 60 for device in devices)
        open_incident = conn.execute("""SELECT id FROM incidents
            WHERE category='RIG_OFFLINE' AND rig=%s AND status<>'RESOLVED'
            ORDER BY opened_at DESC LIMIT 1 FOR UPDATE""", (rig,)).fetchone()
        if stale and not open_incident:
            incident = uuid4()
            key = f"rig-offline:{rig}:{int(now.timestamp()) // 300}"
            conn.execute("""INSERT INTO incidents
                (id,severity,status,category,incident_key,title,summary,rig,
                 affected_users,interrupted_sessions,capacity_lost,capacity_remaining,
                 automated_actions,recovery_attempts,recovery_result,recommended_action)
                VALUES (%s,'CRITICAL','OPEN','RIG_OFFLINE',%s,%s,%s,%s,
                        0,0,%s,%s,'Rig-ul a fost scos din capacitatea comercială',
                        0,'În curs','Verifică alimentarea, rețeaua și serviciul worker')
                ON CONFLICT (incident_key) DO NOTHING""",
                (incident, key, f"{label} offline",
                 "Workerul nu a mai trimis heartbeat în intervalul așteptat.", rig,
                 len(devices), _remaining_capacity(conn)))
            conn.execute("""INSERT INTO incident_notifications(incident_id,event)
                SELECT id,'OPENED' FROM incidents WHERE incident_key=%s
                ON CONFLICT DO NOTHING""", (key,))
            changed += 1
        elif stale:
            conn.execute("""UPDATE incidents SET capacity_remaining=%s,updated_at=clock_timestamp()
                WHERE id=%s""", (_remaining_capacity(conn), open_incident["id"]))
        elif fresh and open_incident:
            conn.execute("""UPDATE incidents SET status='RESOLVED',
                resolved_at=clock_timestamp(),updated_at=clock_timestamp(),
                recovery_result='Worker online și heartbeat valid',
                capacity_remaining=%s WHERE id=%s""",
                (_remaining_capacity(conn), open_incident["id"]))
            conn.execute("""INSERT INTO incident_notifications(incident_id,event)
                VALUES (%s,'RESOLVED') ON CONFLICT DO NOTHING""",
                (open_incident["id"],))
            changed += 1
    reconcile_assets(conn)
    return changed


def reconcile_assets(conn):
    """Project real worker/session/catalog evidence into the GPU and VM state model."""
    rows = conn.execute("""SELECT i.rig,i.gpu,r.rig IS NOT NULL AS registered,
               coalesce(r.available,false) OR coalesce(r.windows_catalog,false) AS available,r.heartbeat,
               w.state AS catalog_state,w.last_seen AS catalog_seen,
               EXISTS (SELECT 1 FROM sessions s WHERE s.rig=i.rig AND s.gpu=i.gpu
                       AND s.state IN ('ALLOCATING','STOPPING_MINER','PREPARING_GPU',
                           'CREATING_VM','BOOTING_VM','PREPARING_STREAM')) AS preparing,
               EXISTS (SELECT 1 FROM sessions s WHERE s.rig=i.rig AND s.gpu=i.gpu
                       AND s.state IN ('READY','DISCONNECTED')) AS in_use,
               EXISTS (SELECT 1 FROM gpu_bookings b WHERE b.rig=i.rig AND b.gpu=i.gpu
                       AND b.released_at IS NULL AND b.ends_at>clock_timestamp()
                       AND b.starts_at<=clock_timestamp()+interval '40 minutes') AS reserved
        FROM gpu_inventory i
        LEFT JOIN browser_rigs r USING (rig,gpu)
        LEFT JOIN windows_catalog_slots w USING (rig,gpu)""").fetchall()
    for row in rows:
        if not row["registered"] or not row["heartbeat"]:
            state, reason = "OFFLINE", "Workerul nu a publicat heartbeat"
        elif (datetime.now(timezone.utc) - row["heartbeat"]).total_seconds() > 60:
            state, reason = "OFFLINE", "Heartbeat expirat"
        elif row["catalog_state"] == "fault":
            state, reason = "QUARANTINED", "Catalogul a raportat o defecțiune"
        elif row["preparing"]:
            state, reason = "PREPARING", "Sesiune în pregătire"
        elif row["in_use"]:
            state, reason = "IN_USE", "Sesiune activă"
        elif row["reserved"]:
            state, reason = "RESERVED", "Rezervare apropiată"
        elif not row["available"]:
            state, reason = "MAINTENANCE", "Workerul nu acceptă alocări"
        else:
            state, reason = "AVAILABLE", None
        for kind in ("GPU", "VM"):
            asset_id = row["gpu"] if kind == "GPU" else f"{row['rig']}:{row['gpu']}"
            conn.execute("""INSERT INTO asset_health
                (asset_kind,asset_id,rig,state,reason,observed_at)
                VALUES (%s,%s,%s,%s,%s,clock_timestamp())
                ON CONFLICT (asset_kind,asset_id) DO UPDATE
                SET rig=excluded.rig,state=excluded.state,reason=excluded.reason,
                    observed_at=excluded.observed_at""",
                (kind, asset_id, row["rig"], state, reason))
