"""Bridge the isolated WHIP sender to one authenticated signaling generation."""
from contextlib import ExitStack
from dataclasses import dataclass
from threading import Event, Lock
from uuid import UUID
from time import monotonic

import windows_pilot_signaling as signaling


@dataclass(frozen=True)
class PilotGeneration:
    account_id: int
    session_id: UUID
    generation: int
    peer_ipv4: str
    relay: bool = False
    direct_peer_ipv4: str | None = None
    lan: bool = False


class PilotController:
    def __init__(self, db, job, permit_media):
        self.db = db
        self.job = job
        self.permit_media = permit_media
        self.closed = Event()
        self.media = ExitStack()
        self.media_lock = Lock()
        self.startup_since = None

    def current(self):
        job = self.job
        with self.db() as conn:
            row = signaling.active(conn, job.account_id, job.session_id)
            if row is not None and row["generation"] == job.generation:
                return row
        return None

    def exchange(self, offer, timeout=40):
        job = self.job
        with self.db() as conn:
            signaling.offer(conn, job.account_id, job.session_id, job.generation, offer)
        if self.startup_since is not None:
            print(f"QA_STARTUP offer-published {1000 * (monotonic() - self.startup_since):.1f}", flush=True)
        deadline = monotonic() + timeout
        while not self.closed.is_set() and monotonic() < deadline:
            row = self.current()
            if row is None:
                raise signaling.SignalingConflict("Sesiunea pilot a fost revocată.")
            if row["answer"]:
                peer, port = signaling.media_endpoint(row["answer"], job.peer_ipv4, relay=job.relay,
                                                      direct_peer=job.direct_peer_ipv4, lan=job.lan)
                with self.db() as conn:
                    active = signaling.active(conn, job.account_id, job.session_id)
                    if (active is None or active["generation"] != job.generation or
                            active["answer"] != row["answer"]):
                        raise signaling.SignalingConflict("Răspunsul SDP nu mai este activ.")
                    with self.media_lock:
                        if self.closed.is_set():
                            raise signaling.SignalingConflict("Sesiunea pilot a fost revocată.")
                        self.media.enter_context(self.permit_media(peer, port))
                if self.startup_since is not None:
                    print(f"QA_STARTUP media-authorized {1000 * (monotonic() - self.startup_since):.1f}", flush=True)
                return row["answer"]
            self.closed.wait(.2)
        raise TimeoutError("Browserul nu a răspuns la oferta pilot.")

    def monitor(self, sender_alive=lambda: True):
        """Drop the temporary allowance if the browser revokes or restarts."""
        try:
            while not self.closed.wait(.25) and sender_alive() and self.current() is not None:
                pass
        finally:
            self.close()

    def close(self):
        self.closed.set()
        with self.media_lock:
            self.media.close()
