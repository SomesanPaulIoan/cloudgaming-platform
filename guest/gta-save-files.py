"""Extract or restore only GTA V Enhanced Story Mode saves as the desktop user."""
import base64
import json
import os
import re
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

CANDIDATES = (
    ".steam/debian-installation/steamapps/compatdata/3240220",
    ".local/share/Steam/steamapps/compatdata/3240220",
)
LIBRARY = Path("/mnt/pcg-games")
SUFFIX = "pfx/drive_c/users/steamuser/Documents/Rockstar Games/GTAV Enhanced/Profiles"
PROFILE = re.compile(r"[a-fA-F0-9]{8}/SGTA5[0-9]{4}(?:\.bak)?")


def safe_directory(root, directory, *, create=False):
    resolved_root = root.resolve(strict=True)
    path = directory.resolve(strict=False)
    if not path.is_relative_to(resolved_root):
        raise ValueError("Save directory escapes its expected volume")
    if create:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def run(action):
    if os.geteuid() == 0:
        raise SystemExit("Run as the guest desktop user")
    if action in {"snapshot-closed", "check-closed"}:
        for process in Path("/proc").iterdir():
            if not process.name.isdecimal():
                continue
            try:
                command = (process / "cmdline").read_bytes().split(b"\0")
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
            if any(re.search(rb'(^|[\\/])gta5_enhanced\.exe$', arg, re.IGNORECASE) for arg in command):
                raise SystemExit("Close GTA V before capturing its save")
    if action == "check-closed":
        return
    home = Path.home()
    locations = [(home, home / candidate) for candidate in CANDIDATES]
    if LIBRARY.is_mount():
        locations.insert(0, (LIBRARY, LIBRARY / "steamapps/compatdata/3240220"))
    initialized = [(root, prefix) for root, prefix in locations if prefix.is_dir()]
    unique = {prefix.resolve(strict=True): (root, prefix) for root, prefix in reversed(initialized)}
    if len(unique) > 1:
        raise SystemExit("Multiple GTA V Enhanced Proton prefixes found. Resolve before syncing.")
    selection = next(iter(unique.values()), None)
    if not selection:
        raise SystemExit("Proton prefix is not initialized")
    root, prefix = selection
    directory = safe_directory(root, prefix / SUFFIX, create=action == "restore")
    if action in {"snapshot", "snapshot-closed"}:
        batch = {}
        total = 0
        for path in sorted(directory.glob("*/*")):
            name = str(path.relative_to(directory))
            if not PROFILE.fullmatch(name) or path.is_symlink() or path.parent.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as file:
                stat = os.fstat(file.fileno())
                data = file.read(2 * 1024**2 + 1)
                current = path.stat(follow_symlinks=False)
                if (current.st_ino, current.st_size, current.st_mtime_ns, current.st_ctime_ns) != (
                    stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
                ):
                    raise OSError("Save changed during snapshot; retry on the next checkpoint")
            if not 0 < len(data) <= 2 * 1024**2:
                raise ValueError("Invalid save size")
            total += len(data)
            if total > 24 * 1024**2 or len(batch) >= 96:
                raise ValueError("Save snapshot exceeds Vault limits")
            batch[name] = base64.b64encode(data).decode()
        print(json.dumps(batch))
        return
    files = json.load(sys.stdin)
    planned = []
    for name, encoded in files.items():
        if not PROFILE.fullmatch(name):
            raise ValueError("Invalid save name")
        data = base64.b64decode(encoded, validate=True)
        if not 0 < len(data) <= 2 * 1024**2:
            raise ValueError("Invalid save size")
        path = directory / name
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("Unsafe save location")
        if path.exists():
            with path.open("rb") as file:
                if file.read(2 * 1024**2 + 1) != data:
                    raise FileExistsError("Local save differs. Keep both versions and resolve before restoring.")
        else:
            planned.append((path, data))
    for path, data in planned:
        path.parent.mkdir(exist_ok=True, mode=0o700)
        with NamedTemporaryFile(dir=path.parent, prefix=".vault-restore-") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            # Publish only complete files, and never replace an existing slot.
            os.link(file.name, path)
    print(f"Restored {len(planned)} save files")


if __name__ == "__main__":
    if sys.argv[1:] not in (["snapshot"], ["snapshot-closed"], ["check-closed"], ["restore"]):
        raise SystemExit("Usage: gta-save-files.py snapshot|snapshot-closed|check-closed|restore")
    run(sys.argv[1])
