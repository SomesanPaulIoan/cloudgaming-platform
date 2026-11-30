"""Single-use local WHIP answer broker for the isolated Windows/browser QA probe."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
from tempfile import NamedTemporaryFile
from threading import Condition
from time import time_ns

SDP_LIMIT = 64 * 1024
PAGE = b"""<!doctype html><meta charset=utf-8><title>Windows QA media probe</title>
<style>
:root { color-scheme: dark; font: 16px system-ui; }
body { margin: 0; }
#player { position: fixed; inset: 0; display: grid; place-items: center; background: #07080b; }
video { width: 100%; height: 100%; object-fit: contain; }
#controls { position: absolute; right: 1rem; bottom: 1rem; display: flex; gap: .5rem; background: #131521; padding: .6rem; border-radius: .5rem; }
button { font: inherit; }
</style>
<main id="player" aria-label="Player QA GTA">
    <video muted autoplay playsinline></video>
    <div id="controls">
        <button id="audio" type="button" aria-pressed="false">Sunet</button>
        <button id="fullscreen" type="button">Fullscreen</button>
    </div>
</main>
<script>
document.getElementById("fullscreen").onclick = async () => {
    const player = document.getElementById("player");
    try {
        if (document.fullscreenElement === player) await document.exitFullscreen();
        else await player.requestFullscreen();
        window.fullscreenVerified = document.fullscreenElement === player;
    } catch {
        window.fullscreenVerified = false;
    }
};
document.getElementById("audio").onclick = async event => {
    const video = document.querySelector("video");
    video.muted = !video.muted;
    event.currentTarget.setAttribute("aria-pressed", String(!video.muted));
};
window.result = (async () => {
    const startedAt = performance.now();
    const pc = new RTCPeerConnection({iceServers: []});
    const stream = new MediaStream();
    const player = document.querySelector('video');
    pc.ontrack = ({track}) => { stream.addTrack(track); player.srcObject = stream; };
    const offer = await fetch('offer', {cache: 'no-store'});
    if (!offer.ok) throw new Error('Missing offer: ' + offer.status);
    await pc.setRemoteDescription({type: 'offer', sdp: await offer.text()});
    await pc.setLocalDescription(await pc.createAnswer());
    await new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('ICE gathering timed out.')), 7000);
        function ready() {
            if (pc.iceGatheringState === 'complete') {
                clearTimeout(timer);
                pc.removeEventListener('icegatheringstatechange', ready);
                resolve();
            }
        }
        pc.addEventListener('icegatheringstatechange', ready);
        ready();
    });
    const reply = await fetch('answer', {method: 'POST', headers: {'Content-Type': 'application/sdp'},
        body: pc.localDescription.sdp});
    if (!reply.ok) throw new Error('Answer rejected: ' + reply.status);
    const intervals = [];
    let previous = null;
    let missedCallbacks = 0;
    let firstPresentationMs = null;
    function frame(now, info) {
        if (firstPresentationMs === null) firstPresentationMs = now - startedAt;
        if (previous) {
            const frameDelta = info.presentedFrames - previous.presentedFrames;
            if (frameDelta === 1) {
                const gap = info.expectedDisplayTime - previous.expectedDisplayTime;
                if (Number.isFinite(gap) && gap > 0) intervals.push(gap);
            } else if (frameDelta > 1) {
                missedCallbacks += frameDelta - 1;
            }
        }
        previous = info;
        player.requestVideoFrameCallback(frame);
    }
    player.requestVideoFrameCallback(frame);
    for (let i=0; i<60; i++) {
        const records = await pc.getStats();
        const entry = [...records.values()].find(s => s.type === 'inbound-rtp' && s.kind === 'video');
        const audio = [...records.values()].find(s => s.type === 'inbound-rtp' && s.kind === 'audio');
        const transport = entry && records.get(entry.transportId);
        const pair = transport && records.get(transport.selectedCandidatePairId);
        if (entry?.framesDecoded >= 240 && audio?.packetsReceived > 0 && pair?.state === 'succeeded') {
            const local = records.get(pair.localCandidateId);
            const remote = records.get(pair.remoteCandidateId);
            intervals.sort((a, b) => a - b);
            const p99 = intervals[Math.min(intervals.length - 1, Math.floor(intervals.length * .99))];
            return {presentationIntervals: intervals.length, presentationP99Ms: p99,
                consecutiveGapsAbove50Ms: intervals.filter(gap => gap > 50).length,
                missedCallbacks, firstPresentationMs,
                framesReceived: entry.framesReceived, framesDropped: entry.framesDropped,
                decodedFrames: entry.framesDecoded, resolution: [player.videoWidth, player.videoHeight],
                codec: records.get(entry.codecId)?.mimeType, audioPackets: audio.packetsReceived,
                localIce: local?.candidateType, remoteIce: remote?.candidateType,
                protocol: local?.protocol, nominated: pair.nominated, connectionState: pc.connectionState,
                receiverFps: entry.framesPerSecond, rttMs: pair.currentRoundTripTime * 1000,
                packetsLost: entry.packetsLost, nackCount: entry.nackCount, jitterMs: entry.jitter * 1000,
                avgJitterBufferMs: entry.jitterBufferEmittedCount > 0
                    ? 1000 * entry.jitterBufferDelay / entry.jitterBufferEmittedCount : null,
                audioCodec: records.get(audio.codecId)?.mimeType};
        }
        await new Promise(resolve => setTimeout(resolve, 500));
    }
    const finalStats = [...(await pc.getStats()).values()];
    const video = finalStats.find(s => s.type === 'inbound-rtp' && s.kind === 'video');
    const audio = finalStats.find(s => s.type === 'inbound-rtp' && s.kind === 'audio');
    throw new Error('Media did not meet probe thresholds. ' + JSON.stringify({
        ice: pc.iceConnectionState, videoPackets: video?.packetsReceived ?? null,
        framesDecoded: video?.framesDecoded ?? null, framesReceived: video?.framesReceived ?? null,
        audioPackets: audio?.packetsReceived ?? null, receivedFps: video?.framesPerSecond ?? null
    }));
})();
</script>"""


def sdp_summary(data):
    lines = data.splitlines()
    return {"media": [line.decode("ascii", "replace").split()[0:4] for line in lines if line.startswith(b"m=")],
            "directions": [line[2:].decode("ascii") for line in lines
                           if line in (b"a=sendonly", b"a=recvonly", b"a=inactive", b"a=sendrecv")],
            "candidates": sum(line.startswith(b"a=candidate:") for line in lines),
            "mdns": sum(b".local " in line and line.startswith(b"a=candidate:") for line in lines)}


class Probe(ThreadingHTTPServer):
    def __init__(self, port, ticket, peer_port_file=None, pilot=None):
        super().__init__(("127.0.0.1", port), Handler)
        self.prefix = "/" + ticket + "/"
        self.condition = Condition()
        self.offer = self.answer = None
        self.revoked = False
        self.peer_port_file = peer_port_file
        self.pilot = pilot


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        # HTTP paths carry the one-time per-probe capability.
        pass

    def reply(self, code, body=b"", content_type="text/plain", **headers):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.server.pilot is not None:
            if self.path == self.server.prefix + "lease":
                if self.server.pilot.closed.is_set():
                    return self.reply(410)
                if self.headers.get("X-Pilot-QA-Wire-Clock") == "1":
                    return self.reply(204, **{"X-Pilot-QA-Wire-Clock": str(time_ns())})
                return self.reply(204)
            if self.path != self.server.prefix + "control" or not hasattr(self.server.pilot, "job"):
                return self.reply(404)
            from windows_pilot_input import read
            pilot = self.server.pilot
            if pilot.closed.is_set():
                return self.reply(410)
            job = pilot.job
            with pilot.db() as conn:
                state = read(conn, job.account_id, job.session_id, job.generation)
            return self.reply(200, json.dumps(state).encode(), "application/json")
        if self.path == self.server.prefix:
            return self.reply(200, PAGE, "text/html")
        if self.path != self.server.prefix + "offer":
            return self.reply(404)
        with self.server.condition:
            if not self.server.condition.wait_for(lambda: self.server.offer or self.server.revoked, timeout=65):
                return self.reply(504)
            if self.server.revoked:
                return self.reply(410)
            return self.reply(200, self.server.offer, "application/sdp")

    def do_POST(self):
        asset = self.path.removeprefix(self.server.prefix)
        if not self.path.startswith(self.server.prefix) or asset not in {"whip", "answer"}:
            return self.reply(404)
        if self.headers.get_content_type() != "application/sdp":
            return self.reply(415)
        size = self.headers.get("Content-Length", "")
        if not size.isdecimal() or not 1 <= int(size) <= SDP_LIMIT:
            return self.reply(400)
        self.connection.settimeout(5)
        data = self.rfile.read(int(size))
        if not data.startswith(b"v=0") or b"\nm=video " not in data:
            return self.reply(400)
        if self.server.pilot is not None:
            if asset != "whip":
                return self.reply(404)
            from windows_pilot_signaling import SignalingConflict
            try:
                answer = self.server.pilot.exchange(data.decode("utf-8")).encode("utf-8")
            except SignalingConflict:
                return self.reply(409)
            except (UnicodeError, ValueError):
                return self.reply(422)
            except TimeoutError:
                return self.reply(504)
            return self.reply(201, answer, "application/sdp", Location=self.server.prefix + "resource")
        with self.server.condition:
            if self.server.revoked:
                return self.reply(410)
            if asset == "answer":
                if not self.server.offer or self.server.answer:
                    return self.reply(409)
                if self.server.peer_port_file is not None:
                    ports = set()
                    for line in data.splitlines():
                        if line.startswith(b"a=candidate:"):
                            fields = line.split()
                            if (len(fields) >= 8 and fields[2].lower() == b"udp" and
                                    fields[4] == b"31.97.46.227" and fields[5].isdigit()):
                                port = int(fields[5])
                                if 1024 <= port <= 65535:
                                    ports.add(port)
                    if len(ports) != 1:
                        return self.reply(422)
                    with NamedTemporaryFile(dir=self.server.peer_port_file.parent, delete=False, mode="w") as target:
                        target.write(str(ports.pop()) + "\n")
                    Path(target.name).replace(self.server.peer_port_file)
                self.server.answer = data
                print("Browser answer", json.dumps(sdp_summary(data)), flush=True)
                self.server.condition.notify_all()
                return self.reply(204)
            if self.server.offer:
                return self.reply(409)
            self.server.offer = data
            print("Windows offer", json.dumps(sdp_summary(data)), flush=True)
            self.server.condition.notify_all()
            if not self.server.condition.wait_for(lambda: self.server.answer or self.server.revoked, timeout=20):
                self.server.revoked = True
                self.server.offer = None
                self.server.condition.notify_all()
                return self.reply(504)
            if self.server.revoked:
                return self.reply(410)
            return self.reply(201, self.server.answer, "application/sdp",
                              Location=self.server.prefix + "resource")

    def do_DELETE(self):
        if self.path != self.server.prefix + "resource":
            return self.reply(404)
        if self.server.pilot is not None:
            self.server.pilot.close()
        with self.server.condition:
            self.server.revoked = True
            self.server.offer = self.server.answer = None
            self.server.condition.notify_all()
        self.reply(204)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capability", type=Path)
    parser.add_argument("--hostinger-peer-port", type=Path)
    args = parser.parse_args()
    ticket = secrets.token_urlsafe(24)
    with Probe(18751, ticket, args.hostinger_peer_port) as server:
        with NamedTemporaryFile(dir=args.capability.parent, delete=False, mode="w") as output:
            output.write(ticket + "\n")
        Path(output.name).replace(args.capability)
        try:
            server.serve_forever()
        finally:
            args.capability.unlink(missing_ok=True)
