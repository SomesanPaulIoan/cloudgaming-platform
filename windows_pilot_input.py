"""Validated, short-lived keyboard and mouse state for the GTA pilot."""
from time import monotonic

from windows_pilot_signaling import active, SignalingConflict

# No Windows key, Alt, Ctrl, Tab, function keys or system shortcuts.
KEYS = frozenset((*range(48, 58), *range(65, 91), 13, 16, 27, 32, 37, 38, 39, 40))


def submit(conn, account, session, generation, data, *, arrived_at=None):
    if arrived_at is None:
        arrived_at = monotonic()
    sequence, keys, buttons, dx, dy = (data.get(k) for k in ("seq", "keys", "buttons", "dx", "dy"))
    if (type(sequence) is not int or not 0 <= sequence < 2**53 or
            not isinstance(keys, list) or len(keys) > 12 or
            any(type(key) is not int or key not in KEYS for key in keys) or
            type(buttons) is not int or not 0 <= buttons <= 3 or
            any(type(axis) is not int or abs(axis) > 2400 for axis in (dx, dy))):
        raise ValueError("Input invalid.")
    row = active(conn, account, session)
    if row is None or row["generation"] != generation or row["answer"] is None:
        raise SignalingConflict("Sesiunea de input nu este activă.")
    # Count live authorization and database wait as part of the packet's age.
    age_ms = max(0, (monotonic() - arrived_at) * 1000)
    if age_ms >= 350:
        return
    conn.execute("""
        INSERT INTO v2_windows_pilot_input VALUES (%s,%s,%s,
            clock_timestamp() - (%s * interval '1 millisecond'),%s,%s,%s,%s)
        ON CONFLICT (session_id,generation) DO UPDATE SET sequence=excluded.sequence,
            updated_at=excluded.updated_at, keys=excluded.keys, buttons=excluded.buttons,
            dx=excluded.dx, dy=excluded.dy
        WHERE v2_windows_pilot_input.sequence < excluded.sequence
    """, (session, generation, sequence, age_ms, sorted(set(keys)), buttons, dx, dy))


def read(conn, account, session, generation):
    row = conn.execute("""
        SELECT i.sequence AS seq,i.keys,i.buttons,i.dx,i.dy,
               greatest(0,round(extract(epoch FROM clock_timestamp()-i.updated_at)*1000))::integer AS age_ms
        FROM v2_windows_pilot_input i
        JOIN v2_windows_pilot_signal p USING (session_id,generation)
        WHERE i.session_id=%s AND i.generation=%s AND p.account_id=%s
          AND p.revoked_at IS NULL AND p.expires_at>clock_timestamp()
          AND i.updated_at>clock_timestamp()-interval '350 milliseconds'
    """, (session, generation, account)).fetchone()
    return row or {"seq": -1, "keys": [], "buttons": 0, "dx": 0, "dy": 0, "age_ms": None}
