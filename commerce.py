"""Account commerce. Provider callbacks enqueue work and never mutate balances."""
import base64
from email.utils import parseaddr
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from uuid import UUID, uuid4

from flask import Blueprint, abort, g, request
from psycopg.types.json import Jsonb

from payment_providers import NoRedirect, PACKAGE_PRICES_BANI, ProviderError, RevolutMerchant, SmartBill

bp = Blueprint("commerce", __name__)
WEBHOOK = "/api/webhooks/revolut"
OTP_TTL = 300


def db():
    from app import db as connect
    return connect()


def enabled(name):
    return os.environ.get("PCG_" + name) == "1"


def require(name):
    if not enabled(name):
        abort(503, "Funcția este momentan indisponibilă.")


def body():
    from app import body as parse
    return parse()


def identifier(value):
    try:
        return UUID(str(value))
    except ValueError:
        abort(400, "Identificator invalid.")


def merchant():
    origin = os.environ["APP_ORIGIN"]
    base = os.environ["REVOLUT_BASE_URL"].rstrip("/")
    production = origin == "https://cloudgaming.ro"
    expected = "https://merchant.revolut.com" if production else "https://sandbox-merchant.revolut.com"
    if base != expected or os.environ.get("PCG_COMMERCE_MODE") != ("production" if production else "sandbox"):
        raise ProviderError("Revolut environment does not match the application origin")
    return RevolutMerchant(base, os.environ["REVOLUT_SECRET_KEY"],
                           os.environ["REVOLUT_API_VERSION"])


def balance(conn, account):
    from app import balance as wallet
    return wallet(conn, account)


def lock_account(conn, account):
    conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,))


def credit(conn, account, seconds, reason, source):
    before = balance(conn, account)
    conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                    VALUES (%s,%s,'CREDIT',%s,%s)""", (account, seconds, reason, source))
    return before, before + seconds


def billing_fields(form):
    if not isinstance(form, dict) or form.get("type") not in {"person", "company"}:
        abort(400, "Alege tipul clientului pentru facturare.")
    keys = ("name", "address", "city", "county")
    result = {"country": "Romania"}
    for key in keys:
        value = form.get(key)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 160:
            abort(400, "Completează numele și adresa de facturare.")
        result[key] = value.strip()
    if form["type"] == "company":
        vat = str(form.get("vat_code", "")).upper().strip()
        if not re.fullmatch(r"(?:RO)?[0-9]{2,10}", vat):
            abort(400, "CIF invalid.")
        result["vatCode"] = vat
    return result


def accepts_orders():
    gate = os.environ.get("PCG_COMMERCE_ACCEPTANCE_FILE")
    return enabled("COMMERCE_PAYMENTS") and (not gate or Path(gate).is_file())


@bp.get("/api/commerce/catalog")
def catalog():
    trial = enabled("COMMERCE_SMS")
    available = False
    if trial:
        with db() as conn:
            available = conn.execute("""SELECT NOT EXISTS
                (SELECT 1 FROM commerce_trials WHERE account_id=%s) AS available""",
                (g.account["id"],)).fetchone()["available"]
    return {"payments": accepts_orders(), "trial": trial, "trial_available": available,
            "packages": [{"hours": hours, "amount": amount, "seconds": hours*3600, "currency":"RON"}
                         for hours, amount in PACKAGE_PRICES_BANI.items()]}


@bp.post("/api/commerce/orders")
def order():
    if not accepts_orders():
        abort(503,"Checkoutul nu este încă disponibil.")
    if os.environ["APP_ORIGIN"] == "https://cloudgaming.ro":
        require("COMMERCE_INVOICES")
        require("COMMERCE_INVOICE_EMAIL")
        from account_services import mail_enabled
        remote = bool(os.environ.get("PCG_PAYMENTS_VPS_SSH_CONFIG"))
        if (os.environ.get("SMARTBILL_SERIES_NAME") != "GAM"
                or os.environ.get("SMARTBILL_VAT_MODE") != "non_vat"
                or (not remote and (parseaddr(os.environ.get("SMTP_FROM",""))[1] != "zecelainfo@gmail.com"
                    or not mail_enabled() or not os.environ.get("REVOLUT_WEBHOOK_SECRETS")))):
            abort(503, "Checkoutul nu este configurat complet.")
    data = body()
    if set(data) != {"hours", "request_id", "billing"}:
        abort(400, "Cerere de comandă invalidă.")
    hours = data["hours"]
    if type(hours) is not int or hours not in PACKAGE_PRICES_BANI:
        abort(400, "Pachet indisponibil.")
    key, account = identifier(data["request_id"]), g.account["id"]
    billing = billing_fields(data["billing"])
    billing["email"] = g.account["email"]
    with db() as conn:
        lock_account(conn, account)
        if not g.account["admin"] and conn.execute(
                "SELECT 1 FROM qa_session_entitlements WHERE account_id=%s", (account,)).fetchone():
            abort(403, "Conturile QA nu folosesc checkoutul.")
        row = conn.execute("""SELECT * FROM commerce_orders WHERE account_id=%s AND request_id=%s""",
                           (account,key)).fetchone()
        if row:
            if row["hours"] != hours or row["billing"] != billing:
                abort(409, "Identificator reutilizat cu alte date.")
            return {"id": row["id"], "state": row["state"], "checkout_url": row["checkout_url"]}
        new = uuid4()
        conn.execute("""INSERT INTO commerce_orders(id,account_id,request_id,hours,amount,billing)
                        VALUES (%s,%s,%s,%s,%s,%s)""",
                     (new,account,key,hours,PACKAGE_PRICES_BANI[hours],Jsonb(billing)))
    return {"id": new, "state":"PENDING"}, 202


@bp.get("/api/commerce/orders")
def orders():
    if not enabled("COMMERCE_PAYMENTS"):
        return {"orders":[]}
    with db() as conn:
        rows = conn.execute("""SELECT o.id,o.hours,o.amount,o.currency,o.checkout_url,o.state,o.created_at,
             o.paid_at,i.state AS invoice_state,i.number,i.series
             FROM commerce_orders o LEFT JOIN commerce_invoices i ON i.order_id=o.id
             WHERE o.account_id=%s ORDER BY o.created_at DESC LIMIT 100""", (g.account["id"],)).fetchall()
    return {"orders":rows}


def valid_signature(raw, timestamp, signatures, keys, now):
    if not re.fullmatch(r"[0-9]{13}", timestamp) or abs(now*1000-int(timestamp)) > 300_000:
        return False
    options = [s.strip() for s in signatures.split(",") if re.fullmatch(r"v1=[0-9a-f]{64}",s.strip())]
    content = b"v1." + timestamp.encode() + b"." + raw
    return any(hmac.compare_digest(signature,"v1="+hmac.digest(key.encode(),content,"sha256").hex())
               for key in keys for signature in options)


@bp.post(WEBHOOK)
def webhook():
    if not enabled("COMMERCE_WEBHOOK"):
        require("COMMERCE_PAYMENTS")
    raw = request.stream.read(16_385)
    if len(raw) > 16_384:
        abort(400)
    stamp = request.headers.get("Revolut-Request-Timestamp","")
    signatures = request.headers.get("Revolut-Signature","")
    if os.environ.get("PCG_PAYMENTS_VPS_SSH_CONFIG"):
        signed = bool(re.fullmatch(r"[0-9]{13}",stamp) and abs(time.time()*1000-int(stamp))<=300_000
                      and re.fullmatch(r"v1=[0-9a-f]{64}(,\s*v1=[0-9a-f]{64}){0,7}",signatures))
        try:
            valid = signed and payments_rpc("hook_verify",raw=base64.b64encode(raw).decode(),
                                            timestamp=stamp,signatures=signatures) is True
        except ProviderError:
            abort(503)
    else:
        valid = valid_signature(raw,stamp,signatures,os.environ.get("REVOLUT_WEBHOOK_SECRETS","").split(),time.time())
    if not valid:
        abort(403, "Semnătură invalidă.")
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        abort(400)
    if not isinstance(data,dict):
        abort(400)
    if data.get("event") not in {"ORDER_COMPLETED","ORDER_AUTHORISED","ORDER_CANCELLED",
                                 "ORDER_PAYMENT_DECLINED","ORDER_FAILED"}:
        return "", 204
    external = identifier(data.get("order_id"))
    hashed = hashlib.sha256(raw).hexdigest()
    with db() as conn:
        conn.execute("""INSERT INTO commerce_events(digest,external_id,event) VALUES (%s,%s,%s)
                        ON CONFLICT(digest) DO UPDATE SET duplicates=commerce_events.duplicates+1""",
                     (hashed,external,data["event"]))
        conn.execute("""UPDATE commerce_orders
                        SET next_check=now(),state='AWAITING_CONFIRMATION'
                        WHERE external_id=%s AND (state='AWAITING_CONFIRMATION'
                          OR (%s='ORDER_COMPLETED' AND state IN ('FAILED','CANCELLED')))""",
                     (external,data["event"]))
    return "", 204


def phone_number(value):
    if not isinstance(value,str) or len(value)>40:
        abort(400, "Număr de telefon invalid.")
    value = re.sub(r"[ ().-]", "", value)
    if re.fullmatch(r"07[0-9]{8}", value):
        value = "+4" + value
    if value.startswith("00"):
        value = "+" + value[2:]
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}",value):
        abort(400, "Introdu numărul cu prefixul internațional.")
    return value


def fingerprint(secret, label, value):
    return hmac.digest(secret.encode(), f"{label}:{value}".encode(),"sha256").hex()


def sms_rpc(operation, **data):
    return provider_rpc("PCG_SMS_VPS_SSH_CONFIG","pcg-sms-vps",operation,data,10)


def payments_rpc(operation, **data):
    return provider_rpc("PCG_PAYMENTS_VPS_SSH_CONFIG","pcg-payments-vps",operation,data,30)


def provider_rpc(env, host, operation, data, timeout):
    config = os.environ[env]
    payload = json.dumps({"operation":operation,"data":data}).encode()
    try:
        result = subprocess.run(["ssh","-F",config,host],input=payload,
                                capture_output=True,timeout=timeout,check=True)
        return json.loads(result.stdout)["value"]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise ProviderError("VPS provider service unavailable") from None


def sms_fingerprints(label, value):
    if os.environ.get("PCG_SMS_VPS_SSH_CONFIG"):
        return [sms_rpc("otp_fingerprint",label=label,value=value)]
    if label == "otp":
        keys = [os.environ["PCG_OTP_KEY"]] + os.environ.get("PCG_OTP_PREVIOUS_KEYS","").split()
    else:
        keys = [os.environ["PCG_PHONE_ID_KEY"]]
    return [fingerprint(key,label,value) for key in keys]


def sms_send(phone,code):
    if os.environ.get("PCG_SMS_VPS_SSH_CONFIG"):
        sms_rpc("sms",phone=phone,code=code)
        return
    data = urlencode({"connection_id":os.environ["SMSLINK_CONNECTION_ID"],
                      "password":os.environ["SMSLINK_CONNECTION_PASSWORD"],"to":phone,
                      "message":f"CloudGaming.ro: codul tau este {code}. Expira in 5 minute."}).encode()
    req = Request("https://secure.smslink.ro/sms/gateway/communicate/index.php",data,
                  {"Content-Type":"application/x-www-form-urlencoded"})
    try:
        with build_opener(NoRedirect()).open(req,timeout=10) as response:
            result = response.read(1024).decode().strip()
    except (OSError,ValueError):
        raise ProviderError("SMS indisponibil") from None
    if not result.startswith("MESSAGE;1;"):
        raise ProviderError("SMS neacceptat")


@bp.post("/api/commerce/otp/send")
def otp_send():
    require("COMMERCE_SMS")
    phone = phone_number(body().get("phone"))
    account = g.account["id"]
    peer = request.remote_addr or ""
    if peer in {"127.0.0.1","::1"}:
        peer = request.headers.get("X-PCG-Gateway-Peer") or peer
    challenge, code = uuid4(), f"{secrets.randbelow(1_000_000):06d}"
    try:
        phone_hash = sms_fingerprints("phone",phone)[0]
        ip_hash = sms_fingerprints("ip",peer)[0]
        verifier = sms_fingerprints("otp",f"{challenge}:{code}")[0]
    except ProviderError:
        abort(503,"Serviciul SMS este momentan indisponibil.")
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(1842037141)")
        lock_account(conn,account)
        if not g.account["admin"] and conn.execute(
                "SELECT 1 FROM qa_session_entitlements WHERE account_id=%s", (account,)).fetchone():
            abort(403,"Conturile QA nu folosesc trialul.")
        limits = conn.execute("""SELECT
             count(*) FILTER (WHERE account_id=%s) AS account,
             count(*) FILTER (WHERE phone_hash=%s) AS phone,
             count(*) FILTER (WHERE ip_hash=%s) AS ip,
             bool_or(account_id=%s AND created_at>now()-interval '60 seconds') AS cooldown
           FROM commerce_otp WHERE created_at>now()-interval '1 day'
             AND (account_id=%s OR phone_hash=%s OR ip_hash=%s)""",
             (account,phone_hash,ip_hash,account,account,phone_hash,ip_hash)).fetchone()
        if limits["cooldown"] or limits["account"]>=3 or limits["phone"]>=3 or limits["ip"]>=12:
            abort(429,"Prea multe cereri. Încearcă mai târziu.")
        conn.execute("UPDATE commerce_otp SET consumed_at=now() WHERE account_id=%s AND consumed_at IS NULL",(account,))
        conn.execute("""INSERT INTO commerce_otp(id,account_id,phone_hash,ip_hash,verifier,expires_at)
                       VALUES (%s,%s,%s,%s,%s,now()+make_interval(secs=>%s))""",
                     (challenge,account,phone_hash,ip_hash,verifier,OTP_TTL))
    try:
        sms_send(phone,code)
    except ProviderError:
        abort(503,"SMS-ul nu a putut fi trimis.")
    with db() as conn:
        conn.execute("UPDATE commerce_otp SET sent=true WHERE id=%s",(challenge,))
    return {"challenge":challenge,"retry_after":60}


@bp.post("/api/commerce/otp/verify")
def otp_verify():
    require("COMMERCE_SMS")
    data = body()
    challenge, account = identifier(data.get("challenge")), g.account["id"]
    code = data.get("code")
    if not isinstance(code,str) or not re.fullmatch(r"[0-9]{6}",code):
        abort(400,"Introdu codul din SMS.")
    try:
        verifiers = sms_fingerprints("otp",f"{challenge}:{code}")
    except ProviderError:
        abort(503,"Serviciul SMS este momentan indisponibil.")
    with db() as conn:
        lock_account(conn,account)
        row = conn.execute("""UPDATE commerce_otp SET attempts=attempts+1
            WHERE id=%s AND account_id=%s AND sent AND consumed_at IS NULL
            AND attempts<5 AND expires_at>now() RETURNING phone_hash,verifier""",
            (challenge,account)).fetchone()
        if not row or not any(hmac.compare_digest(row["verifier"], value) for value in verifiers):
            return {"error":"Cod invalid sau expirat."},400
        conn.execute("UPDATE commerce_otp SET consumed_at=now() WHERE id=%s",(challenge,))
        conn.execute("""INSERT INTO commerce_verified_phones(account_id,phone_hash) VALUES (%s,%s)
           ON CONFLICT(account_id) DO UPDATE SET phone_hash=excluded.phone_hash,verified_at=now()""",
           (account,row["phone_hash"]))
        before = balance(conn,account)
        award = conn.execute("""INSERT INTO commerce_trials(account_id,phone_hash,redemption_id,before_seconds,after_seconds)
                  VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING account_id""",
                 (account,row["phone_hash"],challenge,before,before+3600)).fetchone()
        if award:
            credit(conn,account,3600,"Trial SMS CloudGaming.ro",challenge)
    return {"verified":True,"awarded":bool(award),"seconds":before+(3600 if award else 0)}


@bp.get("/api/admin/commerce")
def admin_status():
    if not any(enabled(flag) for flag in ("COMMERCE_PAYMENTS","COMMERCE_SMS","COMMERCE_GAME_ACCESS")):
        abort(503,"Monitorizarea comercială este indisponibilă.")
    with db() as conn:
        return conn.execute("""SELECT
          (SELECT count(*) FROM commerce_orders WHERE state='PAID') AS paid,
          (SELECT count(*) FROM commerce_orders WHERE state IN ('PENDING','CREATING','AWAITING_CONFIRMATION')) AS pending,
          (SELECT count(*) FROM commerce_orders WHERE state IN ('FAILED','CANCELLED','REVIEW')) AS order_issues,
          (SELECT count(*) FROM commerce_invoices WHERE state<>'ISSUED') AS invoices_pending,
          (SELECT count(*) FROM commerce_invoices WHERE state='REVIEW') AS invoices_review,
          (SELECT count(*) FROM commerce_invoices WHERE email_state='SENT') AS invoice_email_sent,
          (SELECT count(*) FROM commerce_invoices WHERE email_state='REVIEW') AS invoice_email_review,
          (SELECT count(*) FROM commerce_events WHERE processed_at IS NOT NULL) AS events_processed,
          (SELECT count(*) FROM commerce_otp WHERE sent) AS sms_accepted,
          (SELECT count(*) FROM commerce_verified_phones) AS verified_phones,
          (SELECT coalesce(sum(duplicates),0) FROM commerce_events) AS duplicate_events,
          (SELECT count(*) FROM commerce_trials) AS trials,
          (SELECT count(*) FROM commerce_otp WHERE attempts>=5) AS otp_locked""").fetchone()


def smartbill():
    return SmartBill(os.environ["SMARTBILL_USERNAME"],os.environ["SMARTBILL_TOKEN"],
                     os.environ["SMARTBILL_COMPANY_VAT_CODE"],os.environ["SMARTBILL_SERIES_NAME"])


@bp.get("/api/commerce/orders/<uuid:order_id>/invoice")
def invoice_pdf(order_id):
    require("COMMERCE_PAYMENTS")
    from flask import Response
    with db() as conn:
        row = conn.execute("""SELECT i.series,i.number FROM commerce_invoices i
             JOIN commerce_orders o ON o.id=i.order_id
             WHERE i.order_id=%s AND o.account_id=%s AND i.state='ISSUED'""",
             (order_id,g.account["id"])).fetchone()
    if not row:
        abort(404)
    try:
        pdf = fetch_invoice_pdf(row["series"], row["number"])
    except ProviderError:
        abort(503,"Factura nu este disponibilă momentan.")
    return Response(pdf,mimetype="application/pdf",headers={
        "Content-Disposition":"inline; filename=factura-cloudgaming.pdf","Cache-Control":"private, no-store",
        "X-Content-Type-Options":"nosniff"})


def fetch_invoice_pdf(series, number):
    if os.environ.get("PCG_PAYMENTS_VPS_SSH_CONFIG"):
        try:
            return base64.b64decode(payments_rpc("invoice_pdf",series=series,number=number),validate=True)
        except ValueError:
            raise ProviderError("Invalid invoice document") from None
    return smartbill().invoice_pdf(series, number)


@bp.get("/api/admin/commerce/spv")
def manual_spv():
    with db() as conn:
        rows = conn.execute("""SELECT i.order_id,i.series,i.number,i.issued_at,o.amount
            FROM commerce_invoices i JOIN commerce_orders o ON o.id=i.order_id
            WHERE i.state='ISSUED' AND i.series='GAM'
            ORDER BY i.issued_at DESC LIMIT 200""").fetchall()
    return {"mode":"manual","invoices":rows}
