"""Measure actual Selkies WebRTC frames in an isolated guest, with no TURN."""
import asyncio
import json
import socket
from pathlib import Path

from aiohttp import ClientSession, ClientTimeout, WSMsgType
from selkies.webrtc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from selkies.webrtc.sdp import candidate_from_sdp


async def local_probe():
    seed = Path("/run/browser-seed")
    session = (seed / "session").read_text().strip()
    origin = (seed / "origin").read_text().strip()
    endpoint = f"http://127.0.0.1:8080/s/{session}/api/webrtc/signaling"
    local_media = None
    source_address = None
    port_path = seed / "qa-direct-port"
    if port_path.exists():
        port = int(port_path.read_text().strip())
        source_address = "86.125.131.3" if (51000 <= port <= 51004 or 52000 <= port <= 52004) else "86.124.100.90"
        advertised = seed / "qa-direct-public-ip"
        if advertised.is_file():
            source_address = advertised.read_text().strip()
            if not 50000 <= port <= 50003 or source_address != "86.125.131.3":
                raise ValueError("Unexpected Rig 1 QA endpoint")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("1.1.1.1", 53))
            local_media = sock.getsockname()[0]
    return await probe(endpoint, origin, {"Host": origin.removeprefix("https://")},
                       in_guest=True, local_media=local_media, source_address=source_address)


async def probe(endpoint, origin, headers, *, in_guest=False, expected_remote=None, decoder_path=None, local_media=None,
                source_address="86.124.100.90"):
    peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    frames = {"video": 0, "audio": 0}
    frame_times = []
    loop = asyncio.get_running_loop()
    encoded_video = bytearray()
    channels = set()
    signaling_events = []
    observed = asyncio.Event()

    @peer.on("datachannel")
    def got_channel(channel):
        if channel.label != "input":
            channels.add(channel.label)
            return
        @channel.on("open")
        def start():
            channels.add(channel.label)
            channel.send("START_VIDEO")
            channel.send("START_AUDIO")
        if channel.readyState == "open":
            start()

    @peer.on("track")
    def got_track(track):
        receiver = next(t.receiver for t in peer.getTransceivers() if t.receiver.track is track)

        def on_encoded_frame(codec, frame):
            frames[track.kind] += 1
            if track.kind == "video" and len(frame_times) < 60:
                if codec.mimeType.lower() != "video/h264":
                    return
                if len(encoded_video) + len(frame.data) > 16 * 1024 * 1024:
                    return
                encoded_video.extend(frame.data)
                frame_times.append(loop.time())
                if len(frame_times) == 60:
                    observed.set()

        # This vendored aiortc build intentionally does not decode track.recv().
        if track.kind == "video":
            receiver._encoded_video_sink = on_encoded_frame
        else:
            receiver._encoded_audio_sink = on_encoded_frame

    try:
        async with ClientSession(timeout=ClientTimeout(total=35)) as client:
            async with client.ws_connect(endpoint, origin=origin,
                                         headers=headers) as ws:
                metadata = {"client_type": "controller", "client_slot": 1, "display_id": "primary",
                            "client_tab_id": "hardware-webrtc-probe", "page_size": [1920, 1080]}
                await ws.send_str("HELLO client " + json.dumps(metadata))
                async def signal():
                    async for msg in ws:
                        if msg.type != WSMsgType.TEXT:
                            continue
                        line = msg.data
                        signaling_events.append(line.split(" ", 1)[0] if not line.startswith("{") else "json")
                        if line == "HELLO":
                            await ws.send_str("SESSION server")
                        elif line.startswith("ERROR"):
                            raise RuntimeError(line)
                        else:
                            sender, _, payload = line.partition(" ")
                            if not payload.startswith("{"):
                                continue
                            message = json.loads(payload)
                            signaling_events.extend(message.keys())
                            if "sdp" in message:
                                if local_media:
                                    description = message["sdp"]
                                    description["sdp"] = description["sdp"].replace(source_address, local_media)
                                await peer.setRemoteDescription(RTCSessionDescription(**message["sdp"]))
                                await peer.setLocalDescription(await peer.createAnswer())
                                answer = peer.localDescription
                                await ws.send_str(sender + " " + json.dumps({
                                    "sdp": {"type": answer.type, "sdp": answer.sdp},
                                }))
                            elif message.get("ice", {}).get("candidate"):
                                ice = message["ice"]
                                candidate = ice["candidate"].removeprefix("candidate:")
                                if local_media:
                                    candidate = candidate.replace(source_address, local_media)
                                c = candidate_from_sdp(candidate)
                                c.sdpMid = ice.get("sdpMid")
                                c.sdpMLineIndex = ice.get("sdpMLineIndex")
                                await peer.addIceCandidate(c)
                signaling = asyncio.create_task(signal())
                complete = asyncio.create_task(observed.wait())
                try:
                    finished, _ = await asyncio.wait({signaling, complete}, timeout=28,
                                                     return_when=asyncio.FIRST_COMPLETED)
                    if signaling in finished:
                        await signaling
                    if not observed.is_set():
                        raise RuntimeError(f"WebRTC frame timeout, state={peer.connectionState}, frames={frames}, signaling={signaling_events}")
                    stats = await peer.getStats()
                    tx = next(t for t in peer.getTransceivers() if t.kind == "video")
                    # Selkies 2.2.1 uses its vendored aioice connection for ICE.
                    ice = tx.receiver.transport.transport
                    pairs = list(ice._connection._nominated.values())
                    if not pairs or any(p.local_candidate.transport != "udp" or
                                        p.remote_candidate.type != "host" for p in pairs):
                        raise RuntimeError("No nominated direct UDP host pair")
                    if expected_remote and any(p.remote_addr != expected_remote for p in pairs):
                        raise RuntimeError("Selected candidate does not match the Rig 3 UDP endpoint")
                    decoded = None
                    if in_guest or decoder_path:
                        decoder = await asyncio.create_subprocess_exec(
                            decoder_path or "/usr/bin/ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "h264",
                            "-i", "pipe:0", "-f", "null", "-", "-progress", "pipe:1",
                            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
                        progress, _ = await asyncio.wait_for(decoder.communicate(encoded_video), 10)
                        decoded = max((int(line.split(b"=", 1)[1]) for line in progress.splitlines()
                                       if line.startswith(b"frame=")), default=0)
                        if decoder.returncode or not decoded:
                            raise RuntimeError("Received H.264 stream did not decode")
                    packets = {s.kind: s.packetsReceived for s in stats.values() if s.type == "inbound-rtp"}
                    output = None
                    if in_guest:
                        gpu = await asyncio.create_subprocess_exec(
                            "/usr/bin/nvidia-smi", "--query-gpu=encoder.stats.sessionCount",
                            "--format=csv,noheader,nounits", stdout=asyncio.subprocess.PIPE)
                        output, _ = await gpu.communicate()
                        if gpu.returncode or not output.strip().isdigit() or int(output) < 1:
                            raise RuntimeError("NVENC session not active")
                    print(json.dumps({"encoded_frames": frames, "decoded_video_frames": decoded, "packets_received": packets,
                                      "data_channels": sorted(channels), "transport": "udp",
                                      "candidate_types": ["host", "host"], "nvenc_sessions": int(output) if output else None,
                                      "video_receive_fps": round((len(frame_times)-1) / (frame_times[-1]-frame_times[0]), 2)}))
                finally:
                    for task in (signaling, complete):
                        task.cancel()
                    await asyncio.gather(signaling, complete, return_exceptions=True)
    finally:
        await peer.close()


if __name__ == "__main__":
    asyncio.run(local_probe())
