"""Register promoted, immutable GTA builds on the two RTX 5080 rigs."""
import argparse
from pathlib import Path
import shlex
import subprocess

from app import db
from game_vault import PILOT_BUILDS

RIGS = {"rig1": "100.121.132.6", "rig3": "100.123.210.104", "rig4": "100.80.13.40"}
LIBRARY = Path("/var/lib/libvirt/images/gaming-pilot/library")


def verified_builds(rig):
    user = "paul-ioan-somesan-rig-ai-" + rig[-1]
    ssh = [
        "ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=5",
        "-i", str(Path.home() / ".ssh/pcg-rig-audit-ed25519"),
        f"{user}@{RIGS[rig]}",
    ]
    for app_id, build in PILOT_BUILDS.items():
        directory = LIBRARY / str(app_id) / build
        expected = (directory / "sha256").read_text().strip()
        metadata = subprocess.check_output(
            [*ssh, "bash -s -- " + shlex.quote(str(directory))],
            input="""set -euo pipefail
cd -- "$1"
for name in base.qcow2 sha256; do
    [[ -f $name && ! -L $name && $(stat -c '%u:%a' "$name") == 0:444 ]]
done
cat sha256
stat -c '%b %B' base.qcow2
""", text=True, timeout=12,
        ).splitlines()
        digest, blocks = metadata
        if digest != expected:
            raise ValueError(f"{rig} Steam AppID {app_id} differs from the promoted source")
        count, block_size = map(int, blocks.split())
        yield app_id, build, count * block_size, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rig", choices=RIGS)
    rig = parser.parse_args().rig
    builds = list(verified_builds(rig))
    with db() as conn:
        for app_id, build, size, digest in builds:
            conn.execute("""INSERT INTO game_library_builds
                (rig,app_id,build,physical_bytes,sha256,state)
                VALUES (%s,%s,%s,%s,%s,'INSTALLED')
                ON CONFLICT (rig,app_id,build) DO NOTHING""",
                (rig, app_id, build, size, digest))
            row = conn.execute("""SELECT sha256,state FROM game_library_builds
                WHERE rig=%s AND app_id=%s AND build=%s""", (rig, app_id, build)).fetchone()
            if row["sha256"] != digest:
                raise ValueError(f"{rig} Steam AppID {app_id} conflicts with the catalog")
            print(f"{rig} Steam AppID {app_id} {build}: {row['state']}")


if __name__ == "__main__":
    main()
