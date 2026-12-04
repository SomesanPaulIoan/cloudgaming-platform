#!/usr/bin/env python3
"""Run off-host: alert when the public CloudGaming.ro service is unreachable."""
import json
import os
from pathlib import Path
import time
from urllib.request import urlopen

from account_services import normalize_email, send_mail
from email.message import EmailMessage


def probe(url):
    with urlopen(url, timeout=10) as response:
        body = response.read(4096)
        return response.status == 200 and b'"ok":true' in body.replace(b" ", b"")


def transition(state, healthy, *, now=None, threshold=3, cooldown=900):
    now = time.time() if now is None else now
    if healthy:
        recovery = state.get("alerted", False)
        return {"failures": 0, "alerted": False, "last_alert": state.get("last_alert", 0)}, recovery
    failures = int(state.get("failures", 0)) + 1
    alerted = bool(state.get("alerted", False))
    last_alert = float(state.get("last_alert", 0))
    should_alert = failures >= threshold and (
        not alerted or (now - last_alert >= cooldown and failures % threshold == 0))
    return {"failures": failures, "alerted": alerted or should_alert,
            "last_alert": now if should_alert else last_alert}, should_alert


def load_state(path):
    try:
        value = json.loads(Path(path).read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def save_state(path, state):
    target = Path(path)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = target.with_suffix(".new")
    with open(temporary, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        json.dump(state, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(target)


def message(recipient, *, recovery):
    value = EmailMessage()
    value["From"] = os.environ["SMTP_FROM"]
    value["To"] = recipient
    if recovery:
        value["Subject"] = "CloudGaming.ro — serviciu restabilit"
        value.set_content("Monitorizarea externă confirmă că https://cloudgaming.ro răspunde din nou.")
    else:
        value["Subject"] = "Eroare critica la cloudgaming.ro backend indisponibil"
        value.set_content(
            "Monitorizarea externă nu poate accesa https://cloudgaming.ro/health.\n"
            "Verifică imediat VPS-ul, reverse proxy-ul, baza de date și rețeaua publică.\n"
            "Alerta este deduplicată și va fi retrimisă doar la intervale controlate."
        )
    return value


def check(*, state_path, url, recipient, probe_fn=probe, send_fn=send_mail, now=None):
    previous = load_state(state_path)
    healthy = bool(probe_fn(url))
    state, should_alert = transition(previous, healthy, now=now)
    recovery = healthy and bool(previous.get("alerted"))
    state["checked_at"] = time.time() if now is None else now
    save_state(state_path, state)
    if should_alert or recovery:
        send_fn(message(recipient, recovery=recovery))
    return state


if __name__ == "__main__":
    monitor_url = os.environ.get("PCG_EXTERNAL_MONITOR_URL", "https://cloudgaming.ro/health")
    recipient = normalize_email(os.environ.get(
        "PCG_ALERT_NOTIFICATION_TO", "paul.somesan02@gmail.com"))
    if not recipient:
        raise SystemExit("PCG_ALERT_NOTIFICATION_TO is invalid")
    state_path = os.environ.get("PCG_EXTERNAL_MONITOR_STATE",
                                "/var/lib/cloudgaming-external-monitor/state.json")
    check(state_path=state_path, url=monitor_url, recipient=recipient)
