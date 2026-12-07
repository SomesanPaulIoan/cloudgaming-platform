"""Deliver queued confirmation notifications to the configured platform owner."""
from email.message import EmailMessage
import logging
import os
import smtplib
import time

from account_services import deliver_lifecycle_email, mail_enabled, normalize_email, send_mail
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


def deliver_owner_event(recipient):
    with db() as conn:
        item = conn.execute("""SELECT n.id,n.attempts,n.contact_id,n.order_id,
                   c.email AS contact_email,c.message,o.hours,o.amount,o.billing->>'email' AS buyer_email
            FROM owner_event_notifications n
            LEFT JOIN contact_messages c ON c.id=n.contact_id
            LEFT JOIN commerce_orders o ON o.id=n.order_id
            WHERE n.sent_at IS NULL AND n.next_attempt_at<=now()
            ORDER BY n.next_attempt_at,n.id LIMIT 1 FOR UPDATE OF n SKIP LOCKED""").fetchone()
        if not item:
            return False
        message = EmailMessage()
        message["From"] = os.environ["SMTP_FROM"]
        message["To"] = recipient
        message["Message-ID"] = f"<owner-event-{item['id']}@cloudgaming.ro>"
        if item["contact_id"] is not None:
            message["Subject"] = "CloudGaming.ro — mesaj nou de contact"
            reply = normalize_email(item["contact_email"])
            if reply:
                message["Reply-To"] = reply
            message.set_content(
                f"Mesaj primit de la {item['contact_email']}:\n\n{item['message']}\n"
            )
        else:
            message["Subject"] = "CloudGaming.ro — plată confirmată"
            message.set_content(
                f"Pachet: {item['hours']} ore\n"
                f"Sumă: {item['amount'] // 100} lei\n"
                f"Cumpărător: {item['buyer_email']}\n"
                f"Comandă: {item['order_id']}\n"
            )
        try:
            send_mail(message)
        except (OSError, ValueError, smtplib.SMTPException) as exc:
            delay = min(6 * 3600, 30 * 2 ** min(item["attempts"], 10))
            conn.execute("""UPDATE owner_event_notifications SET attempts=attempts+1,
                next_attempt_at=clock_timestamp() + (%s * interval '1 second') WHERE id=%s""",
                (delay,item["id"]))
            LOG.warning("Owner event notification will retry (%s)",type(exc).__name__)
        else:
            conn.execute("UPDATE owner_event_notifications SET sent_at=clock_timestamp() WHERE id=%s",
                         (item["id"],))
            LOG.info("Owner event notification accepted by SMTP")
        return True


def deliver_customer_lifecycle():
    with db() as conn:
        conn.execute("""UPDATE account_lifecycle_emails SET state='REVIEW'
            WHERE state='SENDING' AND claimed_at<now()-interval '2 minutes'""")
        item = conn.execute("""SELECT account_id FROM account_lifecycle_emails
            WHERE state IN ('PENDING','REVIEW') AND next_attempt_at<=now()
            ORDER BY next_attempt_at,account_id LIMIT 1
            FOR UPDATE SKIP LOCKED""").fetchone()
        if not item:
            return False
        result = deliver_lifecycle_email(conn, item["account_id"])
        if result:
            LOG.info("Customer lifecycle email result for account %s: %s",
                     item["account_id"], result)
        return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    recipient = normalize_email(os.environ.get("PCG_ACCESS_NOTIFICATION_TO"))
    if not recipient or not mail_enabled():
        raise SystemExit("Notification recipient and SMTP are required")
    events_recipient = normalize_email(os.environ.get("PCG_OWNER_EVENT_NOTIFICATION_TO"))
    while True:
        access_delivered = deliver_one(recipient)
        event_delivered = events_recipient and deliver_owner_event(events_recipient)
        customer_delivered = deliver_customer_lifecycle()
        if not access_delivered and not event_delivered and not customer_delivered:
            time.sleep(10)
