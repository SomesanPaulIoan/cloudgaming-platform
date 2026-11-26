"""Steam OpenID 2.0 identity and optional public library lookup."""
from datetime import datetime, timedelta, timezone
import json
import re
from urllib.parse import urlencode
import requests

PROVIDER = "https://steamcommunity.com/openid/login"
NAMESPACE = "http://specs.openid.net/auth/2.0"
IDENTIFIER = "http://specs.openid.net/auth/2.0/identifier_select"
LIBRARY = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
SIGNED = {"op_endpoint", "return_to", "response_nonce", "assoc_handle", "claimed_id", "identity"}


def return_to(origin, state):
    return origin + "/auth/steam/callback?" + urlencode({"state": state})


def authorization_url(origin, state):
    return PROVIDER + "?" + urlencode({
        "openid.ns": NAMESPACE, "openid.mode": "checkid_setup",
        "openid.return_to": return_to(origin, state), "openid.realm": origin + "/",
        "openid.identity": IDENTIFIER, "openid.claimed_id": IDENTIFIER,
    })


def verify(fields, origin, state, *, now=None):
    if not isinstance(fields, dict) or any(
        not k.startswith("openid.") or not isinstance(v, str) or len(v) > 1500
        for k, v in fields.items()
    ):
        raise ValueError("Răspuns Steam invalid.")
    identity = fields.get("openid.claimed_id", "")
    match = re.fullmatch(r"https://steamcommunity\.com/openid/id/(7656[0-9]{13})", identity)
    if (not match or fields.get("openid.identity") != identity
        or fields.get("openid.ns") != NAMESPACE or fields.get("openid.mode") != "id_res"
        or fields.get("openid.op_endpoint") != PROVIDER
        or fields.get("openid.return_to") != return_to(origin, state)
        or not SIGNED.issubset(fields.get("openid.signed", "").split(","))
        or any(not fields.get("openid." + name) for name in SIGNED)
        or not fields.get("openid.sig")):
        raise ValueError("Răspuns Steam invalid.")
    nonce = fields["openid.response_nonce"]
    if not 21 <= len(nonce) <= 255:
        raise ValueError("Răspuns Steam invalid.")
    issued = datetime.strptime(nonce[:20], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    if abs((now or datetime.now(timezone.utc)) - issued) > timedelta(minutes=5):
        raise ValueError("Răspunsul Steam a expirat.")
    response = requests.post(PROVIDER, data={**fields, "openid.mode": "check_authentication"},
                             timeout=(3, 5), allow_redirects=False)
    if response.status_code != 200 or [line for line in response.text.splitlines()
                                        if line.startswith("is_valid:")] != ["is_valid:true"]:
        raise ValueError("Steam nu a confirmat autentificarea.")
    return match[1], nonce


def owned_games(steam_id, key, catalog_ids=()):
    allowed = set(catalog_ids)
    arguments = {"steamid": steam_id, "include_played_free_games": True}
    if allowed:
        arguments["appids_filter"] = sorted(allowed)
    response = requests.get(LIBRARY, params={"key": key, "input_json": json.dumps(arguments)},
                            timeout=(3, 5), allow_redirects=False)
    if response.status_code != 200:
        # Do not raise HTTPError, which embeds the API key in the request URL.
        raise RuntimeError("Biblioteca Steam nu este disponibilă temporar.")
    data = response.json().get("response", {})
    count, games = data.get("game_count"), data.get("games", [])
    if type(count) is not int or not isinstance(games, list) or count != len(games):
        return None
    return sorted({item["appid"] for item in games if isinstance(item, dict)
                   and type(item.get("appid")) is int and 0 < item["appid"] <= 2147483647
                   and (not allowed or item["appid"] in allowed)})
