"""Persistent commercial registration settings with fail-closed defaults."""
import json

from psycopg.types.json import Jsonb

DEFAULTS = {
    "beta_registration_mode": True,
    "require_phone_number": True,
    "require_manual_approval": True,
    "enable_feedback_contact": True,
}

PUBLIC_KEYS = tuple(DEFAULTS)


def load(conn):
    row = conn.execute("""SELECT beta_registration_mode, require_phone_number,
        require_manual_approval, enable_feedback_contact, updated_at
        FROM platform_settings WHERE singleton""").fetchone()
    if not row:
        return {**DEFAULTS, "updated_at": None}
    return {
        "beta_registration_mode": row["beta_registration_mode"],
        "require_phone_number": row["require_phone_number"],
        "require_manual_approval": row["require_manual_approval"],
        "enable_feedback_contact": row["enable_feedback_contact"],
        "updated_at": row["updated_at"],
    }


def update(conn, actor, changes):
    clean = {}
    for key in PUBLIC_KEYS:
        if key in changes:
            if type(changes[key]) is not bool:
                raise ValueError("Setările de acces trebuie să fie booleene.")
            clean[key] = changes[key]
    if not clean:
        raise ValueError("Nu există setări de actualizat.")
    row = conn.execute("""UPDATE platform_settings SET
        beta_registration_mode=coalesce(%(beta_registration_mode)s,beta_registration_mode),
        require_phone_number=coalesce(%(require_phone_number)s,require_phone_number),
        require_manual_approval=coalesce(%(require_manual_approval)s,require_manual_approval),
        enable_feedback_contact=coalesce(%(enable_feedback_contact)s,enable_feedback_contact),
        updated_at=now(), updated_by=%(actor)s
        WHERE singleton
        RETURNING beta_registration_mode, require_phone_number,
                  require_manual_approval, enable_feedback_contact, updated_at""",
        {
            "actor": actor,
            "beta_registration_mode": clean.get("beta_registration_mode"),
            "require_phone_number": clean.get("require_phone_number"),
            "require_manual_approval": clean.get("require_manual_approval"),
            "enable_feedback_contact": clean.get("enable_feedback_contact"),
        }).fetchone()
    return row


def audit(conn, actor, before, after):
    before = json.loads(json.dumps(before, default=str))
    after = json.loads(json.dumps(after, default=str))
    conn.execute("""INSERT INTO platform_settings_audit(actor_account_id,before_value,after_value)
        VALUES (%s,%s,%s)""", (actor, Jsonb(before), Jsonb(after)))
