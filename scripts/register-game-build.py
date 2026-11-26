"""Register a locally verified library build without marking it playable."""
import hashlib
import os
from pathlib import Path
import re
import sys

import psycopg

if len(sys.argv) not in (2, 3) or not re.fullmatch(r"[0-9]{1,15}", sys.argv[1]):
    raise SystemExit("Usage: register-game-build.py BUILD [3240220|271590]")
build = sys.argv[1]
app_id = sys.argv[2] if len(sys.argv) == 3 else "3240220"
if app_id not in {"3240220", "271590"}:
    raise SystemExit("Unsupported game AppID")
root = Path("/var/lib/libvirt/images/gaming-pilot/library") / app_id / build
image = root / "base.qcow2"
expected = (root / "sha256").read_text().split()[0]
with image.open("rb") as source:
    actual = hashlib.file_digest(source, "sha256").hexdigest()
if actual != expected:
    raise SystemExit("Library image checksum mismatch")
size = image.stat().st_blocks * 512
with psycopg.connect(os.environ["DATABASE_URL"]) as db:
    db.execute("""INSERT INTO game_library_builds (rig,app_id,build,physical_bytes,sha256,state)
                VALUES ('rig2',%s,%s,%s,%s,'INSTALLED')
                ON CONFLICT (rig,app_id,build) DO NOTHING""", (app_id, build, size, actual))
    registered = db.execute("""SELECT sha256, state FROM game_library_builds
                               WHERE rig='rig2' AND app_id=%s AND build=%s""", (app_id, build)).fetchone()
    if registered is None or registered[0] != actual:
        raise SystemExit("An existing catalog build has a different checksum")
print(f"{registered[1]} Steam AppID {app_id} {build}, {size} physical bytes")
