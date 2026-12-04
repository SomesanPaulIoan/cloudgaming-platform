"""Summarize local QA MangoHud frame logs while excluding title/launcher metadata."""
import argparse
import csv
import json
import math
import re
from pathlib import Path


def summarize(path):
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Frame log exceeds the QA limit")
    frame_times = []
    start = end = None
    with path.open(newline="") as data:
        rows = csv.reader(data)
        fields = next((row for row in rows if {"fps", "frametime", "elapsed"} <= set(row)), None)
        if fields is None:
            raise ValueError("Unsupported frame log")
        ms_index, ns_index = fields.index("frametime"), fields.index("elapsed")
        for row in rows:
            try:
                elapsed, frametime = int(row[ns_index]), float(row[ms_index])
            except (ValueError, IndexError):
                continue
            if elapsed < 0 or (end is not None and elapsed <= end) or not math.isfinite(frametime) or frametime <= 0:
                continue
            if start is None:
                start = elapsed
            end = elapsed
            frame_times.append(frametime)
    if len(frame_times) < 2:
        raise ValueError("The game did not produce a native frame series")
    frame_times.sort()
    return {"frames": len(frame_times), "seconds": round((end - start) / 1e9, 3),
            "fpsFromFrames": round((len(frame_times) - 1) * 1e9 / (end - start), 3),
            "frametimeMs": {str(p): frame_times[math.ceil(len(frame_times)*p/100)-1]
                            for p in (50, 95, 99, 99.9, 100)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--vulkan-smoke", action="store_true")
    args = parser.parse_args()
    title = r"vkcube(?:-wayland)?" if args.vulkan_smoke else r"GTA5(?:_Enhanced)?(?:\.exe)?"
    if not (args.vulkan_smoke and args.log.name == "vulkan-frame-log.csv") and not re.fullmatch(title + r"_[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2}\.csv",
                        args.log.name, re.IGNORECASE):
        parser.error("Expected a game-process frame log, not a launcher or summary")
    print(json.dumps(summarize(args.log)))


if __name__ == "__main__":
    main()
