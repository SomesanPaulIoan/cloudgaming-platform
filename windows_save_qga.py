"""Move a Windows seat's save grant through its private QEMU guest agent."""
import base64
from contextlib import ExitStack, contextmanager
import json
import re
import socket
import stat
from time import monotonic, sleep
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from staging_qemu import QemuLauncher
from windows_qemu import verify_windows_owner
from windows_lease_network import GUEST_SAVE_ENDPOINT
from windows_worker import WindowsSaveSeat


POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
SAVE_SCRIPT = Path(__file__).with_name("guest") / "windows" / "Sync-GtaStorySaves.ps1"


@contextmanager
def agent(console):
    with socket.socket(socket.AF_UNIX) as connection:
        # Guest profile switches and first-boot servicing can starve the QGA
        # for several seconds while Windows is rebooting.
        connection.settimeout(30)
        connection.connect(str(console))
        with connection.makefile("rwb", buffering=0) as wire:
            nonce = uuid4().int % (2**53)
            sync = {"execute": "guest-sync-delimited", "arguments": {"id": nonce}}
            wire.write(b"\xff" + json.dumps(sync).encode() + b"\n")
            for line in wire:
                if line.startswith(b"\xff") and json.loads(line[1:]).get("return") == nonce:
                    break
            else:
                raise ConnectionError("Windows agent did not synchronize")

            def send(operation, args):
                request_id = uuid4().hex
                connection.sendall(json.dumps({"execute": operation, "arguments": args,
                                               "id": request_id}).encode() + b"\n")
                for line in wire:
                    if line.startswith(b"\xff"):
                        continue
                    reply = json.loads(line)
                    if reply.get("id") != request_id:
                        continue
                    if "return" not in reply:
                        raise RuntimeError(f"Windows agent rejected {operation}")
                    return reply["return"]
                raise ConnectionError("Windows guest agent disconnected")
            yield send


def powershell(send, args, *, timeout=30):
    process = send("guest-exec", {"path": POWERSHELL, "arg": args, "capture-output": True})
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        record = send("guest-exec-status", {"pid": process["pid"]})
        if record.get("exited"):
            stdout = base64.b64decode(
                record.get("out-data", ""), validate=True
            ).decode("utf-8", "replace")
            stderr = base64.b64decode(
                record.get("err-data", ""), validate=True
            ).decode("utf-8", "replace")
            if record.get("exitcode") != 0 or record.get("out-truncated"):
                detail = (stderr or stdout).strip().replace("\0", "")
                if len(detail) > 1200:
                    detail = detail[-1200:]
                suffix = f": {detail}" if detail else ""
                raise RuntimeError(
                    f"Windows save action did not produce a valid receipt{suffix}"
                )
            return stdout.strip()
        sleep(0.2)
    raise TimeoutError("Windows save action timed out")


@contextmanager
def ready_agent(console, timeout=100):
    # QMP is ready before Windows boots and enables its guest agent. Retry
    # only the channel handshake. Never replay a guest command on disconnect.
    deadline = monotonic() + timeout
    with ExitStack() as stack:
        while True:
            try:
                send = stack.enter_context(agent(console))
                break
            except OSError:
                if monotonic() >= deadline:
                    raise
                sleep(0.5)
        yield send


class WindowsSaveQga:
    def __init__(self, runtime_lookup, issue_grant, *, verify_runtime=None):
        self.runtime_lookup = runtime_lookup
        self.issue_grant = issue_grant
        self.verify_runtime = verify_runtime

    def _runtime(self, session, token):
        if not isinstance(session, UUID) or not isinstance(token, UUID):
            raise ValueError("Expected the Windows VM lease identity")
        runtime = self.runtime_lookup(session, token)
        root = Path(runtime.sockets)
        if root.is_symlink() or root.stat().st_mode & 0o077:
            raise RuntimeError("Windows administration sockets require a private directory")
        for name in ("qmp.sock", "agent.sock"):
            if not stat.S_ISSOCK(root.joinpath(name).lstat().st_mode):
                raise RuntimeError("Expected a private Windows administration socket")
        if self.verify_runtime is None:
            verify_windows_owner(runtime, session, QemuLauncher.qmp)
        else:
            self.verify_runtime(runtime, session, token)
        return runtime

    @staticmethod
    def _write(send, path, content):
        handle = send("guest-file-open", {"path": str(path), "mode": "wb"})
        try:
            for offset in range(0, len(content), 131072):
                chunk = content[offset:offset + 131072]
                result = send("guest-file-write", {
                    "handle": handle, "buf-b64": base64.b64encode(chunk).decode("ascii"),
                })
                if result["count"] != len(chunk):
                    raise OSError("Incomplete Windows guest file write")
            send("guest-file-flush", {"handle": handle})
        finally:
            send("guest-file-close", {"handle": handle})

    def prepare(self, session, token, profiles, endpoint, build):
        profiles = PureWindowsPath(profiles)
        if not re.fullmatch(
                r"(?:C:\\Users\\pcg-[a-z0-9]{1,32}|P:\\Profile\\Windows)"
                r"\\Documents\\Rockstar Games\\GTAV Enhanced\\Profiles",
                str(profiles), flags=re.IGNORECASE):
            raise ValueError("Expected the dedicated Windows gaming profile")
        origin = urlsplit(endpoint)
        if endpoint != GUEST_SAVE_ENDPOINT and (
                origin.scheme != "https" or not origin.hostname or origin.username is not None
                or origin.query or origin.fragment or origin.path != "/internal/game-save"):
            raise ValueError("Expected the trusted Windows game save endpoint")
        if not re.fullmatch(r"[0-9]{1,15}", build):
            raise ValueError("Expected the selected GTA game build")
        runtime = self._runtime(session, token)
        directory = PureWindowsPath(r"C:\Program Files\CloudGaming\SaveSeats") / str(session)
        script = directory / SAVE_SCRIPT.name
        # Program Files already restricts writes. Seal the session directory
        # before uploading the script or opening a file containing the grant.
        command = f"""
$ErrorActionPreference = 'Stop'
$path = '{directory}'
for ($check = $path; $check; $check = [IO.Path]::GetDirectoryName($check)) {{
    if ((Test-Path -LiteralPath $check) -and
        ((Get-Item -LiteralPath $check -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {{
        throw 'Unexpected save seat path.'
    }}
}}
$null = [IO.Directory]::CreateDirectory($path)
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetAccessRuleProtection($true, $false)
foreach ($id in @('S-1-5-18', 'S-1-5-32-544')) {{
    $sid = [Security.Principal.SecurityIdentifier]::new($id)
    $rule = [Security.AccessControl.FileSystemAccessRule]::new(
        $sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}}
Set-Acl -LiteralPath $path -AclObject $acl
foreach ($name in @('{script.name}', 'save-grant.txt')) {{
    $child = Join-Path $path $name
    if (Test-Path -LiteralPath $child) {{
        $item = Get-Item -LiteralPath $child -Force
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {{
            throw 'Unexpected save seat file.'
        }}
        Remove-Item -LiteralPath $child -Force
    }}
}}
"""
        with ready_agent(Path(runtime.sockets) / "agent.sock") as send:
            powershell(send, ["-NoProfile", "-NonInteractive", "-Command", command])
            self._write(send, script, SAVE_SCRIPT.read_bytes())
            self._write_grant(send, directory, session, token)
        return WindowsSaveSeat(str(script), str(profiles), str(directory), endpoint, build)

    def _write_grant(self, send, directory, session, token):
        grant = self.issue_grant(session, token)
        if not isinstance(grant, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", grant):
            raise RuntimeError("Controller did not issue a Windows save grant")
        self._write(send, directory / "save-grant.txt", grant.encode("ascii"))

    def refresh_grant(self, session, token):
        runtime = self._runtime(session, token)
        directory = PureWindowsPath(r"C:\Program Files\CloudGaming\SaveSeats") / str(session)
        with ready_agent(Path(runtime.sockets) / "agent.sock") as send:
            self._write_grant(send, directory, session, token)

    def run_powershell(self, session, token, args):
        runtime = self._runtime(session, token)
        with agent(Path(runtime.sockets) / "agent.sock") as send:
            return powershell(send, ["-ExecutionPolicy", "RemoteSigned", *args], timeout=90)
