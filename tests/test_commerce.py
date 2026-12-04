from concurrent.futures import ThreadPoolExecutor
import hashlib
from ipaddress import IPv6Address
import hmac
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from app import app, db, digest, login_cookie
from commerce import valid_signature
from commerce_worker import settle

DSN = os.environ.get("TEST_COMMERCE_DATABASE_URL")
ORIGIN = "https://staging.example.test"


class SignatureTests(unittest.TestCase):
    def test_signature_timestamp_rotation_and_raw_body(self):
        now = 1_790_000_000
        stamp = str(now * 1000)
        raw = b'{"event":"ORDER_COMPLETED"}'
        sig = "v1=" + hmac.digest(b"old", b"v1."+stamp.encode()+b"."+raw, "sha256").hex()
        self.assertTrue(valid_signature(raw, stamp, sig, ["current","old"], now))
        self.assertFalse(valid_signature(raw + b" ", stamp, sig, ["old"], now))
        self.assertFalse(valid_signature(raw, stamp, sig, ["old"], now+301))
        self.assertFalse(valid_signature(raw, stamp, sig, ["current"], now))


@unittest.skipUnless(DSN, "requires isolated PostgreSQL")
class CommerceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = patch.dict(os.environ, DATABASE_URL=DSN, APP_ORIGIN=ORIGIN,
                             PCG_COMMERCE_PAYMENTS="1", PCG_COMMERCE_SMS="1",
                             PCG_OTP_KEY="test-otp", PCG_PHONE_ID_KEY="test-phone",
                             REVOLUT_WEBHOOK_SECRETS="test-signature")
        cls.env.start()
        cls.addClassCleanup(cls.env.stop)
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            conn.execute(Path("migrations/commerce.sql").read_text())
            conn.execute(Path("migrations/commerce-delivery.sql").read_text())
            conn.execute(Path("migrations/commerce-invoice-retry.sql").read_text())

    def setUp(self):
        self.users = [self.create_user(),self.create_user()]
        self.headers = {"Origin": ORIGIN}
        self.client_ip = str(IPv6Address(uuid4().int))

    def create_user(self):
        token = uuid4().hex
        with db() as conn:
            row = conn.execute("""INSERT INTO accounts(username,password,email,email_verified_at,access_status)
                  VALUES (%s,'!',%s,now(),'APPROVED') RETURNING id""",(token,token+"@example.test")).fetchone()
            conn.execute("INSERT INTO login_tokens VALUES (%s,%s,now()+interval '1 day')",
                         (digest(token),row["id"]))
        return row["id"],token

    def client(self, number):
        client = app.test_client()
        client.set_cookie(login_cookie(),self.users[number][1],secure=True)
        return client

    def post(self, number, path, data):
        return self.client(number).post(path,json=data,headers=self.headers,
                                        environ_overrides={"REMOTE_ADDR": self.client_ip})

    def test_concurrent_payment_and_signed_duplicate(self):
        key = str(uuid4())
        payload = {"hours":2,"request_id":key,"billing":{"type":"person","name":"Client QA",
                    "city":"Test","county":"Test","address":"Test"}}
        self.assertEqual(self.post(0,"/api/commerce/orders",{**payload,"amount":1}).status_code,400)
        resp = self.post(0,"/api/commerce/orders",payload)
        self.assertEqual(resp.status_code,202)
        oid = resp.json["id"]
        ext = str(uuid4())
        with db() as conn:
            conn.execute("""UPDATE commerce_orders SET external_id=%s,state='AWAITING_CONFIRMATION'
                       WHERE id=%s""",(ext,oid))
        stamp = str(int(time.time()*1000))
        data = ('{"event":"ORDER_COMPLETED","order_id":"'+ext+'"}').encode()
        signature = "v1="+hmac.digest(b"test-signature",b"v1."+stamp.encode()+b"."+data,"sha256").hex()
        headers = {"Revolut-Request-Timestamp":stamp,"Revolut-Signature":signature}
        guest = app.test_client()
        self.assertEqual(guest.post("/api/webhooks/revolut",data=data+b" ",headers=headers).status_code,403)
        for _ in range(10):
            self.assertEqual(guest.post("/api/webhooks/revolut",data=data,headers=headers).status_code,204)
        account = self.users[0][0]
        with db() as conn:
            settle(conn,oid,account,"authorised")
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM ledger WHERE account_id=%s",(account,)).fetchone()["n"],0)
        def run(_):
            with db() as conn:
                settle(conn,oid,account,"completed")
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(run,range(10)))
        with db() as conn:
            self.assertEqual(conn.execute("SELECT delta FROM ledger WHERE account_id=%s",(account,)).fetchall(),[{"delta":7200}])
            self.assertEqual(conn.execute("SELECT duplicates FROM commerce_events WHERE digest=%s",
                (hashlib.sha256(data).hexdigest(),)).fetchone()["duplicates"],9)
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM commerce_invoices WHERE order_id=%s",(oid,)).fetchone()["n"],1)
        self.assertEqual(self.client(1).get("/api/commerce/orders").json,{"orders":[]})
        self.assertEqual(self.client(1).get(f"/api/commerce/orders/{oid}/invoice").status_code,404)

    def test_phone_cannot_get_trial_twice(self):
        phone = "+407" + str(uuid4().int % 100_000_000).zfill(8)
        challenges = []
        for actor in range(2):
            with patch("commerce.sms_send") as sms:
                response = self.post(actor,"/api/commerce/otp/send",{"phone":phone})
                self.assertEqual(response.status_code,200,response.json)
                code = sms.call_args.args[1]
                self.assertNotIn(code,str(response.json))
            challenges.append({"challenge":response.json["challenge"],"code":code})
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(lambda actor:self.post(actor,"/api/commerce/otp/verify",challenges[actor]),range(2)))
        self.assertEqual(sorted(r.json["awarded"] for r in result),[False,True])
        for actor, response in enumerate(result):
            catalog = self.client(actor).get("/api/commerce/catalog")
            self.assertEqual(catalog.json["trial_available"], not response.json["awarded"])
        self.assertEqual(self.post(0,"/api/commerce/otp/verify",challenges[0]).status_code,400)
        self.assertEqual(self.post(0,"/api/commerce/otp/send",{"phone":phone}).status_code,429)
        with db() as conn:
            self.assertEqual(conn.execute("SELECT delta FROM ledger WHERE account_id=ANY(%s)",
                ([user[0] for user in self.users],)).fetchall(),[{"delta":3600}])

    def test_worker_reconciles_without_webhook_and_keeps_credit_on_invoice_timeout(self):
        from commerce_worker import create_checkout, invoice, reconcile
        from payment_providers import ProviderError
        payload = {"hours":10,"request_id":str(uuid4()),"billing":{"type":"company","name":"Client QA",
                    "vat_code":"1234","city":"Test","county":"Test","address":"Test"}}
        response = self.post(0,"/api/commerce/orders",payload)
        self.assertEqual(response.status_code,202)
        oid = response.json["id"]
        account, _ = self.users[0]
        ext = uuid4()
        with patch("commerce_worker.merchant") as provider:
            provider.return_value.create_checkout.return_value = (ext,"https://sandbox-checkout.revolut.com/payment-link/test")
            create_checkout()
            provider.return_value.order_state.return_value = "completed"
            with db() as conn:
                conn.execute("UPDATE commerce_orders SET next_check=now() WHERE id=%s",(oid,))
            reconcile()
            provider.return_value.order_state.assert_called_once()
        with patch.dict(os.environ,PCG_COMMERCE_INVOICES="1",SMARTBILL_TAX_NAME="Fixture",SMARTBILL_TAX_PERCENTAGE="0"),                 patch("commerce_worker.smartbill") as provider:
            # Limit the job fixture to this order.
            with db() as conn:
                conn.execute("UPDATE commerce_invoices SET state='REVIEW' WHERE order_id<>%s AND state='PENDING'",(oid,))
            provider.return_value.invoice_package.side_effect = ProviderError("timeout")
            invoice()
            invoice()
            provider.return_value.invoice_package.assert_called_once()
        with db() as conn:
            self.assertEqual(conn.execute("SELECT delta FROM ledger WHERE account_id=%s",
                                         (account,)).fetchall(),[{"delta":36000}])
            self.assertEqual(conn.execute("SELECT state FROM commerce_invoices WHERE order_id=%s",
                                           (oid,)).fetchone()["state"],"REVIEW")

    def test_otp_expiration_attempts_and_changed_phone(self):
        def challenge():
            phone = "+407" + str(uuid4().int % 100_000_000).zfill(8)
            with patch("commerce.sms_send") as sms:
                response = self.post(0,"/api/commerce/otp/send",{"phone":phone})
                self.assertEqual(response.status_code,200)
                return {"challenge":response.json["challenge"],"code":sms.call_args.args[1]}

        def elapsed():
            with db() as conn:
                conn.execute("UPDATE commerce_otp SET created_at=now()-interval '70 seconds' WHERE account_id=%s",
                             (self.users[0][0],))

        first = challenge()
        wrong = "999999" if first["code"] != "999999" else "000000"
        for _ in range(5):
            self.assertEqual(self.post(0,"/api/commerce/otp/verify",{**first,"code":wrong}).status_code,400)
        self.assertEqual(self.post(0,"/api/commerce/otp/verify",first).status_code,400)
        elapsed()
        second = challenge()
        self.assertTrue(self.post(0,"/api/commerce/otp/verify",second).json["awarded"])
        elapsed()
        third = challenge()
        self.assertFalse(self.post(0,"/api/commerce/otp/verify",third).json["awarded"])
        with db() as conn:
            conn.execute("UPDATE commerce_otp SET expires_at=now()-interval '1 second' WHERE id=%s",(third["challenge"],))
            self.assertEqual(conn.execute("SELECT sum(delta) AS total FROM ledger WHERE account_id=%s",
                                         (self.users[0][0],)).fetchone()["total"],3600)
        self.assertEqual(self.post(0,"/api/commerce/otp/verify",third).status_code,400)

    def test_invoice_pdf_email_sends_once(self):
        from commerce_worker import invoice_email
        payload = {"hours":2,"request_id":str(uuid4()),"billing":{"type":"person","name":"Client QA",
                    "city":"Test","county":"Test","address":"Test"}}
        response = self.post(0,"/api/commerce/orders",payload)
        self.assertEqual(response.status_code,202)
        order_id = response.json["id"]
        with db() as conn:
            settle(conn,order_id,self.users[0][0],"completed")
            conn.execute("""UPDATE commerce_invoices SET state='ISSUED',series='CLOUDGAMING',
                number=%s,issued_at=now() WHERE order_id=%s""",(str(uuid4()),order_id))
        with patch.dict(os.environ,PCG_COMMERCE_INVOICE_EMAIL="1",SMTP_FROM="test@example.test"),                 patch("commerce_worker.mail_enabled",return_value=True),                 patch("commerce_worker.fetch_invoice_pdf",return_value=b"%PDF-42"),                 patch("commerce_worker.send_mail") as send:
            invoice_email()
            invoice_email()
            send.assert_called_once()
            message = send.call_args.args[0]
            self.assertIn(order_id,message["Subject"])
            self.assertEqual(next(message.iter_attachments()).get_payload(decode=True),b"%PDF-42")
        with db() as conn:
            self.assertEqual(conn.execute("SELECT email_state FROM commerce_invoices WHERE order_id=%s",
                                           (order_id,)).fetchone()["email_state"],"SENT")


class FiscalTests(unittest.TestCase):
    def test_gam_non_vat_invoice_omits_rate(self):
        from payment_providers import SmartBill
        adapter = SmartBill("fixture","fixture","53193948","GAM")
        invoice = adapter.invoice_package({"name":"Client QA"},2,non_vat=True,reference=uuid4())
        self.assertEqual(invoice["seriesName"],"GAM")
        self.assertEqual(invoice["currency"],"RON")
        self.assertEqual(invoice["products"][0]["price"],10)
        self.assertTrue({"taxName","taxPercentage","isTaxIncluded"}.isdisjoint(invoice["products"][0]))
        with self.assertRaises(ValueError):
            adapter.invoice_package({"name":"Client QA"},2,"Normala",0,non_vat=True)


class InvoiceDeliveryTests(unittest.TestCase):
    def test_smartbill_pdf_requires_octet_stream(self):
        from payment_providers import SmartBill
        bill = SmartBill("fixture","fixture","53193948","GAM")
        with patch("payment_providers.build_opener") as opener:
            fetch = opener.return_value.open
            fetch.return_value.__enter__.return_value.read.return_value = b"%PDF-1.4"
            self.assertEqual(bill.invoice_pdf("GAM","0001"),b"%PDF-1.4")
            req = fetch.call_args.args[0]
            self.assertEqual(req.get_header("Accept"),"application/octet-stream")
            self.assertIn("number=0001",req.full_url)

    def test_vps_report_pdf_failure_before_smtp(self):
        from payment_providers import ProviderError
        from provider_vps import dispatch
        env = {"REVOLUT_BASE_URL":"https://merchant.revolut.com","REVOLUT_SECRET_KEY":"fixture",
               "REVOLUT_API_VERSION":"fixture","SMARTBILL_USERNAME":"fixture","SMARTBILL_TOKEN":"fixture",
               "SMARTBILL_COMPANY_VAT_CODE":"53193948","SMARTBILL_SERIES_NAME":"GAM",
               "SMARTBILL_VAT_MODE":"non_vat"}
        data = {"reference":str(uuid4()),"email":"qa@example.test","series":"GAM","number":"0001"}
        with patch("provider_vps.SmartBill.invoice_pdf",side_effect=ProviderError("fixture")), \
             patch("provider_vps.send_mail") as smtp:
            self.assertEqual(dispatch(env,"invoice_email",data),"retry_pdf")
            smtp.assert_not_called()
