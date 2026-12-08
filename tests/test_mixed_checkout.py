"""Local mixed-seller acceptance test. Requires a disposable platform operator."""
import os
import secrets
import unittest
from uuid import uuid4

from test_integration import BASE, request


@unittest.skipUnless(BASE and os.getenv("SHOP_QA_OPERATOR_TOKEN"), "requires local test operator")
class MixedSellerCheckout(unittest.TestCase):
    def test_separate_shipments_and_stock(self):
        operator = os.environ["SHOP_QA_OPERATOR_TOKEN"]
        tag = uuid4().hex[:10]
        password = secrets.token_urlsafe(24)

        def call(path, token=None, data=None, method=None, expected=200):
            status, result = request(path, token, data, method or ("POST" if data is not None else "GET"))
            self.assertEqual(status, expected, path)
            return result

        sellers, products = [], []
        for idx in range(2):
            tenant = f"qa-{tag}-{idx}"
            login = dict(tenant_id=tenant, email=tenant+"@example.test", password=password)
            created = call("/auth/signup", data=dict(**login, name=tenant, market="IN"), expected=201)
            call("/auth/verify-email", data={"token": created["verification_url"].split("#verify=")[1]})
            seller = call("/auth/login", data=login)["access_token"]
            call("/api/seller/application", seller, {"business_name": tenant}, expected=201)
            call("/api/platform/sellers/"+tenant, operator, {"status":"approved"}, "PATCH")
            product = dict(title="QA mixed cart "+tenant, description="Integration test", category="QA", stock=2, price=100, active=True)
            pid = call("/api/seller/products", seller, product, expected=201)["id"]
            self.addCleanup(call, "/api/seller/products/"+pid, seller, dict(product, active=False), "PUT")
            sellers.append(seller)
            products.append(pid)

        login = dict(email=tag+"@example.test", password=password)
        created = call("/api/shop/auth/signup", data=dict(**login, name="Test buyer"), expected=201)
        call("/api/shop/auth/verify", data={"token":created["verification_url"].split("#verify=")[1]})
        buyer = call("/api/shop/auth/login", data=login)["access_token"]
        address = call("/api/shop/addresses", buyer, dict(recipient="QA buyer", phone="0000000000", line1="Demo address", city="Pune", region="MH", postal_code="411001"), expected=201)
        lines = [dict(product_id=pid, quantity=1, expected_price=100) for pid in products]
        payload = dict(address_id=address["id"], payment_method="cod", idempotency_key=str(uuid4()), lines=lines)
        lines[0]["expected_price"]=90
        call("/api/shop/checkout", buyer, payload, expected=409)
        lines[0]["expected_price"]=100
        order = call("/api/shop/checkout", buyer, payload, expected=201)
        self.assertEqual(order["id"],call("/api/shop/checkout",buyer,payload,expected=201)["id"])
        oid=order["id"]
        items={item["product_id"]:item["id"] for item in order["items"]}
        first=f"/api/seller/orders/{oid}/items/{items[products[0]]}"
        second=f"/api/shop/orders/{oid}/items/{items[products[1]]}"
        call(first,sellers[1],{"status":"processing"},"PATCH",404)
        call(first,sellers[0],{"status":"processing"},"PATCH")
        call(second+"/cancel",buyer,{})
        call(second+"/cancel",buyer,{},expected=409)
        for status in ("shipped","delivered"):
            call(first,sellers[0],{"status":status},"PATCH")
        result=call("/api/shop/orders/"+oid,buyer)
        self.assertEqual(float(result["active_item_total"]),100)
        self.assertEqual(result["status"],"delivered")
        self.assertEqual({i["status"] for i in result["items"]},{"delivered","cancelled"})
        self.assertEqual(call("/api/shop/products/"+products[1])["stock"],2)
