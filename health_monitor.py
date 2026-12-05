"""Debounced, persistent fleet-health convergence for the mailer supervisor."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import os
import re
from uuid import uuid4

from psycopg.types.json import Jsonb


def _setting(name, default, minimum, maximum):
    try:
        value = int(os.environ.get(name, default))
    except ValueError:
        value = default
    return value if minimum <= value <= maximum else default


def _heartbeat_timeout():
    return _setting("PCG_ALERT_HEARTBEAT_TIMEOUT_SECONDS", 60, 20, 300)


def _failure_grace():
    return _setting("PCG_ALERT_FAILURE_GRACE_SECONDS", 240, 0, 900)


def _failure_sweeps():
    return _setting("PCG_ALERT_FAILURE_SWEEPS", 3, 1, 12)


def _recovery_grace():
    return _setting("PCG_ALERT_RECOVERY_GRACE_SECONDS", 60, 0, 300)


def _recovery_sweeps():
    return _setting("PCG_ALERT_RECOVERY_SWEEPS", 3, 1, 12)


def _startup_grace():
    return _setting("PCG_ALERT_STARTUP_GRACE_SECONDS", 180, 0, 900)


def _reminder_seconds():
    return _setting("PCG_ALERT_REMINDER_SECONDS", 3600, 900, 86400)


def _flap_window():
    return _setting("PCG_ALERT_FLAP_WINDOW_SECONDS", 1800, 300, 21600)


def _policy(conn):
    row = conn.execute("""INSERT INTO alert_policy(singleton) VALUES (true)
        ON CONFLICT (singleton) DO UPDATE SET singleton=excluded.singleton
        RETURNING *""").fetchone()
    return {
        "heartbeat_timeout_seconds": int(row["heartbeat_timeout_seconds"]),
        "failure_grace_seconds": int(row["failure_grace_seconds"]),
        "failure_sweeps": int(row["failure_sweeps"]),
        "recovery_grace_seconds": int(row["recovery_grace_seconds"]),
        "recovery_sweeps": int(row["recovery_sweeps"]),
        "reminder_seconds": int(row["reminder_seconds"]),
        "flap_window_seconds": int(row["flap_window_seconds"]),
        "startup_grace_seconds": int(row["startup_grace_seconds"]),
    }


def _now(conn, value=None):
    if value is not None:
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return conn.execute("SELECT clock_timestamp() AS at").fetchone()["at"]


def _remaining_capacity(conn):
    return conn.execute("""SELECT count(*) AS count
        FROM browser_rigs r
        LEFT JOIN windows_catalog_slots w USING (rig,gpu)
        WHERE r.heartbeat>clock_timestamp()-interval '20 seconds'
          AND ((r.windows_catalog AND w.state='idle'
                AND w.last_seen>clock_timestamp()-interval '45 seconds')
               OR (NOT r.windows_catalog AND r.available))""").fetchone()["count"]


def _heartbeat_groups(conn):
    rows = conn.execute("""SELECT r.rig,r.gpu,r.heartbeat,r.available,r.windows_catalog,
               r.maintenance_owner,w.state AS catalog_state,w.last_seen AS catalog_seen
        FROM browser_rigs r
        LEFT JOIN windows_catalog_slots w USING (rig,gpu)""").fetchall()
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["rig"]].append(row)
    return grouped


def _label(rig):
    match = re.fullmatch(r"rig([0-9]+)", rig)
    return f"Rig {int(match.group(1)):02d}" if match else rig


def _state(conn, scope):
    return conn.execute("SELECT * FROM alert_component_state WHERE scope=%s FOR UPDATE",
                        (scope,)).fetchone()


def _maintenance_active(conn, scope, now):
    return bool(conn.execute("""SELECT 1 FROM alert_maintenance_window
        WHERE scope IN ('global',%s) AND starts_at<=%s AND ends_at>%s
        LIMIT 1""", (scope, now, now)).fetchone())


def _save_state(conn, scope, kind, rig, *, now, evidence, unhealthy, policy, prior=None):
    failures = ((int(prior["consecutive_failures"]) + 1) if prior else 1) if unhealthy else 0
    successes = 0 if unhealthy else ((int(prior["consecutive_successes"]) + 1) if prior else 1)
    first_failure = (prior["first_failure_at"] if prior else None) if unhealthy else (
        prior["first_failure_at"] if prior and prior["incident_id"] else None)
    if unhealthy and first_failure is None:
        first_failure = now
    if unhealthy:
        first_success = None
    elif prior and prior["consecutive_successes"]:
        first_success = prior["first_success_at"] or now
    else:
        first_success = now
    incident_id = prior["incident_id"] if prior else None
    incident_status = None
    if incident_id:
        incident = conn.execute("SELECT status FROM incidents WHERE id=%s", (incident_id,)).fetchone()
        incident_status = incident["status"] if incident else None
    if unhealthy:
        status = "OPEN" if incident_status in ("OPEN", "RECOVERING") else "SUSPECT"
    else:
        status = "RECOVERING" if incident_status in ("OPEN", "RECOVERING") else "HEALTHY"
    flap_count = int(prior["flap_count"]) if prior else 0
    flap_started = prior["flap_window_started_at"] if prior else None
    resolved_at = prior["last_incident_resolved_at"] if prior else None
    new_failure = unhealthy and not (prior and int(prior["consecutive_failures"]) > 0)
    if (new_failure and resolved_at is not None
            and now - resolved_at <= timedelta(seconds=policy["flap_window_seconds"])):
        flap_count += 1
        flap_started = flap_started or now
    row = conn.execute("""INSERT INTO alert_component_state
        (scope,component_kind,rig,status,consecutive_failures,consecutive_successes,
         first_failure_at,first_success_at,last_failure_at,last_success_at,
         last_probe_at,suspect_since,incident_id,last_incident_resolved_at,
         flap_count,flap_window_started_at,evidence,updated_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,
                CASE WHEN %s THEN %s ELSE %s END,
                CASE WHEN %s THEN %s ELSE %s END,
                %s,
                CASE WHEN %s THEN coalesce(%s,%s) ELSE %s END,
                %s,%s,%s,%s,%s,%s)
        ON CONFLICT (scope) DO UPDATE SET
          component_kind=excluded.component_kind,rig=excluded.rig,status=excluded.status,
          consecutive_failures=excluded.consecutive_failures,
          consecutive_successes=excluded.consecutive_successes,
          first_failure_at=excluded.first_failure_at,
          first_success_at=excluded.first_success_at,
          last_failure_at=excluded.last_failure_at,last_success_at=excluded.last_success_at,
          last_probe_at=excluded.last_probe_at,suspect_since=excluded.suspect_since,
          incident_id=excluded.incident_id,
          last_incident_resolved_at=excluded.last_incident_resolved_at,
          flap_count=excluded.flap_count,flap_window_started_at=excluded.flap_window_started_at,
          evidence=excluded.evidence,updated_at=excluded.updated_at
        RETURNING *""",
        (scope, kind, rig, status, failures, successes, first_failure, first_success,
         unhealthy, now, prior["last_failure_at"] if prior else None,
         unhealthy, now, prior["last_success_at"] if prior else None,
         now,
         unhealthy, prior["suspect_since"] if prior else None, now,
         prior["suspect_since"] if prior else None,
         incident_id, resolved_at, flap_count, flap_started,
         Jsonb(evidence), now)).fetchone()
    return row


def _queue(conn, incident_id, event):
    conn.execute("""INSERT INTO incident_notifications(incident_id,event)
        VALUES (%s,%s) ON CONFLICT DO NOTHING""", (incident_id, event))


def _open_platform_incident(conn, now, affected, capacity, policy):
    existing = conn.execute("""SELECT id FROM incidents
        WHERE category='PLATFORM_HEALTH' AND status IN ('OPEN','RECOVERING')
        ORDER BY opened_at DESC LIMIT 1 FOR UPDATE""").fetchone()
    lost = conn.execute("""SELECT count(*) AS count FROM browser_rigs
        WHERE rig=ANY(%s)""", (list(affected),)).fetchone()["count"]
    evidence = {
        "affected_rigs": sorted(affected),
        "heartbeat_timeout_seconds": policy["heartbeat_timeout_seconds"],
        "failure_grace_seconds": policy["failure_grace_seconds"],
        "failure_sweeps": policy["failure_sweeps"],
    }
    if existing:
        conn.execute("""UPDATE incidents SET updated_at=%s,capacity_lost=%s,
            capacity_remaining=%s,evidence=%s WHERE id=%s""",
            (now, lost, capacity, Jsonb(evidence), existing["id"]))
        return existing["id"]
    incident_id = uuid4()
    key = f"platform-health:{int(now.timestamp()) // 900}"
    conn.execute("""INSERT INTO incidents
        (id,opened_at,updated_at,severity,status,category,incident_key,title,summary,
         affected_users,interrupted_sessions,capacity_lost,capacity_remaining,
         automated_actions,recovery_attempts,recovery_result,recommended_action,evidence)
        VALUES (%s,%s,%s,'CRITICAL','OPEN','PLATFORM_HEALTH',%s,%s,%s,
                0,0,%s,%s,
                'Componentele suspecte au fost excluse imediat din alocările noi',
                0,'În curs','Verifică control plane-ul, Tailscale și workerii',
                %s) ON CONFLICT (incident_key) DO NOTHING""",
        (incident_id, now, now, key, "Platforma de gaming este indisponibilă",
         "Mai multe riguri au lipsit simultan din heartbeat-ul confirmat.",
         lost, capacity, Jsonb(evidence)))
    row = conn.execute("SELECT id FROM incidents WHERE incident_key=%s", (key,)).fetchone()
    incident_id = row["id"]
    _queue(conn, incident_id, "OPENED")
    return incident_id


def _open_rig_incident(conn, state, rig, devices, now, policy, *, partial):
    capacity = _remaining_capacity(conn)
    title = f"{_label(rig)} {'degradat' if partial else 'offline'}"
    evidence = {
        "devices": devices,
        "heartbeat_timeout_seconds": policy["heartbeat_timeout_seconds"],
        "failure_grace_seconds": policy["failure_grace_seconds"],
        "failure_sweeps": policy["failure_sweeps"],
        "flap_count": state["flap_count"],
    }
    recent_id = state["incident_id"]
    if recent_id:
        recent = conn.execute("""SELECT status,category,rig FROM incidents
            WHERE id=%s FOR UPDATE""", (recent_id,)).fetchone()
        if (recent and recent["category"] == "RIG_OFFLINE"
                       and recent["rig"] == rig
                       and (recent["status"] != "RESOLVED"
                       or (state["last_incident_resolved_at"] is not None
                           and now - state["last_incident_resolved_at"]
                           <= timedelta(seconds=policy["flap_window_seconds"])))):
            conn.execute("""UPDATE incidents SET status='OPEN',resolved_at=NULL,
                severity=%s,title=%s,summary=%s,capacity_lost=%s,capacity_remaining=%s,
                updated_at=%s,evidence=%s WHERE id=%s""",
                ("ERROR" if partial else "CRITICAL", title,
                 f"{len(devices['stale'])} din {devices['total']} componente nu au heartbeat valid.",
                 len(devices["stale"]), capacity, now, Jsonb(evidence), recent_id))
            return recent_id, False
    incident_id = uuid4()
    key = f"rig-health:{rig}:{int(now.timestamp()) // 900}"
    conn.execute("""INSERT INTO incidents
        (id,opened_at,updated_at,severity,status,category,incident_key,title,summary,
         rig,affected_users,interrupted_sessions,capacity_lost,capacity_remaining,
         automated_actions,recovery_attempts,recovery_result,recommended_action,evidence)
        VALUES (%s,%s,%s,%s,'OPEN','RIG_OFFLINE',%s,%s,%s,%s,0,0,%s,%s,
                'GPU-urile fără heartbeat sunt excluse din alocările noi',
                0,'În curs','Verifică alimentarea, Tailscale și serviciul worker',%s)
        ON CONFLICT (incident_key) DO NOTHING""",
        (incident_id, now, now, "ERROR" if partial else "CRITICAL", key, title,
         f"{len(devices['stale'])} din {devices['total']} componente nu au heartbeat valid.",
         rig, len(devices["stale"]), capacity, Jsonb(evidence)))
    row = conn.execute("SELECT id FROM incidents WHERE incident_key=%s", (key,)).fetchone()
    incident_id = row["id"]
    _queue(conn, incident_id, "OPENED")
    return incident_id, True


def _open_catalog_incident(conn, state, code, devices, now, policy):
    capacity = _remaining_capacity(conn)
    if code.startswith("WINDOWS_LICENSE_"):
        title = "Licență Windows indisponibilă"
        summary = (
            f"{len(devices)} GPU-uri sunt excluse din alocări deoarece "
            "imaginea Windows invitată nu are o licență comercială validă."
        )
        action = "Înlocuiește imaginea Evaluation cu o licență Windows validă"
    else:
        title = "Capacitate de gaming indisponibilă"
        summary = f"{len(devices)} GPU-uri au fost scoase preventiv din alocări."
        action = "Verifică raportul de sănătate al workerului și componentele afectate"
    evidence = {
        "fault_code": code,
        "devices": devices,
        "heartbeat_timeout_seconds": policy["heartbeat_timeout_seconds"],
        "flap_count": state["flap_count"],
    }
    recent_id = state["incident_id"]
    if recent_id:
        recent = conn.execute(
            "SELECT status FROM incidents WHERE id=%s FOR UPDATE", (recent_id,)
        ).fetchone()
        if recent and (
                recent["status"] != "RESOLVED"
                or (state["last_incident_resolved_at"] is not None
                    and now - state["last_incident_resolved_at"]
                    <= timedelta(seconds=policy["flap_window_seconds"]))):
            conn.execute("""UPDATE incidents SET status='OPEN',resolved_at=NULL,
                severity='CRITICAL',title=%s,summary=%s,capacity_lost=%s,
                capacity_remaining=%s,updated_at=%s,evidence=%s WHERE id=%s""",
                (title, summary, len(devices), capacity, now, Jsonb(evidence), recent_id))
            return recent_id, False
    incident_id = uuid4()
    key = f"catalog-fault:{code}:{int(now.timestamp()) // 900}"
    conn.execute("""INSERT INTO incidents
        (id,opened_at,updated_at,severity,status,category,incident_key,title,summary,
         affected_users,interrupted_sessions,capacity_lost,capacity_remaining,
         automated_actions,recovery_attempts,recovery_result,recommended_action,evidence)
        VALUES (%s,%s,%s,'CRITICAL','OPEN','CAPACITY_FAULT',%s,%s,%s,
                0,0,%s,%s,
                'GPU-urile afectate au fost excluse imediat din alocările noi',
                0,'În curs',%s,%s)
        ON CONFLICT (incident_key) DO NOTHING""",
        (incident_id, now, now, key, title, summary, len(devices), capacity,
         action, Jsonb(evidence)))
    incident_id = conn.execute(
        "SELECT id FROM incidents WHERE incident_key=%s", (key,)
    ).fetchone()["id"]
    _queue(conn, incident_id, "OPENED")
    return incident_id, True


def _reconcile_catalog_faults(conn, now, policy):
    """Correlate per-slot health faults into one main incident per cause."""
    rows = conn.execute("""SELECT rig,gpu,detail FROM windows_catalog_slots
        WHERE state='fault' AND last_seen>%s""",
        (now - timedelta(seconds=policy["heartbeat_timeout_seconds"]),)).fetchall()
    current = defaultdict(list)
    for row in rows:
        code = (row["detail"] or "").strip()
        if re.fullmatch(r"[A-Z0-9_]{3,80}", code):
            current[code].append({"rig": row["rig"], "gpu": row["gpu"]})
    prior_codes = {
        row["scope"].removeprefix("catalog-fault:")
        for row in conn.execute("""SELECT scope FROM alert_component_state
            WHERE component_kind='CAPACITY_FAULT'""")
    }
    changed = 0
    for code in sorted(set(current) | prior_codes):
        devices = sorted(current.get(code, []), key=lambda item: (item["rig"], item["gpu"]))
        suppressed = bool(devices) and all(
            _maintenance_active(conn, f"rig:{item['rig']}", now)
            for item in devices)
        unhealthy = bool(devices) and not suppressed
        scope = f"catalog-fault:{code}"
        prior = _state(conn, scope)
        state = _save_state(
            conn, scope, "CAPACITY_FAULT", None, now=now,
            evidence={"fault_code": code, "devices": devices},
            unhealthy=unhealthy, policy=policy, prior=prior)
        if suppressed:
            conn.execute("""UPDATE alert_component_state SET status='MAINTENANCE'
                WHERE scope=%s""", (scope,))
            continue
        incident_id = state["incident_id"]
        if unhealthy:
            confirmed = (
                code.startswith("WINDOWS_LICENSE_")
                and code != "WINDOWS_LICENSE_PROBE_UNAVAILABLE")
            eligible = confirmed or (
                state["consecutive_failures"] >= policy["failure_sweeps"]
                and state["first_failure_at"] is not None
                and now - state["first_failure_at"]
                >= timedelta(seconds=policy["failure_grace_seconds"]))
            if eligible:
                incident_id, created = _open_catalog_incident(
                    conn, state, code, devices, now, policy)
                if incident_id != state["incident_id"]:
                    conn.execute("""UPDATE alert_component_state
                        SET incident_id=%s,status='OPEN' WHERE scope=%s""",
                        (incident_id, scope))
                changed += int(created)
            continue
        if not incident_id:
            continue
        incident = conn.execute(
            "SELECT status FROM incidents WHERE id=%s FOR UPDATE", (incident_id,)
        ).fetchone()
        if (incident and incident["status"] != "RESOLVED"
                and state["consecutive_successes"] >= policy["recovery_sweeps"]
                and state["first_success_at"] is not None
                and now - state["first_success_at"]
                >= timedelta(seconds=policy["recovery_grace_seconds"])):
            if _resolve(conn, incident_id, now,
                        "Toate componentele afectate au raportat sănătate stabilă"):
                conn.execute("""UPDATE alert_component_state SET status='HEALTHY',
                    last_incident_resolved_at=%s,first_failure_at=NULL,
                    first_success_at=NULL WHERE scope=%s""", (now, scope))
                changed += 1
    return changed


def _reconcile_backup_heartbeat(conn, now, policy):
    """Alert when the encrypted off-host backup misses its hourly cadence."""
    scope = "system:offhost-backup"
    heartbeat = conn.execute("""SELECT last_seen_at,detail FROM system_heartbeats
        WHERE name='offhost-backup'""").fetchone()
    age = (now - heartbeat["last_seen_at"]).total_seconds() if heartbeat else None
    unhealthy = age is None or age > 90 * 60
    prior = _state(conn, scope)
    state = _save_state(
        conn, scope, "BACKUP", None, now=now,
        evidence={"last_success_at": (heartbeat["last_seen_at"].isoformat()
                                      if heartbeat else None),
                  "age_seconds": round(age, 1) if age is not None else None,
                  "expected_interval_seconds": 3600,
                  "stale_after_seconds": 5400},
        unhealthy=unhealthy, policy=policy, prior=prior)
    changed = 0
    incident_id = state["incident_id"]
    if unhealthy:
        eligible = (
            state["consecutive_failures"] >= policy["failure_sweeps"]
            and state["first_failure_at"] is not None
            and now - state["first_failure_at"]
            >= timedelta(seconds=policy["failure_grace_seconds"]))
        if eligible:
            incident = (
                conn.execute("SELECT * FROM incidents WHERE id=%s FOR UPDATE",
                             (incident_id,)).fetchone()
                if incident_id else None)
            if incident and incident["category"] == "BACKUP_FAILURE" \
                    and incident["status"] != "RESOLVED":
                conn.execute("""UPDATE incidents SET updated_at=%s,capacity_remaining=%s,
                    evidence=%s WHERE id=%s""",
                    (now, _remaining_capacity(conn), Jsonb(state["evidence"]),
                     incident_id))
            else:
                incident_id = uuid4()
                key = f"offhost-backup:{int(now.timestamp()) // 900}"
                conn.execute("""INSERT INTO incidents
                    (id,opened_at,updated_at,severity,status,category,incident_key,
                     title,summary,affected_users,interrupted_sessions,capacity_lost,
                     capacity_remaining,automated_actions,recovery_attempts,
                     recovery_result,recommended_action,evidence)
                    VALUES (%s,%s,%s,'CRITICAL','OPEN','BACKUP_FAILURE',%s,
                     'Backup extern eșuat',
                     'Backup-ul PostgreSQL criptat nu a mai fost confirmat în intervalul așteptat.',
                     0,0,0,%s,
                     'Ultima copie validă a rămas disponibilă pe hostul extern',
                     0,'În curs','Verifică timerul, spațiul și criptarea backup-ului',%s)
                    ON CONFLICT (incident_key) DO NOTHING""",
                    (incident_id, now, now, key, _remaining_capacity(conn),
                     Jsonb(state["evidence"])))
                incident_id = conn.execute(
                    "SELECT id FROM incidents WHERE incident_key=%s", (key,)).fetchone()["id"]
                if incident_id != state["incident_id"]:
                    conn.execute("""UPDATE alert_component_state
                        SET incident_id=%s,status='OPEN' WHERE scope=%s""",
                        (incident_id, scope))
                _queue(conn, incident_id, "OPENED")
                changed += 1
        return changed
    if not incident_id:
        return 0
    incident = conn.execute(
        "SELECT status FROM incidents WHERE id=%s FOR UPDATE", (incident_id,)).fetchone()
    if (incident and incident["status"] != "RESOLVED"
            and state["consecutive_successes"] >= policy["recovery_sweeps"]
            and state["first_success_at"] is not None
            and now - state["first_success_at"]
            >= timedelta(seconds=policy["recovery_grace_seconds"])):
        if _resolve(conn, incident_id, now, "Backup extern criptat verificat din nou"):
            conn.execute("""UPDATE alert_component_state SET status='HEALTHY',
                last_incident_resolved_at=%s,first_failure_at=NULL,
                first_success_at=NULL WHERE scope=%s""", (now, scope))
            changed += 1
    return changed


def _resolve(conn, incident_id, now, recovery):
    updated = conn.execute("""UPDATE incidents SET status='RESOLVED',resolved_at=%s,
        updated_at=%s,recovery_result=%s,capacity_remaining=%s
        WHERE id=%s AND status<>'RESOLVED' RETURNING id""",
        (now, now, recovery, _remaining_capacity(conn), incident_id)).fetchone()
    if updated:
        _queue(conn, incident_id, "RESOLVED")
    return bool(updated)


def _queue_reminder(conn, incident_id, now, policy):
    conn.execute("""UPDATE incidents SET last_reminded_at=%s,updated_at=%s
        WHERE id=%s AND status<>'RESOLVED' AND opened_at<=%s
          AND last_reminded_at IS NULL AND NOT test_mode
        RETURNING id""",
        (now, now, incident_id, now - timedelta(seconds=policy["reminder_seconds"])))
    row = conn.execute("SELECT last_reminded_at FROM incidents WHERE id=%s", (incident_id,)).fetchone()
    if row and row["last_reminded_at"] == now:
        _queue(conn, incident_id, "REMINDER")


def sweep(conn, *, now=None):
    """Observe heartbeat evidence and converge debounced incidents."""
    probe_time = _now(conn, now)
    policy = _policy(conn)
    monitor = conn.execute("""INSERT INTO system_heartbeats(name,first_seen_at,last_seen_at,detail)
        VALUES ('alert-monitor',%s,%s,%s)
        ON CONFLICT (name) DO UPDATE SET last_seen_at=excluded.last_seen_at,
          detail=excluded.detail
        RETURNING first_seen_at""",
        (probe_time, probe_time, Jsonb({"pid": os.getpid()}))).fetchone()
    startup_ready = (probe_time - monitor["first_seen_at"]).total_seconds() >= (
        policy["startup_grace_seconds"])

    groups = _heartbeat_groups(conn)
    observations = {}
    configured_failures = policy["failure_sweeps"]
    configured_grace = policy["failure_grace_seconds"]
    timeout = policy["heartbeat_timeout_seconds"]
    for rig, rows in groups.items():
        stale = []
        for row in rows:
            age = (probe_time - row["heartbeat"]).total_seconds() if row["heartbeat"] else None
            if age is None or age > timeout:
                stale.append({"gpu": row["gpu"], "age_seconds": round(age, 1) if age is not None else None})
        maintenance = (
            all(row["maintenance_owner"] is not None and not row["windows_catalog"]
                for row in rows)
            or _maintenance_active(conn, f"rig:{rig}", probe_time))
        unhealthy = bool(stale) and not maintenance
        evidence = {
            "total_devices": len(rows),
            "fresh_devices": len(rows) - len(stale),
            "stale_devices": stale,
            "maintenance": maintenance,
            "last_heartbeats": {
                row["gpu"]: row["heartbeat"].isoformat() if row["heartbeat"] else None
                for row in rows
            },
            "last_heartbeat_at": max((row["heartbeat"] for row in rows if row["heartbeat"]), default=None).isoformat()
            if any(row["heartbeat"] for row in rows) else None,
        }
        prior = _state(conn, f"rig:{rig}")
        state = _save_state(conn, f"rig:{rig}", "RIG", rig, now=probe_time,
                            evidence=evidence, unhealthy=unhealthy, policy=policy, prior=prior)
        if maintenance:
            conn.execute("""UPDATE alert_component_state SET status='MAINTENANCE'
                WHERE scope=%s""", (f"rig:{rig}",))
        observations[rig] = {
            "state": state,
            "rows": rows,
            "stale": stale,
            "maintenance": maintenance,
            "unhealthy": unhealthy,
        }

    changed = _reconcile_catalog_faults(conn, probe_time, policy)
    changed += _reconcile_backup_heartbeat(conn, probe_time, policy)

    eligible = []
    if startup_ready:
        for rig, item in observations.items():
            state = item["state"]
            if (item["unhealthy"] and state["consecutive_failures"] >= configured_failures
                    and state["first_failure_at"] is not None
                    and probe_time - state["first_failure_at"] >= timedelta(seconds=configured_grace)):
                eligible.append(rig)

    platform_id = None
    platform = conn.execute("""SELECT id FROM incidents WHERE category='PLATFORM_HEALTH'
        AND status IN ('OPEN','RECOVERING') ORDER BY opened_at DESC LIMIT 1""").fetchone()
    if platform:
        platform_id = platform["id"]
    if len(eligible) >= 3:
        if platform_id is None:
            platform_id = _open_platform_incident(
                conn, probe_time, eligible, _remaining_capacity(conn), policy)
            changed += 1
        else:
            _open_platform_incident(
                conn, probe_time, eligible, _remaining_capacity(conn), policy)
        for rig in eligible:
            state = observations[rig]["state"]
            if state["incident_id"] != platform_id:
                conn.execute("""UPDATE alert_component_state SET incident_id=%s,status='OPEN'
                    WHERE scope=%s""", (platform_id, f"rig:{rig}"))
                observations[rig]["state"] = _state(conn, f"rig:{rig}")
    else:
        for rig in eligible:
            item = observations[rig]
            state = item["state"]
            incident_id, created = _open_rig_incident(
                conn, state, rig, {"total": len(item["rows"]), "stale": item["stale"]},
                probe_time, policy, partial=len(item["stale"]) < len(item["rows"]))
            if incident_id != state["incident_id"]:
                conn.execute("""UPDATE alert_component_state SET incident_id=%s,status='OPEN'
                    WHERE scope=%s""", (incident_id, f"rig:{rig}"))
                state = _state(conn, f"rig:{rig}")
                observations[rig]["state"] = state
            changed += int(created)

    for rig, item in observations.items():
        if item["maintenance"]:
            continue
        state = item["state"]
        incident_id = state["incident_id"]
        if not incident_id:
            continue
        incident = conn.execute("SELECT * FROM incidents WHERE id=%s FOR UPDATE", (incident_id,)).fetchone()
        if not incident or incident["status"] == "RESOLVED":
            continue
        if item["unhealthy"]:
            item_state = _state(conn, f"rig:{rig}")
            if item_state["status"] not in ("OPEN", "SUSPECT"):
                conn.execute("UPDATE alert_component_state SET status='OPEN' WHERE scope=%s",
                             (f"rig:{rig}",))
            continue
        if (state["consecutive_successes"] >= policy["recovery_sweeps"]
                and state["first_success_at"] is not None
                and probe_time - state["first_success_at"] >= timedelta(
                    seconds=policy["recovery_grace_seconds"])):
            if incident["category"] == "PLATFORM_HEALTH":
                conn.execute("""UPDATE alert_component_state SET status='HEALTHY'
                    WHERE scope=%s""", (f"rig:{rig}",))
                continue
            if _resolve(conn, incident_id, probe_time, "Heartbeat stabil după verificări consecutive"):
                conn.execute("""UPDATE alert_component_state SET status='HEALTHY',
                    last_incident_resolved_at=%s,first_failure_at=NULL,first_success_at=NULL
                    WHERE scope=%s""", (probe_time, f"rig:{rig}"))
                changed += 1

    if platform_id:
        linked = conn.execute("""SELECT count(*) AS count FROM alert_component_state
            WHERE incident_id=%s AND status<>'HEALTHY'""", (platform_id,)).fetchone()["count"]
        if linked == 0:
            linked_states = conn.execute("""SELECT count(*) AS count FROM alert_component_state
                WHERE incident_id=%s""", (platform_id,)).fetchone()["count"]
            recovered = conn.execute("""SELECT count(*) AS count FROM alert_component_state
                WHERE incident_id=%s AND status='HEALTHY'
                  AND consecutive_successes>=%s
                  AND first_success_at<=%s""",
                (platform_id, policy["recovery_sweeps"],
                 probe_time - timedelta(seconds=policy["recovery_grace_seconds"]))).fetchone()["count"]
            if linked_states and recovered == linked_states:
                if _resolve(conn, platform_id, probe_time,
                            "Toate rigurile au revenit stabil"):
                    conn.execute("""UPDATE alert_component_state
                        SET last_incident_resolved_at=%s
                        WHERE incident_id=%s""", (probe_time, platform_id))
                    changed += 1

    open_incidents = conn.execute("""SELECT id FROM incidents
        WHERE status<>'RESOLVED' AND opened_at<=%s""",
        (probe_time - timedelta(seconds=policy["reminder_seconds"]),)).fetchall()
    for incident in open_incidents:
        _queue_reminder(conn, incident["id"], probe_time, policy)

    reconcile_assets(conn, now=probe_time, policy=policy)
    return changed


def reconcile_assets(conn, *, now=None, policy=None):
    """Project live worker/session/catalog evidence into GPU and VM state."""
    observed = _now(conn, now)
    policy = policy or _policy(conn)
    rows = conn.execute("""SELECT i.rig,i.gpu,r.rig IS NOT NULL AS registered,
               coalesce(r.available,false) OR coalesce(r.windows_catalog,false) AS available,r.heartbeat,
               w.state AS catalog_state,w.last_seen AS catalog_seen,
               EXISTS (SELECT 1 FROM sessions s WHERE s.rig=i.rig AND s.gpu=i.gpu
                       AND s.state IN ('ALLOCATING','STOPPING_MINER','PREPARING_GPU',
                           'CREATING_VM','BOOTING_VM','PREPARING_STREAM')) AS preparing,
               EXISTS (SELECT 1 FROM sessions s WHERE s.rig=i.rig AND s.gpu=i.gpu
                       AND s.state IN ('READY','DISCONNECTED')) AS in_use,
               EXISTS (SELECT 1 FROM gpu_bookings b WHERE b.rig=i.rig AND b.gpu=i.gpu
                       AND b.released_at IS NULL AND b.ends_at>%s
                       AND b.starts_at<=%s+interval '40 minutes') AS reserved
        FROM gpu_inventory i
        LEFT JOIN browser_rigs r USING (rig,gpu)
        LEFT JOIN windows_catalog_slots w USING (rig,gpu)""",
        (observed, observed)).fetchall()
    for row in rows:
        if not row["registered"] or not row["heartbeat"]:
            state, reason = "OFFLINE", "Workerul nu a publicat heartbeat"
        elif (observed - row["heartbeat"]).total_seconds() > policy["heartbeat_timeout_seconds"]:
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
                VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (asset_kind,asset_id) DO UPDATE
                SET rig=excluded.rig,state=excluded.state,reason=excluded.reason,
                    observed_at=excluded.observed_at""",
                (kind, asset_id, row["rig"], state, reason, observed))
