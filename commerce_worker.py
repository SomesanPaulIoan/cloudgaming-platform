"""Durable commerce worker. Run with the web application's database and provider settings."""
from email.message import EmailMessage
import logging
import smtplib
import os
import time

from account_services import mail_enabled, send_mail
from commerce import credit, db, enabled, fetch_invoice_pdf, lock_account, merchant, payments_rpc, smartbill
from payment_providers import ProviderError, ProviderHTTPError

log = logging.getLogger("commerce")


def claim_checkout():
    with db() as conn:
        return conn.execute("""WITH job AS (SELECT id FROM commerce_orders WHERE state='PENDING'
          ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
          UPDATE commerce_orders SET state='CREATING',next_check=now()+interval '2 minutes'
          FROM job WHERE commerce_orders.id=job.id RETURNING commerce_orders.id,hours""").fetchone()


def create_checkout():
    row = claim_checkout()
    if not row:
        return
    try:
        if os.environ.get("PCG_PAYMENTS_VPS_SSH_CONFIG"):
            external, checkout = payments_rpc("checkout",reference=str(row["id"]),hours=row["hours"])
        else:
            external, checkout = merchant().create_checkout(row["id"],row["hours"],
                os.environ["APP_ORIGIN"]+"/cont#ore")
    except (ValueError, KeyError, ProviderError):
        log.warning("Checkout creation requires reconciliation for order %s",row["id"])
        return
    with db() as conn:
        conn.execute("""UPDATE commerce_orders
            SET external_id=%s,checkout_url=%s,state='AWAITING_CONFIRMATION',next_check=now()
            WHERE id=%s AND state='CREATING'""",(external,checkout,row["id"]))


def settle(conn, order_id, account, provider_state):
    lock_account(conn, account)
    row = conn.execute("SELECT * FROM commerce_orders WHERE id=%s FOR UPDATE",(order_id,)).fetchone()
    if row["state"] == "PAID":
        return
    if provider_state == "completed":
        before, after = credit(conn,account,row["hours"]*3600,"Plată Revolut CloudGaming.ro",order_id)
        conn.execute("""UPDATE commerce_orders SET state='PAID',paid_at=now(),
            before_seconds=%s,after_seconds=%s WHERE id=%s""",(before,after,order_id))
        conn.execute("INSERT INTO commerce_invoices(order_id) VALUES (%s)",(order_id,))
    elif provider_state in {"failed","cancelled"}:
        conn.execute("UPDATE commerce_orders SET state=%s WHERE id=%s",(provider_state.upper(),order_id))
    conn.execute("UPDATE commerce_events SET processed_at=now() WHERE external_id=%s AND processed_at IS NULL",
                 (row["external_id"],))


def reconcile():
    with db() as conn:
        conn.execute("""UPDATE commerce_orders SET state='REVIEW'
                        WHERE state='CREATING' AND next_check<=now()""")
        row = conn.execute("""WITH job AS (SELECT id FROM commerce_orders
           WHERE state='AWAITING_CONFIRMATION' AND next_check<=now()
           ORDER BY next_check FOR UPDATE SKIP LOCKED LIMIT 1)
           UPDATE commerce_orders SET next_check=now()+interval '45 seconds'
           FROM job WHERE commerce_orders.id=job.id
           RETURNING commerce_orders.id,account_id,external_id,hours""").fetchone()
    if not row:
        return
    try:
        if os.environ.get("PCG_PAYMENTS_VPS_SSH_CONFIG"):
            state = payments_rpc("order_state",external=str(row["external_id"]),
                                 reference=str(row["id"]),hours=row["hours"])
        else:
            state = merchant().order_state(row["external_id"],row["id"],row["hours"])
    except (ValueError, KeyError, ProviderError):
        log.warning("Revolut confirmation unavailable for order %s",row["id"])
        return
    with db() as conn:
        settle(conn,row["id"],row["account_id"],state)


def invoice():
    if not enabled("COMMERCE_INVOICES"):
        return
    remote = bool(os.environ.get("PCG_PAYMENTS_VPS_SSH_CONFIG"))
    provider = None if remote else smartbill()
    non_vat = os.environ.get("SMARTBILL_VAT_MODE") == "non_vat"
    if os.environ["APP_ORIGIN"] == "https://cloudgaming.ro" and (
            (provider and provider.series != "GAM") or not non_vat):
        raise ProviderError("CloudGaming requires the confirmed GAM non-VAT setup")
    tax = None if non_vat else os.environ["SMARTBILL_TAX_NAME"]
    rate = None if non_vat else float(os.environ["SMARTBILL_TAX_PERCENTAGE"])
    with db() as conn:
        conn.execute("""UPDATE commerce_invoices SET state='REVIEW'
                        WHERE state='SENDING' AND started_at<now()-interval '2 minutes'""")
        row = conn.execute("""WITH job AS (SELECT i.order_id FROM commerce_invoices i
              JOIN commerce_orders o ON o.id=i.order_id WHERE i.state='PENDING' AND o.state='PAID' AND i.invoice_next_attempt<=now()
              ORDER BY o.paid_at FOR UPDATE OF i SKIP LOCKED LIMIT 1)
            UPDATE commerce_invoices i SET state='SENDING',started_at=now()
            FROM job,commerce_orders o WHERE i.order_id=job.order_id AND o.id=i.order_id
            RETURNING i.order_id,o.hours,o.billing""").fetchone()
    if not row:
        return
    try:
        if remote:
            result = payments_rpc("invoice",billing=row["billing"],hours=row["hours"],reference=str(row["order_id"]))
        else:
            result = provider.invoice_package(row["billing"],row["hours"],tax,rate,
                                              issue=True,reference=row["order_id"],non_vat=non_vat)
    except (ValueError, KeyError, ProviderError) as exc:
        if isinstance(exc,ProviderHTTPError) and exc.status == 429:
            with db() as conn:
                conn.execute("""UPDATE commerce_invoices SET state='PENDING',
                     invoice_next_attempt=now()+interval '10 minutes'
                     WHERE order_id=%s AND state='SENDING'""",(row["order_id"],))
            return
        # A timed-out POST may already have issued the invoice.
        log.warning("Invoice requires SmartBill reconciliation for order %s",row["order_id"])
        with db() as conn:
            conn.execute("UPDATE commerce_invoices SET state='REVIEW' WHERE order_id=%s",(row["order_id"],))
        return
    with db() as conn:
        conn.execute("""UPDATE commerce_invoices SET state='ISSUED',series=%s,number=%s,
                       provider_id=%s,issued_at=now() WHERE order_id=%s""",
                     (result["series"],result["number"],str(result.get("documentId","")),row["order_id"]))


def retry_email_pdf(order_id):
    with db() as conn:
        conn.execute("""UPDATE commerce_invoices SET email_state='PENDING',
            email_next_attempt=now()+interval '5 minutes' WHERE order_id=%s AND email_state='SENDING'""",
            (order_id,))


def invoice_email():
    remote = bool(os.environ.get("PCG_PAYMENTS_VPS_SSH_CONFIG"))
    if not enabled("COMMERCE_INVOICE_EMAIL") or not (remote or mail_enabled()):
        return
    with db() as conn:
        conn.execute("""UPDATE commerce_invoices SET email_state='REVIEW'
                        WHERE email_state='SENDING' AND email_claimed_at<now()-interval '2 minutes'""")
        row = conn.execute("""WITH job AS (
               SELECT order_id FROM commerce_invoices
               WHERE state='ISSUED' AND email_state='PENDING' AND email_next_attempt<=now()
               ORDER BY issued_at FOR UPDATE SKIP LOCKED LIMIT 1)
            UPDATE commerce_invoices i SET email_state='SENDING',email_claimed_at=now()
            FROM job,commerce_orders o WHERE i.order_id=job.order_id AND o.id=i.order_id
            RETURNING i.order_id,i.series,i.number,o.billing,o.hours,o.amount""").fetchone()
    if not row:
        return
    order_id = row["order_id"]
    if remote:
        try:
            result = payments_rpc("invoice_email",reference=str(order_id),email=row["billing"]["email"],
                                  series=row["series"],number=row["number"],hours=row["hours"],amount=row["amount"])
            if result == "retry_pdf":
                retry_email_pdf(order_id)
                return
            if result is not True:
                raise ProviderError("Unconfirmed invoice email delivery")
        except ProviderError:
            with db() as conn:
                conn.execute("UPDATE commerce_invoices SET email_state='REVIEW' WHERE order_id=%s",(order_id,))
            return
        with db() as conn:
            conn.execute("""UPDATE commerce_invoices SET email_state='SENT',emailed_at=now()
                            WHERE order_id=%s AND email_state='SENDING'""",(order_id,))
        return
    try:
        pdf = fetch_invoice_pdf(row["series"],row["number"])
    except ProviderError:
        retry_email_pdf(order_id)
        return
    message = EmailMessage()
    message["From"] = os.environ["SMTP_FROM"]
    message["To"] = row["billing"]["email"]
    message["Message-ID"] = f"<invoice-{order_id}@cloudgaming.ro>"
    message["Subject"] = f"Factura ta CloudGaming.ro – comanda #{order_id}"
    message.set_content(
        "Îți mulțumim că ai ales CloudGaming.ro!\n\n"
        f"Achiziția ta de {row['hours']} ore este confirmată.\n"
        f"Sumă achitată: {row['amount']//100} lei. Factura: {row['series']} {row['number']}.\n"
        f"Comanda: {order_id}\nContul tău: {os.environ['APP_ORIGIN']}/cont#ore\n"
    )
    message.add_attachment(pdf,maintype="application",subtype="pdf",filename="factura-cloudgaming.pdf")
    try:
        send_mail(message)
    except (OSError,smtplib.SMTPException,ValueError):
        # A lost acknowledgement can follow successful delivery.
        log.warning("Invoice email delivery requires review for order %s",order_id)
        with db() as conn:
            conn.execute("UPDATE commerce_invoices SET email_state='REVIEW' WHERE order_id=%s",(order_id,))
        return
    with db() as conn:
        conn.execute("""UPDATE commerce_invoices SET email_state='SENT',emailed_at=now()
                        WHERE order_id=%s AND email_state='SENDING'""",(order_id,))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            if enabled("COMMERCE_PAYMENTS"):
                create_checkout()
                reconcile()
                invoice()
                invoice_email()
        except Exception as exc:
            log.error("Commerce cycle failed (%s)",type(exc).__name__)
        time.sleep(2)
