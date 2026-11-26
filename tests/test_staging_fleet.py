import asyncio
from dataclasses import dataclass
from threading import Barrier, Event, Lock
import unittest
from unittest.mock import patch
from uuid import uuid4

from staging_fleet import StagingFleet


@dataclass(frozen=True)
class Request:
    session: object


class Worker:
    def __init__(self, capacity):
        self.leases = self
        self.results = {}
        self.lock = Lock()
        self.barrier = Barrier(capacity, timeout=5)

    def active(self):
        with self.lock:
            return list(self.results.values())

    def start(self, request, *, seed):
        self.barrier.wait()
        token = uuid4()
        with self.lock:
            self.results[request.session] = (request, token, "running")
        return token

    def stop(self, session, token):
        with self.lock:
            if self.results[session][1] != token:
                raise ValueError("Lease mismatch")
            self.results.pop(session)
        return True


class FleetTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_caller_keeps_capacity_until_worker_finishes(self):
        worker = Worker(1)
        fleet = StagingFleet(worker, 1)
        entered, release = Event(), Event()
        start = worker.start

        def slow_start(request, *, seed):
            entered.set()
            if not release.wait(timeout=5):
                raise TimeoutError("Test did not release the worker")
            return start(request, seed=seed)

        request = Request(uuid4())
        with patch.object(worker, "start", side_effect=slow_start):
            caller = asyncio.create_task(fleet.start(request, None))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 5))
                caller.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await caller
                task = fleet.tasks[request.session][2]
                with self.assertRaisesRegex(RuntimeError, "capacity"):
                    await fleet.start(Request(uuid4()), None)
            finally:
                release.set()
            token = await task
        self.assertNotIn(request.session, fleet.tasks)
        self.assertEqual(worker.active(), [(request, token, "running")])

    async def test_pending_start_remains_counted_if_it_finishes_during_snapshot(self):
        worker = Worker(1)
        fleet = StagingFleet(worker, 1)
        first = Request(uuid4())
        release_start = asyncio.Event()
        start_entered = asyncio.Event()
        to_thread = asyncio.to_thread

        async def coordinated(fn, *args, **kwargs):
            if fn == worker.start and args[0] == first:
                start_entered.set()
                await release_start.wait()
            if fn == worker.active and start_entered.is_set():
                snapshot = worker.active()
                release_start.set()
                await fleet.tasks[first.session][2]
                return snapshot
            return await to_thread(fn, *args, **kwargs)

        with patch("staging_fleet.asyncio.to_thread", side_effect=coordinated):
            starting = asyncio.create_task(fleet.start(first, None))
            await asyncio.wait_for(start_entered.wait(), timeout=5)
            with self.assertRaisesRegex(RuntimeError, "capacity"):
                await fleet.start(Request(uuid4()), None)
            token = await starting
        self.assertEqual(worker.active(), [(first, token, "running")])

    async def test_two_through_five_parallel_starts_and_independent_stop(self):
        for capacity in range(2, 6):
            with self.subTest(capacity=capacity):
                worker = Worker(capacity)
                fleet = StagingFleet(worker, capacity)
                requests = [Request(uuid4()) for _ in range(capacity)]
                tokens = await asyncio.gather(*(fleet.start(req, None) for req in requests))
                with self.assertRaisesRegex(RuntimeError, "capacity"):
                    await StagingFleet(worker, capacity).start(Request(uuid4()), None)
                await fleet.stop(requests[1].session, tokens[1])
                survivors = {req.session: token for req, token in zip(requests, tokens) if req != requests[1]}
                self.assertEqual({req.session: token for req, token, _ in worker.active()}, survivors)
                worker.barrier = Barrier(1, timeout=5)
                replacement = Request(uuid4())
                restarted = StagingFleet(worker, capacity)
                replacement_token = await restarted.start(replacement, None)
                self.assertEqual({req.session: token for req, token, _ in worker.active()},
                                 {**survivors, replacement.session: replacement_token})
