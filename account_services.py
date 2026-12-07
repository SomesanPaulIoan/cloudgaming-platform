"""Email and catalog configuration for the private pilot."""
from datetime import datetime, timezone
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime, make_msgid, parseaddr
from html import escape
from pathlib import Path

TERMS_VERSION = "2026-12-07"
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


def normalize_phone(value, default_prefix="+40"):
    if not isinstance(value, str):
        return None
    compact = re.sub(r"[\s().-]", "", value.strip())
    if not compact:
        return None
    if compact.startswith("00"):
        compact = "+" + compact[2:]
    if not compact.startswith("+"):
        prefix = re.sub(r"\D", "", default_prefix)
        national = compact.lstrip("0")
        compact = f"+{prefix}{national}"
    if re.fullmatch(r"\+[1-9][0-9]{7,14}", compact):
        return compact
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


def _mail_document(*, heading, intro, button, url, footer, note=None):
    safe_heading = escape(heading)
    safe_intro = escape(intro).replace("\n\n", '</p><p style="margin:0 0 18px;color:#a0a8ba;font-size:16px;line-height:1.7">').replace("\n", "<br>")
    safe_button = escape(button)
    safe_url = escape(url, quote=True)
    safe_footer = escape(footer).replace("&lt;br&gt;", "<br>")
    safe_note = f'<p style="margin:20px 0 0;color:#8891a4;font-size:13px;line-height:1.6">{escape(note)}</p>' if note else ""
    return f"""<!doctype html>
<html lang="ro"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{safe_heading}</title></head>
<body style="margin:0;padding:0;background:#080a0f;color:#f7f8fc;font-family:Arial,Helvetica,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:#080a0f">
<tr><td align="center" style="padding:36px 14px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:600px;background:#0e1119;border:1px solid #262a36;border-radius:18px;overflow:hidden">
<tr><td style="padding:26px 32px;border-bottom:1px solid #222631">
<span style="display:inline-block;width:26px;height:26px;line-height:26px;text-align:center;border-radius:7px;background:#795bff;color:#fff;font-weight:800">C</span>
<span style="font-size:18px;font-weight:800;letter-spacing:-.5px;margin-left:8px;color:#f7f8fc">CloudGaming<span style="color:#a99aff">.ro</span></span>
</td></tr>
<tr><td style="padding:38px 32px 34px">
<h1 style="margin:0 0 18px;font-size:30px;line-height:1.18;letter-spacing:-1px;color:#f7f8fc">{safe_heading}</h1>
<p style="margin:0 0 26px;color:#a0a8ba;font-size:16px;line-height:1.7">{safe_intro}</p>
<table role="presentation" cellspacing="0" cellpadding="0" border="0"><tr><td style="border-radius:10px;background:#795bff">
<a href="{safe_url}" style="display:inline-block;padding:14px 22px;color:#fff;font-size:15px;font-weight:700;text-decoration:none">{safe_button}</a>
</td></tr></table>
<p style="margin:24px 0 0;color:#8891a4;font-size:13px;line-height:1.65">Dacă butonul nu funcționează, deschide acest link:<br>
<a href="{safe_url}" style="color:#a99aff;word-break:break-all">{safe_url}</a></p>
{safe_note}
<p style="margin:28px 0 0;padding-top:20px;border-top:1px solid #222631;color:#a0a8ba;font-size:14px;line-height:1.65">{safe_footer}</p>
</td></tr>
<tr><td style="padding:18px 32px;background:#0a0d14;color:#697185;font-size:12px;line-height:1.5">
CloudGaming.ro · Gaming direct din browser, pe infrastructură NVIDIA RTX.
</td></tr></table></td></tr></table></body></html>"""


def send_verification(address, token):
    message = EmailMessage()
    message["From"] = os.environ["SMTP_FROM"]
    message["To"] = address
    message["Subject"] = "Confirmă-ți adresa de email | CloudGaming.ro"
    url = os.environ["APP_ORIGIN"] + "/confirma-email?token=" + token
    message.set_content(
        "Bună!\n\n"
        "Îți mulțumim că ți-ai creat un cont pe CloudGaming.ro.\n\n"
        "Pentru a continua, confirmă adresa ta de email folosind linkul de mai jos:\n\n"
        f"{url}\n\n"
        "După confirmare, un administrator va verifica și aproba accesul tău la platformă.\n\n"
        "Dacă nu ai creat acest cont, poți ignora mesajul.\n\n"
        "Echipa CloudGaming.ro\n"
    )
    message.add_alternative(_mail_document(
        heading="Confirmă-ți adresa de email",
        intro="Îți mulțumim că ți-ai creat un cont pe CloudGaming.ro. Pentru a continua, confirmă adresa folosind butonul de mai jos.",
        button="Confirmă adresa de email",
        url=url,
        footer="După confirmare, un administrator va verifica și aproba accesul tău la platformă.<br><br>Dacă nu ai creat acest cont, poți ignora mesajul.<br><br>Echipa CloudGaming.ro",
        note="Linkul expiră în 24 de ore.",
    ), subtype="html")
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


def send_approval_email(address, *, beta_mode=True):
    message = EmailMessage()
    message["From"] = os.environ["SMTP_FROM"]
    message["To"] = address
    message["Subject"] = "Ai primit acces la CloudGaming.ro! 🎮"
    url = os.environ["APP_ORIGIN"] + "/cont#jocuri"
    if beta_mode:
        intro = (
            "Avem o veste bună: contul tău CloudGaming.ro a fost aprobat!\n\n"
            "De acum poți explora biblioteca noastră, folosi pachetele de ore și începe să te joci direct din browser.\n\n"
            "Dacă ești eligibil pentru oferta de bun venit, ai la dispoziție și prima oră gratuită de gaming.\n\n"
            f"{url}\n\n"
            "Îți mulțumim că faci parte dintre primii utilizatori CloudGaming.ro.\n\n"
            "În perioada beta, este posibil să te contactăm pentru a afla cum a fost experiența ta. "
            "Feedbackul tău ne ajută să îmbunătățim platforma înainte de lansarea oficială.\n\n"
            "Ne vedem în joc!\n\nEchipa CloudGaming.ro\n"
        )
        footer = (
            "Îți mulțumim că faci parte dintre primii utilizatori CloudGaming.ro.<br><br>"
            "În perioada beta, este posibil să te contactăm pentru feedback. "
            "Feedbackul tău ne ajută să îmbunătățim platforma.<br><br>Ne vedem în joc!<br>"
            "Echipa CloudGaming.ro"
        )
        html_intro = (
            "Contul tău CloudGaming.ro a fost aprobat. "
            "De acum poți explora biblioteca noastră, folosi pachetele de ore și începe să te joci direct din browser.\n\n"
            "Dacă ești eligibil pentru oferta de bun venit, ai la dispoziție și prima oră gratuită de gaming."
        )
    else:
        intro = (
            "Avem o veste bună: contul tău CloudGaming.ro este activ!\n\n"
            "De acum poți explora biblioteca noastră, folosi pachetele de ore și începe să te joci direct din browser.\n\n"
            f"{url}\n\nNe vedem în joc!\n\nEchipa CloudGaming.ro\n"
        )
        footer = "Contul tău este activ. Ne vedem în joc!<br><br>Echipa CloudGaming.ro"
        html_intro = (
            "Contul tău CloudGaming.ro este activ. "
            "De acum poți explora biblioteca noastră, folosi pachetele de ore și începe să te joci direct din browser."
        )
    message.set_content(
        "Bună!\n\n" + intro
    )
    message.add_alternative(_mail_document(
        heading="Ai primit acces la CloudGaming.ro!",
        intro=html_intro,
        button="Începe să te joci",
        url=url,
        footer=footer,
    ), subtype="html")
    send_mail(message)


def send_access_approved(address):
    """Compatibility entry point used by the durable approval mailer."""
    send_approval_email(address, beta_mode=True)


def enqueue_lifecycle_email(conn, account, beta_mode):
    kind = "APPROVAL" if beta_mode else "COMMERCIAL_WELCOME"
    conn.execute("""INSERT INTO account_lifecycle_emails(account_id,kind)
        VALUES (%s,%s) ON CONFLICT (account_id,kind) DO NOTHING""", (account, kind))


def deliver_lifecycle_email(conn, account):
    item = conn.execute("""UPDATE account_lifecycle_emails SET state='SENDING',claimed_at=now()
        WHERE account_id=%s AND state IN ('PENDING','REVIEW') AND next_attempt_at<=now()
        RETURNING kind,attempts""", (account,)).fetchone()
    if not item:
        return None
    address = conn.execute("SELECT email FROM accounts WHERE id=%s", (account,)).fetchone()
    if not address or not address["email"]:
        conn.execute("""UPDATE account_lifecycle_emails SET state='REVIEW',
            last_error='Cont fără adresă de email' WHERE account_id=%s AND kind=%s""",
            (account, item["kind"]))
        return "review"
    try:
        send_approval_email(address["email"], beta_mode=item["kind"] == "APPROVAL")
    except (OSError, smtplib.SMTPException, ValueError, KeyError) as exc:
        delay = min(6 * 3600, 30 * 2 ** min(item["attempts"], 10))
        conn.execute("""UPDATE account_lifecycle_emails SET state='PENDING',
            attempts=attempts+1,next_attempt_at=now()+(%s*interval '1 second'),
            last_error=%s WHERE account_id=%s AND kind=%s""",
            (delay, type(exc).__name__, account, item["kind"]))
        return "retry"
    conn.execute("""UPDATE account_lifecycle_emails SET state='SENT',sent_at=now(),
        claimed_at=NULL,last_error=NULL WHERE account_id=%s AND kind=%s""",
        (account, item["kind"]))
    return "sent"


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
