#!/usr/bin/env python3
"""Point one warm slot at a verified incremental QCOW2 game update."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("configuration", type=Path)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("--app-id", type=int, required=True)
    parser.add_argument("--delta", required=True)
    parser.add_argument("--delta-sha256", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--base-sha256", required=True)
    args = parser.parse_args()

    metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    records = {row["appid"]: row for row in metadata.get("games", [])}
    record = records.get(args.app_id)
    if metadata.get("result") != "VERIFIED" or not record:
        raise SystemExit("Library metadata does not contain the approved game")
    for name in ("delta_sha256", "base_sha256"):
        value = getattr(args, name)
        if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
            raise SystemExit(f"Expected a lowercase {name}")
    configuration = args.configuration.resolve(strict=True)
    original = configuration.stat()
    if not stat.S_ISREG(original.st_mode) or original.st_uid != 0:
        raise SystemExit("Expected a root-owned slot configuration")
    document = json.loads(configuration.read_text(encoding="utf-8"))
    additional = document.get("additional_games")
    if not isinstance(additional, dict):
        raise SystemExit("The slot has no additional-game configuration")
    executable = record["executable"]["sha256"]
    additional[str(args.app_id)] = {
        "library": args.delta,
        "library_sha256": args.delta_sha256,
        "backing_library": args.base,
        "backing_sha256": args.base_sha256,
        "build": record["buildid"],
        "executable_sha256": executable,
        "writable": True,
    }
    catalog = list(document.get("catalog_apps", []))
    if args.app_id not in catalog:
        catalog.append(args.app_id)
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
