"""Seat 01 signaling state shared by the authorized gateway and local sender."""
from uuid import uuid4


class SignalingConflict(Exception):
    pass


def start(conn, account_id):
    """Claim the sole pilot seat. Repeated requests return the current session."""
    session = uuid4()
    row = conn.execute("""
        INSERT INTO v2_windows_pilot_signal(seat, session_id, account_id, expires_at)
        VALUES (1, %s, %s, clock_timestamp() + interval '30 minutes')
        ON CONFLICT(seat) DO UPDATE SET
            session_id=excluded.session_id, account_id=excluded.account_id,
            expires_at=excluded.expires_at, revoked_at=NULL, released_at=NULL, generation=1,
            offer=NULL, answer=NULL
        WHERE v2_windows_pilot_signal.released_at IS NOT NULL
        RETURNING session_id, account_id, generation, expires_at
    """, (session, account_id)).fetchone()
    if row is None:
        row = conn.execute("""
            SELECT session_id, account_id, generation, expires_at
            FROM v2_windows_pilot_signal WHERE seat=1 AND revoked_at IS NULL
              AND expires_at > clock_timestamp() FOR UPDATE
        """).fetchone()
        if row is None or row["account_id"] != account_id:
            raise SignalingConflict("Pilotul este ocupat.")
    return {k: row[k] for k in ("session_id", "generation", "expires_at")}


def active(conn, account_id, session_id):
    return conn.execute("""
        SELECT generation, offer, answer FROM v2_windows_pilot_signal
        WHERE seat=1 AND session_id=%s AND account_id=%s AND revoked_at IS NULL
          AND expires_at > clock_timestamp() FOR UPDATE
    """, (session_id, account_id)).fetchone()


def restart(conn, account_id, session_id, generation):
    """Fence the old peer. A sender must publish a fresh offer for the next peer."""
    row = active(conn, account_id, session_id)
    if row is None or row["generation"] != generation:
        raise SignalingConflict("Semnalizarea nu mai este disponibilă.")
    return conn.execute("""
        UPDATE v2_windows_pilot_signal SET generation=generation+1, offer=NULL, answer=NULL
        WHERE seat=1 RETURNING generation
    """).fetchone()["generation"]


def _validate_sdp(sdp):
    if not isinstance(sdp, str) or len(sdp.encode("utf-8")) > 65536:
        raise ValueError("SDP invalid.")
    lines = sdp.splitlines()
    if not lines or lines[0] != "v=0" or not any(line.startswith("m=video ") for line in lines):
        raise ValueError("SDP invalid.")


def offer(conn, account_id, session_id, generation, sdp):
    """Called by the local sender controller, never by an HTTP browser route."""
    _validate_sdp(sdp)
    row = active(conn, account_id, session_id)
    if row is None or row["generation"] != generation or row["offer"] is not None:
        raise SignalingConflict("Oferta nu mai este acceptată.")
    conn.execute("UPDATE v2_windows_pilot_signal SET offer=%s WHERE seat=1", (sdp,))


def answer(conn, account_id, session_id, generation, sdp, *, authorize_media):
    _validate_sdp(sdp)
    row = active(conn, account_id, session_id)
    if row is None or row["generation"] != generation or row["offer"] is None or row["answer"] is not None:
        raise SignalingConflict("Răspunsul nu mai este acceptat.")
    if not authorize_media(sdp):
        raise ValueError("Ruta media nu este autorizată.")
    conn.execute("UPDATE v2_windows_pilot_signal SET answer=%s WHERE seat=1", (sdp,))


def revoke(conn, account_id, session_id, generation=None):
    return conn.execute("""
        UPDATE v2_windows_pilot_signal SET revoked_at=clock_timestamp(), offer=NULL, answer=NULL
        WHERE seat=1 AND account_id=%s AND session_id=%s AND revoked_at IS NULL
          AND (%s::integer IS NULL OR generation=%s)
        RETURNING session_id
    """, (account_id, session_id, generation, generation)).fetchone() is not None


def media_ports(sdp, allowed_ip):
    """Return explicit public UDP destinations for one trusted, observed peer IP."""
    from ipaddress import ip_address

    _validate_sdp(sdp)
    observed = ip_address(allowed_ip)
    if observed.version != 4 or not observed.is_global or observed.is_multicast:
        raise ValueError("Adresă publică indisponibilă.")
    ports = set()
    for line in sdp.splitlines():
        if not line.startswith("a=candidate:"):
            continue
        fields = line.split()
        if len(fields) < 8 or fields[2].lower() != "udp" or fields[6].lower() != "typ":
            raise ValueError("Candidat ICE invalid.")
        try:
            address = ip_address(fields[4])
            port = int(fields[5])
        except ValueError as exc:
            raise ValueError("Candidat ICE invalid.") from exc
        if address != observed or not 32768 <= port <= 65535:
            raise ValueError("Candidat ICE neautorizat.")
        ports.add(port)
        if len(ports) > 4:
            raise ValueError("Prea multe destinații media.")
    if not ports:
        raise ValueError("Nu există un candidat UDP public autorizat.")
    return ports


def confirm_release(conn, session_id):
    """Called only by the seat controller after stopping media and cleaning up."""
    return conn.execute("""
        UPDATE v2_windows_pilot_signal SET released_at=clock_timestamp(), offer=NULL, answer=NULL
        WHERE seat=1 AND session_id=%s AND released_at IS NULL
          AND (revoked_at IS NOT NULL OR expires_at <= clock_timestamp())
        RETURNING session_id
    """, (session_id,)).fetchone() is not None
