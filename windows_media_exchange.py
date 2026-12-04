"""Bridge the native Windows sender to its assigned customer WebRTC lease."""
from contextlib import ExitStack
from ipaddress import IPv4Address
from threading import Event, Lock
from time import monotonic
from urllib.error import HTTPError

from windows_pilot_signaling import SignalingConflict


class WindowsMediaExchange:
    def __init__(self, call, generation, permit_media_endpoints):
        self.call = call
        self.generation = generation
        self.permit_media_endpoints = permit_media_endpoints
        self.closed = Event()
        self.media_permitted = Event()
        self.media = ExitStack()
        self.lock = Lock()

    def request(self, operation, **payload):
        try:
            return self.call(operation=operation, generation=self.generation, **payload)
        except HTTPError as error:
            if error.code in (404, 409):
                raise SignalingConflict("Windows media lease is inactive") from error
            raise

    def exchange(self, offer, timeout=40):
        # The native sender blocks with this call before applying remote SDP.
        self.request("publish", offer=offer)
        deadline = monotonic() + timeout
        while not self.closed.is_set() and monotonic() < deadline:
            row = self.request("poll")
            if row["answer"]:
                endpoints = set()
                for item in row.get("media_endpoints") or ():
                    try:
                        address = IPv4Address(item["ip"])
                        port = item["port"]
                    except (KeyError, TypeError, ValueError):
                        raise RuntimeError("Invalid authorized media endpoint") from None
                    if ((not row.get("lan") and not address.is_global) or address.is_multicast
                            or type(port) is not int or not 1024 <= port <= 65535):
                        raise RuntimeError("Invalid authorized media endpoint")
                    endpoints.add((str(address), port))
                if not endpoints:
                    raise RuntimeError("No authorized media endpoint")
                with self.lock:
                    if self.closed.is_set():
                        raise SignalingConflict("Windows media has been closed")
                    self.media.enter_context(self.permit_media_endpoints(endpoints))
                    self.media_permitted.set()
                return row["answer"]
            self.closed.wait(0.25)
        raise TimeoutError("Windows WebRTC answer did not arrive")

    def monitor(self, sender_alive, media_verified):
        """Publish readiness only while the native sender verifies live media."""
        try:
            while not self.closed.is_set() and sender_alive():
                self.request("poll")
                if self.media_permitted.is_set() and media_verified():
                    self.request("ready")
                self.closed.wait(2)
        finally:
            try:
                self.close()
            finally:
                self.request("revoke")

    def close(self):
        self.closed.set()
        with self.lock:
            self.media_permitted.clear()
            self.media.close()
