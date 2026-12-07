"""Deliver durable account, compensation and incident notifications."""
from datetime import datetime, timezone
from email.message import EmailMessage
import logging
import os
import smtplib
import time

from account_services import mail_enabled, normalize_email, send_approval_email, send_mail
import platform_config
from app import db
from health_monitor import sweep as sweep_health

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


def retry_or_finish(conn, table, key, value, exc):
    delay = min(6 * 3600, 30 * 2 ** min(value, 10))
    conn.execute(f"""UPDATE {table} SET attempts=attempts+1,
        next_attempt_at=clock_timestamp() + (%s * interval '1 second')
        WHERE {"account_id" if table == "account_approved_notifications" else "claim_id" if table == "compensation_notifications" else "id"}=%s""",
        (delay, key))
    LOG.warning("%s notification will retry in %s s (%s)", table, delay, type(exc).__name__)


def deliver_approval():
    with db() as conn:
        item = conn.execute("""SELECT n.account_id,n.attempts,a.email
            FROM account_approved_notifications n JOIN accounts a ON a.id=n.account_id
            WHERE n.sent_at IS NULL AND n.next_attempt_at<=clock_timestamp()
              AND a.access_status='APPROVED' AND a.email_verified_at IS NOT NULL
            ORDER BY n.next_attempt_at,n.account_id
            LIMIT 1 FOR UPDATE OF n SKIP LOCKED""").fetchone()
        if not item:
            return False
        try:
            beta_mode = platform_config.load(conn)["beta_registration_mode"]
            send_approval_email(item["email"], beta_mode=beta_mode)
        except (OSError, ValueError, smtplib.SMTPException) as exc:
            retry_or_finish(conn, "account_approved_notifications", item["account_id"],
                            item["attempts"], exc)
        else:
            conn.execute("""UPDATE account_approved_notifications
                SET sent_at=clock_timestamp() WHERE account_id=%s""", (item["account_id"],))
            LOG.info("Account approval email accepted by SMTP")
        return True


def deliver_compensation():
    with db() as conn:
        item = conn.execute("""SELECT c.id,n.attempts,c.refund_seconds,c.bonus_seconds,
                   a.email,s.id AS session_id
            FROM compensation_notifications n
            JOIN compensation_claims c ON c.id=n.claim_id
            JOIN accounts a ON a.id=c.account_id
            LEFT JOIN sessions s ON s.id=c.session_id
            WHERE n.sent_at IS NULL AND n.next_attempt_at<=clock_timestamp()
              AND a.email IS NOT NULL
            ORDER BY n.next_attempt_at,c.created_at
            LIMIT 1 FOR UPDATE OF n SKIP LOCKED""").fetchone()
        if not item:
            return False
        message = EmailMessage()
        message["From"] = os.environ["SMTP_FROM"]
        message["To"] = item["email"]
        message["Subject"] = "Actualizare importantă despre sesiunea ta CloudGaming.ro"
        message["Message-ID"] = f"<compensation-{item['id']}@cloudgaming.ro>"
        message.set_content(
            "Ne pare rău pentru întreruperea sesiunii tale.\n\n"
            "Am întâmpinat o problemă tehnică și nu am putut continua sesiunea de gaming.\n\n"
            f"Timp restituit automat: {item['refund_seconds'] // 60} minute.\n"
            f"Timp bonus oferit: {item['bonus_seconds'] // 60} minute.\n\n"
            "Poți verifica soldul actualizat și istoricul în contul tău. Dacă există "
            "capacitate disponibilă, poți relua jocul sau poți face o rezervare.\n\n"
            "Îți mulțumim pentru înțelegere și pentru că ai ales CloudGaming.ro.\n"
        )
        try:
            send_mail(message)
        except (OSError, ValueError, smtplib.SMTPException) as exc:
            retry_or_finish(conn, "compensation_notifications", item["id"], item["attempts"], exc)
        else:
            conn.execute("""UPDATE compensation_notifications SET sent_at=clock_timestamp()
                WHERE claim_id=%s""", (item["id"],))
            conn.execute("""UPDATE compensation_claims SET status='NOTIFIED'
                WHERE id=%s AND status='POSTED'""", (item["id"],))
            LOG.info("Compensation email accepted by SMTP")
        return True


def deliver_incident(recipient):
    with db() as conn:
        item = conn.execute("""SELECT n.id AS notification_id,n.attempts,n.event,
            i.id AS incident_id,i.*
            FROM incident_notifications n JOIN incidents i ON i.id=n.incident_id
            WHERE n.sent_at IS NULL AND n.next_attempt_at<=clock_timestamp()
            ORDER BY n.next_attempt_at,n.id
            LIMIT 1 FOR UPDATE OF n SKIP LOCKED""").fetchone()
        if not item:
            return False
        if item["test_mode"]:
            conn.execute("UPDATE incident_notifications SET sent_at=clock_timestamp() WHERE id=%s",
                         (item["notification_id"],))
            LOG.info("Suppressed email for synthetic incident %s", item["incident_id"])
            return True
        state = {
            "RESOLVED": "REZOLVAT",
            "REMINDER": "ACTIV · REAMINTIRE",
        }.get(item["event"], "ACTIV")
        message = EmailMessage()
        message["From"] = os.environ["SMTP_FROM"]
        message["To"] = recipient
        message["Subject"] = f"Eroare critica la cloudgaming.ro {item['title']}"
        message["Message-ID"] = f"<incident-{item['incident_id']}-{item['event'].lower()}@cloudgaming.ro>"
        message.set_content(
            f"Incident: {item['title']}\n"
            f"ID unic: {item['incident_id']}\n"
            f"Data și ora: {item['opened_at'].isoformat()}\n"
            f"Severitate: {item['severity']}\n"
            f"Stare: {state}\n"
            f"Rig: {item['rig'] or 'neatribuit'}\n"
            f"GPU: {item['gpu'] or 'neatribuit'}\n"
            f"VM: {item['vm'] or 'neatribuit'}\n"
            f"Descriere: {item['summary']}\n"
            f"Utilizatori afectați: {item['affected_users']}\n"
            f"Sesiuni întrerupte: {item['interrupted_sessions']}\n"
            f"Capacitate pierdută: {item['capacity_lost']} GPU\n"
            f"Capacitate rămasă: {item['capacity_remaining'] if item['capacity_remaining'] is not None else 'necunoscută'}\n"
            f"Timp restituit: {item['refund_seconds'] // 60} minute\n"
            f"Bonusuri acordate: {item['bonus_seconds'] // 60} minute\n"
            f"Încercări de recuperare: {item['recovery_attempts']}\n"
            f"Rezultat recuperare: {item['recovery_result'] or 'în curs'}\n"
            f"Acțiuni automate: {item['automated_actions'] or 'niciuna'}\n"
            f"Recomandare: {item['recommended_action'] or 'verifică dashboard-ul administrativ'}\n"
            "Dashboard: https://cloudgaming.ro/cont#administrare\n"
        )
        try:
            send_mail(message)
        except (OSError, ValueError, smtplib.SMTPException) as exc:
            retry_or_finish(conn, "incident_notifications", item["notification_id"],
                            item["attempts"], exc)
        else:
            conn.execute("UPDATE incident_notifications SET sent_at=clock_timestamp() WHERE id=%s",
                         (item["notification_id"],))
            LOG.info("Incident email accepted by SMTP")
        return True


def deliver_waitlist():
    with db() as conn:
        item = conn.execute("""SELECT n.entry_id,n.attempts,w.status,w.rig,w.gpu,
                   w.game_app_id,w.offer_expires_at,a.email
            FROM waitlist_notifications n
            JOIN waitlist_entries w ON w.id=n.entry_id
            JOIN accounts a ON a.id=w.account_id
            WHERE n.sent_at IS NULL AND n.next_attempt_at<=clock_timestamp()
              AND a.email IS NOT NULL
            ORDER BY n.next_attempt_at,w.requested_at
            LIMIT 1 FOR UPDATE OF n SKIP LOCKED""").fetchone()
        if not item:
            return False
        if item["status"] != "OFFERED" or item["offer_expires_at"] <= datetime.now(timezone.utc):
            conn.execute("UPDATE waitlist_notifications SET sent_at=clock_timestamp() WHERE entry_id=%s",
                         (item["entry_id"],))
            return True
        message = EmailMessage()
        message["From"] = os.environ["SMTP_FROM"]
        message["To"] = item["email"]
        message["Subject"] = "Un sistem CloudGaming.ro este disponibil pentru tine"
        message["Message-ID"] = f"<waitlist-{item['entry_id']}@cloudgaming.ro>"
        message.set_content(
            "Un sistem de gaming este disponibil pentru jocul ales.\n\n"
            "Intră în cont în următoarele 10 minute și pornește sesiunea. "
            "Oferta este valabilă până la ora "
            f"{item['offer_expires_at'].astimezone(timezone.utc).isoformat()} UTC.\n\n"
            f"Sistem: {item['rig']}\n"
            f"Joc: {item['game_app_id']}\n\n"
            f"{os.environ['APP_ORIGIN']}/cont#jocuri\n"
        )
        try:
            send_mail(message)
        except (OSError, ValueError, smtplib.SMTPException) as exc:
            retry_or_finish(conn, "waitlist_notifications", item["entry_id"], item["attempts"], exc)
        else:
            conn.execute("UPDATE waitlist_notifications SET sent_at=clock_timestamp() WHERE entry_id=%s",
                         (item["entry_id"],))
            LOG.info("Waitlist offer email accepted by SMTP")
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


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    recipient = normalize_email(os.environ.get("PCG_ACCESS_NOTIFICATION_TO"))
    if not recipient or not mail_enabled():
        raise SystemExit("Notification recipient and SMTP are required")
    events_recipient = normalize_email(os.environ.get("PCG_OWNER_EVENT_NOTIFICATION_TO"))
    alert_recipient = normalize_email(os.environ.get(
        "PCG_ALERT_NOTIFICATION_TO", "paul.somesan02@gmail.com"))
    while True:
        with db() as conn:
            sweep_health(conn)
        access_delivered = deliver_one(recipient)
        approval_delivered = deliver_approval()
        compensation_delivered = deliver_compensation()
        incident_delivered = alert_recipient and deliver_incident(alert_recipient)
        waitlist_delivered = deliver_waitlist()
        event_delivered = events_recipient and deliver_owner_event(events_recipient)
        if not any((access_delivered, approval_delivered, compensation_delivered,
                    incident_delivered, waitlist_delivered, event_delivered)):
            time.sleep(10)
