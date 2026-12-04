"""Email and catalog configuration for CloudGaming.ro."""
from datetime import datetime, timezone
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime, make_msgid, parseaddr
from pathlib import Path

TERMS_VERSION = "2026-12-04"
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


def send_password_reset(address, token):
    message = EmailMessage()
    message["From"] = os.environ["SMTP_FROM"]
    message["To"] = address
    message["Subject"] = "Resetează parola CloudGaming.ro"
    url = os.environ["APP_ORIGIN"] + "/reseteaza-parola#" + token
    message.set_content(f"Folosește acest link pentru a seta o parolă nouă:\n\n{url}\n\n"
                        "Linkul expiră în 30 de minute. Dacă nu ai cerut resetarea, ignoră acest mesaj.")
    send_mail(message)


def send_access_approved(address):
    message = EmailMessage()
    message["From"] = os.environ["SMTP_FROM"]
    message["To"] = address
    message["Subject"] = "Contul tău CloudGaming.ro este activ"
    message["Message-ID"] = make_msgid(domain="cloudgaming.ro")
    message.set_content(
        "Bine ai venit pe CloudGaming.ro!\n\n"
        "Contul tău a fost activat. Poți alege jocul preferat, poți folosi timpul "
        "disponibil în cont și poți începe o sesiune direct din browser.\n\n"
        "Accesul rămâne supus disponibilității normale a infrastructurii, soldului "
        "și regulilor de securitate.\n\n"
        f"Intră în cont: {os.environ.get('APP_ORIGIN', 'https://cloudgaming.ro')}/conectare\n"
    )
    send_mail(message)


def send_mail(message):
    host = os.environ["SMTP_HOST"]
    port_file = Path(__file__).resolve().parent / "runtime/smtp-port"
    try:
        port = int(port_file.read_text().strip())
    except FileNotFoundError:
        port = int(os.environ.get("SMTP_PORT", "465"))
    recipient = parseaddr(message["To"])[1]
    sender = parseaddr(message["From"])[1]
    if host == "smtp.gmail.com" and port == 587 and sender == os.environ.get("SMTP_USER"):
        message.replace_header("From", sender)
    if "Date" not in message:
        message["Date"] = format_datetime(datetime.now(timezone.utc))
    if "Message-ID" not in message:
        message["Message-ID"] = make_msgid(domain="cloudgaming.ro")
    context = ssl.create_default_context()
    if port == 587:
        connection = smtplib.SMTP(host, port, timeout=8)
    else:
        connection = smtplib.SMTP_SSL(host, port, context=context, timeout=8)
    with connection as smtp:
        if port == 587:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
        if os.environ.get("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], smtp_password())
        smtp.sendmail(sender, [recipient], message.as_bytes(policy=SMTP))


def enqueue_access_notification(conn, account):
    conn.execute("""INSERT INTO access_request_notifications(account_id)
        SELECT r.account_id FROM account_access_requests r JOIN accounts a ON a.id=r.account_id
        WHERE r.account_id=%s AND r.approved_at IS NULL AND a.email_verified_at IS NOT NULL
        ON CONFLICT (account_id) DO NOTHING""", (account,))


def enqueue_approval_notification(conn, account):
    conn.execute("""INSERT INTO account_approved_notifications(account_id)
        SELECT id FROM accounts
        WHERE id=%s AND access_status='APPROVED' AND email_verified_at IS NOT NULL
        ON CONFLICT (account_id) DO NOTHING""", (account,))
