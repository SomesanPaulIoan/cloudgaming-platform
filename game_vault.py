"""Versioned vault for allowlisted GTA V Enhanced story save files."""
import base64
import hashlib
import json
import os
import re
from pathlib import Path
from uuid import UUID, uuid4

APP_ID = 3240220
PILOT_ACCOUNT = "paul"
PILOT_BUILD = "25971420"
PILOT_BUILDS = {APP_ID: PILOT_BUILD, 271590: "24129523"}
PILOT_RIG = "rig2"
PILOT_GPU = "GPU-06177836-e3bb-94f3-4a27-93c4de292fe6"
MAX_UPLOAD = 32 * 1024**2
PROFILE = re.compile(r"[a-fA-F0-9]{8}/SGTA5[0-9]{4}(?:\.bak)?")


def gta_allowed(account, username):
    if username == PILOT_ACCOUNT:
        return True
    configured = os.environ.get("PCG_GTA_ACCOUNT_IDS", "")
    return str(account) in {value.strip() for value in configured.split(",") if value.strip().isdigit()}


def steam_import_allowed(account):
    try:
        account_file = Path(__file__).resolve().parent / "runtime/steam-import-account"
        return account == int(account_file.read_text().strip())
    except (OSError, ValueError):
        return False


def root():
    return Path(os.environ.get("PCG_VAULT_ROOT", Path(__file__).parent / "runtime/save-vault"))


def current_saves(conn, account, app_id=None):
    return conn.execute("""SELECT DISTINCT ON (v.app_id)
          v.id,v.app_id,v.build,v.rig,v.session_id,v.size_bytes,v.status,v.created_at
        FROM game_save_versions v
        WHERE v.account_id=%s AND (%s::integer IS NULL OR v.app_id=%s) AND v.status='COMMITTED'
          AND NOT EXISTS (SELECT 1 FROM game_save_versions child
            WHERE child.account_id=v.account_id AND child.app_id=v.app_id
              AND child.parent_id=v.id AND child.status='COMMITTED')
        ORDER BY v.app_id,v.created_at DESC,v.id DESC""", (account, app_id, app_id)).fetchall()


def latest(conn, account):
    saves = current_saves(conn, account, APP_ID)
    return {"id": saves[0]["id"]} if saves else None


def commit(conn, account, files, *, build, rig, parent=None, session=None):
    if not isinstance(files, dict) or not 1 <= len(files) <= 96:
        raise ValueError("Invalid save count")
    if not isinstance(build, str) or not re.fullmatch(r"[0-9]{1,15}", build):
        raise ValueError("Invalid build")
    raw_bytes = 0
    for name, data in files.items():
        if not PROFILE.fullmatch(name) or not isinstance(data, str) or len(data) > 3 * 1024**2:
            raise ValueError("Invalid save path or file")
        size = len(base64.b64decode(data, validate=True))
        if not 1 <= size <= 2 * 1024**2:
            raise ValueError("Invalid save size")
        raw_bytes += size
        if raw_bytes > 24 * 1024**2:
            raise ValueError("Save batch too large")
    payload = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    checksum = hashlib.sha256(payload).hexdigest()
    if not conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,)).fetchone():
        raise ValueError("Unknown account")
    if parent and not conn.execute("""SELECT 1 FROM game_save_versions WHERE id=%s AND account_id=%s
        AND app_id=%s""", (parent, account, APP_ID)).fetchone():
        raise ValueError("Unknown parent")
    quota = int(os.environ.get("PCG_VAULT_QUOTA_BYTES", "5000000000"))
    existing = conn.execute("""SELECT id,status FROM game_save_versions WHERE account_id=%s AND app_id=%s
        AND sha256=%s AND parent_id IS NOT DISTINCT FROM %s ORDER BY created_at DESC LIMIT 1""",
        (account, APP_ID, checksum, parent)).fetchone()
    if existing:
        return existing
    used = conn.execute("SELECT coalesce(sum(size_bytes),0) AS total FROM game_save_versions WHERE account_id=%s",
                        (account,)).fetchone()["total"]
    if used + len(payload) > quota:
        raise ValueError("Save quota exceeded")
    current = latest(conn, account)
    status = "COMMITTED" if parent == (current["id"] if current else None) else "CONFLICT"
    identifier = uuid4()
    directory = root()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / f"{identifier}.json"
    # Metadata becomes visible only after the complete immutable payload exists.
    with open(path, "xb", opener=private_open) as output:
        output.write(payload)
        output.flush()
        os.fsync(output.fileno())
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    conn.execute("""INSERT INTO game_save_versions
        (id,account_id,app_id,session_id,parent_id,build,rig,size_bytes,sha256,status)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (identifier, account, APP_ID, session, parent, build, rig, len(payload), checksum, status))
    return {"id": identifier, "status": status}


def private_open(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW, 0o600)


def load(conn, account, identifier):
    identifier = UUID(str(identifier))
    row = conn.execute("SELECT sha256,size_bytes FROM game_save_versions WHERE id=%s AND account_id=%s",
                       (identifier, account)).fetchone()
    if not row:
        raise LookupError("Unknown save")
    with open(root() / f"{identifier}.json", "rb", opener=private_open) as source:
        data = source.read(row["size_bytes"] + 1)
    if len(data) != row["size_bytes"] or hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise OSError("Save integrity failure")
    return json.loads(data)
