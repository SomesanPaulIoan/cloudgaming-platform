"""Collect only native GTA QA frame timings from the disposable guest."""
import base64
import json
import os
from pathlib import Path
from math import ceil
from statistics import mean
import subprocess
import time

import psycopg

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime"
DEST = RUNTIME / "owner-gta-qa"
DSN = f"dbname=postgres host={RUNTIME}/socket port=55432 connect_timeout=4"
OWNER = "paul.somesan02@gmail.com"
GUEST = """
import csv, json, math, pathlib, re, subprocess, sys, time
base = pathlib.Path('/dev/shm/pcg-gta-native')
offsets = json.loads(sys.argv[1])
for p in sorted(base.glob('*.csv'))[-6:]:
    if not re.fullmatch(r'GTA5(?:_Enhanced)?(?:\\.exe)?_\\d{4}-\\d{2}-\\d{2}_\\d{2}-\\d{2}-\\d{2}\\.csv', p.name, re.I):
        continue
    start = offsets.get(p.name, 0)
    frames = []
    render = None
    with p.open() as f:
        f.seek(start)
        for _ in range(950):
            pos = f.tell()
            line = f.readline(4096)
            if not line.endswith('\\n'):
                f.seek(pos)
                break
            row = next(csv.reader([line]))
            try:
                frame, elapsed = float(row[1]), int(row[-1])
            except (ValueError, IndexError):
                continue
            if math.isfinite(frame) and frame > 0 and elapsed >= 0:
                frames.append([elapsed, frame])
                if len(row) == 12:
                    try:
                        render = dict(zip(('cpuPercent','gpuPercent','vramGiB','ramGiB'),
                                          (float(row[i]) for i in (2,3,8,10))))
                    except ValueError:
                        pass
        if f.tell() != start:
            cores = {row[0]: [int(n) for n in row[1:9]]
                     for line in pathlib.Path('/proc/stat').read_text().splitlines()
                     if (row := line.split()) and re.fullmatch(r'cpu[0-9]+', row[0])}
            disks = {row[2]: [int(row[i]) for i in (3,6,7,10)]
                     for line in pathlib.Path('/proc/diskstats').read_text().splitlines()
                     if len(row := line.split()) > 10 and re.fullmatch(r'(vd[a-z]+|sd[a-z]+|nvme[0-9]+n[0-9]+)',row[2])}
            scheduling = {}
            for proc in pathlib.Path('/proc').iterdir():
                if not proc.name.isdigit():
                    continue
                try:
                    if not re.fullmatch(r'GTA5(?:_Enhanced)?(?:\\.exe)?', (proc/'comm').read_text().strip(), re.I):
                        continue
                    for thread in (proc/'task').iterdir():
                        try:
                            fields = (thread/'schedstat').read_text().split()
                            scheduling[thread.name] = [int(x) for x in fields[:3]]
                        except OSError:
                            pass
                except OSError:
                    pass
            latest = p.stat()
            print(json.dumps(dict(log=p.name, nextOffset=f.tell(), frames=frames,
                caughtUp=f.tell()+4096 >= latest.st_size, newestWriteAt=latest.st_mtime,
                resources=dict(at=time.time(), render=render, coreTicks=cores, diskCounters=disks, gameSchedstat=scheduling),
                birthTime=subprocess.check_output(['stat','-c','%w','--',str(p)],text=True).strip()), separators=(',',':')))
            break
"""
HOST = """
import base64,json,socket,sys,time
def q(name, args):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(3)
        s.connect('/var/lib/pcg-vm/' + sys.argv[1] + '/qemu/agent.sock')
        s.sendall((json.dumps(dict(execute=name,arguments=args))+'\\n').encode())
        return json.loads(s.makefile().readline())['return']
result=q('guest-exec',{'path':'/usr/sbin/runuser','arg':['-u','gaming','--','/usr/bin/python3','-c',sys.argv[2],sys.argv[3]],'capture-output':True})
for _ in range(10):
    time.sleep(.1)
    data=q('guest-exec-status',{'pid':result['pid']})
    if data.get('exited'):
        if data['exitcode'] or data.get('out-truncated'):
            raise SystemExit(2)
        sys.stdout.buffer.write(base64.b64decode(data.get('out-data','')))
        break
"""


def collect(session, offsets):
    result = subprocess.run(["sudo", "-n", "/usr/bin/python3", "-c", HOST, str(session), GUEST,
                             json.dumps(offsets)], capture_output=True, timeout=9, check=True)
    for line in result.stdout.splitlines():
        batch = json.loads(line)
        with (DEST / f"{session}-native.jsonl").open("a") as out:
            out.write(json.dumps(batch, separators=(",", ":")) + "\n")
        offsets[batch["log"]] = batch["nextOffset"]
        if not batch["caughtUp"] or batch["resources"]["at"] - batch["newestWriteAt"] > 12:
            continue
        if frames := sorted(frame[1] for frame in batch["frames"]):
            summary = {
                "capturedAtEpoch": min(batch["resources"]["at"], batch["newestWriteAt"]),
                "frames": len(frames),
                "fps": round(1000 / mean(frames), 2),
                "p50Ms": frames[ceil(len(frames) * .50) - 1],
                "p999Ms": frames[ceil(len(frames) * .999) - 1],
                "over33ms": sum(x > 33 for x in frames),
                "over50ms": sum(x > 50 for x in frames),
                "over100ms": sum(x > 100 for x in frames),
                "p95Ms": frames[ceil(len(frames) * .95) - 1],
                "p99Ms": frames[ceil(len(frames) * .99) - 1],
                "maxMs": frames[-1],
            }
            target = DEST / f"{session}-summary.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(json.dumps(summary))
            temporary.replace(target)


def previous_offsets(session):
    path = DEST / f"{session}-native.jsonl"
    offsets = {}
    if path.is_file():
        with path.open() as stream:
            for line in stream:
                if line.endswith("\n"):
                    row = json.loads(line)
                    offsets[row["log"]] = row["nextOffset"]
    return offsets


def main():
    os.umask(0o077)
    cursors = {}
    while (RUNTIME / "qa-owner-gta-native").exists():
        with psycopg.connect(DSN) as conn:
            sessions = conn.execute("""SELECT s.id FROM sessions s JOIN accounts a ON a.id=s.account_id
                WHERE s.rig='rig2' AND s.game_app_id IN (271590,3240220) AND s.qa_entitlement_account=a.id
                AND a.admin AND lower(a.email)=%s AND s.state='READY'""", (OWNER,)).fetchall()
        for (session,) in sessions:
            try:
                if session not in cursors:
                    cursors[session] = previous_offsets(session)
                collect(session, cursors[session])
            except (subprocess.SubprocessError, ValueError, OSError):
                continue
        time.sleep(10)


if __name__ == "__main__":
    main()
