"""Patch the pinned guest-local Selkies build for one bounded QA trace."""
from pathlib import Path


sender = Path("/opt/selkies/lib/python3.12/site-packages/selkies/webrtc/rtcrtpsender.py")
source = sender.read_text()
anchor = "class RTCRtpSender(AsyncIOEventEmitter):"
before_send = "        self._frame_left = (seq, time.monotonic())"
receive_anchor = "        data = await self.__track.recv()"
before_queue = "                    self.transport.frame_end(last, self._frame_on_wire, last, enc_frame.keyframe,"
ready_anchor = """                if self.__kind == "video" and (
                    self.__force_keyframe_used or enc_frame.keyframe
                ):"""
for marker in (anchor, before_send, before_queue, ready_anchor, receive_anchor):
    if source.count(marker) != 1:
        raise RuntimeError("Unexpected Selkies build for frame trace")
source = source.replace(anchor, '''_pcg_trace_file = None
_pcg_trace_count = 0


def _pcg_trace(stage, capture_ns, fields):
    global _pcg_trace_file, _pcg_trace_count
    # There are at most 420,000 records in this disposable guest.
    if not capture_ns or _pcg_trace_count >= 420000:
        return
    if _pcg_trace_file is None:
        import os
        filename = os.path.join(os.environ["XDG_RUNTIME_DIR"], "pcg-frame-trace.tsv")
        fd = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        _pcg_trace_file = os.fdopen(fd, "w", buffering=16384)
        import gc
        from collections import deque
        loop = asyncio.get_running_loop()
        started = {}
        pauses = deque(maxlen=4096)
        def gc_event(phase, info):
            now = time.monotonic_ns()
            generation = info["generation"]
            if phase == "start":
                started[generation] = now
            elif generation in started:
                duration = now - started.pop(generation)
                if duration >= 1_000_000:
                    pauses.append((now, duration, generation))
        def probe(deadline):
            now = loop.time()
            for _ in range(len(pauses)):
                ended, duration, generation = pauses.popleft()
                _pcg_trace("gc", ended, (duration, generation))
            if now - deadline > 0.005:
                _pcg_trace("loop", time.monotonic_ns(), (int((now - deadline) * 1e9),))
            if _pcg_trace_count < 420000:
                loop.call_at(now + 0.05, probe, now + 0.05)
        gc.callbacks.append(gc_event)
        if os.path.isfile("/run/browser-seed/qa-loop-profile"):
            from functools import partial
            handle_type = asyncio.events.Handle
            original_run = handle_type._run
            def timed_handle(handle):
                wall_start = time.monotonic_ns()
                cpu_start = time.thread_time_ns()
                try:
                    return original_run(handle)
                finally:
                    wall = time.monotonic_ns() - wall_start
                    if wall >= 8_000_000:
                        cpu = time.thread_time_ns() - cpu_start
                        callback = handle._callback
                        if isinstance(callback, partial):
                            callback = callback.func
                        bound = getattr(callback, "__self__", None)
                        if isinstance(bound, asyncio.Task):
                            callback = bound.get_coro()
                        name = getattr(callback, "__qualname__", type(callback).__name__)
                        name = name.replace(chr(9), "_").replace(chr(10), "_")
                        _pcg_trace("loop_callback", wall_start, (wall, cpu, name[:160]))
            handle_type._run = timed_handle
        deadline = loop.time() + 0.05
        loop.call_at(deadline, probe, deadline)
    _pcg_trace_file.write("\\t".join(map(str, (stage, capture_ns, time.monotonic_ns(), *fields))) + "\\n")
    _pcg_trace_count += 1
    if _pcg_trace_count % 128 == 0:
        _pcg_trace_file.flush()


''' + anchor, 1)
source = source.replace(receive_anchor, receive_anchor + '''
        timing = getattr(data, "timing", None)
        if self.__kind == "video" and timing:
            _pcg_trace("dequeue", timing[0], ())
''', 1)
source = source.replace(ready_anchor, '''                if self.__kind == "video" and enc_frame.timing:
                    _pcg_trace("ready", enc_frame.timing[0], ())
''' + ready_anchor, 1)
send_anchor = "                    await self._send(packet_bytes, twcc_seq)"
if source.count(send_anchor) != 1:
    raise RuntimeError("Unexpected RTP send path")
source = source.replace(send_anchor, '''                    final_video_packet = (self.__kind == "video" and twcc_seq is not None
                                          and last is not None and twcc_seq == last and enc_frame.timing)
                    if final_video_packet:
                        _pcg_trace("send_call", enc_frame.timing[0], (twcc_seq,))
                    sent = await self._send(packet_bytes, twcc_seq)
                    if final_video_packet:
                        _pcg_trace("send_return", enc_frame.timing[0], (twcc_seq, int(bool(sent))))
'''.rstrip(), 1)
source = source.replace(before_send, before_send + '\n        _pcg_trace("sent", captured, (seq, size))', 1)
source = source.replace(before_queue, '''                    if enc_frame.timing:
                        _pcg_trace("enqueue", captured, (timestamp, *enc_frame.timing[1:3]))
''' + before_queue, 1)
engine = sender.parent.parent / "webrtc_engine.py"
engine_source = engine.read_text()
bridge_anchor = "                        bridge.set_data(packet, keyframe)"
if engine_source.count(bridge_anchor) != 1:
    raise RuntimeError("Unexpected Selkies bridge for frame trace")
engine_source = engine_source.replace(bridge_anchor, '''                        if timing:
                            from .webrtc.rtcrtpsender import _pcg_trace
                            _pcg_trace("bridge", timing[0], timing[1:3])
                            before = (bridge.dropped, bridge.over_budget, bridge._queue.qsize())
                        bridge.set_data(packet, keyframe)
                        if timing:
                            _pcg_trace("bridge_done", timing[0], (*before, bridge.dropped,
                                       bridge.over_budget, bridge._queue.qsize()))
'''.rstrip(), 1)
if Path("/run/browser-seed/qa-bridge-preserve").is_file():
    known = """                self._drop(queue.get_nowait())
                if reference in self._lost:"""
    unknown = """        if queue.full():
            self.dropped += 1
            if not self._queued_keyframe:
                queue.get_nowait()
                self.dropped += 1
            self._gated_at = now"""
    for marker in (known, unknown):
        if engine_source.count(marker) != 1:
            raise RuntimeError("Unexpected video bridge overflow handling")
    engine_source = engine_source.replace(known, """                pending = queue.get_nowait()
                pending_dependency = getattr(pending, "dependency", None)
                if pending_dependency is not None and reference == pending_dependency[0]:
                    # The incoming frame cannot replace the reference it needs.
                    queue.task_done()
                    queue.put_nowait(pending)
                    self._drop(data)
                    return
                self._drop(pending)
                if reference in self._lost:""", 1)
    engine_source = engine_source.replace(unknown, """        if queue.full():
            # Keep the frame already accepted into this decoding chain.
            self.dropped += 1
            self._gated_at = now""", 1)
if Path("/run/browser-seed/qa-loop-profile").is_file():
    drop_site = "        self._lost.append(item.dependency[0])"
    hold_site = "        self._lost.append(frame_id)"
    if engine_source.count(drop_site) != 1 or engine_source.count(hold_site) != 1:
        raise RuntimeError("Unexpected bridge reference recovery")
    engine_source = engine_source.replace(drop_site, drop_site + '''
        timing = getattr(item, "timing", None)
        if timing:
            from .webrtc.rtcrtpsender import _pcg_trace
            _pcg_trace("bridge_discard", timing[0], (item.dependency[0],))
'''.rstrip(), 1)
    engine_source = engine_source.replace(hold_site, hold_site + '''
        if timing:
            from .webrtc.rtcrtpsender import _pcg_trace
            _pcg_trace("bridge_wait_reference", timing[0], (frame_id,))
'''.rstrip(), 1)
pipeline = engine.parent / "webrtc_media_pipeline.py"
pipeline_source = pipeline.read_text()
callback = """                self.async_event_loop.call_soon_threadsafe(
                    functools.partial(self.produce_data, data_bytes, pts, "video", keyframe,
                                      timing=timing, dependency=dependency, codec=codec, anchor=anchor)
                )"""
if pipeline_source.count(callback) != 1:
    raise RuntimeError("Unexpected pixelflux callback")
callback_entry = '        self._framed = True\n        try:\n            view = memoryview(frame)'
if pipeline_source.count(callback_entry) != 1:
    raise RuntimeError("Unexpected pixelflux callback entry")
pipeline_source = pipeline_source.replace(
    callback_entry, '        entered = time.monotonic_ns()\n' + callback_entry, 1)
pipeline_source = pipeline_source.replace(callback, '''                posted = time.monotonic_ns()
                native_id = frame.frame_id
                def deliver():
                    from .webrtc.rtcrtpsender import _pcg_trace
                    _pcg_trace("callback", captured, (posted, native_id, entered))
                    self.produce_data(data_bytes, pts, "video", keyframe, timing=timing,
                                      dependency=dependency, codec=codec, anchor=anchor)
                self.async_event_loop.call_soon_threadsafe(deliver)
'''.rstrip(), 1)
pacer = sender.with_name("pacer.py")
pacer_source = pacer.read_text()
if Path("/run/browser-seed/qa-pacer-accrue").is_file():
    marker = """                delay = min(
                    max((head - self.credit) * 8.0 / self._pace_bps, 0.0005),"""
    if pacer_source.count(marker) != 1:
        raise RuntimeError("Unexpected RTP pacer deadline calculation")
    pacer_source = pacer_source.replace(marker, """                # Credit also accumulates during the awaited socket sends.
                self._accrue()
                if head <= self.credit:
                    continue
""" + marker, 1)
compile(pipeline_source, str(pipeline), "exec")
compile(pacer_source, str(pacer), "exec")
compile(source, str(sender), "exec")
compile(engine_source, str(engine), "exec")
sender.write_text(source)
engine.write_text(engine_source)
pipeline.write_text(pipeline_source)
if Path("/run/browser-seed/qa-pacer-accrue").is_file():
    pacer.write_text(pacer_source)
