"""Short-lived TURN credentials and tightly scoped Windows media endpoints."""
from base64 import b64encode
from dataclasses import dataclass
from hashlib import sha1
import hmac
from ipaddress import IPv4Address
import os
from pathlib import Path
import re
import stat
import time
from urllib.parse import quote


@dataclass(frozen=True)
class TurnSettings:
    host: IPv4Address
    listening_port: int
    relay_min: int
    relay_max: int
    urls: tuple[str, ...]
    secret: bytes


def configured():
    path = Path(os.environ.get(
        "PCG_WINDOWS_TURN_SECRET_FILE",
        Path.home() / ".config/cloudgaming/turn-secret",
    ))
    try:
        metadata = path.stat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & 0o077:
            return None
        secret = path.read_text().strip().encode("ascii")
    except (OSError, UnicodeError):
        return None
    if not 32 <= len(secret) <= 256:
        return None
    try:
        host = IPv4Address(os.environ.get("PCG_WINDOWS_TURN_HOST", "31.97.46.227"))
        listening_port = int(os.environ.get("PCG_WINDOWS_TURN_PORT", "27050"))
        relay_min = int(os.environ.get("PCG_WINDOWS_TURN_RELAY_MIN", "49200"))
        relay_max = int(os.environ.get("PCG_WINDOWS_TURN_RELAY_MAX", "49219"))
    except ValueError:
        return None
    if (not host.is_global or not 1024 <= listening_port <= 65535
            or not 1024 <= relay_min <= relay_max <= 65535):
        return None
    urls = (
        f"turn:{host}:{listening_port}?transport=udp",
        f"turn:{host}:{listening_port}?transport=tcp",
    )
    override = os.environ.get("PCG_WINDOWS_TURN_URLS", "")
    if override:
        urls = tuple(part for part in override.split(",") if part)
        if (not 1 <= len(urls) <= 4
                or any(not re.fullmatch(r"turns?:[^,\s]+", value) for value in urls)):
            return None
    return TurnSettings(host, listening_port, relay_min, relay_max, urls, secret)


def ice_servers(session, *, lan=False, now=None, turn=True):
    servers = []
    stun = os.environ.get("PCG_WINDOWS_CUSTOMER_STUN", "")
    if stun == "stun:31.97.46.227:27049":
        stun = "stun:31.97.46.227:3478"
    if not lan and stun.startswith("stun:"):
        servers.append({"urls": stun})
    settings = configured() if turn else None
    if lan or settings is None:
        return servers
    expires = int(time.time() if now is None else now) + 600
    username = f"{expires}:{session}"
    digest = hmac.new(settings.secret, username.encode("ascii"), sha1).digest()
    credential = b64encode(digest).decode("ascii")
    servers.append({
        "urls": list(settings.urls),
        "username": username,
        "credential": credential,
    })
    return servers


def sender_url(session, *, now=None):
    """Return one short-lived TURN URI for GStreamer's webrtcbin."""
    settings = configured()
    if settings is None:
        return None
    expires = int(time.time() if now is None else now) + 600
    usercombo = f"{expires}:{session}"
    digest = hmac.new(settings.secret, usercombo.encode("ascii"), sha1).digest()
    credential = b64encode(digest).decode("ascii")
    return (
        f"turn://{expires}%3A{quote(str(session), safe='')}:{quote(credential, safe='')}"
        f"@{settings.host}:{settings.listening_port}"
    )


def media_endpoints(sdp, direct_peer, *, lan=False):
    """Accept only the browser's direct UDP candidate or the dedicated TURN relay."""
    if not isinstance(sdp, str) or "\x00" in sdp:
        raise ValueError("Invalid WebRTC answer")
    direct = IPv4Address(direct_peer)
    if direct.is_multicast or (not lan and not direct.is_global):
        raise ValueError("Invalid direct media peer")
    settings = None if lan else configured()
    endpoints = set()
    for line in sdp.splitlines():
        if not line.startswith("a=candidate:"):
            continue
        fields = line.split()
        if len(fields) < 8 or fields[2].lower() != "udp" or fields[6].lower() != "typ":
            continue
        try:
            address = IPv4Address(fields[4])
            port = int(fields[5])
        except ValueError:
            continue
        candidate_type = fields[7].lower()
        if lan and candidate_type == "host" and address == direct and 32768 <= port <= 65535:
            endpoints.add((str(address), port))
        elif not lan and candidate_type in ("host", "srflx") and address == direct and 32768 <= port <= 65535:
            endpoints.add((str(address), port))
        elif (not lan and settings is not None and candidate_type == "relay"
              and address == settings.host and settings.relay_min <= port <= settings.relay_max):
            endpoints.add((str(address), port))
    if not endpoints:
        raise ValueError("No authorized direct or TURN media endpoint")
    return tuple(sorted(endpoints))
