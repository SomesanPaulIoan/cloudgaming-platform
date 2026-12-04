"""Short-lived proof of the public IPv4 observed by the IPv4 HTTPS ingress."""
from hmac import compare_digest, digest
from pathlib import Path

from itsdangerous import BadData, URLSafeTimedSerializer

from windows_customer_stream import public_peer

ORIGIN = "https://cloudgaming.ro"
URL = "https://31.97.46.227/api/windows-ipv4/prove"
KEY = Path.home() / ".config/private-cloud-gaming/windows-ipv4-proof-key"


def _key():
    try:
        return KEY.read_bytes()
    except FileNotFoundError:
        return None


def _serializer(key, kind):
    return URLSafeTimedSerializer(key, salt=f"windows-ipv4-{kind}")


def _binding(key, login, request_id):
    return digest(key, f"{login}:{request_id}".encode(), "sha256").hex()


def challenge(login, request_id):
    key = _key()
    if not key or not login:
        return None
    return _serializer(key, "challenge").dumps(_binding(key, login, request_id))


def prove(ticket, address):
    key = _key()
    peer = public_peer(address)
    if not key or not peer or not ticket or len(ticket) > 512:
        return None
    try:
        binding = _serializer(key, "challenge").loads(ticket, max_age=60)
    except BadData:
        return None
    return _serializer(key, "peer").dumps([binding, peer])


def verify(proof, login, request_id):
    key = _key()
    if not key or not login or not isinstance(proof, str) or len(proof) > 512:
        return None
    try:
        binding, peer = _serializer(key, "peer").loads(proof, max_age=60)
    except (BadData, ValueError, TypeError):
        return None
    if isinstance(binding, str) and compare_digest(binding, _binding(key, login, request_id)):
        return public_peer(peer)
