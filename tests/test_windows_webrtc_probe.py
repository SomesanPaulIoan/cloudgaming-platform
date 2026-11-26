from concurrent.futures import ThreadPoolExecutor
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from urllib.error import HTTPError
from urllib.request import Request, urlopen

spec = spec_from_file_location("windows_webrtc_probe", Path(__file__).resolve().parents[1]
                               / "scripts/windows-webrtc-probe.py")
module = module_from_spec(spec)
spec.loader.exec_module(module)

OFFER = b"v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n"
ANSWER = OFFER + b"a=candidate:1 1 UDP 2122260223 31.97.46.227 50101 typ host\r\n"


class WindowsWebRTCProbeTests(TestCase):
    def test_single_use_whip_with_fixed_external_peer(self):
        with TemporaryDirectory() as directory:
            peer = Path(directory) / "peer"
            with module.Probe(0, "test-capability", peer) as server:
                serve = Thread(target=server.serve_forever, daemon=True)
                serve.start()
                try:
                    base = "http://127.0.0.1:" + str(server.server_port)
                    api = base + server.prefix

                    def post(route, body, content_type="application/sdp"):
                        request = Request(api + route, data=body,
                                          headers={"Content-Type": content_type})
                        return urlopen(request, timeout=2)

                    with self.assertRaises(HTTPError) as unauthorized:
                        urlopen(base + "/wrong/", timeout=2)
                    self.assertEqual(unauthorized.exception.code, 404)
                    with self.assertRaises(HTTPError) as bad_type:
                        post("whip", OFFER, "text/plain")
                    self.assertEqual(bad_type.exception.code, 415)
                    with ThreadPoolExecutor(max_workers=1) as operator:
                        waiting_sender = operator.submit(post, "whip", OFFER)
                        with urlopen(api + "offer", timeout=2) as fetched:
                            self.assertEqual(fetched.read(), OFFER)
                        with self.assertRaises(HTTPError) as unapproved_peer:
                            post("answer", ANSWER.replace(b"31.97.46.227", b"192.168.1.1"))
                        self.assertEqual(unapproved_peer.exception.code, 422)
                        self.assertFalse(peer.exists())
                        with post("answer", ANSWER) as submitted:
                            self.assertEqual(submitted.status, 204)
                        with waiting_sender.result(timeout=2) as response:
                            self.assertEqual(response.status, 201)
                            self.assertEqual(response.read(), ANSWER)
                            self.assertEqual(response.headers["Location"], server.prefix + "resource")
                    self.assertEqual(peer.read_text().strip(), "50101")
                    with self.assertRaises(HTTPError) as repeated:
                        post("whip", OFFER)
                    self.assertEqual(repeated.exception.code, 409)
                    with urlopen(Request(api + "resource", method="DELETE"), timeout=2) as revoked:
                        self.assertEqual(revoked.status, 204)
                    with self.assertRaises(HTTPError) as after_revoke:
                        urlopen(api + "offer", timeout=2)
                    self.assertEqual(after_revoke.exception.code, 410)
                    with self.assertRaises(HTTPError) as answer_after_revoke:
                        post("answer", ANSWER)
                    self.assertEqual(answer_after_revoke.exception.code, 410)
                finally:
                    server.shutdown()
                    serve.join(3)
