"""Read the completed QA input counters through the existing private guest agent."""
from contextlib import closing
import json
from pathlib import Path
import re
from runpy import run_path


def main():
    probe = run_path(str(Path(__file__).with_name("windows-seat-probe.py")))
    with closing(probe["channel"]()) as session:
        receipt = probe["read_guest_file"](
            next(session), r"C:\Users\pcgqa\AppData\Local\Temp\cloudgaming-qa-input-status.txt",
            max_chunks=2, chunk_size=4096,
        ).strip()
    if not receipt.startswith("RELEASED "):
        raise SystemExit("No completed Windows input receipt")
    counters = {name: int(value) for name, value in re.findall(r"([A-Za-z]+)=([0-9]+)(?=\s|$)", receipt)}
    print(json.dumps(counters))


if __name__ == "__main__":
    main()
