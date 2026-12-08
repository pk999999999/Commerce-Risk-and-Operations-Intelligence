"""Opt-in live checks against a local Compose environment."""
import os
import unittest
from test_integration import BASE, request


@unittest.skipUnless(BASE, "set COMMERCE_INTEGRATION_URL for live checks")
class MarketplaceAccessTests(unittest.TestCase):
    def test_public_store_and_private_management(self):
        self.assertEqual(request("/shop")[0], 200)
        self.assertEqual(request("/api/shop/products")[0], 200)
        for path in ("/api/shop/orders", "/api/seller/products", "/api/platform/sellers"):
            self.assertEqual(request(path)[0], 401, path)

    def test_workspace_admin_cannot_manage_platform(self):
        status, session = request("/auth/login", body={
            "tenant_id": "north-shop", "email": "admin@north.test",
            "password": os.environ["DEMO_ADMIN_PASSWORD"],
        }, method="POST")
        self.assertEqual(status, 200)
        token = session["access_token"]
        self.assertEqual(request("/api/platform/sellers", token)[0], 403)
        self.assertEqual(request("/api/shop/orders", token)[0], 401)
        self.assertEqual(request("/api/seller/application", token)[0], 200)
