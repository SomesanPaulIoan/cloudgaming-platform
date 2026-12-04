"""Read one real Selkies frame over a private per-lease Unix relay."""
import base64
from hashlib import sha1
import json
import os
import socket
import struct
import time


def send_frame(sock, opcode, payload):
    size = len(payload)
    if size >= 65536:
        raise ValueError("Unexpectedly large probe message")
    header = bytes((0x80 | opcode, 0x80 | size)) if size < 126 else bytes((0x80 | opcode, 254)) + struct.pack("!H", size)
    mask = os.urandom(4)
    sock.sendall(header + mask + bytes(value ^ mask[index % 4] for index, value in enumerate(payload)))


def video_frame(path, session, timeout=20, *, verify_encoder=None):
    started = time.monotonic()
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(timeout)
        peer.connect(str(path))
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        peer.sendall((f"GET /s/{session}/api/websockets HTTP/1.1\r\n"
                      "Host: localhost\r\nOrigin: https://localhost\r\n"
                      "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode("ascii"))
        expected = base64.b64encode(sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11")
                                        .encode("ascii")).digest()).decode("ascii")
        with peer.makefile("rb") as wire:
            status = wire.readline(1024).split()
            if len(status) < 2 or status[1] != b"101":
                raise RuntimeError("Selkies rejected WebSocket upgrade")
            for _ in range(64):
                header = wire.readline(2048)
                if header in (b"\r\n", b""):
                    break
                if header.lower().startswith(b"sec-websocket-accept:"):
                    if header.partition(b":")[2].strip().decode("ascii") != expected:
                        raise RuntimeError("Invalid WebSocket handshake")
                    expected = None
            else:
                raise RuntimeError("WebSocket headers exceeded probe limits")
            if expected is not None:
                raise RuntimeError("Missing WebSocket handshake confirmation")
            settings = {"displayId": "primary", "tabId": "rig4-staging-probe", "encoder": "h264enc",
                        "initialClientWidth": 1920, "initialClientHeight": 1080, "framerate": 60}
            send_frame(peer, 1, ("SETTINGS," + json.dumps(settings)).encode())
            send_frame(peer, 1, b"START_VIDEO")
            while (remaining := started + timeout - time.monotonic()) > 0:
                peer.settimeout(remaining)
                header = wire.read(2)
                if len(header) != 2:
                    break
                opcode = header[0] & 0x0F
                length = header[1] & 0x7F
                if header[1] & 0x80:
                    raise RuntimeError("Unexpected masked WebSocket server message")
                if length in (126, 127):
                    length = int.from_bytes(wire.read(2 if length == 126 else 8), "big")
                if length > 16 * 1024**2:
                    raise RuntimeError("Selkies frame exceeded the probe limit")
                frame = wire.read(length)
                if opcode == 2 and len(frame) == length and frame.startswith(b"\x04"):
                    evidence = {"payload_bytes": length, "seconds": time.monotonic() - started}
                    if verify_encoder is not None:
                        sessions = verify_encoder()
                        if type(sessions) is not int or sessions < 1:
                            raise RuntimeError("Selkies video arrived but NVENC is inactive")
                        evidence["nvenc_sessions"] = sessions
                    return evidence
                if opcode == 8:
                    break
                if opcode == 9:
                    send_frame(peer, 10, frame)
    raise RuntimeError("No video frame received from Selkies")
