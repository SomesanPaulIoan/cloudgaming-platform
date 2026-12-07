"""Server-side REST clients for CloudGaming payment and invoicing."""
import base64
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

PACKAGE_PRICES_BANI = {2: 1000, 10: 4000, 50: 15000, 100: 25000}
FOUNDER_PACK_AMOUNT_BANI = 2900
REVOLUT_HOSTS = {"https://merchant.revolut.com", "https://sandbox-merchant.revolut.com"}
SMARTBILL_BASE = "https://ws.smartbill.ro/SBORO/api"


class ProviderError(RuntimeError):
    pass


class ProviderHTTPError(ProviderError):
    def __init__(self, status):
        super().__init__(f"Provider HTTP {status}")
        self.status = status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(url, headers, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(url, data, {"Accept": "application/json",
                                  "Content-Type": "application/json", **headers})
    try:
        with build_opener(NoRedirect()).open(request, timeout=12) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise ProviderHTTPError(exc.code) from None
    except (URLError, TimeoutError, ValueError):
        raise ProviderError("Provider request did not return a confirmed JSON response") from None
    if not isinstance(result, dict):
        raise ProviderError("Unexpected provider response")
    return result


class RevolutMerchant:
    def __init__(self, base, secret, version):
        self.base = base.rstrip("/")
        if self.base not in REVOLUT_HOSTS:
            raise ValueError("Invalid Revolut Merchant origin")
        self.headers = {"Authorization": f"Bearer {secret}", "Revolut-Api-Version": version}

    def create_checkout(self, reference, hours, redirect_url=None, *, amount=None, description=None):
        amount = PACKAGE_PRICES_BANI[hours] if amount is None else amount
        payload = {
            "amount": amount, "currency": "RON", "capture_mode": "automatic",
            "description": description or f"CloudGaming.ro · {hours} ore",
            "merchant_order_data": {"reference": str(UUID(str(reference)))},
        }
        if redirect_url:
            payload["redirect_url"] = redirect_url
        order = request_json(f"{self.base}/api/orders", self.headers, payload)
        checkout = urlsplit(order.get("checkout_url", ""))
        if checkout.scheme != "https" or checkout.netloc not in {
            "checkout.revolut.com", "sandbox-checkout.revolut.com",
        }:
            raise ProviderError("Unexpected Revolut checkout origin")
        return UUID(order["id"]), order["checkout_url"]

    def order_state(self, order_id, reference, hours, *, amount=None):
        identifier = str(UUID(str(order_id)))
        order = request_json(f"{self.base}/api/orders/{identifier}", self.headers)
        amount = PACKAGE_PRICES_BANI[hours] if amount is None else amount
        if (order.get("id") != identifier
                or order.get("amount") != amount
                or order.get("currency") != "RON"
                or (order.get("merchant_order_data") or {}).get("reference") != str(UUID(str(reference)))):
            raise ProviderError("Revolut order does not match the expected purchase")
        if order.get("state") == "completed":
            if order.get("capture_mode", "automatic") != "automatic" or order.get("outstanding_amount", 0) != 0:
                raise ProviderError("Revolut order has no confirmed full automatic capture")
        return order.get("state")

    def completed(self, order_id, reference, hours, *, amount=None):
        return self.order_state(order_id, reference, hours, amount=amount) == "completed"


class SmartBill:
    def __init__(self, username, token, company_vat_code, series):
        authorization = base64.b64encode(f"{username}:{token}".encode()).decode()
        self.headers = {"Authorization": f"Basic {authorization}"}
        self.company_vat_code = company_vat_code
        self.series = series

    def invoice_pdf(self, series, number):
        query = urlencode({"cif":self.company_vat_code,"seriesname":series,"number":number})
        req = Request(f"{SMARTBILL_BASE}/invoice/pdf?{query}",
                      headers={**self.headers,"Accept":"application/octet-stream"})
        try:
            with build_opener(NoRedirect()).open(req,timeout=10) as response:
                pdf = response.read(8_388_609)
        except OSError:
            raise ProviderError("Unable to download the invoice") from None
        if len(pdf)>8_388_608 or not pdf.startswith(b"%PDF-"):
            raise ProviderError("Invalid invoice document")
        return pdf

    def invoice_package(self, client, hours, tax_name=None, tax_percentage=None, *, issue=False,
                        reference=None, non_vat=False, amount=None, product_name=None):
        amount = PACKAGE_PRICES_BANI[hours] if amount is None else amount
        payload = {
            "companyVatCode": self.company_vat_code,
            "seriesName": self.series,
            "currency": "RON",
            "client": client,
            "products": [{"name": product_name or f"CloudGaming.ro · {hours} ore", "quantity": 1,
                          "measuringUnitName": "buc", "price": amount // 100,
                          "isService": True}],
        }
        if non_vat:
            if tax_name is not None or tax_percentage is not None:
                raise ValueError("A non-VAT invoice may not declare a VAT rate")
        else:
            if not tax_name or tax_percentage is None:
                raise ValueError("A VAT invoice needs the configured SmartBill rate")
            payload["products"][0].update(isTaxIncluded=True, taxName=tax_name, taxPercentage=tax_percentage)
        if reference:
            payload["mentions"] = f"CloudGaming order {UUID(str(reference))}"
        if not issue:
            return payload
        result = request_json(f"{SMARTBILL_BASE}/invoice/v2", self.headers, payload)
        if result.get("errorText") or not result.get("number") or result.get("series") != self.series:
            raise ProviderError("SmartBill invoice creation was not confirmed")
        return result
