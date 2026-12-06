"""Transactional retail teaching application; no live payments or customer PII.

Every operation uses one SQLite transaction for business records, stock, audit,
and its idempotency result. The local application never edits existing ledger
entries; this is an application audit trail, not a tamper-proof database.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import csv
import hashlib
import hmac
import json
import secrets
import sqlite3


class DomainError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _integer(value, name="Quantity", positive=True):
    if type(value) is not int or abs(value) > 100000 or (value <= 0 if positive else value == 0):
        raise DomainError(f"{name} must be a {'positive ' if positive else 'nonzero '}whole number up to 100,000 in magnitude.")
    return value


def _items(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise DomainError("Provide between 1 and 100 sale or return lines.")
    merged = {}
    for item in items:
        if not isinstance(item, dict) or set(item) != {"sku", "quantity"}:
            raise DomainError("Each line needs only sku and quantity.")
        sku = _sku(item["sku"])
        merged[sku] = merged.get(sku, 0) + _integer(item["quantity"])
        _integer(merged[sku])
    return [{"sku": sku, "quantity": merged[sku]} for sku in sorted(merged)]


def _sku(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 40:
        raise DomainError("Enter a valid product SKU.")
    return value.strip()


def _reason(value):
    if not isinstance(value, str) or not 3 <= len(value.strip()) <= 200:
        raise DomainError("A reason of 3–200 characters is required.")
    return value.strip()


def _password(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()


class RetailStore:
    def __init__(self, db_path):
        self.db_path = Path(db_path)

    @contextmanager
    def connection(self):
        con = sqlite3.connect(self.db_path, timeout=15, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=15000")
        try:
            yield con
        finally:
            con.close()

    def initialize(self, products_csv):
        """Create a local demo once. Existing business data is never reset."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(Path(__file__).with_name("schema.sql").read_text())
            con.execute("BEGIN IMMEDIATE")
            try:
                if con.execute("SELECT count(*) FROM products").fetchone()[0]:
                    con.commit()
                    return {"initialized": False}
                with Path(products_csv).open(newline="", encoding="utf-8") as handle:
                    products = list(csv.DictReader(handle))
                if not products:
                    raise DomainError("The product catalogue is empty.")
                con.executemany("INSERT INTO stores(id,name) VALUES (?,?)", [(1, "Riverside"), (2, "Market Square")])
                for user_id, username, role, store in [(1, "manager", "manager", None), (2, "cashier", "cashier", 1), (3, "inventory", "inventory", 1)]:
                    salt = secrets.token_hex(16)
                    con.execute("INSERT INTO users(id,username,role,store_id,password_salt,password_hash) VALUES (?,?,?,?,?,?)",
                                (user_id, username, role, store, salt, _password("DemoAccess2026!", salt)))
                for product in products:
                    sku = _sku(product["sku"])
                    price = int(product["price_pence"])
                    if price <= 0 or not product["name"].strip():
                        raise DomainError("The product catalogue has an invalid name or price.")
                    con.execute("INSERT INTO products VALUES (?,?,?)", (sku, product["name"].strip(), price))
                    for store_id, quantity in [(1, 30), (2, 20)]:
                        con.execute("INSERT INTO inventory(store_id,sku,on_hand) VALUES (?,?,?)", (store_id, sku, quantity))
                        self._movement(con, store_id, sku, quantity, "opening", "opening", 0, None)
                self._audit(con, None, None, "demo_initialized", "setup", 0,
                            {"products": len(products), "opening_stock": "simulated; 30/20 units per SKU", "payments": "simulated"})
                con.commit()
                return {"initialized": True, "products": len(products), "stores": 2}
            except Exception:
                con.rollback()
                raise

    @staticmethod
    def _actor(con, actor_id, roles=None, store_id=None):
        if type(actor_id) is not int:
            raise DomainError("Sign in to continue.", 401)
        user = con.execute("SELECT id,username,role,store_id FROM users WHERE id=? AND active=1", (actor_id,)).fetchone()
        if user is None:
            raise DomainError("Sign in to continue.", 401)
        if roles is not None and user["role"] not in roles:
            raise DomainError("Your role cannot perform this operation.", 403)
        if store_id is not None:
            RetailStore._store(con, store_id)
            if user["role"] != "manager" and user["store_id"] != store_id:
                raise DomainError("You do not have access to that store.", 403)
        return dict(user)

    @staticmethod
    def _store(con, store_id):
        if type(store_id) is not int or con.execute("SELECT id FROM stores WHERE id=?", (store_id,)).fetchone() is None:
            raise DomainError("Store not found.", 404)

    @staticmethod
    def _movement(con, store, sku, delta, kind, object_type, object_id, actor):
        con.execute("INSERT INTO stock_movements(store_id,sku,delta,kind,object_type,object_id,actor_id,created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (store, sku, delta, kind, object_type, object_id, actor, _now()))

    @staticmethod
    def _audit(con, actor, store, event, object_type, object_id, details):
        con.execute("INSERT INTO audit_events(actor_id,store_id,event,object_type,object_id,details_json,created_at) VALUES (?,?,?,?,?,?,?)",
                    (actor, store, event, object_type, object_id, _json(details), _now()))

    @staticmethod
    def _stock(con, store, sku, delta, kind, object_type, object_id, actor):
        changed = con.execute("UPDATE inventory SET on_hand=on_hand+? WHERE store_id=? AND sku=? AND on_hand+?>=0",
                              (delta, store, sku, delta)).rowcount
        if changed != 1:
            if con.execute("SELECT 1 FROM inventory WHERE store_id=? AND sku=?", (store, sku)).fetchone() is None:
                raise DomainError("Product is not stocked at that store.", 404)
            raise DomainError(f"Insufficient stock for {sku}.", 409)
        RetailStore._movement(con, store, sku, delta, kind, object_type, object_id, actor)

    def _write(self, actor_id, request_key, operation, payload, action):
        if not isinstance(request_key, str) or not 8 <= len(request_key) <= 128 or not request_key.isprintable():
            raise DomainError("A request key of 8–128 printable characters is required.")
        digest = hashlib.sha256(_json({"operation": operation, "payload": payload}).encode()).hexdigest()
        with self.connection() as con:
            con.execute("BEGIN IMMEDIATE")
            try:
                # Recheck current permissions even when returning a saved result.
                roles = {
                    "sale": {"cashier", "manager"}, "return": {"manager"},
                    "receipt": {"inventory", "manager"}, "adjustment": {"manager"},
                    "transfer_dispatch": {"manager"}, "transfer_receive": {"inventory", "manager"},
                    "replenishment_request": {"inventory", "manager"}, "replenishment_receive": {"inventory", "manager"},
                }[operation]
                store_id = payload.get("store_id", payload.get("source_store_id"))
                if operation == "return":
                    row = con.execute("SELECT store_id FROM sales WHERE id=?", (payload["sale_id"],)).fetchone()
                    store_id = row[0] if row else None
                elif operation == "transfer_receive":
                    row = con.execute("SELECT destination_store_id FROM transfers WHERE id=?", (payload["transfer_id"],)).fetchone()
                    store_id = row[0] if row else None
                elif operation == "replenishment_receive":
                    row = con.execute("SELECT store_id FROM replenishments WHERE id=?", (payload["request_id"],)).fetchone()
                    store_id = row[0] if row else None
                self._actor(con, actor_id, roles, store_id)
                previous = con.execute("SELECT payload_hash,result_json FROM idempotency_keys WHERE actor_id=? AND request_key=?", (actor_id, request_key)).fetchone()
                if previous:
                    if previous["payload_hash"] != digest:
                        raise DomainError("This request key was already used for different details.", 409)
                    result = json.loads(previous["result_json"])
                else:
                    result = action(con)
                    con.execute("INSERT INTO idempotency_keys VALUES (?,?,?,?,?)", (actor_id, request_key, digest, _json(result), _now()))
                con.commit()
                return result
            except Exception:
                con.rollback()
                raise

    def authenticate(self, username, password):
        if not isinstance(username, str) or not isinstance(password, str) or len(password) > 256:
            return None
        with self.connection() as con:
            row = con.execute("SELECT * FROM users WHERE username=? AND active=1", (username.strip(),)).fetchone()
            salt = row["password_salt"] if row else "00" * 16
            actual = _password(password, salt)
            if row and hmac.compare_digest(actual, row["password_hash"]):
                return {key: row[key] for key in ("id", "username", "role", "store_id")}
        return None

    def get_user(self, user_id):
        with self.connection() as con:
            try:
                return self._actor(con, user_id)
            except DomainError:
                return None

    def stores(self, actor_id=None):
        with self.connection() as con:
            actor = self._actor(con, actor_id) if actor_id is not None else None
            rows = con.execute("SELECT * FROM stores ORDER BY id").fetchall()
            return [dict(row) for row in rows if not actor or actor["role"] == "manager" or row["id"] == actor["store_id"]]

    def products(self, store_id, actor_id=None):
        with self.connection() as con:
            self._store(con, store_id)
            if actor_id is not None:
                self._actor(con, actor_id, store_id=store_id)
            rows = con.execute("SELECT p.*,i.on_hand,i.reorder_level FROM products p JOIN inventory i USING(sku) WHERE i.store_id=? ORDER BY p.name,p.sku", (store_id,)).fetchall()
            return [{**dict(r), "low_stock": r["on_hand"] < r["reorder_level"], "suggested_quantity": max(0, 30-r["on_hand"])} for r in rows]

    def dashboard(self, store_id, actor_id=None):
        with self.connection() as con:
            self._store(con, store_id)
            if actor_id is not None:
                self._actor(con, actor_id, store_id=store_id)
            sales = con.execute("SELECT count(*),coalesce(sum(total_pence),0) FROM sales WHERE store_id=? AND status='approved'", (store_id,)).fetchone()
            refunds = con.execute("SELECT count(*),coalesce(sum(r.total_pence),0) FROM returns r JOIN sales s ON r.sale_id=s.id WHERE s.store_id=?", (store_id,)).fetchone()
            stock = con.execute("SELECT coalesce(sum(on_hand),0),sum(on_hand<reorder_level) FROM inventory WHERE store_id=?", (store_id,)).fetchone()
            return {"store_id": store_id, "approved_sales": sales[0], "sales_pence": sales[1], "return_count": refunds[0],
                    "refunds_pence": refunds[1], "net_sales_pence": sales[1]-refunds[1], "units_on_hand": stock[0], "low_stock_count": stock[1] or 0,
                    "open_replenishments": con.execute("SELECT count(*) FROM replenishments WHERE store_id=? AND status='open'", (store_id,)).fetchone()[0],
                    "in_transit_units": con.execute("SELECT coalesce(sum(quantity),0) FROM transfers WHERE source_store_id=? AND status='dispatched'", (store_id,)).fetchone()[0]}

    def sell(self, actor_id, store_id, items, idempotency_key, payment_outcome="approved"):
        items = _items(items)
        if payment_outcome not in ("approved", "declined"):
            raise DomainError("Choose the approved or declined demo payment outcome.")
        def action(con):
            self._actor(con, actor_id, {"cashier", "manager"}, store_id)
            priced, total = [], 0
            for item in items:
                row = con.execute("SELECT p.price_pence,i.on_hand FROM products p JOIN inventory i USING(sku) WHERE p.sku=? AND i.store_id=?", (item["sku"], store_id)).fetchone()
                if row is None:
                    raise DomainError("Product not found.", 404)
                if row["on_hand"] < item["quantity"]:
                    raise DomainError(f"Insufficient stock for {item['sku']}.", 409)
                priced.append({**item, "unit_price_pence": row["price_pence"]})
                total += item["quantity"] * row["price_pence"]
            sale_id = con.execute("INSERT INTO sales(store_id,actor_id,status,total_pence,created_at) VALUES (?,?,?,?,?)", (store_id, actor_id, payment_outcome, total, _now())).lastrowid
            for item in priced:
                con.execute("INSERT INTO sale_items VALUES (?,?,?,?)", (sale_id, item["sku"], item["quantity"], item["unit_price_pence"]))
                if payment_outcome == "approved":
                    self._stock(con, store_id, item["sku"], -item["quantity"], "sale", "sale", sale_id, actor_id)
            self._audit(con, actor_id, store_id, "sale_"+payment_outcome, "sale", sale_id, {"items": priced, "total_pence": total, "payment": "simulated"})
            return {"id": sale_id, "status": payment_outcome, "total_pence": total, "store_id": store_id}
        return self._write(actor_id, idempotency_key, "sale", {"store_id": store_id, "items": items, "payment_outcome": payment_outcome}, action)

    def sale_details(self, sale_id, actor_id=None):
        with self.connection() as con:
            row = con.execute("SELECT s.*,u.username FROM sales s JOIN users u ON s.actor_id=u.id WHERE s.id=?", (sale_id,)).fetchone()
            if row is None:
                raise DomainError("Sale not found.", 404)
            if actor_id is not None:
                self._actor(con, actor_id, {"manager", "cashier"}, row["store_id"])
            items = []
            for item in con.execute("SELECT si.*,p.name FROM sale_items si JOIN products p USING(sku) WHERE sale_id=? ORDER BY sku", (sale_id,)):
                returned = con.execute("SELECT coalesce(sum(ri.quantity),0) FROM return_items ri JOIN returns r ON ri.return_id=r.id WHERE r.sale_id=? AND ri.sku=?", (sale_id, item["sku"])).fetchone()[0]
                items.append({**dict(item), "returned_quantity": returned, "remaining_quantity": item["quantity"]-returned,
                              "line_total_pence": item["quantity"]*item["unit_price_pence"]})
            return {**dict(row), "items": items}

    def list_sales(self, store_id, actor_id=None):
        with self.connection() as con:
            self._store(con, store_id)
            if actor_id is not None:
                self._actor(con, actor_id, {"manager", "cashier"}, store_id)
            return [dict(r) for r in con.execute("SELECT s.*,u.username,coalesce((SELECT sum(r.total_pence) FROM returns r WHERE r.sale_id=s.id),0) AS refunded_pence FROM sales s JOIN users u ON s.actor_id=u.id WHERE s.store_id=? ORDER BY s.id DESC LIMIT 100", (store_id,))]

    def return_items(self, actor_id, sale_id, items, idempotency_key):
        items = _items(items)
        def action(con):
            self._actor(con, actor_id, {"manager"})
            sale = con.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
            if sale is None:
                raise DomainError("Sale not found.", 404)
            if sale["status"] != "approved":
                raise DomainError("A declined payment cannot be refunded.", 409)
            total, priced = 0, []
            for item in items:
                original = con.execute("SELECT * FROM sale_items WHERE sale_id=? AND sku=?", (sale_id, item["sku"])).fetchone()
                returned = con.execute("SELECT coalesce(sum(ri.quantity),0) FROM return_items ri JOIN returns r ON r.id=ri.return_id WHERE r.sale_id=? AND ri.sku=?", (sale_id, item["sku"])).fetchone()[0]
                if original is None or item["quantity"] > original["quantity"]-returned:
                    raise DomainError("Return quantity exceeds the unreturned quantity from this sale.", 409)
                priced.append({**item, "unit_price_pence": original["unit_price_pence"]})
                total += item["quantity"]*original["unit_price_pence"]
            return_id = con.execute("INSERT INTO returns(sale_id,actor_id,total_pence,created_at) VALUES (?,?,?,?)", (sale_id, actor_id, total, _now())).lastrowid
            for item in priced:
                con.execute("INSERT INTO return_items VALUES (?,?,?,?)", (return_id, item["sku"], item["quantity"], item["unit_price_pence"]))
                self._stock(con, sale["store_id"], item["sku"], item["quantity"], "return", "return", return_id, actor_id)
            self._audit(con, actor_id, sale["store_id"], "return_completed", "return", return_id, {"sale_id": sale_id, "total_pence": total, "items": priced, "refund": "simulated"})
            return {"id": return_id, "sale_id": sale_id, "status": "completed", "total_pence": total, "store_id": sale["store_id"]}
        return self._write(actor_id, idempotency_key, "return", {"sale_id": sale_id, "items": items}, action)

    def receive_stock(self, actor_id, store_id, sku, quantity, reason, idempotency_key):
        sku, quantity, reason = _sku(sku), _integer(quantity), _reason(reason)
        return self._change_stock(actor_id, store_id, sku, quantity, reason, idempotency_key, "receipt", {"inventory", "manager"})

    def adjust_stock(self, actor_id, store_id, sku, delta, reason, idempotency_key):
        sku, delta, reason = _sku(sku), _integer(delta, "Adjustment", False), _reason(reason)
        return self._change_stock(actor_id, store_id, sku, delta, reason, idempotency_key, "adjustment", {"manager"})

    def _change_stock(self, actor_id, store_id, sku, delta, reason, key, operation, roles):
        def action(con):
            self._actor(con, actor_id, roles, store_id)
            # Audit identity ties a manual stock operation to its ledger movement.
            self._audit(con, actor_id, store_id, operation, operation, 0, {"sku": sku, "delta": delta, "reason": reason})
            record_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
            self._stock(con, store_id, sku, delta, operation, operation, record_id, actor_id)
            return {"id": record_id, "status": "completed", "store_id": store_id, "sku": sku, "delta": delta,
                    "on_hand": con.execute("SELECT on_hand FROM inventory WHERE store_id=? AND sku=?", (store_id, sku)).fetchone()[0]}
        return self._write(actor_id, key, operation, {"store_id": store_id, "sku": sku, "delta": delta, "reason": reason}, action)

    def dispatch_transfer(self, actor_id, source_store_id, destination_store_id, sku, quantity, idempotency_key):
        sku, quantity = _sku(sku), _integer(quantity)
        def action(con):
            self._actor(con, actor_id, {"manager"}, source_store_id)
            self._store(con, destination_store_id)
            if source_store_id == destination_store_id:
                raise DomainError("Source and destination must be different stores.")
            if con.execute("SELECT 1 FROM inventory WHERE store_id=? AND sku=?", (source_store_id, sku)).fetchone() is None:
                raise DomainError("Product is not stocked at the source store.", 404)
            transfer_id = con.execute("INSERT INTO transfers(source_store_id,destination_store_id,sku,quantity,status,actor_id,created_at) VALUES (?,?,?,?,?,?,?)", (source_store_id, destination_store_id, sku, quantity, "dispatched", actor_id, _now())).lastrowid
            self._stock(con, source_store_id, sku, -quantity, "transfer_out", "transfer", transfer_id, actor_id)
            self._audit(con, actor_id, source_store_id, "transfer_dispatched", "transfer", transfer_id, {"destination_store_id": destination_store_id, "sku": sku, "quantity": quantity})
            return {"id": transfer_id, "status": "dispatched", "source_store_id": source_store_id, "destination_store_id": destination_store_id, "sku": sku, "quantity": quantity}
        return self._write(actor_id, idempotency_key, "transfer_dispatch", {"source_store_id": source_store_id, "destination_store_id": destination_store_id, "sku": sku, "quantity": quantity}, action)

    def receive_transfer(self, actor_id, transfer_id, idempotency_key):
        def action(con):
            row = con.execute("SELECT * FROM transfers WHERE id=?", (transfer_id,)).fetchone()
            if row is None:
                raise DomainError("Transfer not found.", 404)
            self._actor(con, actor_id, {"inventory", "manager"}, row["destination_store_id"])
            if row["status"] != "dispatched":
                raise DomainError("This transfer has already been received.", 409)
            self._stock(con, row["destination_store_id"], row["sku"], row["quantity"], "transfer_in", "transfer", transfer_id, actor_id)
            con.execute("UPDATE transfers SET status='received',received_at=? WHERE id=?", (_now(), transfer_id))
            self._audit(con, actor_id, row["destination_store_id"], "transfer_received", "transfer", transfer_id, {"sku": row["sku"], "quantity": row["quantity"]})
            return {"id": transfer_id, "status": "received", "store_id": row["destination_store_id"]}
        return self._write(actor_id, idempotency_key, "transfer_receive", {"transfer_id": transfer_id}, action)

    def transfers(self, store_id, actor_id=None):
        with self.connection() as con:
            self._store(con, store_id)
            if actor_id is not None:
                self._actor(con, actor_id, {"inventory", "manager"}, store_id)
            return [dict(r) for r in con.execute("SELECT t.*,p.name,s.name AS source_name,d.name AS destination_name FROM transfers t JOIN products p USING(sku) JOIN stores s ON s.id=t.source_store_id JOIN stores d ON d.id=t.destination_store_id WHERE source_store_id=? OR destination_store_id=? ORDER BY t.id DESC LIMIT 100", (store_id, store_id))]

    def request_replenishment(self, actor_id, store_id, sku, quantity, idempotency_key):
        sku, quantity = _sku(sku), _integer(quantity)
        def action(con):
            self._actor(con, actor_id, {"inventory", "manager"}, store_id)
            if con.execute("SELECT 1 FROM inventory WHERE store_id=? AND sku=?", (store_id, sku)).fetchone() is None:
                raise DomainError("Product is not stocked at this store.", 404)
            if con.execute("SELECT 1 FROM replenishments WHERE store_id=? AND sku=? AND status='open'", (store_id, sku)).fetchone():
                raise DomainError("An open replenishment request already exists for this item and store.", 409)
            in_transit = con.execute("SELECT coalesce(sum(quantity),0) FROM transfers WHERE destination_store_id=? AND sku=? AND status='dispatched'", (store_id, sku)).fetchone()[0]
            on_hand = con.execute("SELECT on_hand FROM inventory WHERE store_id=? AND sku=?", (store_id, sku)).fetchone()[0]
            if in_transit and on_hand + in_transit >= 30:
                raise DomainError("An incoming transfer already covers the target stock level; receive or review it first.", 409)
            request_id = con.execute("INSERT INTO replenishments(store_id,sku,quantity,status,actor_id,created_at) VALUES (?,?,?,?,?,?)", (store_id, sku, quantity, "open", actor_id, _now())).lastrowid
            self._audit(con, actor_id, store_id, "replenishment_requested", "replenishment", request_id, {"sku": sku, "quantity": quantity, "incoming_transfer_units": in_transit})
            return {"id": request_id, "status": "open", "store_id": store_id, "sku": sku, "quantity": quantity, "incoming_transfer_units": in_transit}
        return self._write(actor_id, idempotency_key, "replenishment_request", {"store_id": store_id, "sku": sku, "quantity": quantity}, action)

    def receive_replenishment(self, actor_id, request_id, idempotency_key):
        def action(con):
            row = con.execute("SELECT * FROM replenishments WHERE id=?", (request_id,)).fetchone()
            if row is None:
                raise DomainError("Replenishment request not found.", 404)
            self._actor(con, actor_id, {"inventory", "manager"}, row["store_id"])
            if row["status"] != "open":
                raise DomainError("This replenishment has already been received.", 409)
            self._stock(con, row["store_id"], row["sku"], row["quantity"], "replenishment", "replenishment", request_id, actor_id)
            con.execute("UPDATE replenishments SET status='received',received_at=? WHERE id=?", (_now(), request_id))
            self._audit(con, actor_id, row["store_id"], "replenishment_received", "replenishment", request_id, {"sku": row["sku"], "quantity": row["quantity"]})
            return {"id": request_id, "status": "received", "store_id": row["store_id"], "sku": row["sku"], "quantity": row["quantity"]}
        return self._write(actor_id, idempotency_key, "replenishment_receive", {"request_id": request_id}, action)

    def replenishments(self, store_id, actor_id=None):
        with self.connection() as con:
            self._store(con, store_id)
            if actor_id is not None:
                self._actor(con, actor_id, {"inventory", "manager"}, store_id)
            return [dict(row) for row in con.execute(
                "SELECT r.*,p.name FROM replenishments r JOIN products p USING(sku) "
                "WHERE r.store_id=? ORDER BY r.id DESC LIMIT 100", (store_id,))]

    def audit_log(self, store_id, actor_id=None):
        with self.connection() as con:
            self._store(con, store_id)
            if actor_id is not None:
                self._actor(con, actor_id, {"manager"}, store_id)
            rows = con.execute("SELECT a.*,u.username FROM audit_events a LEFT JOIN users u ON a.actor_id=u.id WHERE a.store_id=? OR a.store_id IS NULL ORDER BY a.id DESC LIMIT 100", (store_id,)).fetchall()
            return [{**dict(row), "details": json.loads(row["details_json"])} for row in rows]

    def reconciliation(self, actor_id=None):
        """Check financial and inventory invariants without modifying records."""
        with self.connection() as con:
            con.execute("BEGIN")  # A coherent read snapshot during concurrent activity.
            if actor_id is not None:
                self._actor(con, actor_id, {"manager"})
            failures = []
            for row in con.execute("SELECT i.store_id,i.sku,i.on_hand,coalesce(sum(m.delta),0) AS ledger FROM inventory i LEFT JOIN stock_movements m ON i.store_id=m.store_id AND i.sku=m.sku GROUP BY i.store_id,i.sku HAVING i.on_hand != ledger OR i.on_hand<0"):
                failures.append({"check": "stock_balance", **dict(row)})
            for sale in con.execute("SELECT * FROM sales"):
                line_total = con.execute("SELECT coalesce(sum(quantity*unit_price_pence),0) FROM sale_items WHERE sale_id=?", (sale["id"],)).fetchone()[0]
                if sale["total_pence"] != line_total:
                    failures.append({"check": "sale_total", "id": sale["id"]})
                for item in con.execute("SELECT * FROM sale_items WHERE sale_id=?", (sale["id"],)):
                    movement = con.execute("SELECT coalesce(sum(delta),0) FROM stock_movements WHERE kind='sale' AND object_type='sale' AND object_id=? AND sku=? AND store_id=?", (sale["id"], item["sku"], sale["store_id"])).fetchone()[0]
                    expected = -item["quantity"] if sale["status"] == "approved" else 0
                    returned = con.execute("SELECT coalesce(sum(ri.quantity),0) FROM return_items ri JOIN returns r ON r.id=ri.return_id WHERE r.sale_id=? AND ri.sku=?", (sale["id"], item["sku"])).fetchone()[0]
                    if movement != expected or returned > item["quantity"] or (returned and sale["status"] != "approved"):
                        failures.append({"check": "sale_stock_or_return_limit", "id": sale["id"], "sku": item["sku"]})
            for refund in con.execute("SELECT r.*,s.store_id FROM returns r JOIN sales s ON r.sale_id=s.id"):
                total = 0
                for item in con.execute("SELECT * FROM return_items WHERE return_id=?", (refund["id"],)):
                    total += item["quantity"]*item["unit_price_pence"]
                    original = con.execute("SELECT unit_price_pence FROM sale_items WHERE sale_id=? AND sku=?", (refund["sale_id"], item["sku"])).fetchone()
                    moved = con.execute("SELECT coalesce(sum(delta),0) FROM stock_movements WHERE kind='return' AND object_type='return' AND object_id=? AND sku=? AND store_id=?", (refund["id"], item["sku"], refund["store_id"])).fetchone()[0]
                    if not original or original[0] != item["unit_price_pence"] or moved != item["quantity"]:
                        failures.append({"check": "return_price_or_stock", "id": refund["id"], "sku": item["sku"]})
                if total != refund["total_pence"]:
                    failures.append({"check": "return_total", "id": refund["id"]})
            for transfer in con.execute("SELECT * FROM transfers"):
                outgoing = con.execute("SELECT coalesce(sum(delta),0) FROM stock_movements WHERE kind='transfer_out' AND object_type='transfer' AND object_id=? AND store_id=? AND sku=?", (transfer["id"], transfer["source_store_id"], transfer["sku"])).fetchone()[0]
                incoming = con.execute("SELECT coalesce(sum(delta),0) FROM stock_movements WHERE kind='transfer_in' AND object_type='transfer' AND object_id=? AND store_id=? AND sku=?", (transfer["id"], transfer["destination_store_id"], transfer["sku"])).fetchone()[0]
                if outgoing != -transfer["quantity"] or incoming != (transfer["quantity"] if transfer["status"] == "received" else 0):
                    failures.append({"check": "transfer_balance", "id": transfer["id"]})
            for request in con.execute("SELECT * FROM replenishments"):
                moved = con.execute("SELECT coalesce(sum(delta),0) FROM stock_movements WHERE kind='replenishment' AND object_type='replenishment' AND object_id=? AND store_id=? AND sku=?", (request["id"], request["store_id"], request["sku"])).fetchone()[0]
                if moved != (request["quantity"] if request["status"] == "received" else 0):
                    failures.append({"check": "replenishment_balance", "id": request["id"]})
            return {"status": "passed" if not failures else "failed", "failures": failures,
                    "inventory_positions": con.execute("SELECT count(*) FROM inventory").fetchone()[0],
                    "stock_movements": con.execute("SELECT count(*) FROM stock_movements").fetchone()[0],
                    "sales": con.execute("SELECT count(*) FROM sales").fetchone()[0],
                    "returns": con.execute("SELECT count(*) FROM returns").fetchone()[0],
                    "transfers": con.execute("SELECT count(*) FROM transfers").fetchone()[0],
                    "replenishments": con.execute("SELECT count(*) FROM replenishments").fetchone()[0]}
