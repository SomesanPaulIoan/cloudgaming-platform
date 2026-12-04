"""Manage shared read-only releases and private Windows seat overlays."""
import argparse
from contextlib import contextmanager
import fcntl
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from uuid import UUID

from windows_storage import AUXILIARY_BYTES, qcow_measure

DISKS = {"system": "windows", "games": "library"}


def qemu(*args, timeout=60):
    return subprocess.run(["qemu-img", *map(str, args)], check=True, timeout=timeout,
                          capture_output=True, text=True).stdout


def info(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular image: {path}")
    return json.loads(qemu("info", "--force-share", "--output=json", path))


class SeatStorage:
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        st = self.root.stat()
        if not self.root.is_dir() or st.st_uid != os.geteuid() or st.st_mode & 0o022:
            raise ValueError("Storage root must be owned by the operator and protected from writes")

    def directory(self, *parts):
        path = self.root
        for part in parts:
            path = path / part
            path.mkdir(exist_ok=True, mode=0o700)
            if path.is_symlink() or not path.is_dir() or path.stat().st_mode & 0o077:
                raise ValueError(f"Expected a private directory: {path}")
        return path

    @contextmanager
    def locked(self):
        fd = os.open(self.root / ".storage.lock", os.O_CREAT | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def release_path(self, kind, version):
        if kind not in DISKS or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", version):
            raise ValueError("Invalid release")
        family = "golden" if kind == "system" else "games"
        return self.root / family / version / f"{DISKS[kind]}.qcow2"

    def publish(self, kind, version, source, checksum):
        """Atomically publish a verified offline candidate; existing versions stay pinned."""
        target = self.release_path(kind, version)
        if not re.fullmatch(r"[a-fA-F0-9]{64}", checksum):
            raise ValueError("Expected a SHA-256 checksum")
        source = Path(source)
        metadata = info(source)
        specific = metadata.get("format-specific", {}).get("data", {})
        if (source.stat().st_mode & 0o222 or metadata["format"] != "qcow2"
                or metadata.get("backing-filename") or metadata.get("snapshots")
                or metadata.get("encrypted") or specific.get("data-file") or specific.get("corrupt")):
            raise ValueError("Expected an offline, immutable, standalone QCOW2")
        with self.locked():
            parent = self.directory(target.parent.parent.name)
            if target.parent.exists():
                raise FileExistsError(target.parent)
            staged = self.root / "updates" / version / "library.qcow2"
            if kind == "games" and source.absolute() == staged:
                if set(staged.parent.iterdir()) != {staged}:
                    raise ValueError("Unexpected files in the update directory")
                self.verify_candidate(staged, checksum)
                staged.parent.rename(target.parent)
                return target
            pending = self.directory(parent.name, f".{version}.building")
            candidate = pending / target.name
            if list(pending.iterdir()):
                raise RuntimeError("An earlier interrupted publication needs inspection")
            try:
                if source.stat().st_blocks * 512 > self.report()["headroom_bytes"]:
                    raise RuntimeError("Insufficient space for the release and host reserve")
                subprocess.run(["cp", "--sparse=always", "--", source, candidate], check=True)
                self.verify_candidate(candidate, checksum)
                pending.rename(target.parent)
                return target
            finally:
                if pending.exists():
                    candidate.unlink(missing_ok=True)
                    pending.rmdir()

    @staticmethod
    def verify_candidate(candidate, checksum):
        with candidate.open("rb") as handle:
            if file_digest(handle, "sha256").hexdigest() != checksum.lower():
                raise ValueError("Release checksum mismatch")
        qemu("check", "-f", "qcow2", candidate, timeout=1800)
        candidate.chmod(0o400)
        with candidate.open("rb") as handle:
            os.fsync(handle.fileno())

    @staticmethod
    def reserve(usage):
        return usage.total // 5 + AUXILIARY_BYTES

    def profile(self, user):
        # Opaque IDs avoid filesystem traversal and keep profile data outside the reset boundary.
        return self.directory("profiles", str(UUID(str(user))))

    def report(self):
        usage = shutil.disk_usage(self.root)
        overlays = []
        for path in sorted((self.root / "seats").glob("*/*/*-overlay.qcow2")):
            metadata = info(path)
            allocated = path.stat().st_blocks * 512
            maximum = qcow_measure(metadata["virtual-size"])
            overlays.append({"path": str(path), "allocated_bytes": allocated,
                             "maximum_bytes": maximum, "remaining_bytes": max(0, maximum - allocated)})
        remaining = sum(x["remaining_bytes"] for x in overlays)
        pending = 0
        for path in (self.root / "updates").glob("*/library.qcow2"):
            maximum = qcow_measure(info(path)["virtual-size"])
            pending += max(0, maximum - path.stat().st_blocks * 512)
        return {"available_bytes": usage.free, "reserve_bytes": self.reserve(usage),
                "remaining_overlay_bytes": remaining, "remaining_update_bytes": pending,
                "headroom_bytes": usage.free - self.reserve(usage) - remaining - pending,
                "overlays": overlays}

    def stage_games_update(self, version, current):
        """Create an offline writable builder, independent of every live backing chain."""
        self.release_path("games", version)
        source = self.release_path("games", current)
        with self.locked():
            if self.release_path("games", version).exists():
                raise FileExistsError(version)
            metadata = info(source)
            if source.stat().st_mode & 0o222 or metadata["format"] != "qcow2":
                raise ValueError("Expected an immutable games release")
            if qcow_measure(metadata["virtual-size"]) > self.report()["headroom_bytes"]:
                raise RuntimeError("Insufficient room to verify a full offline library update")
            stage = self.directory("updates", version)
            candidate = stage / "library.qcow2"
            if list(stage.iterdir()):
                raise FileExistsError(candidate)
            try:
                qemu("convert", "-f", "qcow2", "-O", "qcow2", source, candidate, timeout=14400)
                return candidate
            except BaseException:
                candidate.unlink(missing_ok=True)
                stage.rmdir()
                raise

    def prepare(self, slot, session, system, games, *, user=None, readonly_games=False):
        if not re.fullmatch(r"0[1-5]", slot):
            raise ValueError("Invalid slot")
        session = str(UUID(str(session)))
        user = str(UUID(str(user))) if user is not None else None
        releases = {"system": system, "games": games}
        with self.locked():
            seat = self.directory("seats", slot)
            target = seat / session
            bases = {kind: self.release_path(kind, version) for kind, version in releases.items()}
            if readonly_games:
                shared = bases["games"]
                metadata = info(shared)
                if shared.stat().st_mode & 0o222 or metadata["format"] != "qcow2" or metadata.get("backing-filename"):
                    raise ValueError("Expected a published standalone read-only games release")
            if target.is_symlink():
                raise ValueError("Unexpected session directory")
            if target.exists():
                if self._profile_owner(target) != user:
                    raise ValueError("Existing seat is pinned to a different profile")
                release = target / "games-release"
                if os.path.lexists(release) != readonly_games or (readonly_games and
                        (release.is_symlink() or release.read_text() != games + "\n"
                         or os.path.lexists(target / "games-overlay.qcow2"))):
                    raise ValueError("Existing seat is pinned to a different game release or mode")
                for kind, base in bases.items():
                    if kind == "games" and readonly_games:
                        continue
                    image = target / f"{kind}-overlay.qcow2"
                    if info(image).get("full-backing-filename") != str(base):
                        raise ValueError("Existing seat is pinned to a different release")
                return target
            if any(seat.iterdir()):
                raise RuntimeError("Slot has retained session data or an unfinished preparation")
            if user is not None:
                for other_slot in (self.root / "seats").iterdir():
                    if other_slot.is_symlink() or not other_slot.is_dir():
                        raise ValueError("Unexpected seat directory")
                    if any(self._profile_owner(run) == user for run in other_slot.iterdir()):
                        raise RuntimeError("The profile is already assigned to another session")
                self.profile(user)
            maximum = 0
            for kind, base in bases.items():
                metadata = info(base)
                if base.stat().st_mode & 0o222 or metadata["format"] != "qcow2" or metadata.get("backing-filename"):
                    raise ValueError("Expected a published standalone read-only base")
                if kind != "games" or not readonly_games:
                    maximum += qcow_measure(metadata["virtual-size"])
            if maximum > self.report()["headroom_bytes"]:
                raise RuntimeError("Insufficient space for worst-case overlay growth")
            pending = self.directory("seats", slot, ".preparing")
            try:
                if user is not None:
                    (pending / "profile-id").write_text(user + "\n", encoding="ascii")
                for kind, base in bases.items():
                    if kind == "games" and readonly_games:
                        (pending / "games-release").write_text(games + "\n", encoding="ascii")
                        continue
                    qemu("create", "-f", "qcow2", "-F", "qcow2", "-b", base,
                         pending / f"{kind}-overlay.qcow2")
                pending.rename(target)
            finally:
                if pending.exists():
                    shutil.rmtree(pending)
            return target

    @staticmethod
    def _profile_owner(session):
        if session.is_symlink() or not session.is_dir():
            raise ValueError("Unexpected session directory")
        owner = session / "profile-id"
        if owner.is_symlink():
            raise ValueError("Unexpected profile identifier")
        if not owner.exists():
            return None
        if not owner.is_file() or owner.stat().st_size != 37:
            raise ValueError("Invalid profile identifier")
        return str(UUID(owner.read_text(encoding="ascii").strip()))

    def reset_after_cleanup(self, slot, session, *, cleanup_verified):
        """Called by the lease owner only after confirmed VM stop and private-save export."""
        if cleanup_verified is not True or not re.fullmatch(r"0[1-5]", slot):
            raise ValueError("Verified stop and save export are required")
        session = str(UUID(str(session)))
        with self.locked():
            path = self.root / "seats" / slot / session
            if path.parent.is_symlink() or path.is_symlink():
                raise ValueError("Unexpected seat contents")
            if not path.exists():
                return
            if {p.name for p in path.iterdir()} - {
                    "system-overlay.qcow2", "games-overlay.qcow2", "games-release", "profile-id"}:
                raise ValueError("Unexpected seat contents")
            self._profile_owner(path)
            for image in path.glob("*-overlay.qcow2"):
                if image.is_symlink() or not image.is_file():
                    raise ValueError("Unexpected seat image")
                # A query without force-share fails while QEMU holds a writer lock.
                qemu("info", "--output=json", image)
            shutil.rmtree(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    commands = parser.add_subparsers(dest="command", required=True)
    publish = commands.add_parser("publish")
    for name in ("kind", "version", "source", "checksum"):
        publish.add_argument(name)
    prepare = commands.add_parser("prepare")
    for name in ("slot", "session", "system", "games"):
        prepare.add_argument(name)
    prepare.add_argument("--user", type=UUID)
    prepare.add_argument("--readonly-games", action="store_true")
    commands.add_parser("report")
    update = commands.add_parser("stage_games_update")
    update.add_argument("version")
    update.add_argument("current")
    args = vars(parser.parse_args())
    storage = SeatStorage(args.pop("root"))
    print(json.dumps(getattr(storage, args.pop("command"))(**args), default=str, indent=2))


if __name__ == "__main__":
    main()
