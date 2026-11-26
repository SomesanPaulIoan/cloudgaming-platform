"""Evidence gates and fencing for an isolated Windows seat."""
from dataclasses import dataclass, replace
from uuid import UUID


@dataclass(frozen=True)
class Seat:
    mode: str = "COLD_READY"
    revision: int = 0
    owner: UUID | None = None


@dataclass(frozen=True)
class Evidence:
    vfio_owned: bool = False
    vfio_released: bool = False
    pool_accepted: bool = False
    host_mining_accepted: bool = False
    miner_stopped: bool = False
    restart_disabled: bool = False
    gpu_idle: bool = False
    isolated_profile: bool = False
    usable_stream: bool = False
    stream_revoked: bool = False
    game_stopped: bool = False
    saves_checkpointed: bool = False
    private_state_discarded: bool = False


def transition(seat, target, expected_revision, *, owner=None, evidence=Evidence()):
    if type(expected_revision) is not int or expected_revision != seat.revision:
        raise ValueError("Stale seat command")
    if owner is not None and not isinstance(owner, UUID):
        raise ValueError("Invalid session owner")
    if seat.mode == target and owner == seat.owner:
        return seat
    if target == "FAILED" and owner == seat.owner:
        # Keep ownership until verified recovery.
        return replace(seat, mode=target, revision=seat.revision + 1)
    e = evidence
    next_owner = seat.owner
    if target == "MAINTENANCE" and seat.mode in {"COLD_READY","IDLE_MINING","FAILED"} and seat.owner is None:
        if owner is not None:
            raise ValueError("Maintenance is not a gaming session")
    elif target == "IDLE_MINING" and seat.mode in {"MAINTENANCE","CLEANUP"}:
        if owner != seat.owner or not (e.vfio_owned and e.pool_accepted):
            raise ValueError("A fresh pool acknowledgement and owned GPU are required")
        if seat.mode == "CLEANUP" and not (e.stream_revoked and e.game_stopped
                                         and e.saves_checkpointed and e.private_state_discarded):
            raise ValueError("The outgoing session has not been cleaned")
        next_owner = None
    elif target == "PREPARING_GAME" and seat.mode == "IDLE_MINING":
        if owner is None or not e.vfio_owned:
            raise ValueError("A scheduler lease on the attached GPU is required")
        next_owner = owner
    elif target == "GAMING" and seat.mode == "PREPARING_GAME":
        if owner != seat.owner or not (e.vfio_owned and e.miner_stopped and e.restart_disabled
                                       and e.gpu_idle and e.isolated_profile and e.usable_stream):
            raise ValueError("A verified isolated stream and quiesced GPU are required")
    elif target == "CLEANUP" and seat.mode in {"PREPARING_GAME","GAMING","FAILED"}:
        if owner is None or owner != seat.owner:
            raise ValueError("Only the owned session can be cleaned")
    elif target == "COLD_READY" and seat.mode in {"MAINTENANCE","FAILED","CLEANUP"}:
        if owner != seat.owner or not (e.vfio_released and e.host_mining_accepted):
            raise ValueError("Host GPU and mining recovery must be verified")
        if seat.owner and not (e.stream_revoked and e.game_stopped
                               and e.saves_checkpointed and e.private_state_discarded):
            raise ValueError("The outgoing session has not been cleaned")
        next_owner = None
    else:
        raise ValueError("Invalid seat transition")
    return Seat(target, seat.revision + 1, next_owner)


def persist_transition(conn, rig, slot, target, revision, *, owner=None, evidence=Evidence()):
    """Compare-and-swap under the same DB transaction as the QA event."""
    row = conn.execute("""SELECT mode,revision,session_owner FROM v2_windows_seats
        WHERE rig=%s AND slot=%s FOR UPDATE""",(rig,slot)).fetchone()
    if not row:
        raise ValueError("Unknown QA seat")
    current = Seat(row["mode"],row["revision"],row["session_owner"])
    desired = transition(current,target,revision,owner=owner,evidence=evidence)
    if desired is current:
        return desired
    conn.execute("""UPDATE v2_windows_seats SET mode=%s,revision=%s,session_owner=%s,changed_at=now()
        WHERE rig=%s AND slot=%s""",(desired.mode,desired.revision,desired.owner,rig,slot))
    conn.execute("""INSERT INTO v2_windows_seat_events (rig,slot,revision,from_mode,to_mode,session_owner)
        VALUES (%s,%s,%s,%s,%s,%s)""",(rig,slot,desired.revision,current.mode,desired.mode,owner))
    return desired
