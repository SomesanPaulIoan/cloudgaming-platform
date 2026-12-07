"""Durable commerce worker. Run with the web application's database and provider settings."""
from email.message import EmailMessage
import logging
import smtplib
import os
import time
from uuid import uuid4

from account_services import mail_enabled, send_mail
from commerce import (
    balance, credit, db, enabled, fetch_invoice_pdf, lock_account, merchant,
    payments_rpc, release_expired_founder_reservations, smartbill,
)
from payment_providers import ProviderError, ProviderHTTPError

log = logging.getLogger("commerce")


def claim_checkout():
    with db() as conn:
        release_expired_founder_reservations(conn)
        return conn.execute("""WITH job AS (SELECT id FROM commerce_orders WHERE state='PENDING'
          ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
          UPDATE commerce_orders SET state='CREATING',next_check=now()+interval '2 minutes'
          FROM job WHERE commerce_orders.id=job.id
          RETURNING commerce_orders.id,hours,amount,product_code""").fetchone()


def create_checkout():
    row = claim_checkout()
    if not row:
        return
    try:
        if os.environ.get("PCG_PAYMENTS_VPS_SSH_CONFIG"):
            external, checkout = payments_rpc("checkout",reference=str(row["id"]),hours=row["hours"],
                                              amount=row["amount"],product_code=row["product_code"])
        else:
            external, checkout = merchant().create_checkout(
                row["id"], row["hours"], os.environ["APP_ORIGIN"]+"/cont#ore",
                amount=row["amount"],
                description=("CloudGaming.ro · Founder Pack · 10 ore"
                             if row["product_code"] == "FOUNDER"
                             else f"CloudGaming.ro · {row['hours']} ore"))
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
    if not row:
        return
    if row["state"] == "PAID" and provider_state == "completed":
        return
    if row["state"] == "REFUNDED" and provider_state in {"refunded", "chargeback"}:
        return
    if provider_state == "completed":
        founder_slot = None
        if row["product_code"] == "FOUNDER":
            founder_slot = conn.execute("""SELECT slot_no,awarded_at FROM founder_pack_slots
                WHERE order_id=%s FOR UPDATE""", (order_id,)).fetchone()
            if not founder_slot:
                conn.execute("""UPDATE commerce_orders SET state='REVIEW',
                    cancel_reason='Plată Founder Pack fără rezervarea de stoc aferentă.'
                    WHERE id=%s""", (order_id,))
                return
        reason = ("Founder Pack CloudGaming.ro" if row["product_code"] == "FOUNDER"
                  else "Plată Revolut CloudGaming.ro")
        before, after = credit(conn, account, row["hours"]*3600, reason, order_id)
        if founder_slot:
            award = conn.execute("""INSERT INTO founder_pack_awards(slot_no,order_id,account_id)
                VALUES (%s,%s,%s) ON CONFLICT (order_id) DO NOTHING RETURNING slot_no""",
                (founder_slot["slot_no"], order_id, account)).fetchone()
            if not award and not conn.execute("""SELECT 1 FROM founder_pack_awards
                    WHERE order_id=%s AND account_id=%s AND revoked_at IS NULL""",
                    (order_id, account)).fetchone():
                conn.execute("""UPDATE commerce_orders SET state='REVIEW',
                    cancel_reason='Founder Pack nu poate fi acordat de două ori.' WHERE id=%s""",
                    (order_id,))
                return
            conn.execute("""UPDATE founder_pack_slots SET awarded_at=now(),reserved_until=NULL,
                updated_at=now() WHERE slot_no=%s AND order_id=%s""",
                (founder_slot["slot_no"], order_id))
        conn.execute("""UPDATE commerce_orders SET state='PAID',paid_at=now(),
            before_seconds=%s,after_seconds=%s,stock_reserved_until=NULL,
            next_check=now()+interval '1 day' WHERE id=%s""",(before,after,order_id))
        conn.execute("INSERT INTO commerce_invoices(order_id) VALUES (%s)",(order_id,))
    elif provider_state in {"failed","cancelled","expired"}:
        state = "EXPIRED" if provider_state == "expired" else provider_state.upper()
        conn.execute("""UPDATE commerce_orders SET state=%s,cancel_reason=%s,next_check=now()+interval '1 day'
            WHERE id=%s""", (state, f"Checkout {provider_state}.", order_id))
        conn.execute("""UPDATE founder_pack_slots SET order_id=NULL,reserved_until=NULL,updated_at=now()
            WHERE order_id=%s AND awarded_at IS NULL""", (order_id,))
    elif provider_state in {"refunded","chargeback"}:
        award = conn.execute("""SELECT slot_no FROM founder_pack_awards
            WHERE order_id=%s AND revoked_at IS NULL FOR UPDATE""", (order_id,)).fetchone()
        refundable = min(row["hours"]*3600, max(0, balance(conn, account)))
        if refundable:
            conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,%s,'CORRECTION',%s,%s)""",
                (account, -refundable,
                 f"Rambursare {row['product_code']} CloudGaming.ro", uuid4()))
        if award:
            conn.execute("""UPDATE founder_pack_awards SET revoked_at=now(),
                revoke_reason=%s WHERE order_id=%s AND revoked_at IS NULL""",
                (provider_state, order_id))
            conn.execute("""UPDATE founder_pack_slots SET order_id=NULL,awarded_at=NULL,
                reserved_until=NULL,updated_at=now() WHERE slot_no=%s""", (award["slot_no"],))
        conn.execute("""UPDATE commerce_orders SET state='REFUNDED',refunded_at=now(),
            cancel_reason=%s,next_check=now()+interval '1 day' WHERE id=%s""",
            (f"Plată {provider_state}.", order_id))
    conn.execute("UPDATE commerce_events SET processed_at=now() WHERE external_id=%s AND processed_at IS NULL",
                 (row["external_id"],))


def reconcile():
    with db() as conn:
        conn.execute("""UPDATE commerce_orders SET state='REVIEW'
                        WHERE state='CREATING' AND next_check<=now()""")
        row = conn.execute("""WITH job AS (SELECT id FROM commerce_orders
           WHERE state IN ('AWAITING_CONFIRMATION','PAID') AND next_check<=now()
           ORDER BY next_check FOR UPDATE SKIP LOCKED LIMIT 1)
           UPDATE commerce_orders SET next_check=now()+interval '45 seconds'
           FROM job WHERE commerce_orders.id=job.id
           RETURNING commerce_orders.id,account_id,external_id,hours,amount,product_code""").fetchone()
    if not row:
        return
    try:
        if os.environ.get("PCG_PAYMENTS_VPS_SSH_CONFIG"):
            state = payments_rpc("order_state",external=str(row["external_id"]),
                                 reference=str(row["id"]),hours=row["hours"],amount=row["amount"])
        else:
            state = merchant().order_state(row["external_id"],row["id"],row["hours"],
                                           amount=row["amount"])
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
            RETURNING i.order_id,o.hours,o.billing,o.amount,o.product_code""").fetchone()
    if not row:
        return
    try:
        if remote:
            result = payments_rpc("invoice",billing=row["billing"],hours=row["hours"],
                                  reference=str(row["order_id"]),amount=row["amount"],
                                  product_code=row["product_code"])
        else:
            result = provider.invoice_package(row["billing"],row["hours"],tax,rate,
                                              issue=True,reference=row["order_id"],non_vat=non_vat,
                                              amount=row["amount"],
                                              product_name=("CloudGaming.ro · Founder Pack · 10 ore"
                                                            if row["product_code"] == "FOUNDER" else None))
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
            RETURNING i.order_id,i.series,i.number,o.billing,o.hours,o.amount,o.product_code""").fetchone()
    if not row:
        return
    order_id = row["order_id"]
    if remote:
        try:
            result = payments_rpc("invoice_email",reference=str(order_id),email=row["billing"]["email"],
                                  series=row["series"],number=row["number"],hours=row["hours"],
                                  amount=row["amount"],product_code=row["product_code"])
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
    product = "Founder Pack · 10 ore" if row["product_code"] == "FOUNDER" else f"{row['hours']} ore"
    message["Subject"] = f"Factura ta CloudGaming.ro – comanda #{order_id}"
    message.set_content(
        "Îți mulțumim că ai ales CloudGaming.ro!\n\n"
        f"Achiziția ta ({product}) este confirmată.\n"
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
