from hashlib import sha1
import base64
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from uuid import uuid4

from staging_stream_probe import video_frame


class StreamingProbeTests(unittest.TestCase):
    def run_probe(self, encoder_count):
        with TemporaryDirectory() as temp, socket.socket(socket.AF_UNIX) as server:
            path = Path(temp) / "relay.sock"
            server.bind(str(path))
            server.listen()
            session = uuid4()
            requests = []

            def relay():
                with server.accept()[0] as peer, peer.makefile("rb") as wire:
                    requests.append(wire.readline())
                    headers = {}
                    while (line := wire.readline()) != b"\r\n":
                        key, value = line.split(b":", 1)
                        headers[key.lower()] = value.strip()
                    challenge = headers[b"sec-websocket-key"] + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
                    accept = base64.b64encode(sha1(challenge).digest())
                    peer.sendall(b"HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: " +
                                 accept + b"\r\n\r\n")
                    for _ in range(2):
                        _, length = wire.read(2)
                        size = length & 0x7f
                        if size == 126:
                            size = int.from_bytes(wire.read(2), "big")
                        wire.read(4 + size)
                    peer.sendall(b"\x82\x04\x04abc")

            thread = Thread(target=relay, daemon=True)
            thread.start()
            try:
                result = video_frame(path, session, timeout=3, verify_encoder=lambda: encoder_count)
            finally:
                thread.join(timeout=3)
            self.assertEqual(result["payload_bytes"], 4)
            self.assertEqual(result["nvenc_sessions"], encoder_count)
            self.assertEqual(requests, [f"GET /s/{session}/api/websockets HTTP/1.1\r\n".encode()])

    def test_accepts_frame_with_active_nvenc(self):
        self.run_probe(1)

    def test_rejects_frame_without_active_nvenc(self):
        with self.assertRaisesRegex(RuntimeError, "NVENC is inactive"):
            self.run_probe(0)
