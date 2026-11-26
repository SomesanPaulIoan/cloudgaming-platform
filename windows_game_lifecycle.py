"""Windows QA job policy. Existing GPU leases remain the authority for cleanup."""
from dataclasses import dataclass
from datetime import datetime, timedelta


# State dwell limits are independent of an already-running game's time budget.
TIMEOUTS = {
    "REQUESTED": 30, "ALLOCATING_GPU": 60, "PREPARING_INSTANCE": 90, "BOOTING": 180,
    "PREPARING_GAME": 120, "AUTH_REQUIRED": 300, "LAUNCHING_GAME": 180,
    "CONNECTING_STREAM": 60, "READY": 45, "RECONNECTING": 90, "STOPPING": 45,
    "SAVING": 60, "CLEANUP": 120,
}

NEXT = {
    "REQUESTED": {"ALLOCATING_GPU"}, "ALLOCATING_GPU": {"PREPARING_INSTANCE"},
    "PREPARING_INSTANCE": {"BOOTING"}, "BOOTING": {"PREPARING_GAME"},
    "PREPARING_GAME": {"AUTH_REQUIRED", "LAUNCHING_GAME"},
    "AUTH_REQUIRED": {"LAUNCHING_GAME"}, "LAUNCHING_GAME": {"AUTH_REQUIRED", "CONNECTING_STREAM"},
    "CONNECTING_STREAM": {"READY"}, "READY": {"PLAYING", "RECONNECTING"},
    "PLAYING": {"RECONNECTING", "LAUNCHING_GAME"},
    "RECONNECTING": {"PLAYING"}, "STOPPING": {"SAVING", "CLEANUP"},
    "SAVING": {"CLEANUP"}, "CLEANUP": {"COMPLETED", "FAILED"},
}


@dataclass(frozen=True)
class Job:
    state: str
    entered_at: datetime
    failed: bool = False


def advance(job, target, now, *, media_verified=False, lease_released=False, failed=False):
    if job.state == target:
        return job
    if target == "STOPPING" and job.state in NEXT.keys() - {"STOPPING", "SAVING", "CLEANUP"}:
        return Job(target, now, failed or job.failed)
    if target not in NEXT.get(job.state, ()):
        raise ValueError("Invalid Windows job transition")
    if target in {"READY", "PLAYING"} and not media_verified:
        raise ValueError("Verified game media required")
    if job.state == "CLEANUP" and (not lease_released or (job.failed and target != "FAILED")):
        raise ValueError("Terminal state requires confirmed lease cleanup")
    return Job(target, now, failed or job.failed)


def timeout_action(job, now):
    seconds = TIMEOUTS.get(job.state)
    if seconds is None or now < job.entered_at + timedelta(seconds=seconds):
        return None
    if job.state in {"STOPPING", "SAVING", "CLEANUP"}:
        return "reconcile_lease"
    return "stop_failed"
