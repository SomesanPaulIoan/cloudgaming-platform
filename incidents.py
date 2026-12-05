"""Incident accounting and idempotent customer compensation."""
from datetime import datetime, timezone
import re
from uuid import uuid4


def _capacity_remaining(conn):
    # Imported lazily to avoid a lifecycle/incidents/scheduling import cycle.
    import scheduling

    return conn.execute(f"""SELECT count(*) AS count
        FROM browser_rigs
        WHERE available AND heartbeat>clock_timestamp()-interval '20 seconds'
          AND {scheduling.commercial_rig_sql("browser_rigs")}""").fetchone()["count"]


def _test_account(conn, account_id, row=None):
    account = conn.execute("SELECT email,admin FROM accounts WHERE id=%s",
                           (account_id,)).fetchone()
    if not account:
        return True
    email = (account["email"] or "").lower()
    reason = (row["reason"] if row and row.get("reason") else "") or ""
    rig = (row["rig"] if row and row.get("rig") else "") or ""
    return bool(account["admin"] or reason.upper().startswith("TEST")
                or rig.endswith("-test") or re.search(r"\+qa[a-z0-9-]*@", email))


def record_session_failure(conn, row, billed):
    """Post refund and bonus exactly once for a failed, previously usable session.

    The caller has already locked the account and session. A ten-minute bucket
    groups simultaneous failures on the same GPU into one operational incident,
    while every affected account receives its own idempotent claim.
    """
    if row["state"] != "FAILED":
        return None
    usable = row["ready_at"] is not None
    if row["booking_id"] and not usable:
        # An unfulfilled reservation is compensated once by
        # record_booking_failure after the bounded retry path. Compensating
        # each failed attempt would multiply the bonus for one reservation.
        return None
    rule_code = "SESSION_PREMATURE_TECHNICAL" if usable else "SESSION_NOT_STARTED"
    rule = conn.execute("""SELECT bonus_seconds,enabled,cause_class FROM compensation_rules
        WHERE code=%s""", (rule_code,)).fetchone()
    if not rule or not rule["enabled"]:
        raise RuntimeError(f"Compensation rule {rule_code} is unavailable")
    refund_seconds = int(billed) if usable else 0
    # A technical failure that prevents the session from becoming usable is
    # still a customer-facing platform outage. Billing remains zero, while the
    # mandatory inconvenience bonus is granted once per affected session.
    bonus_seconds = int(rule["bonus_seconds"])
    opened = conn.execute("SELECT clock_timestamp() AS at").fetchone()["at"]
    bucket = int(opened.replace(tzinfo=timezone.utc).timestamp()) // 600
    incident_key = f"session-failure:{row['rig']}:{row['gpu']}:{bucket}"
    title = f"sesiune intrerupta pe {row['rig'] or 'sistemul de gaming'}"
    incident_id = uuid4()
    test_mode = _test_account(conn, row["account_id"], row)
    inserted = conn.execute("""INSERT INTO incidents
        (id,severity,status,category,incident_key,title,summary,rig,gpu,session_id,
         affected_users,interrupted_sessions,capacity_lost,capacity_remaining,
         automated_actions,recovery_attempts,recovery_result,recommended_action,test_mode)
        VALUES (%s,'ERROR','OPEN','SESSION_FAILURE',%s,%s,%s,%s,%s,%s,1,1,1,1,
                %s,0,'Nereușită','Verifică starea GPU, VM-ului și serviciului de streaming',%s)
        ON CONFLICT (incident_key) DO NOTHING RETURNING id""",
        (incident_id, incident_key, title,
         "Sesiunea de gaming s-a încheiat înainte de finalul planificat.",
         row["rig"], row["gpu"], row["id"],
         "Taxarea a fost oprită, starea a fost înregistrată și compensarea a fost evaluată",
         test_mode)).fetchone()
    if inserted:
        incident_id = inserted["id"]
        remaining = _capacity_remaining(conn)
        conn.execute("""UPDATE incidents SET capacity_remaining=%s,
            affected_users=1,interrupted_sessions=1 WHERE id=%s""", (remaining, incident_id))
        if not test_mode:
            conn.execute("""INSERT INTO incident_notifications(incident_id,event)
                VALUES (%s,'OPENED') ON CONFLICT DO NOTHING""", (incident_id,))
    else:
        existing = conn.execute("""SELECT id FROM incidents WHERE incident_key=%s FOR UPDATE""",
                                (incident_key,)).fetchone()
        incident_id = existing["id"]
        conn.execute("""UPDATE incidents SET updated_at=clock_timestamp(),
            affected_users=affected_users+1,interrupted_sessions=interrupted_sessions+1,
            capacity_lost=capacity_lost+1,capacity_remaining=%s,test_mode=test_mode OR %s
            WHERE id=%s""", (_capacity_remaining(conn), test_mode, incident_id))

    claim_id = uuid4()
    claim = conn.execute("""INSERT INTO compensation_claims
        (id,incident_id,account_id,session_id,rule_code,cause_class,refund_seconds,
         bonus_seconds,status,reason,posted_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'POSTED',%s,clock_timestamp())
        ON CONFLICT (session_id,booking_id,account_id,rule_code) DO NOTHING
        RETURNING id""",
        (claim_id, incident_id, row["account_id"], row["id"], rule_code,
         rule["cause_class"], refund_seconds, bonus_seconds,
         "Sesiune închisă prematur din cauză tehnică"
         if usable else "Sesiunea nu a devenit utilizabilă din cauză tehnică")).fetchone()
    if not claim:
        return None
    if refund_seconds == 0 and bonus_seconds == 0:
        conn.execute("UPDATE compensation_claims SET status='VOID' WHERE id=%s", (claim_id,))
        return {"incident_id": incident_id, "claim_id": claim_id,
                "refund_seconds": 0, "bonus_seconds": 0}

    if refund_seconds:
        conn.execute("""INSERT INTO ledger
            (account_id,delta,kind,reason,session_id,request_id,funding_type,incident_id,claim_id)
            VALUES (%s,%s,'CORRECTION',%s,%s,%s,'REFUND',%s,%s)""",
            (row["account_id"], refund_seconds, "Restituire timp afectat", row["id"],
             uuid4(), incident_id, claim_id))
    if bonus_seconds:
        conn.execute("""INSERT INTO ledger
            (account_id,delta,kind,reason,session_id,request_id,funding_type,incident_id,claim_id)
            VALUES (%s,%s,'COMPENSATION',%s,%s,%s,'BONUS',%s,%s)""",
            (row["account_id"], bonus_seconds,
             f"Compensare întrerupere sesiune · {bonus_seconds // 60} minute",
             row["id"], uuid4(), incident_id, claim_id))
    conn.execute("""INSERT INTO compensation_notifications(claim_id)
        VALUES (%s) ON CONFLICT DO NOTHING""", (claim_id,))
    conn.execute("""UPDATE incidents SET refund_seconds=refund_seconds+%s,
        bonus_seconds=bonus_seconds+%s,updated_at=clock_timestamp() WHERE id=%s""",
        (refund_seconds, bonus_seconds, incident_id))
    conn.execute("""INSERT INTO events(session_id,state,detail)
        VALUES (%s,'COMPENSATION_POSTED',%s)""",
        (row["id"], f"refund={refund_seconds};bonus={bonus_seconds}"))
    if usable and row["game_app_id"] is not None:
        from waitlist import available_slots, enqueue
        if not available_slots(conn, row["game_app_id"]):
            enqueue(conn, row["account_id"], row["game_app_id"], priority=100)
    return {"incident_id": incident_id, "claim_id": claim_id,
            "refund_seconds": refund_seconds, "bonus_seconds": bonus_seconds}


def record_booking_failure(conn, booking_id, reason="Rezervarea nu a putut fi onorată"):
    """Release an unconsumed reservation hold and grant the approved bonus once."""
    booking = conn.execute("""SELECT b.id,b.account_id,b.rig,b.gpu,b.starts_at,b.ends_at
        FROM gpu_bookings b WHERE b.id=%s FOR UPDATE""", (booking_id,)).fetchone()
    if not booking:
        return None
    conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (booking["account_id"],))
    existing = conn.execute("""SELECT id,refund_seconds,bonus_seconds
        FROM compensation_claims WHERE booking_id=%s AND rule_code='BOOKING_PLATFORM_FAILURE'""",
        (booking_id,)).fetchone()
    if existing:
        return dict(existing)
    held = conn.execute("""SELECT greatest(0,-coalesce(sum(delta),0)) AS seconds
        FROM ledger WHERE account_id=%s AND request_id=%s AND kind='ADJUSTMENT'""",
        (booking["account_id"], booking_id)).fetchone()["seconds"]
    rule = conn.execute("""SELECT bonus_seconds,cause_class,enabled FROM compensation_rules
        WHERE code='BOOKING_PLATFORM_FAILURE'""").fetchone()
    if not rule or not rule["enabled"]:
        raise RuntimeError("Booking compensation rule is unavailable")
    incident_id, claim_id = uuid4(), uuid4()
    test_mode = _test_account(conn, booking["account_id"])
    conn.execute("""INSERT INTO incidents
        (id,severity,status,category,incident_key,title,summary,rig,gpu,affected_users,
         interrupted_sessions,capacity_lost,capacity_remaining,automated_actions,
         recovery_attempts,recovery_result,recommended_action,test_mode)
        VALUES (%s,'ERROR','OPEN','BOOKING_FAILURE',%s,'rezervare neonorata',
                'Rezervarea confirmată nu a putut fi onorată.',%s,%s,1,0,1,%s,
                'Creditul rezervării a fost eliberat și compensarea a fost evaluată',
                0,'Nereușită','Verifică rezervarea și starea infrastructurii',%s)""",
        (incident_id, f"booking-failure:{booking_id}", booking["rig"], booking["gpu"],
         _capacity_remaining(conn), test_mode))
    conn.execute("""INSERT INTO compensation_claims
        (id,incident_id,account_id,booking_id,rule_code,cause_class,refund_seconds,
         bonus_seconds,status,reason,posted_at)
        VALUES (%s,%s,%s,%s,'BOOKING_PLATFORM_FAILURE',%s,%s,%s,'POSTED',%s,clock_timestamp())""",
        (claim_id, incident_id, booking["account_id"], booking_id, rule["cause_class"],
         held, rule["bonus_seconds"], reason))
    if held:
        conn.execute("""INSERT INTO ledger
            (account_id,delta,kind,reason,request_id,funding_type,incident_id,claim_id)
            VALUES (%s,%s,'CORRECTION','Eliberare credit rezervare',%s,'REFUND',%s,%s)""",
            (booking["account_id"], held, uuid4(), incident_id, claim_id))
    if rule["bonus_seconds"]:
        conn.execute("""INSERT INTO ledger
            (account_id,delta,kind,reason,request_id,funding_type,incident_id,claim_id)
            VALUES (%s,%s,'COMPENSATION',%s,%s,'BONUS',%s,%s)""",
            (booking["account_id"], rule["bonus_seconds"],
             f"Compensare rezervare neonorată · {rule['bonus_seconds'] // 60} minute",
             uuid4(), incident_id, claim_id))
    conn.execute("""UPDATE gpu_bookings SET released_at=coalesce(released_at,clock_timestamp())
        WHERE id=%s""", (booking_id,))
    conn.execute("""INSERT INTO booking_events(booking_id,event,detail)
        VALUES (%s,'FAILED_COMPENSATED',%s)""", (booking_id, reason))
    conn.execute("""INSERT INTO compensation_notifications(claim_id) VALUES (%s)""", (claim_id,))
    if not test_mode:
        conn.execute("""INSERT INTO incident_notifications(incident_id,event)
            VALUES (%s,'OPENED') ON CONFLICT DO NOTHING""", (incident_id,))
    conn.execute("""UPDATE incidents SET refund_seconds=%s,bonus_seconds=%s,
        affected_users=1,updated_at=clock_timestamp() WHERE id=%s""",
        (held, rule["bonus_seconds"], incident_id))
    return {"id": claim_id, "refund_seconds": held,
            "bonus_seconds": rule["bonus_seconds"]}
