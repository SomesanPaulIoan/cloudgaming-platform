"""Deliver queued confirmation notifications to the configured platform owner."""
from email.message import EmailMessage
import logging
import os
import smtplib
import time

from account_services import mail_enabled, normalize_email, send_mail
from app import db

LOG = logging.getLogger(__name__)


def deliver_one(recipient):
    with db() as conn:
        item = conn.execute("""SELECT n.account_id,n.attempts,a.email
            FROM access_request_notifications n JOIN accounts a ON a.id=n.account_id
            WHERE n.sent_at IS NULL AND n.next_attempt_at<=now()
            ORDER BY n.next_attempt_at,n.account_id LIMIT 1 FOR UPDATE OF n SKIP LOCKED""").fetchone()
        if not item:
            return False
        message = EmailMessage()
        message["From"] = os.environ["SMTP_FROM"]
        message["To"] = recipient
        message["Subject"] = "CloudGaming.ro — solicitare nouă de acces"
        message["Message-ID"] = f"<access-request-{item['account_id']}@cloudgaming.ro>"
        message.set_content(
            f"{item['email']} și-a confirmat adresa de email pentru CloudGaming.ro.\n\n"
            "Deschide lista de cereri pentru a verifica și aproba solicitarea:\n"
            "https://cloudgaming.ro/cont#administrare\n"
        )
        try:
            send_mail(message)
        except (OSError, ValueError, smtplib.SMTPException) as exc:
            delay = min(6 * 3600, 30 * 2 ** min(item["attempts"], 10))
            conn.execute("""UPDATE access_request_notifications SET attempts=attempts+1,
                next_attempt_at=clock_timestamp() + (%s * interval '1 second') WHERE account_id=%s""",
                (delay, item["account_id"]))
            LOG.warning("Access request notification will retry in %s s (%s)", delay, type(exc).__name__)
        else:
            conn.execute("""UPDATE access_request_notifications SET sent_at=clock_timestamp()
                WHERE account_id=%s""", (item["account_id"],))
            LOG.info("Access request notification delivered to SMTP")
        return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    recipient = normalize_email(os.environ.get("PCG_ACCESS_NOTIFICATION_TO"))
    if not recipient or not mail_enabled():
        raise SystemExit("Notification recipient and SMTP are required")
    while True:
        if not deliver_one(recipient):
            time.sleep(10)
