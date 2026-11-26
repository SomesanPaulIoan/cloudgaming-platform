"""Refresh the DRM entries of the authorized Rig 4 Pearl containers."""
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import NamedTemporaryFile
import time

from staging_topology import RIG_SLOTS


def output(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()


def updated_spec(text, bdf, uuid):
    marker = f"- name: {uuid}\n"
    if text.count(marker) != 1:
        raise RuntimeError(f"Missing unique CDI entry for {uuid}")
    prefix, body = text.split(marker)
    block, separator, suffix = body.partition("\n- name:")
    information = Path(f"/proc/driver/nvidia/gpus/{bdf}/information").read_text()
    if not re.search(rf"(?m)^GPU UUID:\s*{re.escape(uuid)}$", information):
        raise RuntimeError(f"Unexpected NVIDIA UUID for {bdf}")
    minor, = re.findall(r"(?m)^Device Minor:\s*(\d+)$", information)
    nvidia = Path(f"/dev/nvidia{minor}").stat()
    if not stat.S_ISCHR(nvidia.st_mode) or os.minor(nvidia.st_rdev) != int(minor):
        raise RuntimeError(f"Unexpected NVIDIA device node for {bdf}")
    block, count = re.subn(r"(?m)^    - path: /dev/nvidia\d+(?:\n      major: \d+)?(?:\n      minor: \d+)?$",
                          f"    - path: /dev/nvidia{minor}\n      major: {os.major(nvidia.st_rdev)}\n      minor: {minor}", block)
    if count != 1:
        raise RuntimeError(f"Missing unique NVIDIA character device for {bdf}")
    for kind, node in (("card", "card"), ("render", "renderD")):
        target = Path(f"/dev/dri/by-path/pci-{bdf}-{kind}").resolve(strict=True)
        device = target.stat()
        if target.parent != Path("/dev/dri") or not stat.S_ISCHR(device.st_mode):
            raise RuntimeError(f"Unexpected DRM node for {bdf}")
        pattern = rf"(?m)^(    - path: /dev/dri/)({node}\d+)(?:\n      major: \d+)?(?:\n      minor: \d+)?$"
        match, = re.finditer(pattern, block)
        old = match[2]
        hook = f"../{old}::/dev/dri/by-path/pci-{bdf}-{kind}"
        if block.count(hook) != 1:
            raise RuntimeError(f"Unexpected CDI link hook for {bdf}")
        block = (block[:match.start()] + f"{match[1]}{target.name}\n"
                 f"      major: {os.major(device.st_rdev)}\n      minor: {os.minor(device.st_rdev)}"
                 + block[match.end():]).replace(hook, f"../{target.name}::/dev/dri/by-path/pci-{bdf}-{kind}")
    return prefix + marker + block + separator + suffix


def refresh_generated_entry(bdf, uuid):
    spec = Path("/run/cdi/nvidia.yaml")
    if not spec.exists():
        return
    metadata = spec.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid or metadata.st_mode & 0o022:
        raise RuntimeError("Unexpected NVIDIA runtime CDI specification ownership")

    def span(contents):
        if not re.search(r"(?m)^kind: nvidia\.com/gpu$", contents):
            raise RuntimeError("Unexpected NVIDIA runtime CDI specification")
        entry = re.search(rf"(?m)^([ ]+)- name: {re.escape(uuid)}$", contents)
        if not entry:
            return None
        tail = contents[entry.end():]
        boundary = re.search(rf"(?m)^(?:{entry[1]}- name: |[a-zA-Z][^ :]*:)", tail)
        end = entry.end() + boundary.start() if boundary else len(contents)
        return entry.start(), end

    def mapped(contents, bounds, minor):
        return bounds is not None and bool(re.search(
            rf"(?m)^ +(?:- )?path: /dev/nvidia{minor}$", contents[slice(*bounds)],
        ))

    original = spec.read_text()
    present = span(original)
    if present is None:
        raise RuntimeError(f"Missing generated CDI entry for {uuid}")
    details = Path(f"/proc/driver/nvidia/gpus/{bdf}/information").read_text()
    minor, = re.findall(r"(?m)^Device Minor:\s*(\d+)$", details)
    if mapped(original, present, minor):
        return
    refreshed = subprocess.check_output([
        "/usr/bin/nvidia-ctk", "cdi", "generate", "--quiet", "--format", "yaml", "--device-name-strategy", "uuid",
    ], text=True, timeout=45)
    updated = span(refreshed)
    if not mapped(refreshed, updated, minor):
        raise RuntimeError(f"Generated CDI entry did not match {uuid}")
    if spec.read_text() != original:
        raise RuntimeError("NVIDIA refreshed its CDI specification concurrently")
    backup = spec.with_suffix(f".backup-{time.time_ns()}")
    with backup.open("x") as stream:
        stream.write(original)
    with NamedTemporaryFile(mode="w", dir=spec.parent, prefix=".pcg-cdi-", delete=False) as pending:
        pending.write(original[:present[0]] + refreshed[slice(*updated)] + original[present[1]:])
        os.fchmod(pending.fileno(), stat.S_IMODE(metadata.st_mode))
        pending.flush()
        os.fsync(pending.fileno())
    os.replace(pending.name, spec)
    print(f"{uuid}: refreshed runtime CDI entry", flush=True)


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rig", default="rig4", choices=RIG_SLOTS)
    parser.add_argument("--multi-vm", action="store_true")
    parser.add_argument("targets", nargs="*")
    args = parser.parse_args()
    if os.geteuid() or os.uname().nodename.split(".")[0] != "paul-ioan-somesan-rig-ai-" + args.rig[-1]:
        raise SystemExit("Run as root on the selected pilot rig")
    slots = RIG_SLOTS[args.rig]
    if not args.multi_vm and output("systemctl", "show", "pcg-rig-worker.service", "-p", "ActiveState", "--value") != "inactive":
        raise RuntimeError("Keep the Rig 4 production worker inactive during recovery")
    targets = args.targets or list(slots)
    if len(set(targets)) != len(targets) or any(bdf not in slots for bdf in targets):
        raise SystemExit("Only authorized GPU PCI addresses are supported")
    if args.multi_vm:
        if len(args.targets) != 1:
            raise RuntimeError("Multi-VM recovery requires exactly one reviewed GPU")
        group = slots[targets[0]].group
        with open(f"/run/lock/pcg-staging-vfio-{group}.lock", "ab") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                raise RuntimeError("Expected an active per-GPU recovery owner")
    for bdf in targets:
        uuid = slots[bdf].uuid
        if (Path("/sys/bus/pci/devices") / bdf / "driver").resolve(strict=True).name != "nvidia":
            raise RuntimeError(f"{bdf} is not on the NVIDIA driver")
        container = f"pearl-gpu-{bdf[5:7]}"
        entry, = json.loads(output("docker", "inspect", container))
        requests = entry["HostConfig"]["DeviceRequests"] or []
        if len(requests) != 1 or requests[0].get("DeviceIDs") != [uuid] or requests[0].get("Count") != 0:
            raise RuntimeError(f"{container}: unexpected Docker GPU assignment")
        if entry["State"]["Running"]:
            visible = output("docker", "exec", container, "nvidia-smi", "--query-gpu=uuid",
                             "--format=csv,noheader")
            if visible == uuid:
                print(f"{container}: running on its assigned GPU", flush=True)
                continue
            if visible not in {device.uuid for device in slots.values()}:
                raise RuntimeError(f"{container}: unexpected visible GPU")
            subprocess.run(["docker", "stop", "-t", "10", container], check=True, timeout=20)
        cid = output("docker", "inspect", "-f", "{{.Id}}", container)
        if not re.fullmatch(r"[0-9a-f]{64}", cid):
            raise RuntimeError("Unexpected container ID")
        spec = Path(f"/etc/cdi/D.{cid}.yaml")
        if spec.exists() or spec.is_symlink():
            entry = spec.lstat()
            if not stat.S_ISREG(entry.st_mode) or entry.st_uid != 0 or entry.st_mode & 0o022:
                raise RuntimeError(f"Unexpected CDI file ownership or permissions: {spec}")
            original = spec.read_text()
            updated = updated_spec(original, bdf, uuid)
            if original != updated:
                backup = spec.with_suffix(f".backup-{time.time_ns()}")
                with backup.open("x") as file:
                    file.write(original)
                with NamedTemporaryFile(mode="w", dir=spec.parent, prefix=".rig4-pearl-", delete=False) as temp:
                    temp.write(updated)
                    os.fchmod(temp.fileno(), stat.S_IMODE(entry.st_mode))
                    temp.flush()
                    os.fsync(temp.fileno())
                os.replace(temp.name, spec)
                print(f"{container}: refreshed CDI mapping; backup {backup}", flush=True)
        refresh_generated_entry(bdf, uuid)
        if output("docker", "inspect", "-f", "{{.State.Running}}", container) == "false":
            subprocess.run(["docker", "start", container], check=True, timeout=30)
        if output("docker", "exec", container, "nvidia-smi", "--query-gpu=uuid",
                  "--format=csv,noheader") != uuid:
            subprocess.run(["docker", "stop", "-t", "10", container], check=True, timeout=20)
            raise RuntimeError(f"{container} did not see exclusively its assigned GPU")


if __name__ == "__main__":
    main()
