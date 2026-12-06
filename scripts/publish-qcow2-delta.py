#!/usr/bin/env python3
"""Publish one immutable QCOW2 game update delta without flattening 772 GB."""
from argparse import ArgumentParser
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys


HOSTS = {
    "rig1": "paul-ioan-somesan-rig-ai-1@100.121.132.6",
    "rig2": None,
    "rig3": "paul-ioan-somesan-rig-ai-3@100.123.210.104",
}
ROOT = Path("/home/paul-ioan-somesan-rig-ai-2")
SSH_KEY = ROOT / ".ssh/pcg-rig-audit-ed25519"
KNOWN_HOSTS = ROOT / ".ssh/known_hosts"
ASSETS = Path("/var/lib/pcg-windows-catalog/assets")
CONFIG_GLOBS = {
    "rig1": "/etc/pcg-windows-catalog-warm-rig1-??.json",
    "rig2": "/etc/pcg-windows-catalog-warm??.json",
    "rig3": "/etc/pcg-windows-catalog-warm-rig3-??.json",
}


def command(rig, script, *, input_text=None, timeout=300):
    if rig == "rig2":
        return subprocess.run(
            ["sudo", "-n", "bash", "-lc", script], input=input_text, text=True,
            capture_output=True, check=False, timeout=timeout,
        )
    return subprocess.run(
        [
            "ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", f"UserKnownHostsFile={KNOWN_HOSTS}",
            "-o", "IdentitiesOnly=yes", "-i", str(SSH_KEY), HOSTS[rig], script,
        ],
        input=input_text, text=True, capture_output=True, check=False, timeout=timeout,
    )


def checked(run, operation):
    if run.returncode:
        raise RuntimeError(
            f"{operation} failed ({run.returncode}): "
            f"{(run.stderr or run.stdout).strip()[-2000:]}"
        )
    return run.stdout.strip()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--app-id", type=int, required=True)
    parser.add_argument("--delta", type=Path, required=True)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--rig", action="append", choices=tuple(HOSTS), default=[])
    args = parser.parse_args()
    arms = tuple(args.rig or ("rig1", "rig2", "rig3"))
    delta = args.delta.resolve(strict=True)
    base = args.base.resolve(strict=True)
    sidecar = Path(str(delta) + ".sha256")
    delta_sha = checked(
        subprocess.run(["sha256sum", str(delta)], text=True, capture_output=True, check=True),
        "local delta hash",
    ).split()[0]
    fields = sidecar.read_text().strip().split()
    if fields != [delta_sha, delta.name]:
        raise SystemExit("Delta sidecar must name the delta basename")
    base_sidecar = Path(str(base) + ".sha256")
    base_fields = base_sidecar.read_text().strip().split()
    if len(base_fields) != 2 or base_fields[1] != base.name:
        raise SystemExit("Base sidecar must name the base basename")
    base_sha = base_fields[0]
    if (len(base_sha) != 64
            or any(character not in "0123456789abcdef" for character in base_sha)):
        raise SystemExit("Base sidecar does not contain a lowercase SHA-256")
    info = json.loads(checked(
        subprocess.run(["qemu-img", "info", "--output=json", str(delta)],
                       text=True, capture_output=True, check=True),
        "delta info",
    ))
    if (info.get("format") != "qcow2"
            or Path(info.get("backing-filename", "")).resolve(strict=True) != base
            or info.get("backing-filename-format") != "qcow2"):
        raise SystemExit("Delta does not directly back the approved canonical image")
    checked(
        subprocess.run(["qemu-img", "check", str(delta)],
                       text=True, capture_output=True, check=True),
        "delta check",
    )
    metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    if not any(row.get("appid") == args.app_id for row in metadata.get("games", [])):
        raise SystemExit("Metadata does not contain the updated AppID")
    updater = Path(__file__).with_name("update-library-delta-config.py")
    rollback = "delta-%s-%s" % (
        args.app_id, datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    results = []
    for rig in arms:
        remote_delta = Path("/var/lib/pcg-windows-catalog/assets") / delta.name
        partial = Path(str(remote_delta) + ".partial")
        current = command(
            rig,
            "sudo -n sh -c " + json.dumps(
                f"if test -f {remote_delta}; then printf 'FINAL '; "
                f"sha256sum {remote_delta} | cut -d' ' -f1; "
                f"elif test -f {partial}; then printf 'PARTIAL '; "
                f"sha256sum {partial} | cut -d' ' -f1; fi"
            ),
            timeout=60,
        )
        present = checked(current, f"{rig} delta hash probe").split()
        state = present[0] if present else "ABSENT"
        present_sha = present[1] if len(present) == 2 else None
        if present_sha != delta_sha:
            if rig == "rig2":
                install = (
                    f"sudo -n install -m 0444 -o root -g kvm {delta} {partial}"
                )
                checked(command(rig, install, timeout=300), f"{rig} delta copy")
            else:
                transfer = [
                    "sudo", "-n", "rsync", "-a", "--inplace", "--partial",
                    "--rsync-path=sudo -n rsync",
                    "-e", (
                        f"ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "
                        f"-o UserKnownHostsFile={KNOWN_HOSTS} "
                        f"-o IdentitiesOnly=yes -i {SSH_KEY}"
                    ),
                    str(delta), f"{HOSTS[rig]}:{partial}",
                ]
                checked(subprocess.run(
                    transfer, text=True, capture_output=True, check=False, timeout=1800,
                ), f"{rig} delta transfer")
            verified = checked(command(
                rig, "sudo -n sha256sum " + str(partial), timeout=120,
            ), f"{rig} delta verification").split()[0]
            if verified != delta_sha:
                raise SystemExit(f"{rig} received a different delta")
            checked(command(
                rig,
                f"sudo -n qemu-img check {partial} && "
                f"sudo -n chmod 0444 {partial} && "
                f"sudo -n mv {partial} {remote_delta}",
                timeout=120,
            ), f"{rig} delta promotion")
        elif state != "FINAL":
            checked(command(
                rig,
                f"sudo -n qemu-img check {partial} && "
                f"sudo -n chmod 0444 {partial} && "
                f"sudo -n mv {partial} {remote_delta}",
                timeout=120,
            ), f"{rig} resumed delta promotion")
        checked(command(
            rig,
            f"sudo -n qemu-img check {remote_delta}",
            timeout=120,
        ), f"{rig} final delta check")
        checked(command(
            rig,
            "sudo -n sh -c " + json.dumps(
                f"printf '%s  %s\\n' {delta_sha} {delta.name} > {remote_delta}.sha256.partial && "
                f"chmod 0444 {remote_delta}.sha256.partial && "
                f"chown root:kvm {remote_delta}.sha256.partial && "
                f"mv {remote_delta}.sha256.partial {remote_delta}.sha256"
            ),
            timeout=60,
        ), f"{rig} sidecar")
        script_source = updater.read_text(encoding="utf-8")
        metadata_text = args.metadata.read_text(encoding="utf-8")
        updater_path = Path(f"/tmp/update-library-delta-config-{args.app_id}.py")
        metadata_path = Path(f"/tmp/library-metadata-{rollback}.json")
        checked(command(
            rig,
            "sudo -n sh -c " + json.dumps(
                f"cat > {updater_path} && chmod 0600 {updater_path}"
            ),
            input_text=script_source,
            timeout=60,
        ), f"{rig} updater staging")
        checked(command(
            rig,
            "sudo -n sh -c " + json.dumps(
                f"cat > {metadata_path} && chmod 0600 {metadata_path}"
            ),
            input_text=metadata_text,
            timeout=60,
        ), f"{rig} metadata staging")
        checked(command(
            rig,
            f"sudo -n install -d -m 0700 /var/lib/pcg-windows-catalog/rollback/{rollback}/{rig}; "
            f"for f in {CONFIG_GLOBS[rig]}; do "
            f"sudo -n cp -a \"$f\" /var/lib/pcg-windows-catalog/rollback/{rollback}/{rig}/; done",
            timeout=60,
        ), f"{rig} configuration backup")
        checked(command(
            rig,
            f"for f in {CONFIG_GLOBS[rig]}; do "
            f"sudo -n python3 {updater_path} \"$f\" {metadata_path} "
            f"--app-id {args.app_id} --delta {remote_delta} "
            f"--delta-sha256 {delta_sha} --base {base} "
            f"--base-sha256 {base_sha} || exit 1; done",
            timeout=180,
        ), f"{rig} configuration update")
        verification = checked(command(
            rig,
            f"for f in {CONFIG_GLOBS[rig]}; do "
            f"sudo -n jq -e --arg d {remote_delta} --arg ds {delta_sha} "
            f"--arg b {base} --arg bs {base_sha} "
            f"'.additional_games[\"{args.app_id}\"].library==$d and "
            f".additional_games[\"{args.app_id}\"].library_sha256==$ds and "
            f".additional_games[\"{args.app_id}\"].backing_library==$b and "
            f".additional_games[\"{args.app_id}\"].backing_sha256==$bs' \"$f\" >/dev/null "
            f"|| exit 1; done; echo VERIFIED",
            timeout=120,
        ), f"{rig} configuration verification")
        results.append({"rig": rig, "delta_sha256": delta_sha, "verified": verification})
    print(json.dumps({
        "result": "PUBLISHED",
        "app_id": args.app_id,
        "delta": delta.name,
        "delta_sha256": delta_sha,
        "base_sha256": base_sha,
        "published_at": datetime.now(timezone.utc).isoformat(),
        "rigs": results,
    }, indent=2))


if __name__ == "__main__":
    main()
