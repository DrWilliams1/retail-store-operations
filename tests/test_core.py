"""Behavior tests use tiny, explicitly synthetic products, never customer records."""
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import unittest

from core import DomainError, RetailStore


class RetailCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed_dir = tempfile.TemporaryDirectory()
        cls.catalogue = Path(cls.seed_dir.name) / "products.csv"
        with cls.catalogue.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["sku", "name", "price_pence"])
            writer.writerows([
                ["12345", "SYNTHETIC TEST MUG", 399],
                ["54321", "SYNTHETIC TEST PEN", 125],
            ])
        cls.seed_db = Path(cls.seed_dir.name) / "seed.sqlite3"
        RetailStore(cls.seed_db).initialize(cls.catalogue)

    @classmethod
    def tearDownClass(cls):
        cls.seed_dir.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "retail.sqlite3"
        shutil.copy2(self.seed_db, self.db)
        self.store = RetailStore(self.db)
        self.manager = self.store.authenticate("manager", "DemoAccess2026!")["id"]
        self.cashier = self.store.authenticate("cashier", "DemoAccess2026!")["id"]
        self.inventory = self.store.authenticate("inventory", "DemoAccess2026!")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def quantity(self, sku="12345", store_id=1):
        return next(p["on_hand"] for p in self.store.products(store_id, actor_id=self.manager) if p["sku"] == sku)

    def sell(self, quantity=2, key="sale-001", **kwargs):
        return self.store.sell(self.cashier, 1, [{"sku": "12345", "quantity": quantity}], key, **kwargs)

    def test_authentication_does_not_expose_password_hash(self):
        user = self.store.authenticate("cashier", "DemoAccess2026!")
        self.assertEqual(user["role"], "cashier")
        self.assertEqual(user["store_id"], 1)
        self.assertNotIn("password_hash", user)
        self.assertIsNone(self.store.authenticate("cashier", "wrong"))
        self.assertIsNone(self.store.authenticate("unknown", "DemoAccess2026!"))

    def test_completed_sale_uses_integer_prices_and_updates_stock(self):
        result = self.store.sell(self.cashier, 1, [
            {"sku": "12345", "quantity": 2},
            {"sku": "54321", "quantity": 3},
        ], "multi-sale")
        self.assertEqual(result["total_pence"], 2 * 399 + 3 * 125)
        self.assertIsInstance(result["total_pence"], int)
        self.assertEqual(self.quantity(), 28)
        self.assertEqual(self.quantity("54321"), 27)
        self.assertEqual(len(self.store.list_sales(1, actor_id=self.manager)), 1)
        self.assertTrue(self.store.audit_log(1, actor_id=self.manager))

    def test_declined_payment_preserves_inventory(self):
        result = self.sell(payment_outcome="declined")
        self.assertEqual(result["status"], "declined")
        self.assertEqual(self.quantity(), 30)

    def test_multi_item_shortage_rolls_back_entire_sale(self):
        before = len(self.store.list_sales(1, actor_id=self.manager))
        audit_before = len(self.store.audit_log(1, actor_id=self.manager))
        with self.assertRaises(DomainError):
            self.store.sell(self.cashier, 1, [
                {"sku": "12345", "quantity": 2},
                {"sku": "54321", "quantity": 31},
            ], "cannot-complete")
        self.assertEqual(self.quantity(), 30)
        self.assertEqual(self.quantity("54321"), 30)
        self.assertEqual(len(self.store.list_sales(1, actor_id=self.manager)), before)
        self.assertEqual(len(self.store.audit_log(1, actor_id=self.manager)), audit_before)

    def test_invalid_quantities_are_rejected_without_mutation(self):
        for quantity in [0, -1, True, 1.5, "2", None]:
            with self.subTest(quantity=quantity), self.assertRaises(DomainError):
                self.sell(quantity=quantity, key=f"invalid-{quantity!r}")
        self.assertEqual(self.quantity(), 30)

    def test_unknown_product_and_empty_sale_fail(self):
        for items in [[], [{"sku": "NOT-A-PRODUCT", "quantity": 1}]]:
            with self.subTest(items=items), self.assertRaises(DomainError):
                self.store.sell(self.cashier, 1, items, "invalid-product")
        self.assertEqual(self.quantity(), 30)

    def test_retry_has_one_sale_and_changed_payload_conflicts(self):
        first = self.sell(key="retry-safe")
        again = self.sell(key="retry-safe")
        self.assertEqual(first, again)
        self.assertEqual(self.quantity(), 28)
        self.assertEqual(len(self.store.list_sales(1, actor_id=self.manager)), 1)
        with self.assertRaises(DomainError) as conflict:
            self.sell(quantity=3, key="retry-safe")
        self.assertEqual(conflict.exception.status, 409)
        self.assertEqual(self.quantity(), 28)

    def test_cached_retry_rechecks_current_role_and_store_access(self):
        self.sell(key="rechecked-retry")
        for role, store_id in [("inventory", 1), ("cashier", 2)]:
            with self.subTest(role=role, store_id=store_id):
                # Permission changes in this isolated fixture model revoked access.
                with sqlite3.connect(self.db) as con:
                    con.execute("UPDATE users SET role=?,store_id=? WHERE id=?", (role, store_id, self.cashier))
                with self.assertRaises(DomainError) as denied:
                    self.sell(key="rechecked-retry")
                self.assertEqual(denied.exception.status, 403)
                self.assertEqual(self.quantity(), 28)
        self.assertEqual(len(self.store.list_sales(1, actor_id=self.manager)), 1)

    def test_failed_sale_key_can_be_retried_after_stock_receipt(self):
        with self.assertRaises(DomainError):
            self.sell(quantity=31, key="initial-shortage")
        self.store.receive_stock(self.inventory, 1, "12345", 5, "Synthetic test delivery", "receipt-001")
        sale = self.sell(quantity=31, key="initial-shortage")
        self.assertEqual(sale["total_pence"], 31 * 399)
        self.assertEqual(self.quantity(), 4)

    def test_role_and_store_permissions_are_enforced(self):
        with self.assertRaises(DomainError):
            self.store.sell(self.inventory, 1, [{"sku": "12345", "quantity": 1}], "clerk-sale")
        with self.assertRaises(DomainError):
            self.store.sell(self.cashier, 2, [{"sku": "12345", "quantity": 1}], "wrong-store")
        with self.assertRaises(DomainError):
            self.store.products(2, actor_id=self.cashier)
        with self.assertRaises(DomainError):
            self.store.adjust_stock(self.cashier, 1, "12345", -1, "Forbidden", "adjust-001")
        self.assertEqual(self.quantity(), 30)
        self.assertEqual(self.quantity(store_id=2), 20)

    def test_invalid_actor_cannot_mutate(self):
        with self.assertRaises(DomainError):
            self.store.sell(999999, 1, [{"sku": "12345", "quantity": 1}], "ghost-001")
        self.assertEqual(self.quantity(), 30)

    def test_partial_returns_are_bounded_and_retry_safe(self):
        sale = self.sell(quantity=3)
        first = self.store.return_items(self.manager, sale["id"], [{"sku": "12345", "quantity": 2}], "return-two")
        again = self.store.return_items(self.manager, sale["id"], [{"sku": "12345", "quantity": 2}], "return-two")
        self.assertEqual(first, again)
        self.assertEqual(self.quantity(), 29)
        with self.assertRaises(DomainError):
            self.store.return_items(self.manager, sale["id"], [{"sku": "12345", "quantity": 2}], "too-many")
        self.assertEqual(self.quantity(), 29)
        self.store.return_items(self.manager, sale["id"], [{"sku": "12345", "quantity": 1}], "return-rest")
        self.assertEqual(self.quantity(), 30)
        details = self.store.sale_details(sale["id"], actor_id=self.manager)
        self.assertEqual(details["items"][0]["remaining_quantity"], 0)

    def test_returns_require_manager_and_completed_sale(self):
        approved = self.sell()
        with self.assertRaises(DomainError):
            self.store.return_items(self.cashier, approved["id"], [{"sku": "12345", "quantity": 1}], "cashier-refund")
        declined = self.sell(key="declined", payment_outcome="declined")
        with self.assertRaises(DomainError):
            self.store.return_items(self.manager, declined["id"], [{"sku": "12345", "quantity": 1}], "declined-refund")
        self.assertEqual(self.quantity(), 28)

    def test_refund_uses_original_price_after_catalogue_price_changes(self):
        sale = self.sell(quantity=2)
        # Direct fixture change simulates a subsequent catalogue revision.
        with sqlite3.connect(self.db) as con:
            con.execute("UPDATE products SET price_pence=999 WHERE sku='12345'")
        refund = self.store.return_items(self.manager, sale["id"], [{"sku": "12345", "quantity": 1}], "historical-price")
        self.assertEqual(refund["total_pence"], 399)
        self.assertEqual(self.store.dashboard(1, actor_id=self.manager)["net_sales_pence"], 399)
        self.assertEqual(self.store.reconciliation(actor_id=self.manager)["status"], "passed")

    def test_receipts_and_adjustments_preserve_nonnegative_stock(self):
        self.store.receive_stock(self.inventory, 1, "12345", 4, "Synthetic delivery", "receive-001")
        self.store.receive_stock(self.inventory, 1, "12345", 4, "Synthetic delivery", "receive-001")
        self.assertEqual(self.quantity(), 34)
        self.store.adjust_stock(self.manager, 1, "12345", -3, "Count correction", "count-001")
        self.assertEqual(self.quantity(), 31)
        with self.assertRaises(DomainError):
            self.store.adjust_stock(self.manager, 1, "12345", -32, "Would be negative", "bad-count")
        with self.assertRaises(DomainError):
            self.store.adjust_stock(self.manager, 1, "12345", 1, "", "no-reason")
        self.assertEqual(self.quantity(), 31)

    def test_transfer_moves_stock_only_when_received_and_only_once(self):
        transfer = self.store.dispatch_transfer(self.manager, 1, 2, "12345", 7, "dispatch")
        self.assertEqual(self.quantity(), 23)
        self.assertEqual(self.quantity(store_id=2), 20)
        with self.assertRaises(DomainError):
            self.store.receive_transfer(self.inventory, transfer["id"], "wrong-destination")
        received = self.store.receive_transfer(self.manager, transfer["id"], "receive-transfer")
        self.assertEqual(received, self.store.receive_transfer(self.manager, transfer["id"], "receive-transfer"))
        self.assertEqual(self.quantity(store_id=2), 27)
        with self.assertRaises(DomainError):
            self.store.receive_transfer(self.manager, transfer["id"], "second-receipt")
        self.assertEqual(self.quantity() + self.quantity(store_id=2), 50)

    def test_transfer_rejects_same_store_and_shortage(self):
        for destination, quantity in [(1, 1), (2, 31)]:
            with self.subTest(destination=destination, quantity=quantity), self.assertRaises(DomainError):
                self.store.dispatch_transfer(self.manager, 1, destination, "12345", quantity, "bad-transfer")
        self.assertEqual(self.quantity(), 30)
        self.assertEqual(self.quantity(store_id=2), 20)

    def test_replenishment_prevents_duplicate_open_request_and_double_receipt(self):
        self.store.adjust_stock(self.manager, 1, "12345", -25, "Synthetic low-stock setup", "low-stock")
        request = self.store.request_replenishment(self.inventory, 1, "12345", 25, "request-001")
        self.assertEqual(self.quantity(), 5)
        with self.assertRaises(DomainError):
            self.store.request_replenishment(self.inventory, 1, "12345", 25, "duplicate-request")
        self.store.receive_replenishment(self.inventory, request["id"], "receipt-001")
        self.store.receive_replenishment(self.inventory, request["id"], "receipt-001")
        self.assertEqual(self.quantity(), 30)
        with self.assertRaises(DomainError):
            self.store.receive_replenishment(self.inventory, request["id"], "second-receipt")
        self.assertEqual(self.quantity(), 30)

    def test_incoming_transfer_prevents_redundant_replenishment(self):
        self.store.dispatch_transfer(self.manager, 1, 2, "12345", 10, "target-covered")
        with self.assertRaises(DomainError):
            self.store.request_replenishment(self.manager, 2, "12345", 10, "redundant-order")
        self.assertEqual(self.store.dashboard(2, actor_id=self.manager)["open_replenishments"], 0)

    def test_initialization_preserves_existing_business_records(self):
        self.sell()
        result = self.store.initialize(self.catalogue)
        self.assertFalse(result["initialized"])
        self.assertEqual(self.quantity(), 28)
        self.assertEqual(len(self.store.list_sales(1, actor_id=self.manager)), 1)

    def test_reconciliation_detects_an_out_of_band_balance_change(self):
        self.sell()
        self.assertEqual(self.store.reconciliation(actor_id=self.manager)["status"], "passed")
        # Deliberately corrupt only the isolated fixture to test the read-only audit.
        with sqlite3.connect(self.db) as con:
            con.execute("UPDATE inventory SET on_hand=on_hand+1 WHERE store_id=1 AND sku='12345'")
        audit = self.store.reconciliation(actor_id=self.manager)
        self.assertEqual(audit["status"], "failed")
        self.assertTrue(any(failure["check"] == "stock_balance" for failure in audit["failures"]))
        self.assertEqual(self.quantity(), 29)  # Auditing must not silently repair data.

    def test_concurrent_sales_cannot_both_buy_last_unit(self):
        self.store.adjust_stock(self.manager, 1, "12345", -29, "Last-unit concurrency fixture", "one-left")
        ready = threading.Barrier(2)

        def buy(key):
            connection = RetailStore(self.db)
            ready.wait(timeout=5)
            try:
                connection.sell(self.cashier, 1, [{"sku": "12345", "quantity": 1}], key)
                return "sold"
            except DomainError:
                return "rejected"

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(buy, ["concurrent-a", "concurrent-b"]))
        self.assertCountEqual(outcomes, ["sold", "rejected"])
        self.assertEqual(self.quantity(), 0)
        self.assertEqual(len(self.store.list_sales(1, actor_id=self.manager)), 1)


if __name__ == "__main__":
    unittest.main()
