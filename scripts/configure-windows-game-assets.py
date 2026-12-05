"""Atomically advertise reviewed per-game Windows assets in one worker config."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import re

from windows_games import ADDITIONAL_CATALOG_APP_IDS, CATALOG_APP_IDS, GAMES


def parse_asset(value):
    fields = value.split(":", 3)
    if len(fields) != 4:
        raise ValueError("Expected APP_ID:LIBRARY:SHA256:EXECUTABLE_SHA256")
    app_id, library, image_sha, executable_sha = fields
    app_id = int(app_id)
    if app_id not in ADDITIONAL_CATALOG_APP_IDS:
        raise ValueError(f"Unsupported additional Windows app {app_id}")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", image_sha):
        raise ValueError("Invalid library SHA-256")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", executable_sha):
        raise ValueError("Invalid executable SHA-256")
    library = Path(library).resolve(strict=True)
    metadata = library.stat()
    if not library.is_file() or library.is_symlink() or metadata.st_mode & 0o222:
        raise ValueError("Expected an immutable regular QCOW2")
    return app_id, {
        "library": str(library),
        "library_sha256": image_sha.lower(),
        "build": GAMES[app_id].build,
        "executable_sha256": executable_sha.lower(),
        "writable": True,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("configuration", type=Path)
    parser.add_argument("--asset", action="append", default=[], type=parse_asset)
    args = parser.parse_args()
    assets = dict(args.asset)
    if set(assets) != set(ADDITIONAL_CATALOG_APP_IDS):
        raise SystemExit("All four additional Windows catalog assets are required")
    path = args.configuration.resolve(strict=True)
    metadata = path.stat()
    config = json.loads(path.read_text())
    config["additional_games"] = {str(app_id): assets[app_id]
                                  for app_id in sorted(assets)}
    config["catalog_apps"] = [app_id for app_id in
                              (3240220, 730, 271590, 1174180, 990080, 1091500)
                              if app_id in CATALOG_APP_IDS]
    temporary = path.with_name(path.name + ".games-new")
    temporary.write_text(json.dumps(config, indent=2) + "\n")
    os.chmod(temporary, metadata.st_mode & 0o777)
    os.chown(temporary, metadata.st_uid, metadata.st_gid)
    os.replace(temporary, path)
    print(json.dumps({"configuration": str(path), "apps": config["catalog_apps"]}))


if __name__ == "__main__":
    main()
