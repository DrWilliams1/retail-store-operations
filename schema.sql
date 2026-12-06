PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS stores (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS products (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    price_pence INTEGER NOT NULL CHECK (typeof(price_pence) = 'integer' AND price_pence > 0)
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('manager', 'cashier', 'inventory')),
    store_id INTEGER REFERENCES stores(id),
    password_salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
);
CREATE TABLE IF NOT EXISTS inventory (
    store_id INTEGER NOT NULL REFERENCES stores(id),
    sku TEXT NOT NULL REFERENCES products(sku),
    on_hand INTEGER NOT NULL CHECK (typeof(on_hand) = 'integer' AND on_hand >= 0),
    reorder_level INTEGER NOT NULL DEFAULT 10 CHECK (reorder_level >= 0),
    PRIMARY KEY (store_id, sku)
);
CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    actor_id INTEGER NOT NULL REFERENCES users(id),
    status TEXT NOT NULL CHECK (status IN ('approved', 'declined')),
    total_pence INTEGER NOT NULL CHECK (total_pence >= 0),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sale_items (
    sale_id INTEGER NOT NULL REFERENCES sales(id),
    sku TEXT NOT NULL REFERENCES products(sku),
    quantity INTEGER NOT NULL CHECK (typeof(quantity) = 'integer' AND quantity > 0),
    unit_price_pence INTEGER NOT NULL CHECK (unit_price_pence > 0),
    PRIMARY KEY (sale_id, sku)
);
CREATE TABLE IF NOT EXISTS returns (
    id INTEGER PRIMARY KEY,
    sale_id INTEGER NOT NULL REFERENCES sales(id),
    actor_id INTEGER NOT NULL REFERENCES users(id),
    total_pence INTEGER NOT NULL CHECK (total_pence > 0),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS return_items (
    return_id INTEGER NOT NULL REFERENCES returns(id),
    sku TEXT NOT NULL REFERENCES products(sku),
    quantity INTEGER NOT NULL CHECK (typeof(quantity) = 'integer' AND quantity > 0),
    unit_price_pence INTEGER NOT NULL CHECK (unit_price_pence > 0),
    PRIMARY KEY (return_id, sku)
);
CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY,
    source_store_id INTEGER NOT NULL REFERENCES stores(id),
    destination_store_id INTEGER NOT NULL REFERENCES stores(id),
    sku TEXT NOT NULL REFERENCES products(sku),
    quantity INTEGER NOT NULL CHECK (typeof(quantity) = 'integer' AND quantity > 0),
    status TEXT NOT NULL CHECK (status IN ('dispatched', 'received')),
    actor_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    received_at TEXT,
    CHECK (source_store_id != destination_store_id)
);
CREATE TABLE IF NOT EXISTS replenishments (
    id INTEGER PRIMARY KEY,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    sku TEXT NOT NULL REFERENCES products(sku),
    quantity INTEGER NOT NULL CHECK (typeof(quantity) = 'integer' AND quantity > 0),
    status TEXT NOT NULL CHECK (status IN ('open', 'received')),
    actor_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    received_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_replenishment
    ON replenishments(store_id, sku) WHERE status = 'open';
CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    sku TEXT NOT NULL REFERENCES products(sku),
    delta INTEGER NOT NULL CHECK (typeof(delta) = 'integer' AND delta != 0),
    kind TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id INTEGER NOT NULL,
    actor_id INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY,
    actor_id INTEGER REFERENCES users(id),
    store_id INTEGER REFERENCES stores(id),
    event TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id INTEGER NOT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS idempotency_keys (
    actor_id INTEGER NOT NULL REFERENCES users(id),
    request_key TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (actor_id, request_key)
);
CREATE INDEX IF NOT EXISTS movements_by_item ON stock_movements(store_id, sku);
CREATE INDEX IF NOT EXISTS sales_by_store ON sales(store_id, created_at);
CREATE INDEX IF NOT EXISTS audit_by_store ON audit_events(store_id, id);
