"""Verify the pinned golden artifacts before using them in an isolated QA worker."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def verify(path, digest):
    with path.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    if actual != digest:
        raise SystemExit(f"Checksum mismatch: {path.name}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("image", type=Path)
    p.add_argument("selkies", type=Path)
    p.add_argument("worker_bundle", type=Path)
    args = p.parse_args()
    base = Path(__file__).resolve().parents[1]
    ref = json.loads((base / "deploy/qa/rig2-golden.json").read_text())
    verify(args.image, ref["image"]["sha256"])
    verify(args.selkies, ref["selkies"]["sha256"])
    for name, digest in ref["worker"].items():
        verify(args.worker_bundle / name, digest)
    image = json.loads(subprocess.check_output(
        ["qemu-img", "info", "--output=json", str(args.image.resolve())], timeout=12))
    if (image["format"] != ref["image"]["format"]
            or image["virtual-size"] != ref["image"]["virtual_bytes"]
            or image.get("backing-filename") or image.get("dirty-flag")
            or image.get("format-specific", {}).get("data", {}).get("corrupt")):
        raise SystemExit("Unexpected golden image metadata")
    print(json.dumps(ref["profile"], indent=2))


if __name__ == "__main__":
    main()
