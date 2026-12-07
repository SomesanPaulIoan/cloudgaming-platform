"""Restricted RPC backend for payment, invoice and SMS credentials on the VPS."""
import base64
from email.message import EmailMessage
from account_services import send_mail, normalize_email
import hmac
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from uuid import UUID

from payment_providers import NoRedirect, ProviderError, RevolutMerchant, SmartBill


def settings():
    path = Path(os.environ.get("PCG_VPS_ENV", "/etc/cloudgaming/commerce.env"))
    return {k: json.loads(v) for k, v in (line.split("=", 1) for line in path.read_text().splitlines())}


def sms_send(env, phone, code):
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone) or not re.fullmatch(r"[0-9]{6}", code):
        raise ValueError("Invalid SMS data")
    body = urlencode({"connection_id":env["SMSLINK_CONNECTION_ID"],
                      "password":env["SMSLINK_CONNECTION_PASSWORD"], "to":phone,
                      "message":f"CloudGaming.ro: Codul tau este {code}. Expira in 5 minute. Nu comunica acest cod."}).encode()
    req = Request("https://secure.smslink.ro/sms/gateway/communicate/index.php",body,
                  {"Content-Type":"application/x-www-form-urlencoded"})
    with build_opener(NoRedirect()).open(req,timeout=9) as res:
        if not res.read(1024).startswith(b"MESSAGE;1;"):
            raise ProviderError("SMS was rejected")


def dispatch(env, operation, data):
    if operation == "otp_fingerprint":
        label, value = data["label"], data["value"]
        if label not in {"phone","ip","otp"} or not isinstance(value,str) or len(value)>100:
            raise ValueError("Invalid fingerprint input")
        key = env["PCG_OTP_KEY" if label=="otp" else "PCG_PHONE_ID_KEY"]
        return hmac.digest(key.encode(),f"{label}:{value}".encode(),"sha256").hex()
    if operation == "sms":
        sms_send(env,data["phone"],data["code"])
        return True
    if "REVOLUT_SECRET_KEY" not in env:
        raise ValueError("Unknown provider operation")
    if operation == "hook_verify":
        import time
        raw = base64.b64decode(data["raw"],validate=True)
        stamp = data["timestamp"]
        if not re.fullmatch(r"[0-9]{13}",stamp) or abs(time.time()*1000-int(stamp))>300_000:
            return False
        options = data["signatures"].split(",")[:8]
        msg = b"v1."+stamp.encode()+b"."+raw
        return any(hmac.compare_digest("v1="+hmac.digest(key.encode(),msg,"sha256").hex(),option.strip())
                   for key in env.get("REVOLUT_WEBHOOK_SECRETS","").split() for option in options)
    merchant = RevolutMerchant(env["REVOLUT_BASE_URL"],env["REVOLUT_SECRET_KEY"],env["REVOLUT_API_VERSION"])
    if operation == "checkout":
        product = data.get("product_code","STANDARD")
        description = ("CloudGaming.ro · Founder Pack · 10 ore" if product == "FOUNDER"
                       else f"CloudGaming.ro · {int(data['hours'])} ore")
        order, url = merchant.create_checkout(data["reference"],data["hours"],"https://cloudgaming.ro/cont#ore",
                                              amount=int(data["amount"]),description=description)
        return [str(order),url]
    if operation == "order_state":
        return merchant.order_state(data["external"],data["reference"],data["hours"],
                                    amount=int(data["amount"]))
    bill = SmartBill(env["SMARTBILL_USERNAME"],env["SMARTBILL_TOKEN"],
                     env["SMARTBILL_COMPANY_VAT_CODE"],env["SMARTBILL_SERIES_NAME"])
    if bill.series != "GAM" or env["SMARTBILL_VAT_MODE"]!="non_vat":
        raise ValueError("Expected verified GAM fiscal profile")
    if operation == "invoice":
        product = data.get("product_code","STANDARD")
        return bill.invoice_package(data["billing"],data["hours"],reference=data["reference"],
                                    non_vat=True,issue=True,amount=int(data["amount"]),
                                    product_name=("CloudGaming.ro · Founder Pack · 10 ore"
                                                  if product == "FOUNDER" else None))
    if operation == "invoice_pdf":
        if data["series"]!=bill.series or not re.fullmatch(r"[0-9]{1,20}",str(data["number"])):
            raise ValueError("Unexpected invoice identifier")
        return base64.b64encode(bill.invoice_pdf(bill.series,data["number"])).decode()
    if operation == "invoice_email":
        reference = UUID(data["reference"])
        recipient = normalize_email(data["email"])
        if not recipient:
            raise ValueError("Invalid recipient")
        try:
            pdf = base64.b64decode(dispatch(env,"invoice_pdf",{"series":data["series"],"number":data["number"]}))
        except ProviderError:
            return "retry_pdf"
        for key in ("SMTP_FROM","SMTP_HOST","SMTP_USER","SMTP_PORT","SMTP_PASSWORD"):
            os.environ[key] = env[key]
        assert os.environ["SMTP_FROM"]=="zecelainfo@gmail.com"
        msg = EmailMessage()
        msg["From"] = os.environ["SMTP_FROM"]
        msg["To"] = recipient
        msg["Subject"] = f"Factura ta CloudGaming.ro – comanda #{reference}"
        msg["Message-ID"] = f"<invoice-{reference}@cloudgaming.ro>"
        product = "Founder Pack · 10 ore" if data.get("product_code") == "FOUNDER" else f"{int(data['hours'])} ore"
        msg.set_content(f"Îți mulțumim că ai ales CloudGaming.ro!\n\nAchiziția ta ({product}) este confirmată.\n"
                        f"Sumă: {int(data['amount'])//100} lei. Factura: GAM {data['number']}.\n"
                        f"Comanda: {reference}\nCont: https://cloudgaming.ro/cont#ore\n")
        msg.add_attachment(pdf,maintype="application",subtype="pdf",filename="factura-cloudgaming.pdf")
        send_mail(msg)
        return True
    raise ValueError("Unknown provider operation")


if __name__ == "__main__":
    try:
        args=json.loads(sys.stdin.buffer.read(32_768))
        value=dispatch(settings(),args["operation"],args["data"])
        print(json.dumps({"value":value}))
    except Exception:
        print('{"error":"Provider request failed"}')
        sys.exit(1)
