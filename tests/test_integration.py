"""Run after Compose is healthy with COMMERCE_INTEGRATION_URL set."""
import json
import os
import secrets
import subprocess
import time
import unittest
import urllib.error
import urllib.request

BASE = os.getenv("COMMERCE_INTEGRATION_URL")


def request(path, token=None, body=None, method="GET", api_key=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if api_key:
        headers["X-API-Key"] = api_key
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            raw = response.read()
            return response.status, json.loads(raw) if response.headers.get_content_type() == "application/json" else raw.decode()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return exc.code, raw.decode("utf-8", errors="replace")


@unittest.skipUnless(BASE, "Set COMMERCE_INTEGRATION_URL for Compose integration tests")
class TenantIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        password = os.environ["DEMO_ADMIN_PASSWORD"]
        cls.a = request("/auth/login", body={"tenant_id": "north-shop", "email": "admin@north.test", "password": password}, method="POST")[1]["access_token"]
        cls.b = request("/auth/login", body={"tenant_id": "harbor-store", "email": "admin@harbor.test", "password": password}, method="POST")[1]["access_token"]
        for _ in range(30):
            if request("/api/alerts", cls.a)[1] and request("/api/alerts", cls.b)[1]:
                return
            time.sleep(3)
        raise AssertionError("demo alerts did not arrive within 90 seconds")

    def test_self_service_signup_verification_and_isolation(self):
        slug = "signup-" + secrets.token_hex(5)
        email = "owner-" + secrets.token_hex(5) + "@example.test"
        payload = {"tenant_id": slug, "name": "Signup Test Shop", "email": email, "market": "US", "password": "test-password-very-long-2026"}
        status, created = request("/auth/signup", body=payload, method="POST")
        self.assertEqual(status, 201, created)
        self.assertEqual(request("/auth/login", body={"tenant_id": slug, "email": email, "password": payload["password"]}, method="POST")[0], 401)
        self.assertEqual(request("/auth/signup", body=payload, method="POST")[0], 409)
        token = created["verification_url"].split("#verify=", 1)[1]
        self.assertEqual(request("/auth/verify-email", body={"token": token}, method="POST")[0], 200)
        self.assertEqual(request("/auth/verify-email", body={"token": token}, method="POST")[0], 400)
        status, logged_in = request("/auth/login", body={"tenant_id": slug, "email": email, "password": payload["password"]}, method="POST")
        self.assertEqual(status, 200, logged_in)
        self.assertEqual(request("/api/me", logged_in["access_token"])[1]["tenant_id"], slug)

    def test_alert_and_order_boundaries(self):
        a_alerts = request("/api/alerts", self.a)[1]
        b_alerts = request("/api/alerts", self.b)[1]
        self.assertTrue(a_alerts)
        self.assertTrue(b_alerts)
        self.assertEqual(request("/api/alerts/" + b_alerts[0]["alert_id"], self.a)[0], 404)
        self.assertEqual(request("/api/alerts/" + a_alerts[0]["alert_id"], self.b)[0], 404)
        self.assertEqual(request("/api/alerts/" + b_alerts[0]["alert_id"] + "/status", self.a, {"status": "closed"}, "PATCH")[0], 404)
        a_orders = request("/api/orders", self.a)[1]
        b_orders = request("/api/orders", self.b)[1]
        self.assertTrue(set(o["order_id"] for o in a_orders).isdisjoint(o["order_id"] for o in b_orders))
        status, csv_text = request("/api/export/orders.csv", self.a)
        self.assertEqual(status, 200)
        self.assertNotIn(b_orders[0]["order_id"], csv_text)
        audit_rows = request("/api/admin/audit", self.a)[1]
        self.assertTrue(any(row["action"] == "orders.export_requested" and row["actor"] == "admin@north.test" for row in audit_rows))

    def test_authentication_required(self):
        self.assertEqual(request("/api/alerts")[0], 401)
        self.assertEqual(request("/api/analytics")[0], 401)

    def test_logout_revokes_only_current_session(self):
        password = os.environ["DEMO_ADMIN_PASSWORD"]
        token = request("/auth/login", body={"tenant_id": "north-shop", "email": "admin@north.test", "password": password}, method="POST")[1]["access_token"]
        self.assertEqual(request("/api/me", token)[0], 200)
        self.assertEqual(request("/auth/logout", token, method="POST")[0], 200)
        self.assertEqual(request("/auth/logout", token, method="POST")[0], 200)
        self.assertEqual(request("/api/me", token)[0], 401)
        self.assertEqual(request("/api/me", self.a)[0], 200)

    def test_password_change_revokes_all_user_sessions(self):
        email = "password-test-" + str(time.time_ns()) + "@example.test"
        old_password = "old-password-for-integration"
        new_password = "new-password-for-integration"
        self.assertEqual(request("/api/admin/users", self.a, {"email": email, "password": old_password, "role": "viewer"}, "POST")[0], 200)
        login = {"tenant_id": "north-shop", "email": email, "password": old_password}
        first = request("/auth/login", body=login, method="POST")[1]["access_token"]
        second = request("/auth/login", body=login, method="POST")[1]["access_token"]
        self.assertEqual(request("/auth/change-password", first, {"current_password": old_password, "new_password": new_password}, "POST")[0], 200)
        self.assertEqual(request("/api/me", first)[0], 401)
        self.assertEqual(request("/api/me", second)[0], 401)
        self.assertEqual(request("/auth/login", body=login, method="POST")[0], 401)
        self.assertEqual(request("/auth/login", body={**login, "password": new_password}, method="POST")[0], 200)

    def test_security_headers(self):
        with urllib.request.urlopen(BASE + "/", timeout=10) as response:
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(response.headers["X-Frame-Options"], "DENY")
            self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")

    def test_z_login_attempts_are_limited(self):
        identity = "rate-limit-" + str(int(time.time_ns())) + "@example.test"
        payload = {"tenant_id": "north-shop", "email": identity, "password": "invalid-password"}
        self.assertEqual([request("/auth/login", body=payload, method="POST")[0] for _ in range(10)], [401] * 10)
        # Allow for a minute boundary during the first ten requests.
        self.assertIn(429, [request("/auth/login", body=payload, method="POST")[0] for _ in range(11)])

    def test_api_key_scope_and_revocation(self):
        status, created = request("/api/admin/api-keys", self.a, {"label": "isolation-test", "role": "viewer"}, "POST")
        self.assertEqual(status, 200)
        secret = created["api_key"]
        self.assertEqual(request("/api/alerts", api_key=secret)[0], 200)
        b_alert = request("/api/alerts", self.b)[1][0]
        self.assertEqual(request("/api/alerts/" + b_alert["alert_id"], api_key=secret)[0], 404)
        self.assertEqual(request("/api/admin/api-keys/" + str(created["id"]), self.a, method="DELETE")[0], 200)
        self.assertEqual(request("/api/alerts", api_key=secret)[0], 401)

    def test_workspace_metadata_is_scoped_and_key_secrets_are_not_listed(self):
        me = request("/api/me", self.a)[1]
        self.assertEqual(me["tenant_name"], "North Shop")
        self.assertEqual(me["auth_methods"]["password"], True)
        markets = request("/api/admin/markets", self.a)[1]
        self.assertEqual({item["code"] for item in markets}, {"US", "IN"})
        status, created = request("/api/admin/api-keys", self.a, {"label": "metadata-test", "role": "viewer"}, "POST")
        self.assertEqual(status, 200)
        listed = request("/api/admin/api-keys", self.a)[1]
        row = next(item for item in listed if item["id"] == created["id"])
        self.assertEqual(row["label"], "metadata-test")
        self.assertNotIn("api_key", row)
        self.assertNotIn(created["api_key"], str(listed))
        viewer_email = "metadata-viewer-" + secrets.token_hex(5) + "@example.test"
        viewer_password = "metadata-viewer-test-password"
        self.assertEqual(request("/api/admin/users", self.a, {"email": viewer_email, "password": viewer_password, "role": "viewer"}, "POST")[0], 200)
        viewer = request("/auth/login", body={"tenant_id": "north-shop", "email": viewer_email, "password": viewer_password}, method="POST")[1]["access_token"]
        self.assertEqual(request("/api/admin/api-keys", viewer)[0], 403)
        self.assertEqual(request("/api/admin/markets", viewer)[0], 403)
        self.assertEqual(request("/api/admin/api-keys/" + str(created["id"]), self.a, method="DELETE")[0], 200)

    def test_search_is_tenant_scoped(self):
        b_alerts = request("/api/alerts", self.b)[1]
        self.assertTrue(b_alerts)
        order_id = b_alerts[0]["order_id"]
        for _ in range(20):
            status, own_results = request("/api/alerts/search?q=" + order_id, self.b)
            if status == 200 and own_results:
                break
            time.sleep(3)
        self.assertEqual(status, 200)
        self.assertTrue(own_results)
        self.assertTrue(all(item["tenant_id"] == "harbor-store" for item in own_results))
        status, other_results = request("/api/alerts/search?q=" + order_id, self.a)
        self.assertEqual(status, 200)
        # Full-text matching may return this tenant's own similarly named demo
        # orders. The isolation property is that no foreign document is returned.
        self.assertTrue(all(item["tenant_id"] == "north-shop" for item in other_results))


@unittest.skipUnless(BASE and os.getenv("COMMERCE_REPLAY_TEST") == "1", "Explicitly set COMMERCE_REPLAY_TEST=1 for replay and restart tests")
class ReplayTests(unittest.TestCase):
    def test_replay_and_processor_restart(self):
        password = os.environ["DEMO_ADMIN_PASSWORD"]
        token = request("/auth/login", body={"tenant_id": "north-shop", "email": "admin@north.test", "password": password}, method="POST")[1]["access_token"]
        # API readiness precedes completion of the asynchronous demo stream.
        # The default 24-order run has 13 north-shop orders and 4 alerts.
        for _ in range(30):
            before_orders = {row["order_id"] for row in request("/api/orders?limit=100", token)[1]}
            before_alerts = {row["alert_id"] for row in request("/api/alerts?limit=100", token)[1]}
            if len(before_orders) >= 13 and len(before_alerts) >= 4:
                break
            time.sleep(3)
        else:
            self.fail("demo stream did not finish before replay test")
        subprocess.run(["docker", "compose", "run", "--rm", "generator"], check=True, timeout=180)
        time.sleep(15)
        self.assertEqual(before_orders, {row["order_id"] for row in request("/api/orders?limit=100", token)[1]})
        self.assertEqual(before_alerts, {row["alert_id"] for row in request("/api/alerts?limit=100", token)[1]})
        subprocess.run(["docker", "compose", "restart", "processor"], check=True, timeout=180)
        unique_run = "recovery-" + str(int(time.time()))
        subprocess.run(["docker", "compose", "run", "--rm", "generator", "python", "-m", "app.generator", "--count", "4", "--run-id", unique_run], check=True, timeout=180)
        for _ in range(30):
            after_orders = {row["order_id"] for row in request("/api/orders?limit=100", token)[1]}
            if len(after_orders) > len(before_orders):
                break
            time.sleep(3)
        self.assertGreater(len(after_orders), len(before_orders))


if __name__ == "__main__":
    unittest.main()
