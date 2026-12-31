from __future__ import annotations

import sqlite3

import db


def test_init_db_migrates_products_to_supply_formulas_without_touching_movements(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    monkeypatch.setenv("DATABASE_PATH", str(path))
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_ENV", raising=False)

    connection = sqlite3.connect(path)
    connection.execute("""CREATE TABLE products (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, aliases TEXT NOT NULL DEFAULT '',
        formula_type TEXT NOT NULL, dose_ml REAL, per_kg REAL, options TEXT NOT NULL DEFAULT '',
        rounding TEXT NOT NULL DEFAULT 'integer', is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    connection.execute("""CREATE TABLE supplies (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'Medicina',
        unit TEXT NOT NULL DEFAULT 'ml', min_stock REAL NOT NULL DEFAULT 0,
        product_id INTEGER UNIQUE, notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    connection.execute("""CREATE TABLE supply_movements (
        id INTEGER PRIMARY KEY, supply_id INTEGER NOT NULL, date TEXT NOT NULL,
        kind TEXT NOT NULL, quantity REAL NOT NULL, unit_cost REAL, total_cost REAL,
        purchase_id INTEGER, purchase_item_id INTEGER, source_type TEXT NOT NULL DEFAULT 'manual',
        source_id INTEGER, notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    connection.executemany(
        "INSERT INTO products VALUES (?, ?, '', ?, ?, ?, ?, ?, ?, 't', 't')",
        [(1, "Delcinfox", "linear", 1, 40, "", "integer", 1),
         (2, "Producto oculto", "options", None, None, "5, 10", "half", 0)],
    )
    connection.executemany(
        "INSERT INTO supplies VALUES (?, ?, 'Medicina', 'ml', 0, ?, '', 't', 't')",
        [(1, "Delcinfox", 1), (2, "Producto oculto", 2)],
    )
    connection.executemany(
        "INSERT INTO supply_movements VALUES (?, ?, '2026-01-01', ?, ?, NULL, NULL, NULL, NULL, ?, ?, '', 't', 't')",
        [(1, 1, "apertura", 100, "apertura", None),
         (2, 1, "salida", -5, "vacunacion", 22)],
    )
    connection.commit()
    connection.close()

    db.init_db()
    migrated = db.connect()
    try:
        supplies = db.fetch_all(migrated, "SELECT * FROM supplies ORDER BY id")
        movements = db.fetch_all(migrated, "SELECT id, supply_id, kind, quantity, source_type, source_id FROM supply_movements ORDER BY id")
        tables = {row[0] for row in migrated.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        columns = {row[1] for row in migrated.execute("PRAGMA table_info(supplies)").fetchall()}
    finally:
        migrated.close()
    assert supplies[0]["formula_type"] == "linear"
    assert supplies[0]["dose_ml"] == 1
    assert supplies[0]["per_kg"] == 40
    assert supplies[1]["formula_type"] == "none"
    assert supplies[1]["options"] == "5, 10"
    assert "products" in tables and "product_id" in columns
    assert movements == [
        {"id": 1, "supply_id": 1, "kind": "apertura", "quantity": 100.0, "source_type": "apertura", "source_id": None},
        {"id": 2, "supply_id": 1, "kind": "salida", "quantity": -5.0, "source_type": "vacunacion", "source_id": 22},
    ]
    changed = db.connect()
    try:
        db.execute_write(changed, "UPDATE supplies SET formula_type = 'none' WHERE id = 1")
    finally:
        changed.close()
    db.init_db()
    verified = db.connect()
    try:
        assert db.fetch_one(verified, "SELECT formula_type FROM supplies WHERE id = 1")["formula_type"] == "none"
        assert db.fetch_all(verified, "SELECT id, quantity FROM supply_movements ORDER BY id") == [
            {"id": 1, "quantity": 100.0}, {"id": 2, "quantity": -5.0}
        ]
    finally:
        verified.close()


def test_init_db_new_schema_has_no_products_catalog_or_product_id(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "new.db"))
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_ENV", raising=False)
    db.init_db()
    connection = db.connect()
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        columns = {row[1] for row in connection.execute("PRAGMA table_info(supplies)").fetchall()}
        count = db.fetch_one(connection, "SELECT COUNT(*) AS n FROM supplies")["n"]
    finally:
        connection.close()
    assert "products" not in tables
    assert "product_id" not in columns
    assert {"formula_type", "dose_ml", "per_kg", "options", "rounding"} <= columns
    assert count == 0


def test_init_db_creates_and_prunes_idempotency_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "idempotency.db"))
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_ENV", raising=False)
    db.init_db()
    connection = db.connect()
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert "idempotency_keys" in tables
        connection.execute(
            "INSERT INTO idempotency_keys (key, method, path, status, location, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("old-key-001", "POST", "/animales/nuevo", 302, "/animales/1", "2000-01-01T00:00:00+00:00"),
        )
        connection.execute(
            "INSERT INTO idempotency_keys (key, method, path, status, location, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("new-key-001", "POST", "/animales/nuevo", 302, "/animales/2", "2999-01-01T00:00:00+00:00"),
        )
        connection.commit()
    finally:
        connection.close()
    db.init_db()
    verified = db.connect()
    try:
        keys = [
            row["key"]
            for row in db.fetch_all(
                verified, "SELECT key FROM idempotency_keys ORDER BY key"
            )
        ]
    finally:
        verified.close()
    assert keys == ["new-key-001"]
