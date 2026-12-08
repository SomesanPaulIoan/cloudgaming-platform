"""Bridge the native Windows sender to its assigned customer WebRTC lease."""
from collections import Counter
from contextlib import ExitStack
from contextlib import suppress
from ipaddress import IPv4Address
import logging
from threading import Event, Lock
from time import monotonic
from urllib.error import HTTPError

from windows_pilot_signaling import SignalingConflict


LOG = logging.getLogger(__name__)


class WindowsMediaExchange:
    def __init__(self, call, generation, permit_media_endpoints, permit_media_addresses=None):
        self.call = call
        self.generation = generation
        self.permit_media_endpoints = permit_media_endpoints
        self.permit_media_addresses = permit_media_addresses
        self.closed = Event()
        self.media_permitted = Event()
        self.replacing = Event()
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
        candidate_types = Counter(
            fields[7].lower()
            for line in offer.splitlines()
            if line.startswith("a=candidate:")
            for fields in (line.split(),)
            if len(fields) >= 8 and fields[6].lower() == "typ"
        )
        LOG.info("Sender offer generation %s candidate types: %s",
                 self.generation, dict(sorted(candidate_types.items())))
        self.request("publish", offer=offer)
        browser_address = None
        deadline = monotonic() + timeout
        while not self.closed.is_set() and monotonic() < deadline:
            row = self.request("poll")
            candidate = row.get("candidate_ipv4")
            if (candidate and self.permit_media_addresses is not None
                    and candidate != browser_address):
                with self.lock:
                    if self.closed.is_set():
                        raise SignalingConflict("Windows media has been closed")
                    if browser_address is not None:
                        self.media.close()
                        self.media = ExitStack()
                    self.media.enter_context(self.permit_media_addresses((candidate,)))
                    browser_address = candidate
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
                    self.media.enter_context(self.permit_media_endpoints(
                        endpoints, include_addresses=browser_address is None))
                    self.media_permitted.set()
                return row["answer"]
            self.closed.wait(0.25)
        raise TimeoutError("Windows WebRTC answer did not arrive")

    def monitor(self, sender_alive, media_verified):
        """Publish readiness only while the native sender verifies live media."""
        try:
            while not self.closed.is_set() and sender_alive():
                row = self.request("poll")
                if row["observed_frame"] and self.media_permitted.is_set() and media_verified():
                    self.request("ready")
                self.closed.wait(2)
        finally:
            try:
                self.close()
            finally:
                if not self.replacing.is_set():
                    self.request("revoke")

    def close(self):
        self.closed.set()
        with self.lock:
            self.media_permitted.clear()
            self.media.close()

    def handoff(self, phase, stop_sender):
        """Rotate the lease only after the old sender and its UDP permission are gone."""
        if self.closed.is_set():
            raise SignalingConflict("Windows media has been closed")
        self.replacing.set()
        try:
            self.close()
            if stop_sender() is not True:
                raise RuntimeError("The previous Windows sender did not stop")
            result = self.request("select-phase", phase=phase)
            return type(self)(
                self.call, result["generation"], self.permit_media_endpoints,
                self.permit_media_addresses)
        except Exception:
            with suppress(SignalingConflict):
                self.request("revoke")
            raise
