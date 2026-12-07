"""Generate one permanent warm Windows configuration for every Rig 2 GPU."""

from argparse import ArgumentParser
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import NAMESPACE_URL, UUID, uuid5


MINER_BINARY = "/opt/cloudgaming-v2-permanent-c3x6v3g7/validated-pearl.exe"
SLOTS = (
    ("01", "0000:01:00.0", "pcg-windows-catalog", "01"),
    ("81", "0000:81:00.0", "pcg-windows-catalog-81", "81"),
    ("82", "0000:82:00.0", "pcg-windows-catalog-82", "82"),
    ("c1", "0000:c1:00.0", "pcg-windows-catalog-c1", "c1"),
    ("c2", "0000:c2:00.0", "pcg-windows-catalog-warmc2", "c2"),
)
C2_MACHINE = UUID("d4d38f21-79d0-59b7-8983-d7d2b3e6aa95")


def machine_identity(bdf):
    if bdf == "0000:c2:00.0":
        return C2_MACHINE
    return uuid5(NAMESPACE_URL, f"https://cloudgaming.ro/warm-machine/rig2/{bdf}")


def warm_configuration(base):
    bdf = base["bdf"]
    if base.get("rig") != "rig2":
        raise RuntimeError("Expected a Rig 2 Windows catalog configuration")
    if base.get("readonly_library") is not True or base.get("audio") is not True:
        raise RuntimeError("Warm Windows requires the qualified read-only library and audio")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", base.get("token", "")):
        raise RuntimeError("The Windows worker token is invalid")
    if set(base.get("cs2", {})) != {
            "library", "library_sha256", "build", "executable_sha256"}:
        raise RuntimeError("The warm configuration requires the verified CS2 image")
    slot = Path(base["workspace"]).name.removeprefix("slot-")
    if slot != bdf[5:7]:
        raise RuntimeError("The workspace and GPU identities differ")
    if bdf != "0000:01:00.0" and base.get("qualified") is not True:
        raise RuntimeError("The warm GPU slot is not qualified")

    configuration = dict(base)
    configuration["host_mining_between_leases"] = True
    configuration["evaluation_required"] = False
    if "virtual_display" in base:
        configuration["portable_login_reboot"] = True
    configuration["permanent"] = {
        "machine": str(machine_identity(bdf)),
        "idle_user": "pcg-idle",
        "miner_binary": MINER_BINARY,
        "miner_config": f"/opt/cloudgaming-warm-miner/{bdf[5:7]}.json",
    }
    if bdf == "0000:01:00.0":
        configuration["virtual_display"] = {
            "driver": "/opt/cloudgaming-windows-all-current/"
                      "guest/windows/assets/vdd-26.12.3-driver.zip",
            "width": 2560,
            "height": 1440,
        }
        configuration["gta_video_kbps"] = 25000
    return configuration


def write_private_json(path, value):
    metadata = path.parent.stat()
    if not path.parent.is_dir() or metadata.st_mode & 0o022:
        raise RuntimeError("The configuration directory is not protected")
    with tempfile.NamedTemporaryFile(
            mode="w", dir=path.parent, prefix=f".{path.name}.", delete=False) as pending:
        json.dump(value, pending, indent=2, sort_keys=True)
        pending.write("\n")
        pending.flush()
        os.fchmod(pending.fileno(), 0o600)
        os.fsync(pending.fileno())
    try:
        os.replace(pending.name, path)
    except BaseException:
        Path(pending.name).unlink(missing_ok=True)
        raise


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("/etc"))
    parser.add_argument("--output-dir", type=Path, default=Path("/etc"))
    parser.add_argument("--apply", action="store_true")
    arguments = parser.parse_args()
    if arguments.apply and os.geteuid() != 0:
        raise SystemExit("--apply requires root")
    if not arguments.output_dir.is_dir() or arguments.output_dir.stat().st_mode & 0o022:
        raise SystemExit("The output directory is not protected")

    for label, bdf, base_name, miner_name in SLOTS:
        base_path = arguments.input_dir / f"{base_name}.json"
        if not base_path.is_file():
            raise SystemExit(f"Missing source configuration for slot {label}")
        base = json.loads(base_path.read_text())
        if base.get("bdf") != bdf:
            raise SystemExit(f"Unexpected GPU identity in slot {label}")
        base["workspace"] = f"/var/lib/pcg-windows-catalog/slot-{label}"
        configuration = warm_configuration(base)
        if configuration["permanent"]["miner_config"].endswith(f"/{miner_name}.json") is False:
            raise SystemExit(f"Unexpected miner configuration for slot {label}")
        target = arguments.output_dir / f"pcg-windows-catalog-warm{label}.json"
        if arguments.apply:
            workspace = Path(configuration["workspace"])
            workspace.mkdir(mode=0o750, exist_ok=True)
            workspace.chmod(0o750)
            os.chown(workspace, 0, os.stat("/dev/kvm").st_gid)
            write_private_json(target, configuration)
        print(f"{label} {bdf} {target}")


if __name__ == "__main__":
    main()
