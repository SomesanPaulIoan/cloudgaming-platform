"""Concurrent staging dispatch over a verified per-session launcher."""
import asyncio
from uuid import UUID


class StagingFleet:
    def __init__(self, worker, capacity):
        if type(capacity) is not int or capacity < 1:
            raise ValueError("Expected a positive, certified staging capacity")
        self.worker = worker
        self.capacity = capacity
        self.tasks = {}
        self.lock = asyncio.Lock()

    async def start(self, request, seed):
        async with self.lock:
            existing = self.tasks.get(request.session)
            if existing:
                prior, prior_seed, task = existing
                if prior != request or prior_seed != seed:
                    raise ValueError("Session assignment changed")
            else:
                # The persistent store includes workloads recovered after reboot,
                # plus admissions that have not yet reached the store.
                pending = {
                    session for session, (_, _, task) in self.tasks.items() if not task.done()
                }
                active = await asyncio.to_thread(self.worker.leases.active)
                occupied = {item[0].session for item in active} | pending
                if request.session not in occupied and len(occupied) >= self.capacity:
                    raise RuntimeError("Staging capacity reached")
                task = asyncio.create_task(asyncio.to_thread(self.worker.start, request, seed=seed))
                self.tasks[request.session] = (request, seed, task)
                task.add_done_callback(lambda finished: self._forget_start(request.session, finished))
        return await asyncio.shield(task)

    def _forget_start(self, session, task):
        # The initiating client may have disconnected while the worker ran.
        # Consume the exception even if nobody remains to await the task.
        if not task.cancelled():
            task.exception()
        entry = self.tasks.get(session)
        if entry and entry[2] is task:
            self.tasks.pop(session)

    async def stop(self, session, token):
        if not isinstance(session, UUID):
            raise ValueError("Expected a session UUID")
        async with self.lock:
            entry = self.tasks.get(session)
        if entry:
            await asyncio.shield(asyncio.gather(entry[2], return_exceptions=True))
        return await asyncio.to_thread(self.worker.stop, session, token)
