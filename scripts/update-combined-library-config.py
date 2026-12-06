#!/usr/bin/env python3
"""Point one warm Windows slot at the verified combined Steam library."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile


# Keep compatibility with the four-game release whose AppIDs already exist.
COMBINED_APPS = (271590, 1174180, 990080, 1091500, 570,
                 2357570, 578080, 236390, 230410)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("configuration", type=Path)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("image")
    parser.add_argument("sha256")
    args = parser.parse_args()
    metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    if metadata.get("result") != "VERIFIED":
        raise SystemExit("Library metadata is not verified")
    records = {row["appid"]: row for row in metadata.get("games", [])}
    if set(records) != {570, 2357570, 578080, 236390, 230410}:
        raise SystemExit("Library metadata does not contain all five new games")
    if not (
        len(args.sha256) == 64
        and all(character in "0123456789abcdef" for character in args.sha256)
    ):
        raise SystemExit("Expected a lowercase SHA-256")
    configuration = args.configuration.resolve(strict=True)
    original = configuration.stat()
    if not stat.S_ISREG(original.st_mode) or original.st_uid != 0:
        raise SystemExit("Expected a root-owned slot configuration")
    document = json.loads(configuration.read_text(encoding="utf-8"))
    additional = document.get("additional_games")
    if not isinstance(additional, dict):
        raise SystemExit("The slot has no additional-game configuration")
    for app_id in COMBINED_APPS:
        if app_id in records:
            record = records[app_id]
            build = record["buildid"]
            executable_sha256 = record["executable"]["sha256"]
        elif str(app_id) in additional:
            build = additional[str(app_id)]["build"]
            executable_sha256 = additional[str(app_id)]["executable_sha256"]
        else:
            raise SystemExit(f"Missing metadata for combined AppID {app_id}")
        additional[str(app_id)] = {
            "library": args.image,
            "library_sha256": args.sha256,
            "build": build,
            "executable_sha256": executable_sha256,
            "writable": True,
        }
    catalog = list(document.get("catalog_apps", []))
    for app_id in COMBINED_APPS:
        if app_id not in catalog:
            catalog.append(app_id)
    document["catalog_apps"] = catalog
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=configuration.parent,
        prefix=f".{configuration.name}.", delete=False
    ) as pending:
        json.dump(document, pending, indent=2, ensure_ascii=False)
        pending.write("\n")
        pending.flush()
        os.fchmod(pending.fileno(), stat.S_IMODE(original.st_mode))
        os.fchown(pending.fileno(), original.st_uid, original.st_gid)
        os.fsync(pending.fileno())
    os.replace(pending.name, configuration)


if __name__ == "__main__":
    main()
