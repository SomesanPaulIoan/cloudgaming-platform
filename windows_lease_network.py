"""Per-lease signaling on the QEMU media TAP and narrow UDP authorization."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
import os
from pathlib import Path
import secrets
import subprocess
from threading import Lock, Thread
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID
import re

from game_vault import MAX_UPLOAD
from windows_pilot_signaling import SignalingConflict


HOST_ADDRESS = "10.0.2.2"
GUEST_ADDRESS = "10.0.2.15"
MEDIA_MAC = "52:54:00:57:49:4e"
PORT = 18751
SAVE_PORT = 18752
GUEST_SAVE_ENDPOINT = f"http://{HOST_ADDRESS}:{SAVE_PORT}/internal/game-save"
SDP_LIMIT = 65536


class SignalingHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # The request path is a short-lived signaling capability.

    def respond(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if status == 201:
            # RFC 9725 requires the created WHIP resource location. The
            # GStreamer whipclientsink rejects otherwise valid SDP answers
            # when this header is omitted.
            self.send_header("Location", self.server.prefix + "resource")
        if body:
            self.send_header("Content-Type", "application/sdp")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def authorized(self, resource):
        return secrets.compare_digest(self.path, self.server.prefix + resource)

    def do_GET(self):
        if not self.authorized("lease"):
            return self.respond(404)
        if self.server.exchange.closed.is_set():
            return self.respond(410)
        if self.headers.get("X-PCG-Media-Connected") == "1":
            self.server.connected_at = monotonic()
        return self.respond(204)

    def do_POST(self):
        if not self.authorized("whip"):
            return self.respond(404)
        if self.server.exchange.closed.is_set():
            return self.respond(410)
        length = self.headers.get("Content-Length", "")
        if (self.headers.get_content_type() != "application/sdp" or
                not length.isascii() or not length.isdecimal() or len(length) > 5 or
                not 1 <= int(length) <= SDP_LIMIT):
            return self.respond(400)
        if not self.server.offer_claimed.acquire(blocking=False):
            return self.respond(409)
        try:
            self.connection.settimeout(5)
            offer = self.rfile.read(int(length)).decode("utf-8")
            answer = self.server.exchange.exchange(offer).encode("utf-8")
        except SignalingConflict:
            return self.respond(409)
        except (ValueError, UnicodeError):
            return self.respond(422)
        except (TimeoutError, OSError):
            return self.respond(503)
        return self.respond(201, answer)


class SignalingServer(ThreadingHTTPServer):
    def __init__(self, exchange):
        self.exchange = exchange
        self.prefix = "/" + secrets.token_urlsafe(24) + "/"
        self.connected_at = 0.0
        self.offer_claimed = Lock()
        super().__init__((HOST_ADDRESS, PORT), SignalingHandler)

    @property
    def endpoint(self):
        return f"http://{HOST_ADDRESS}:{PORT}{self.prefix}whip"

    def verify_request(self, request, client_address):
        return client_address[0] == GUEST_ADDRESS

    def media_connected(self):
        return self.connected_at > 0 and monotonic() - self.connected_at < 2


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SaveHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def transfer(self):
        if self.path != "/internal/game-save":
            self.send_error(404)
            return
        auth = self.headers.get("Authorization", "")
        if not re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}", auth):
            self.send_error(401)
            return
        headers = {"Authorization": auth}
        payload = None
        if self.command == "POST":
            length = self.headers.get("Content-Length", "")
            if (self.headers.get_content_type() != "application/json"
                    or not re.fullmatch(r"[0-9]{1,8}", length) or not 1 <= int(length) <= MAX_UPLOAD + 8192):
                self.send_error(400)
                return
            self.connection.settimeout(10)
            payload = self.rfile.read(int(length))
            if len(payload) != int(length):
                self.send_error(400)
                return
            headers["Content-Type"] = "application/json"
        request = Request(self.server.upstream, data=payload, headers=headers, method=self.command)
        try:
            with build_opener(NoRedirect()).open(request, timeout=45) as response:
                body = response.read(MAX_UPLOAD + 8193)
                if len(body) > MAX_UPLOAD + 8192 or response.headers.get_content_type() != "application/json":
                    self.send_error(502)
                    return
                code = response.status
        except HTTPError as error:
            with error:
                self.send_error(error.code if error.code in (400, 401, 403, 409, 413) else 502)
            return
        except OSError:
            self.send_error(502)
            return
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    do_GET = transfer
    do_POST = transfer


class SaveServer(ThreadingHTTPServer):
    def __init__(self, upstream):
        origin = urlsplit(upstream)
        if (origin.scheme != "https" or not origin.hostname or origin.username is not None
                or origin.query or origin.fragment or origin.path != "/internal/game-save"):
            raise ValueError("Expected the private HTTPS Vault endpoint")
        self.upstream = upstream
        super().__init__((HOST_ADDRESS, SAVE_PORT), SaveHandler)

    def verify_request(self, request, client_address):
        return client_address[0] == GUEST_ADDRESS


def inside_namespace(namespace, factory):
    # Move only a throwaway thread. The worker and its backend HTTP calls
    # remain in the host namespace. The bound socket retains its namespace.
    def create():
        namespace_path = Path("/run/netns") / namespace
        with namespace_path.open("rb") as target:
            os.setns(target.fileno(), os.CLONE_NEWNET)
            return factory()

    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(create).result()


class WindowsLeaseNetwork:
    def __init__(self, runtime, session, *, run=subprocess.run, verify_warm_lease=None):
        owner = runtime.network.session
        if not isinstance(session, UUID) or not isinstance(owner, UUID) or runtime.uplink_cleanup is None:
            raise RuntimeError("Expected a prepared Windows runtime with isolated egress")
        if verify_warm_lease is None and owner != session:
            raise RuntimeError("The Windows network belongs to another lease")
        self.runtime = runtime
        self.session = session
        self.table = "pcg_" + owner.hex
        self.run = run
        self.verify_warm_lease = verify_warm_lease
        self.assert_lease()

    def assert_lease(self):
        if self.verify_warm_lease is not None and self.verify_warm_lease(self.session) is not True:
            raise RuntimeError("The active catalog lease does not own this Windows seat")

    def execute(self, *args, **kwargs):
        return self.run(args, check=True, timeout=10, **kwargs)

    def prepare(self):
        self.assert_lease()
        namespace = self.runtime.network.namespace
        self.execute("ip", "-n", namespace, "address", "replace",
                     f"{HOST_ADDRESS}/24", "dev", self.runtime.media_tap)
        self.execute("ip", "-n", namespace, "link", "set", self.runtime.media_tap, "up")

    @contextmanager
    def saves(self, upstream):
        self.assert_lease()
        with inside_namespace(self.runtime.network.namespace, lambda: SaveServer(upstream)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield
            finally:
                server.shutdown()
                thread.join()

    @contextmanager
    def permit_media(self, peer, port):
        with self.permit_media_endpoints(((peer, port),)):
            yield

    @contextmanager
    def permit_media_addresses(self, addresses):
        self.assert_lease()
        approved = set()
        for peer in addresses:
            address = IPv4Address(peer)
            if not address.is_global or address.is_multicast:
                raise ValueError("Expected an approved public browser IPv4")
            approved.add(str(address))
        if not 1 <= len(approved) <= 4:
            raise ValueError("Expected one to four approved browser addresses")
        added = []
        try:
            for address in sorted(approved):
                element = ("inet", self.table, "browser_ip", "{", address, "}")
                self.execute("nft", "add", "element", *element)
                added.append(element)
            yield
        finally:
            for element in reversed(added):
                self.execute("nft", "delete", "element", *element)

    @contextmanager
    def permit_media_endpoints(self, endpoints, *, include_addresses=True):
        self.assert_lease()
        approved = set()
        for peer, port in endpoints:
            address = IPv4Address(peer)
            if (not address.is_global or address.is_multicast
                    or type(port) is not int or not 1024 <= port <= 65535):
                raise ValueError("Expected approved public UDP media endpoints")
            approved.add((str(address), port))
        if not 1 <= len(approved) <= 4:
            raise ValueError("Expected one to four approved UDP media endpoints")
        added = []
        added_addresses = []
        try:
            if include_addresses:
                for address, _port in sorted(approved):
                    address_element = ("inet", self.table, "browser_ip", "{", address, "}")
                    if address not in added_addresses:
                        self.execute("nft", "add", "element", *address_element)
                        added_addresses.append(address)
            for address, port in sorted(approved):
                element = ("inet", self.table, "browser_udp", "{", address, ".", str(port), "}")
                self.execute("nft", "add", "element", *element)
                added.append(element)
            yield
        finally:
            for element in reversed(added):
                self.execute("nft", "delete", "element", *element)
            for address in reversed(added_addresses):
                self.execute("nft", "delete", "element", "inet", self.table,
                             "browser_ip", "{", address, "}")

    @contextmanager
    def signal(self, exchange):
        self.assert_lease()
        server = inside_namespace(self.runtime.network.namespace, lambda: SignalingServer(exchange))
        with server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield server
            finally:
                try:
                    exchange.close()
                finally:
                    server.shutdown()
                    thread.join()
