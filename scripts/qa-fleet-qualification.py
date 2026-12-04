"""Produce expiring fleet QA evidence and optionally store it in a QA database."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

from staging_topology import RIG_SLOTS


HOST_CHECKS = {"timing", "scheduling", "pcie", "gpu_inventory"}
GPU_CHECKS = {"vfio", "nvenc", "native_frametime", "rtp_cadence", "udp_egress",
              "webrtc", "input", "audio", "reconnect", "cleanup"}
MAX_AGE = timedelta(days=7)
LAUNCH_RIGS = ("rig1", "rig2", "rig3")
LAUNCH_GPU_CHECKS = GPU_CHECKS | {"playback", "mouse", "keyboard", "gamepad", "fullscreen", "pointer_lock", "port"}
CONCURRENT_CHECKS = {"cpu", "ram", "gpu_isolation", "pcie", "network",
                     "frame_pacing", "ports", "parallel_boot", "parallel_cleanup"}


def classify(evidence, needed):
    if evidence.get("quarantine") is True:
        return "QUARANTINED"
    checks = evidence.get("checks", {})
    if any(checks.get(check) == "FAIL" for check in needed):
        return "DEGRADED"
    if all(checks.get(check) == "PASS" for check in needed):
        return "HEALTHY"
    return "UNTESTED"


def records(evidence, now):
    for rig, slots in RIG_SLOTS.items():
        for device, needed in [("host", HOST_CHECKS), *((slot.uuid, GPU_CHECKS) for slot in slots.values())]:
            item = evidence.get(rig, {}).get(device, {})
            observed = datetime.fromisoformat(item["at"]) if "at" in item else now
            if observed.tzinfo is None or observed > now:
                raise ValueError("Evidence timestamp must be in the past and timezone-aware")
            valid_until = observed + MAX_AGE
            state = classify(item, needed) if valid_until > now else "UNTESTED"
            yield dict(rig=rig, device=device, state=state, measured_at=observed,
                       valid_until=valid_until, evidence=item.get("reference", "No current qualification"))


def launch_report(evidence, now):
    """Absent or expired evidence leaves the corresponding launch capacity at zero."""
    def current(item, checks):
        if not item.get("at"):
            return False
        measured = datetime.fromisoformat(item["at"])
        return (measured.tzinfo is not None and measured <= now < measured + MAX_AGE
                and classify(item, checks) == "HEALTHY")

    report = {}
    for rig in LAUNCH_RIGS:
        data = evidence.get(rig, {})
        healthy = current(data.get("host", {}), HOST_CHECKS)
        qualified = [slot.uuid for slot in RIG_SLOTS[rig].values()
                     if healthy and current(data.get(slot.uuid, {}), LAUNCH_GPU_CHECKS)]
        capacity = 0
        for count in range(1, len(qualified) + 1):
            step = data.get("concurrent", {}).get(str(count), {})
            devices = step.get("devices", [])
            if (len(set(devices)) != count or not set(devices) <= set(qualified)
                    or not current(step, CONCURRENT_CHECKS)):
                break
            capacity = count
        report[rig] = {"qualified_devices": qualified, "validated_capacity": capacity}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--store-qa", action="store_true")
    mode.add_argument("--launch-report", action="store_true")
    args = parser.parse_args()
    if args.store_qa:
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        dsn = os.environ["PCG_FLEET_QA_DATABASE_URL"]
        target = conninfo_to_dict(dsn)
        if target.get("dbname") != "pcg_fleet_qa":
            parser.error("The destination database must be named pcg_fleet_qa")
    evidence = json.loads(args.evidence.read_text())
    now = datetime.now(timezone.utc)
    if args.launch_report:
        print(json.dumps(launch_report(evidence, now), indent=2))
        return
    data = list(records(evidence, now))
    if args.store_qa:
        # Refresh only measurements present in this job. An omitted GPU's
        # previous record ages out naturally instead of being overwritten.
        measured = [row for row in data if row["device"] in evidence.get(row["rig"], {})]
        with psycopg.connect(dsn) as conn, conn.cursor() as cursor:
            cursor.executemany("""INSERT INTO qa_fleet_health
              (rig,device,state,evidence,measured_at,valid_until)
              VALUES (%(rig)s,%(device)s,%(state)s,%(evidence)s,%(measured_at)s,%(valid_until)s)
              ON CONFLICT (rig,device) DO UPDATE SET state=excluded.state, evidence=excluded.evidence,
              measured_at=excluded.measured_at, valid_until=excluded.valid_until
              WHERE excluded.measured_at>=qa_fleet_health.measured_at""", measured)
    print(json.dumps(data, default=str, indent=2))


if __name__ == "__main__":
    main()
