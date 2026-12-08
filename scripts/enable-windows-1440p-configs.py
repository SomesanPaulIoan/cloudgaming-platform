#!/usr/bin/env python3
"""Enable the reviewed native 1440p VDD on every warm Windows slot."""
from argparse import ArgumentParser
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess


SSH_KEY = Path.home() / ".ssh" / "pcg-rig-audit-ed25519"
HOSTS = {
    "rig1": "paul-ioan-somesan-rig-ai-1@100.121.132.6",
    "rig2": "paul-ioan-somesan-rig-ai-2",
    "rig3": "paul-ioan-somesan-rig-ai-3@100.123.210.104",
    "rig4": "paul-ioan-somesan-rig-ai-4@100.80.13.40",
}
CONFIGS = {
    "rig1": {
        "warm-rig1-17": "/etc/pcg-windows-catalog-warm-rig1-17.json",
        "warm-rig1-65": "/etc/pcg-windows-catalog-warm-rig1-65.json",
        "warm-rig1-b3": "/etc/pcg-windows-catalog-warm-rig1-b3.json",
        "warm-rig1-b4": "/etc/pcg-windows-catalog-warm-rig1-b4.json",
    },
    "rig2": {
        "warm01": "/etc/pcg-windows-catalog-warm01.json",
        "warm81": "/etc/pcg-windows-catalog-warm81.json",
        "warm82": "/etc/pcg-windows-catalog-warm82.json",
        "warmc1": "/etc/pcg-windows-catalog-warmc1.json",
        "warmc2": "/etc/pcg-windows-catalog-warmc2.json",
    },
    "rig3": {
        "warm-rig3-01": "/etc/pcg-windows-catalog-warm-rig3-01.json",
        "warm-rig3-41": "/etc/pcg-windows-catalog-warm-rig3-41.json",
        "warm-rig3-42": "/etc/pcg-windows-catalog-warm-rig3-42.json",
        "warm-rig3-81": "/etc/pcg-windows-catalog-warm-rig3-81.json",
        "warm-rig3-c1": "/etc/pcg-windows-catalog-warm-rig3-c1.json",
    },
    "rig4": {
        "warm-rig4-01": "/etc/pcg-windows-catalog-warm-rig4-01.json",
        "warm-rig4-41": "/etc/pcg-windows-catalog-warm-rig4-41.json",
        "warm-rig4-42": "/etc/pcg-windows-catalog-warm-rig4-42.json",
        "warm-rig4-81": "/etc/pcg-windows-catalog-warm-rig4-81.json",
        "warm-rig4-c1": "/etc/pcg-windows-catalog-warm-rig4-c1.json",
    },
}
DRIVER = (
    "/opt/cloudgaming-windows-all-current/"
    "guest/windows/assets/vdd-26.12.3-driver.zip"
)


REMOTE_APPLY = r'''
import json
import os
from pathlib import Path
import sys
import tempfile

stamp = sys.argv[1]
mapping = json.loads(sys.argv[2])
for path_text in mapping.values():
    path = Path(path_text)
    if not path.is_file() or path.is_symlink() or path.stat().st_uid != 0:
        raise SystemExit(f"Untrusted Windows config: {path}")
    original = path.read_bytes()
    data = json.loads(original)
    backup = path.with_name(path.name + f".before-1440p-{stamp}")
    if not backup.exists():
        backup.write_bytes(original)
        backup.chmod(0o600)
    data["virtual_display"] = {
        "driver": __DRIVER__,
        "width": 2560,
        "height": 1440,
    }
    payload = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        os.chown(temporary, 0, 0)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if Path(temporary).exists():
            Path(temporary).unlink()
    result = json.loads(path.read_text())
    if result.get("virtual_display") != data["virtual_display"]:
        raise SystemExit(f"Windows config verification failed: {path}")
    print(json.dumps({
        "config": str(path),
        "backup": str(backup),
        "virtual_display": result["virtual_display"],
    }, separators=(",", ":")))
'''


def ssh(rig, command, *, input_text=None, timeout=120):
    if rig == "rig2":
        run = subprocess.run(
            ["bash", "-lc", command], input=input_text, text=True,
            capture_output=True, timeout=timeout, check=False,
        )
    else:
        run = subprocess.run(
            [
                "ssh", "-i", str(SSH_KEY), "-o", "BatchMode=yes",
                "-o", "StrictHostKeyChecking=yes", "-o", "IdentitiesOnly=yes",
                HOSTS[rig], command,
            ],
            input=input_text, text=True, capture_output=True,
            timeout=timeout, check=False,
        )
    if run.returncode:
        raise RuntimeError(
            f"{rig} config update failed: {(run.stderr or run.stdout).strip()[-2000:]}"
        )
    return run.stdout.strip()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--rig", action="append", choices=tuple(CONFIGS))
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%MZ")
    for rig, mapping in CONFIGS.items():
        if args.rig and rig not in args.rig:
            continue
        if not args.apply:
            print(json.dumps({"rig": rig, "configs": mapping}, indent=2))
            continue
        remote = REMOTE_APPLY.replace("__DRIVER__", json.dumps(DRIVER))
        encoded_script = base64.b64encode(remote.encode()).decode("ascii")
        encoded_mapping = base64.b64encode(
            json.dumps(mapping, separators=(",", ":")).encode()
        ).decode("ascii")
        command = (
            "sudo -n python3 -B -c "
            f"\"$(printf %s {encoded_script} | base64 -d)\" "
            f"{stamp} \"$(printf %s {encoded_mapping} | base64 -d)\""
        )
        output = ssh(rig, command, timeout=120)
        print(json.dumps({"rig": rig, "result": output}, separators=(",", ":")))


if __name__ == "__main__":
    main()
