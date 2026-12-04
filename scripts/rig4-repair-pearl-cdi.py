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
from copy import deepcopy

import yaml

from staging_topology import RIG_SLOTS


def output(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()


def start_container(container):
    """Wait for Docker's asynchronous CDI cache refresh after a spec rewrite."""
    for attempt in range(20):
        result = subprocess.run(
            ["docker", "start", container], text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        )
        if result.returncode == 0:
            print(result.stdout.strip(), flush=True)
            return
        message = result.stderr.strip()
        if ("unresolvable CDI devices" not in message
                or "unknown" not in message or attempt == 19):
            raise subprocess.CalledProcessError(
                result.returncode, result.args, result.stdout, result.stderr,
            )
        time.sleep(1)


def container_gpu(container, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = subprocess.run(
            ["docker", "exec", container, "nvidia-smi", "--query-gpu=uuid",
             "--format=csv,noheader"],
            capture_output=True, text=True, timeout=15,
        )
        visible = result.stdout.strip()
        if result.returncode == 0 and re.fullmatch(r"GPU-[0-9a-f-]{36}", visible):
            return visible
        time.sleep(1)
    raise RuntimeError(f"{container} did not expose its assigned GPU")


def device_identity(bdf, uuid):
    information = Path(f"/proc/driver/nvidia/gpus/{bdf}/information").read_text()
    if not re.search(rf"(?m)^GPU UUID:\s*{re.escape(uuid)}$", information):
        raise RuntimeError(f"Unexpected NVIDIA UUID for {bdf}")
    minor_text, = re.findall(r"(?m)^Device Minor:\s*(\d+)$", information)
    minor = int(minor_text)
    nvidia = Path(f"/dev/nvidia{minor}").stat()
    if not stat.S_ISCHR(nvidia.st_mode) or os.minor(nvidia.st_rdev) != minor:
        raise RuntimeError(f"Unexpected NVIDIA device node for {bdf}")
    identity = {
        "nvidia": (f"/dev/nvidia{minor}", os.major(nvidia.st_rdev), minor),
        "dri": {},
    }
    for kind, node in (("card", "card"), ("render", "renderD")):
        target = Path(f"/dev/dri/by-path/pci-{bdf}-{kind}").resolve(strict=True)
        device = target.stat()
        if target.parent != Path("/dev/dri") or not stat.S_ISCHR(device.st_mode):
            raise RuntimeError(f"Unexpected DRM node for {bdf}")
        identity["dri"][kind] = (
            target.name, os.major(device.st_rdev), os.minor(device.st_rdev),
        )
    return identity


def patch_cdi_document(document, bdf, uuid):
    """Patch one GPU entry in either generated or container-specific CDI YAML."""
    if not isinstance(document, dict) or not str(document.get("kind", "")).endswith("/gpu"):
        raise RuntimeError("Unexpected CDI specification")
    devices = document.get("devices")
    if not isinstance(devices, list) or not devices:
        raise RuntimeError("Generated CDI specification has no GPU entries")
    entries = [entry for entry in devices if isinstance(entry, dict)
               and isinstance(entry.get("containerEdits"), dict)]
    current = next((entry for entry in entries if entry.get("name") == uuid), None)
    if current is None:
        templates = [entry for entry in entries if str(entry.get("name", "")).startswith("GPU-")]
        if not templates:
            raise RuntimeError("Generated CDI specification has no GPU identity template")
        current = deepcopy(templates[0])
        current["name"] = uuid
        devices.append(current)
    else:
        current["name"] = uuid

    identity = device_identity(bdf, uuid)
    nvidia_path, nvidia_major, nvidia_minor = identity["nvidia"]
    container = current["containerEdits"]
    nodes = container.get("deviceNodes")
    if not isinstance(nodes, list):
        raise RuntimeError("CDI entry has no device nodes")
    seen = {"nvidia": 0, "card": 0, "render": 0}
    for node in nodes:
        path = node.get("path") if isinstance(node, dict) else None
        if not isinstance(path, str):
            continue
        kind = "nvidia" if re.fullmatch(r"/dev/nvidia\d+", path) else (
            "card" if re.fullmatch(r"/dev/dri/card\d+", path) else (
                "render" if re.fullmatch(r"/dev/dri/renderD\d+", path) else None))
        if kind is None:
            continue
        target, major, minor = (
            (nvidia_path, nvidia_major, nvidia_minor)
            if kind == "nvidia" else identity["dri"][kind]
        )
        node["path"] = target if kind == "nvidia" else f"/dev/dri/{target}"
        node["major"] = major
        node["minor"] = minor
        seen[kind] += 1
    if seen != {"nvidia": 1, "card": 1, "render": 1}:
        raise RuntimeError(f"Unexpected CDI device nodes for {bdf}")

    hook_count = 0
    for hook in container.get("hooks", []):
        arguments = hook.get("args") if isinstance(hook, dict) else None
        if not isinstance(arguments, list):
            continue
        for index, value in enumerate(arguments):
            if not isinstance(value, str):
                continue
            if re.fullmatch(r"GPU-[0-9a-fA-F-]{36}", value):
                arguments[index] = uuid
                continue
            match = re.fullmatch(
                r"\.\./(card\d+|renderD\d+)::/dev/dri/by-path/pci-[0-9a-fA-F:.]+-(card|render)",
                value,
            )
            if match:
                kind = match[2]
                target, _, _ = identity["dri"][kind]
                arguments[index] = (
                    f"../{target}::/dev/dri/by-path/pci-{bdf}-{kind}"
                )
                hook_count += 1
    if hook_count != 2:
        raise RuntimeError(f"Unexpected CDI link hooks for {bdf}")
    return document


def cdi_matches(text, bdf, uuid):
    document = yaml.safe_load(text)
    patched = patch_cdi_document(deepcopy(document), bdf, uuid)
    return document == patched, yaml.safe_dump(patched, sort_keys=False, width=4096)


def updated_spec(text, bdf, uuid):
    _, dumped = cdi_matches(text, bdf, uuid)
    return dumped


def refresh_generated_entry(bdf, uuid):
    spec = Path("/run/cdi/nvidia.yaml")
    if not spec.exists():
        return
    metadata = spec.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid or metadata.st_mode & 0o022:
        raise RuntimeError("Unexpected NVIDIA runtime CDI specification ownership")

    original = spec.read_text()
    candidates = [original]
    static = Path("/etc/cdi/nvidia.yaml")
    if static.is_file():
        candidates.append(static.read_text())
    candidates.extend(path.read_text() for path in sorted(
        spec.parent.glob("nvidia.yaml.backup-*"), reverse=True,
    ))
    source = None
    try:
        for possible in candidates:
            try:
                mapped, candidate = cdi_matches(possible, bdf, uuid)
            except RuntimeError:
                continue
            source = possible
            break
        else:
            raise RuntimeError(f"No recoverable CDI specification for {uuid}")
    except yaml.YAMLError:
        raise RuntimeError("Invalid generated CDI specification") from None
    if source == original and mapped:
        return
    if spec.read_text() != original:
        raise RuntimeError("NVIDIA refreshed its CDI specification concurrently")
    backup = spec.with_suffix(f".backup-{time.time_ns()}")
    with backup.open("x") as stream:
        stream.write(original)
    with NamedTemporaryFile(mode="w", dir=spec.parent, prefix=".pcg-cdi-", delete=False) as pending:
        pending.write(candidate)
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
        cid = output("docker", "inspect", "-f", "{{.Id}}", container)
        if not re.fullmatch(r"[0-9a-f]{64}", cid):
            raise RuntimeError("Unexpected container ID")
        spec = Path(f"/etc/cdi/D.{cid}.yaml")
        if spec.exists() or spec.is_symlink():
            metadata = spec.lstat()
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022:
                raise RuntimeError(f"Unexpected CDI file ownership or permissions: {spec}")
            original = spec.read_text()
            updated = updated_spec(original, bdf, uuid)
            if original != updated:
                backup = spec.with_suffix(f".backup-{time.time_ns()}")
                with backup.open("x") as file:
                    file.write(original)
                with NamedTemporaryFile(mode="w", dir=spec.parent, prefix=".rig4-pearl-", delete=False) as temp:
                    temp.write(updated)
                    os.fchmod(temp.fileno(), stat.S_IMODE(metadata.st_mode))
                    temp.flush()
                    os.fsync(temp.fileno())
                os.replace(temp.name, spec)
                print(f"{container}: refreshed CDI mapping; backup {backup}", flush=True)
        refresh_generated_entry(bdf, uuid)
        if entry["State"]["Running"]:
            visible = container_gpu(container)
            if visible == uuid:
                print(f"{container}: running on its assigned GPU", flush=True)
                continue
            if visible not in {device.uuid for device in slots.values()}:
                raise RuntimeError(f"{container}: unexpected visible GPU")
            subprocess.run(["docker", "stop", "-t", "10", container], check=True, timeout=20)
        if output("docker", "inspect", "-f", "{{.State.Running}}", container) == "false":
            start_container(container)
        if container_gpu(container) != uuid:
            subprocess.run(["docker", "stop", "-t", "10", container], check=True, timeout=20)
            raise RuntimeError(f"{container} did not see exclusively its assigned GPU")


if __name__ == "__main__":
    main()
