#!/usr/bin/env python3
"""Run off-host: alert when the public CloudGaming.ro service is unreachable."""
import json
import os
from pathlib import Path
import socket
import ssl
import time
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from account_services import normalize_email, send_mail
from email.message import EmailMessage


def probe(url):
    request = Request(url, headers={"User-Agent": "CloudGamingMonitor/1.0"})
    try:
        with urlopen(request, timeout=10) as response:
            body = response.read(4096)
            if response.status != 200 or b'"ok":true' not in body.replace(b" ", b""):
                return False
            try:
                payload = json.loads(body)
            except ValueError:
                return False
            return payload.get("alert_monitor_ok") is not False
    except (HTTPError, URLError, TimeoutError, OSError):
        return False


def certificate_days(url):
    target = urlsplit(url)
    if target.scheme != "https" or not target.hostname:
        return None
    context = ssl.create_default_context()
    with socket.create_connection((target.hostname, target.port or 443), timeout=10) as raw:
        with context.wrap_socket(raw, server_hostname=target.hostname) as secure:
            expires = ssl.cert_time_to_seconds(secure.getpeercert()["notAfter"])
    return max(0, int((expires - time.time()) // 86400))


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


def message(recipient, *, recovery, test=False):
    value = EmailMessage()
    value["From"] = os.environ["SMTP_FROM"]
    value["To"] = recipient
    if test:
        value["Subject"] = "Eroare critica la cloudgaming.ro TEST monitor extern"
        value.set_content(
            "TEST al monitorului independent CloudGaming.ro.\n"
            "Livrarea confirmă că alertarea poate porni de pe hostul extern."
        )
    elif recovery:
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


def self_test(recipient, *, send_fn=send_mail):
    send_fn(message(recipient, recovery=False, test=True))


def certificate_message(recipient, days, *, renewed=False):
    value = EmailMessage()
    value["From"] = os.environ["SMTP_FROM"]
    value["To"] = recipient
    if renewed:
        value["Subject"] = "CloudGaming.ro — certificat HTTPS reînnoit"
        value.set_content("Monitorizarea externă confirmă că certificatul HTTPS este valid pentru cel puțin 14 zile.")
    else:
        value["Subject"] = f"Eroare critica la cloudgaming.ro certificat HTTPS expira in {days} zile"
        value.set_content(
            f"Certificatul HTTPS pentru cloudgaming.ro expiră în aproximativ {days} zile.\n"
            "Reînnoiește certificatul și verifică automatizarea."
        )
    return value


def check(*, state_path, url, recipient, probe_fn=probe, cert_fn=certificate_days,
          send_fn=send_mail, now=None, certificate_threshold_days=14):
    previous = load_state(state_path)
    healthy = bool(probe_fn(url))
    state, should_alert = transition(previous, healthy, now=now)
    recovery = healthy and bool(previous.get("alerted"))
    try:
        certificate = cert_fn(url)
    except (OSError, ssl.SSLError, TimeoutError, ValueError):
        certificate = None
    certificate_alerted = bool(previous.get("certificate_alerted", False))
    certificate_alert = certificate is not None and certificate < certificate_threshold_days
    certificate_recovery = (certificate is not None and certificate >= certificate_threshold_days
                            and certificate_alerted)
    if certificate is not None:
        state["certificate_days"] = certificate
        state["certificate_alerted"] = certificate_alert
    else:
        state["certificate_days"] = previous.get("certificate_days")
        state["certificate_alerted"] = certificate_alerted
    state["checked_at"] = time.time() if now is None else now
    save_state(state_path, state)
    if should_alert or recovery:
        send_fn(message(recipient, recovery=recovery))
    if certificate_alert and not certificate_alerted:
        send_fn(certificate_message(recipient, certificate))
    elif certificate_recovery:
        send_fn(certificate_message(recipient, certificate, renewed=True))
    return state


if __name__ == "__main__":
    monitor_url = os.environ.get("PCG_EXTERNAL_MONITOR_URL", "https://cloudgaming.ro/health")
    recipient = normalize_email(os.environ.get(
        "PCG_ALERT_NOTIFICATION_TO", "paul.somesan02@gmail.com"))
    if not recipient:
        raise SystemExit("PCG_ALERT_NOTIFICATION_TO is invalid")
    state_path = os.environ.get("PCG_EXTERNAL_MONITOR_STATE",
                                "/var/lib/cloudgaming-external-monitor/state.json")
    if os.environ.get("PCG_EXTERNAL_MONITOR_SELF_TEST") == "1":
        self_test(recipient)
    else:
        check(state_path=state_path, url=monitor_url, recipient=recipient)
