"""Check stale-credit timer behavior against original and patched Selkies sources."""
import argparse
import asyncio
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

async def run(path):
    spec = spec_from_file_location("pacer", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    clock = [10.]
    module.time = SimpleNamespace(monotonic=lambda: clock[0])
    packets, waits = [], []
    async def socket_send(data):
        packets.append(data)
        clock[0] += 0.020
    pacer = module.RtpPacer(encoder_bps=1_000_000, send_now=socket_send)
    pacer.credit = 1000
    pacer._last = clock[0]
    pacer._queues[module.CLASS_VIDEO].extend((b"a"*1000,b"b"*1000))
    pacer._video_ts.extend((clock[0],)*2)
    pacer._video_tags.extend((1,2))
    pacer._bytes_queued = pacer._video_bytes = 2000
    async def scheduled_wait(coro, timeout):
        coro.close()
        waits.append(timeout)
        clock[0] += timeout
        raise asyncio.TimeoutError()
    with patch.object(module.asyncio,"wait_for",scheduled_wait):
        await pacer._drain()
    assert packets == [b"a"*1000,b"b"*1000]
    return waits

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("patched", type=Path)
    args = parser.parse_args()
    before = asyncio.run(run(args.original))
    after = asyncio.run(run(args.patched))
    assert len(before) == 1 and not after, (before, after)
    print(f"Before: {before[0]*1000:g} ms avoidable sleep. After: no additional sleep.")


if __name__ == "__main__":
    main()
