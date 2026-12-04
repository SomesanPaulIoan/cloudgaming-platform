"""Isolated Rig 3 TAP qualification using the Selkies 2.2.1 WebRTC stack."""
import asyncio
import base64
from fractions import Fraction
import json
from pathlib import Path
import socket
import subprocess
import sys

from selkies.ice import UdpMux
from selkies.ice import ice
from selkies.webrtc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from selkies.webrtc.codecs.base import EncodedPacket
from selkies.webrtc.mediastreams import VideoStreamTrack
from selkies.webrtc.rtcconfiguration import RTCBundlePolicy
from selkies.webrtc.rtcrtpsender import RTCRtpSender

CLIENT, HOST, GUEST = "100.106.202.56", "100.123.210.104", "172.29.253.2"


class TestVideo(VideoStreamTrack):
    def __init__(self, path):
        super().__init__()
        self.sample = path.read_bytes()
        self.frame = 0

    async def recv(self):
        await asyncio.sleep(1 / 30)
        self.frame += 1
        return EncodedPacket(self.sample, self.frame, Fraction(1, 30), codec="video/H264")


async def guest(root):
    # Negative tests exercise the host input and forward filters.
    for address in ("172.29.253.1", CLIENT):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.sendto(b"pcg-isolation-negative-test", (address, 52000))
    mux = UdpMux(52000)
    await mux.open([GUEST])
    peer = RTCPeerConnection(RTCConfiguration(iceServers=[], iceLite=True,
        iceHostPublicIps=[HOST], iceUdpMux=mux, bundlePolicy=RTCBundlePolicy.MAX_BUNDLE))
    finished = asyncio.Event()

    @peer.on("datachannel")
    def channel_open(channel):
        @channel.on("message")
        def echo(value):
            if value == "pcg-test":
                channel.send("pcg-ack")
            elif value == "pcg-finish":
                finished.set()

    try:
        await peer.setRemoteDescription(RTCSessionDescription((root / "offer").read_text(), "offer"))
        sender = peer.addTrack(TestVideo(root / "sample.h264"))
        transceiver = next(t for t in peer.getTransceivers() if t.sender == sender)
        transceiver.setCodecPreferences([c for c in RTCRtpSender.getCapabilities("video").codecs
                                         if c.mimeType == "video/H264"])
        await peer.setLocalDescription(await peer.createAnswer())
        print("PCG_ANSWER " + base64.b64encode(peer.localDescription.sdp.encode()).decode(), flush=True)
        await asyncio.wait_for(finished.wait(), 55)
    finally:
        await peer.close()
        await mux.close()


async def client(root, decoder):
    ice.get_host_addresses = lambda *_, **__: [CLIENT]
    peer = RTCPeerConnection(RTCConfiguration(iceServers=[], bundlePolicy=RTCBundlePolicy.MAX_BUNDLE))
    frames, times = [], []
    done, echoed = asyncio.Event(), asyncio.Event()
    channel = peer.createDataChannel("diagnostic-input")
    tx = peer.addTransceiver("video", direction="recvonly")
    tx.setCodecPreferences([c for c in RTCRtpSender.getCapabilities("video").codecs
                            if c.mimeType == "video/H264"])
    @channel.on("open")
    def send():
        channel.send("pcg-test")

    @channel.on("message")
    def check(value):
        if value == "pcg-ack":
            echoed.set()

    @peer.on("track")
    def track_open(track):
        def receive(codec, frame):
            if len(frames) < 60:
                frames.append(frame.data)
                times.append(asyncio.get_running_loop().time())
            if len(frames) == 60:
                done.set()
        tx.receiver._encoded_video_sink = receive

    try:
        await peer.setLocalDescription(await peer.createOffer())
        (root / "offer").write_text(peer.localDescription.sdp)
        for _ in range(120):
            if (root / "answer").exists():
                break
            await asyncio.sleep(.5)
        sdp = (root / "answer").read_text()
        candidates = [line for line in sdp.splitlines() if line.startswith("a=candidate:")]
        assert candidates and all(f" {HOST} 52000 typ host" in line for line in candidates)
        await peer.setRemoteDescription(RTCSessionDescription(sdp, "answer"))
        await asyncio.wait_for(asyncio.gather(done.wait(), echoed.wait()), 20)
        connection = tx.receiver.transport.transport._connection
        pairs = list(connection._nominated.values())
        assert peer.connectionState == "connected" and pairs
        assert all(pair.remote_addr == (HOST, 52000) and pair.local_candidate.transport == "udp" for pair in pairs)
        raw = b"".join(frames)
        decoded = subprocess.run([decoder, "-v", "error", "-f", "h264", "-i", "pipe:0",
            "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"], input=raw, capture_output=True, check=True)
        assert len(decoded.stdout) == 60 * 160 * 120
        stats = await peer.getStats()
        print(json.dumps(dict(connection=peer.connectionState, ice=peer.iceConnectionState,
            selected_remote=pairs[0].remote_addr, candidate_type=pairs[0].remote_candidate.type,
            decoded_frames=60, video_fps=59 / (times[-1] - times[0]), datachannel_echo=True,
            inbound=[{k: getattr(s, k) for k in ("packetsReceived", "packetsLost", "jitter")}
                     for s in stats.values() if s.type == "inbound-rtp"])), flush=True)
        channel.send("pcg-finish")
        await asyncio.sleep(.5)
    finally:
        await peer.close()


if __name__ == "__main__":
    asyncio.run(guest(Path(sys.argv[2])) if sys.argv[1] == "guest"
                else client(Path(sys.argv[2]), sys.argv[3]))
