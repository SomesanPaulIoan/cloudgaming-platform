"""Summarize completed runs without pooling percentile samples across sessions."""
import argparse
from collections import Counter
from pathlib import Path
import json
import re
import subprocess
import sys

EXPECTED = ("original", "bridge", "rust")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    parser.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args()
    runs = []
    used = set()
    compare = Path(__file__).with_name("qa-gaming-results.py")
    for log in sorted(args.matrix.glob("*.log")):
        match = re.fullmatch(r"(\d+)-(original|bridge|rust)\.log", log.name)
        if not match:
            continue
        contents = log.read_text()
        if "QA cleanup COMPLETED" not in contents:
            continue
        found = re.findall(r"^Output directory: (.+)$", contents, re.M)
        if len(found) != 1:
            raise ValueError(f"{log.name}: expected one isolated session")
        directory = Path(found[0]).resolve()
        if directory in used:
            raise ValueError(f"{log.name}: duplicate benchmark capture")
        used.add(directory)
        variant = match[2]
        if variant == "rust":
            exe = (directory / "guest-engine.txt").read_text().strip()
            if exe != "/opt/pcg-selkies-rust/opt/selkies/bin/selkies":
                raise ValueError(f"{log.name}: wrong native engine")
        else:
            sender = json.loads((directory / "50ms-15-sender-summary.txt").read_text())
            if sender["bridgePreservesPendingReference"] is not (variant == "bridge"):
                raise ValueError(f"{log.name}: wrong Python bridge")
            if sender["pacerCreditRefresh"]:
                raise ValueError(f"{log.name}: unexpected pacer variant")
        summary = json.loads(subprocess.check_output([sys.executable, str(compare), str(directory)]))
        result = summary["50ms-15"]
        if (result["screening"] or result["seconds"] < 600 or result["qa"]["scene"] != "video"
                or result["qa"]["hardware"] != {"vcpus": 8, "ramMiB": 16384}
                or result["gpu"] != ["NVIDIA GeForce RTX 5080"]
                or result["sentBitrateTarget"] != [15000] or result["bufferTargetMs"] != [50]
                or result["resolution"] != ["1920×1080"]
                or {label.split(" / ")[0].lower() for label in result["codec"]} != {"video/h264"}
                or result["qa"]["network"] != "natural"
                or result.get("guestResources", {}).get("samples", 0) < 100
                or (result.get("guestResources", {}).get("encoderBusyPercent") or {}).get("p99", 0) <= 0):
            raise ValueError(f"{log.name}: unexpected starting configuration")
        runs.append({"run": int(match[1]), "variant": variant, "directory": str(directory), **result})
    counts = Counter(row["variant"] for row in runs)
    if not args.allow_partial and any(counts[variant] != 3 for variant in EXPECTED):
        parser.error(f"Three qualified independent sessions required per variant. Completed: {dict(counts)}")
    print(json.dumps({"completed": dict(counts), "runs": runs}, indent=2))


if __name__ == "__main__":
    main()
