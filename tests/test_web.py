"""HTTP workflow and access-control checks against isolated synthetic test stores."""
import csv
from pathlib import Path
import shutil
import tempfile
import unittest

from app import create_app
from core import RetailStore


class RetailWebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed_dir = tempfile.TemporaryDirectory()
        cls.catalogue = Path(cls.seed_dir.name) / "products.csv"
        with cls.catalogue.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["sku", "name", "price_pence"])
            writer.writerow(["12345", "SYNTHETIC TEST MUG", 399])
        cls.seed_db = Path(cls.seed_dir.name) / "seed.sqlite3"
        RetailStore(cls.seed_db).initialize(cls.catalogue)

    @classmethod
    def tearDownClass(cls):
        cls.seed_dir.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "test.sqlite3"
        shutil.copy2(self.seed_db, self.db)
        self.app = create_app({
            "TESTING": True, "SECRET_KEY": "test-only-session-secret",
            "DATABASE": self.db, "PRODUCTS_CSV": self.catalogue,
        })
        self.client = self.app.test_client()
        self.shop = self.app.extensions["retail"]
        self.manager_id = self.shop.authenticate("manager", "DemoAccess2026!")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def csrf(self):
        with self.client.session_transaction() as state:
            return state["csrf_token"]

    def login(self, username="cashier"):
        self.client.get("/login")
        return self.client.post("/login", data={
            "username": username, "password": "DemoAccess2026!", "csrf_token": self.csrf(),
        })

    def quantity(self):
        return self.shop.products(1, actor_id=self.manager_id)[0]["on_hand"]

    def sale_form(self, **updates):
        fields = {"store_id": "1", "sku": "12345", "quantity": "2",
                  "payment_outcome": "approved", "idempotency_key": "http-sale",
                  "csrf_token": self.csrf()}
        fields.update(updates)
        return fields

    def test_private_pages_require_login(self):
        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/login"))

    def test_login_rotates_csrf_and_sets_cookie_protections(self):
        page = self.client.get("/login")
        old = self.csrf()
        self.assertIn(old.encode(), page.data)
        response = self.client.post("/login", data={
            "username": "cashier", "password": "DemoAccess2026!", "csrf_token": old,
        })
        self.assertEqual(response.status_code, 302)
        self.assertNotEqual(old, self.csrf())
        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)

    def test_failed_login_does_not_establish_identity(self):
        self.client.get("/login")
        response = self.client.post("/login", data={
            "username": "manager", "password": "incorrect", "csrf_token": self.csrf(),
        })
        self.assertEqual(response.status_code, 401)
        with self.client.session_transaction() as state:
            self.assertNotIn("user_id", state)

    def test_each_role_can_open_its_dashboard(self):
        for role in ["cashier", "inventory", "manager"]:
            with self.subTest(role=role):
                self.login(role)
                self.assertEqual(self.client.get("/dashboard").status_code, 200)

    def test_host_header_allowlist_rejects_untrusted_origin(self):
        response = self.client.get("/login", headers={"Host": "untrusted.example"})
        self.assertEqual(response.status_code, 400)

    def test_missing_or_bad_csrf_cannot_make_sale(self):
        self.login()
        for token in ["", "forged-token"]:
            response = self.client.post("/actions/sale", data=self.sale_form(csrf_token=token))
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.quantity(), 30)

    def test_sale_http_flow_and_retry_produce_one_receipt(self):
        self.login()
        fields = self.sale_form()
        response = self.client.post("/actions/sale", data=fields)
        again = self.client.post("/actions/sale", data=fields)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, again.location)
        receipt = self.client.get(response.location)
        self.assertEqual(receipt.status_code, 200)
        self.assertIn(b"SYNTHETIC TEST MUG", receipt.data)
        self.assertEqual(self.quantity(), 28)

    def test_manager_receipt_exposes_and_processes_partial_return(self):
        sale = self.shop.sell(self.manager_id, 1, [{"sku": "12345", "quantity": 2}], "returnable-sale")
        self.login("manager")
        page = self.client.get(f"/sales/{sale['id']}")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'action="/actions/return"', page.data)
        response = self.client.post("/actions/return", data={
            "store_id": "1", "sale_id": str(sale["id"]), "sku": "12345", "quantity": "1",
            "idempotency_key": "web-partial-return", "csrf_token": self.csrf(),
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.quantity(), 29)
        self.assertEqual(self.shop.dashboard(1, actor_id=self.manager_id)["refunds_pence"], 399)

    def test_transfer_ui_displays_arrival_action_at_destination(self):
        self.login("manager")
        response = self.client.post("/actions/dispatch", data={
            "store_id": "1", "destination_store_id": "2", "sku": "12345", "quantity": "5",
            "idempotency_key": "web-transfer-dispatch", "csrf_token": self.csrf(),
        })
        self.assertEqual(response.status_code, 302)
        page = self.client.get("/transfers?store_id=2")
        self.assertIn(b"Confirm arrival", page.data)
        transfer_id = self.shop.transfers(2, actor_id=self.manager_id)[0]["id"]
        received = self.client.post("/actions/receive_transfer", data={
            "store_id": "2", "transfer_id": str(transfer_id),
            "idempotency_key": "web-transfer-receive", "csrf_token": self.csrf(),
        })
        self.assertEqual(received.status_code, 302)
        self.assertEqual(self.shop.products(2, actor_id=self.manager_id)[0]["on_hand"], 25)
        self.assertNotIn(b"Confirm arrival", self.client.get("/transfers?store_id=2").data)

    def test_replenishment_ui_creates_and_receives_low_stock_request(self):
        self.shop.adjust_stock(self.manager_id, 1, "12345", -25, "Low stock web fixture", "web-low-stock")
        self.login("inventory")
        page = self.client.get("/replenishment")
        self.assertIn(b"Create request", page.data)
        response = self.client.post("/actions/request", data={
            "store_id": "1", "sku": "12345", "quantity": "25",
            "idempotency_key": "web-replenishment-request", "csrf_token": self.csrf(),
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn(b"Receive full request", self.client.get("/replenishment").data)
        request_id = self.shop.replenishments(1, actor_id=self.manager_id)[0]["id"]
        received = self.client.post("/actions/receive_request", data={
            "store_id": "1", "request_id": str(request_id),
            "idempotency_key": "web-replenishment-receive", "csrf_token": self.csrf(),
        })
        self.assertEqual(received.status_code, 302)
        self.assertEqual(self.quantity(), 30)
        self.assertNotIn(b"Receive full request", self.client.get("/replenishment").data)

    def test_fractional_quantity_and_changed_retry_payload_fail(self):
        self.login()
        invalid = self.client.post("/actions/sale", data=self.sale_form(quantity="1.5"))
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(self.quantity(), 30)
        self.client.post("/actions/sale", data=self.sale_form())
        conflict = self.client.post("/actions/sale", data=self.sale_form(quantity="3"))
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(self.quantity(), 28)

    def test_forged_role_in_form_or_session_does_not_promote_cashier(self):
        self.login()
        with self.client.session_transaction() as state:
            state["role"] = "manager"
        response = self.client.post("/actions/adjust", data={
            "store_id": "1", "sku": "12345", "delta": "20", "reason": "Forged role test",
            "role": "manager", "idempotency_key": "role-forgery", "csrf_token": self.csrf(),
        })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.quantity(), 30)
        self.assertEqual(self.client.get("/audit").status_code, 403)

    def test_cashier_cannot_read_or_write_another_store(self):
        self.login()
        self.assertEqual(self.client.get("/inventory?store_id=2").status_code, 403)
        response = self.client.post("/actions/sale", data=self.sale_form(store_id="2"))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.quantity(), 30)

    def test_receipt_cannot_be_read_from_wrong_store(self):
        sale = self.shop.sell(self.manager_id, 2, [{"sku": "12345", "quantity": 1}], "store-two")
        self.login()
        self.assertEqual(self.client.get(f"/sales/{sale['id']}").status_code, 403)

    def test_inventory_user_cannot_open_sales_or_manager_audit(self):
        self.login("inventory")
        for path in ["/sales", "/checkout", "/audit"]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.get("/inventory").status_code, 200)

    def test_manager_and_inventory_export_obey_store_scope(self):
        self.login("inventory")
        allowed = self.client.get("/export/inventory.csv?store_id=1")
        self.assertEqual(allowed.status_code, 200)
        self.assertIn("attachment", allowed.headers["Content-Disposition"])
        self.assertIn(b"SYNTHETIC TEST MUG", allowed.data)
        self.assertEqual(self.client.get("/export/inventory.csv?store_id=2").status_code, 403)

    def test_logout_removes_identity_and_old_form_is_invalid(self):
        self.login()
        token = self.csrf()
        self.assertEqual(self.client.post("/logout", data={"csrf_token": token}).status_code, 302)
        self.assertEqual(self.client.get("/dashboard").status_code, 302)
        response = self.client.post("/actions/sale", data={
            "store_id": "1", "sku": "12345", "quantity": "2",
            "idempotency_key": "after-logout", "csrf_token": token,
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.quantity(), 30)

    def test_response_security_headers_are_set(self):
        response = self.client.get("/login")
        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
