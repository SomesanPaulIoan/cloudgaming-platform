"""Email and catalog configuration for the private pilot."""
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

TERMS_VERSION = "pilot-2026-11-20"
CATALOG = (
    {"id": "rtx-4090", "name": "RTX 4090", "vram": 24, "status": "În selector",
     "description": "24 GB VRAM pentru jocuri și setări grafice solicitante."},
    {"id": "rtx-5080", "name": "RTX 5080", "vram": 16, "status": "În selector",
     "description": "GPU NVIDIA Blackwell cu 16 GB VRAM."},
    {"id": "rtx-4080", "name": "RTX 4080", "vram": 16, "status": "Momentan indisponibilă",
     "description": "Modelul sub care afișăm plăcile din seria RTX 4080."},
)


def normalize_email(value):
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    if len(value) <= 254 and re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-z0-9-]+(?:\.[a-z0-9-]+)+", value):
        return value
    return None


def registration_enabled():
    return os.environ.get("PCG_OPEN_REGISTRATION") == "1"


def smtp_password():
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if directory:
        path = Path(directory) / "smtp-password"
        if path.is_file():
            return path.read_text().strip()
    return os.environ.get("SMTP_PASSWORD", "")


def mail_enabled():
    return (all(os.environ.get(key) for key in ("SMTP_HOST", "SMTP_FROM"))
            and (not os.environ.get("SMTP_USER") or bool(smtp_password())))


def send_verification(address, token):
    message = EmailMessage()
    message["From"] = os.environ["SMTP_FROM"]
    message["To"] = address
    message["Subject"] = "Confirmă adresa pentru Cloud Gaming"
    url = os.environ["APP_ORIGIN"] + "/confirma-email#" + token
    message.set_content(f"Confirmă adresa de email pentru cererea ta de acces la CloudGaming.ro. După confirmare, un administrator va analiza solicitarea.\n\n{url}\n\n"
                        "Linkul expiră în 24 de ore. Dacă nu ai cerut un cont, ignoră acest mesaj.")
    send_mail(message)


def send_mail(message):
    with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "465")),
                          context=ssl.create_default_context(), timeout=8) as smtp:
        if os.environ.get("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], smtp_password())
        smtp.send_message(message)


def enqueue_access_notification(conn, account):
    conn.execute("""INSERT INTO access_request_notifications(account_id)
        SELECT r.account_id FROM account_access_requests r JOIN accounts a ON a.id=r.account_id
        WHERE r.account_id=%s AND r.approved_at IS NULL AND a.email_verified_at IS NOT NULL
        ON CONFLICT (account_id) DO NOTHING""", (account,))
