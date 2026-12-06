"""Replicate one portable Windows profile between catalog rigs safely."""
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from uuid import uuid4

from windows_profile_volume import WindowsPortableProfiles


class ReplicatedPortableProfiles(WindowsPortableProfiles):
    """Use Rig 2 as the lock-protected authority for portable profile volumes."""

    def __init__(self, profile_mount, qemu_uid, qemu_gid, *, authority, authority_host,
                 authority_user, ssh_key, rig):
        super().__init__(profile_mount, qemu_uid, qemu_gid)
        self.authority = Path(authority).resolve(strict=True)
        if self.authority != Path("/var/lib/pcg-windows-catalog/profiles/portable"):
            raise ValueError("Unexpected portable profile authority")
        if not re.fullmatch(r"rig[1-4]", rig):
            raise ValueError("Unexpected profile replication rig")
        if not re.fullmatch(r"[a-z0-9.-]+", authority_host):
            raise ValueError("Invalid profile authority host")
        if not re.fullmatch(r"[a-z0-9-]+", authority_user):
            raise ValueError("Invalid profile authority user")
        key = Path(ssh_key)
        metadata = key.lstat()
        if (not key.is_file() or key.is_symlink() or metadata.st_uid != 0
                or metadata.st_mode & 0o077):
            raise ValueError("Expected a protected profile replication key")
        self.authority_host = authority_host
        self.authority_user = authority_user
        self.ssh_key = key
        self.rig = rig

    def _ssh(self, *arguments):
        return ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=10",
                "-i", str(self.ssh_key), f"{self.authority_user}@{self.authority_host}",
                *arguments]

    def _rsync(self, source, destination, *, pull, rsync_path="rsync", extra=()):
        command = ["rsync", "-a", "--numeric-ids", "--delete-delay", "--delete-excluded",
                   "--partial",
                   "--inplace", "--sparse",
                   "--exclude", "profile-pre-repair-*.qcow2",
                   "-e", " ".join(self._ssh()[:-1]),
                   "--rsync-path", rsync_path, *extra, source, destination]
        subprocess.run(command, check=True, timeout=600)

    def _remote_profile(self, account):
        return self.authority / str(account)

    def _revision_path(self, account):
        return self.root / f".revision-{account}"

    def _remote_revision_path(self, account):
        return self.authority / f".revision-{account}"

    def _remote_revision(self, account):
        result = subprocess.run(
            self._ssh("sudo", "-n", "cat", str(self._remote_revision_path(account))),
            timeout=20, check=False, capture_output=True, text=True,
        )
        value = result.stdout.strip()
        return value if result.returncode == 0 and re.fullmatch(r"[0-9a-f-]{36}", value) else None

    @staticmethod
    def _fingerprint(path):
        metadata = path.stat()
        return f"{metadata.st_size}:{int(metadata.st_mtime)}"

    def _remote_fingerprint(self, account):
        path = self._remote_profile(account) / "profile.qcow2"
        result = subprocess.run(
            self._ssh("sudo", "-n", "stat", "-c", "%s:%Y", str(path)),
            timeout=20, check=False, capture_output=True, text=True,
        )
        match = re.fullmatch(r"([0-9]+):([0-9]+)", result.stdout.strip())
        return f"{match.group(1)}:{match.group(2)}" if match else None

    def _write_remote_revision(self, account, revision):
        path = self._remote_revision_path(account)
        command = f"umask 077; printf '%s\\n' {revision} > {path}; chmod 0600 {path}"
        subprocess.run(
            self._ssh("sudo", "-n", "bash", "-c", shlex.quote(command)),
            check=True, timeout=20,
        )

    def _restore_interrupted_sync(self, image):
        listing = subprocess.run(
            ["qemu-img", "info", "--output=json", str(image)],
            check=True, capture_output=True, text=True, timeout=30,
        )
        metadata = json.loads(listing.stdout or "{}")
        snapshots = (
            [item["name"] for item in metadata.get("snapshots", [])
             if item.get("name", "").startswith("pcg-sync-")]
            if isinstance(metadata, dict) else []
        )
        for name in snapshots:
            subprocess.run(
                ["qemu-img", "snapshot", "-a", name, str(image)],
                check=True, timeout=120,
            )
            subprocess.run(
                ["qemu-img", "snapshot", "-d", name, str(image)],
                check=True, timeout=30,
            )

    def _sync_existing_qcow(self, account, target, remote_directory):
        image = target / "profile.qcow2"
        self._restore_interrupted_sync(image)
        snapshot = f"pcg-sync-{uuid4().hex}"
        subprocess.run(
            ["qemu-img", "snapshot", "-c", snapshot, str(image)],
            check=True, timeout=30,
        )
        try:
            self._rsync(
                f"{self.authority_user}@{self.authority_host}:"
                f"{remote_directory}/profile.qcow2",
                str(image), pull=True, rsync_path="sudo -n rsync",
                extra=("--ignore-times",),
            )
        except BaseException:
            subprocess.run(
                ["qemu-img", "snapshot", "-a", snapshot, str(image)],
                check=True, timeout=120,
            )
            subprocess.run(
                ["qemu-img", "snapshot", "-d", snapshot, str(image)],
                check=True, timeout=30,
            )
            raise
        subprocess.run(
            ["qemu-img", "snapshot", "-d", snapshot, str(image)],
            check=True, timeout=30,
        )

    def _pull(self, account):
        dirty = self.root / f".dirty-{account}"
        if dirty.exists():
            self._push(account)
        directory = self._remote_profile(account)
        exists = subprocess.run(
            self._ssh("sudo", "-n", "test", "-d", str(directory)),
            timeout=20, check=False,
        ).returncode == 0
        if not exists:
            return False
        target = self.root / str(account)
        remote_revision = self._remote_revision(account)
        local_revision = self._revision_path(account)
        if (remote_revision and target.is_dir()
                and (target / "profile.qcow2").is_file()
                and local_revision.is_file()
                and local_revision.read_text().strip() == remote_revision):
            return True
        local_fingerprint = self._fingerprint(target / "profile.qcow2") if target.is_dir() else None
        remote_fingerprint = self._remote_fingerprint(account)
        if local_fingerprint and local_fingerprint == remote_fingerprint:
            return True
        if target.is_dir() and (target / "profile.qcow2").is_file():
            # The detached image is updated in place using rsync's block
            # delta. An internal snapshot provides the rollback boundary and
            # avoids copying the full multi-gigabyte qcow2 locally.
            self._sync_existing_qcow(account, target, directory)
        else:
            temporary = self.root / f".incoming-{account}-{uuid4().hex}"
            previous = self.root / f".previous-{account}-{uuid4().hex}"
            self._rsync(
                f"{self.authority_user}@{self.authority_host}:{directory}/",
                f"{temporary}/", pull=True, rsync_path="sudo -n rsync",
            )
            try:
                if target.exists():
                    target.rename(previous)
                temporary.rename(target)
            except BaseException:
                if not target.exists() and previous.exists():
                    previous.rename(target)
                shutil.rmtree(temporary, ignore_errors=True)
                raise
            shutil.rmtree(previous, ignore_errors=True)
        self._directory(target)
        revision = remote_revision or str(uuid4())
        self._revision_path(account).write_text(f"{revision}\n")
        self._revision_path(account).chmod(0o600)
        if remote_revision is None:
            self._write_remote_revision(account, revision)
        return True

    def _push(self, account):
        source = self._remote_profile(account)
        if not source.is_dir():
            raise RuntimeError("The portable profile is unavailable for replication")
        dirty = self.root / f".dirty-{account}"
        revision = str(uuid4())
        dirty.touch(mode=0o600)
        self._revision_path(account).write_text(f"{revision}\n")
        self._revision_path(account).chmod(0o600)
        incoming = self.authority / f".incoming-{self.rig}-{account}-{uuid4().hex}"
        destination = f"{self.authority_user}@{self.authority_host}:{incoming}/"
        existing = self.authority / str(account)
        seed = (
            "set -e; "
            f"if test -d {existing}; then mkdir -m 700 {incoming}; "
            f"find {existing} -mindepth 1 -maxdepth 1 "
            "! -name 'profile-pre-repair-*.qcow2' "
            f"-exec cp -a --reflink=auto {{}} {incoming}/ \\;; "
            f"else mkdir -m 700 {incoming}; fi"
        )
        subprocess.run(
            self._ssh("sudo", "-n", "bash", "-c", shlex.quote(seed)),
            check=True, timeout=180,
        )
        self._rsync(f"{source}/", destination, pull=False, rsync_path="sudo -n rsync")
        previous = f"{incoming}.old"
        script = (
            "set -e; "
            f"test -d {incoming}; "
            f"if test -d {existing}; then mv {existing} {previous}; fi; "
            f"mv {incoming} {existing}; "
            f"test ! -d {previous} || rm -rf {previous}"
        )
        subprocess.run(self._ssh("sudo", "-n", "bash", "-c", shlex.quote(script)),
                       check=True, timeout=60)
        self._write_remote_revision(account, revision)
        dirty.unlink()

    def volume(self, account, qmp_path, agent_path, *, bus, verify_owner):
        self._pull(account)
        return super().volume(account, qmp_path, agent_path, bus=bus, verify_owner=verify_owner)

    def sync_push(self, account):
        if type(account) is not int or account < 1:
            raise ValueError("Expected a portable profile account")
        self._push(account)
