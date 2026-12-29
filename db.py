"""Capa de datos: SQLite local para desarrollo y Turso para producción.

La misma interfaz (conexiones DB-API con parámetros `?`) sirve para ambos
motores. En Vercel las variables TURSO_DATABASE_URL y TURSO_AUTH_TOKEN son
obligatorias; nunca se escribe un archivo local allí.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_INTEGRITY_ERRORS: tuple[type[Exception], ...] = (sqlite3.IntegrityError,)

try:  # El paquete solo se usa cuando hay configuración remota.
    from turso_serverless import IntegrityError as _TursoIntegrityError

    DB_INTEGRITY_ERRORS += (_TursoIntegrityError,)
except Exception:  # pragma: no cover - depende del entorno de ejecución
    pass


class ConfigError(RuntimeError):
    """Falta configuración necesaria para conectar con la base de datos."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS animals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ear_tag TEXT NOT NULL COLLATE NOCASE,
    name TEXT NOT NULL DEFAULT '',
    sex TEXT NOT NULL CHECK (sex IN ('Macho', 'Hembra')),
    breed TEXT NOT NULL DEFAULT '',
    birth_date TEXT,
    entry_date TEXT,
    lot TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Activo' CHECK (status IN ('Activo', 'Vendido', 'Fallecido')),
    notes TEXT NOT NULL DEFAULT '',
    is_deleted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_animals_ear_tag_active
    ON animals (ear_tag COLLATE NOCASE)
    WHERE is_deleted = 0;

CREATE INDEX IF NOT EXISTS idx_animals_status
    ON animals (is_deleted, status);

CREATE TABLE IF NOT EXISTS weights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    animal_id INTEGER NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    kg REAL NOT NULL CHECK (kg > 0),
    operator TEXT NOT NULL DEFAULT 'Sin identificar',
    notes TEXT NOT NULL DEFAULT '',
    photo_url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (animal_id, date)
);

CREATE INDEX IF NOT EXISTS idx_weights_animal_date
    ON weights (animal_id, date DESC);

CREATE TABLE IF NOT EXISTS vaccinations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    animal_id INTEGER NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    product TEXT NOT NULL,
    dose TEXT NOT NULL DEFAULT '',
    vaccine_lot TEXT NOT NULL DEFAULT '',
    operator TEXT NOT NULL DEFAULT 'Sin identificar',
    next_due_date TEXT,
    notes TEXT NOT NULL DEFAULT '',
    weight_id INTEGER REFERENCES weights(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vaccinations_animal_date
    ON vaccinations (animal_id, date DESC);

CREATE TABLE IF NOT EXISTS weight_sanitation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    weight_id INTEGER NOT NULL UNIQUE REFERENCES weights(id) ON DELETE CASCADE,
    animal_id INTEGER NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
    vaccinated INTEGER NOT NULL DEFAULT 0,
    vaccine_product TEXT NOT NULL DEFAULT '',
    vaccine_dose TEXT NOT NULL DEFAULT '',
    vaccine_lot TEXT NOT NULL DEFAULT '',
    vaccine_next_due_date TEXT,
    grub_removal INTEGER NOT NULL DEFAULT 0,
    grub_product TEXT NOT NULL DEFAULT '',
    fly_bath INTEGER NOT NULL DEFAULT 0,
    fly_product TEXT NOT NULL DEFAULT '',
    vaccination_id INTEGER REFERENCES vaccinations(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_weight_sanitation_weight
    ON weight_sanitation (weight_id);

CREATE INDEX IF NOT EXISTS idx_weight_sanitation_animal
    ON weight_sanitation (animal_id);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    aliases TEXT NOT NULL DEFAULT '',
    formula_type TEXT NOT NULL DEFAULT 'none'
        CHECK (formula_type IN ('none', 'linear', 'options')),
    dose_ml REAL,
    per_kg REAL,
    options TEXT NOT NULL DEFAULT '',
    rounding TEXT NOT NULL DEFAULT 'integer'
        CHECK (rounding IN ('integer', 'half', 'decimal')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supplies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    category TEXT NOT NULL DEFAULT 'Medicina'
        CHECK (category IN ('Medicina', 'Alimento', 'Materiales', 'Herramientas', 'Otro')),
    unit TEXT NOT NULL DEFAULT 'ml'
        CHECK (unit IN ('kg', 'g', 'L', 'ml', 'unidad', 'dosis')),
    min_stock REAL NOT NULL DEFAULT 0,
    product_id INTEGER UNIQUE REFERENCES products(id) ON DELETE SET NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supply_presentations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    supply_id INTEGER NOT NULL REFERENCES supplies(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    factor REAL NOT NULL CHECK (factor > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_supply_presentations_supply
    ON supply_presentations (supply_id);

CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    supplier TEXT NOT NULL DEFAULT '',
    invoice_number TEXT NOT NULL DEFAULT '',
    total REAL NOT NULL DEFAULT 0,
    photo_url TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_purchases_date ON purchases (date DESC, id DESC);

CREATE TABLE IF NOT EXISTS purchase_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_id INTEGER NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
    supply_id INTEGER NOT NULL REFERENCES supplies(id) ON DELETE RESTRICT,
    presentation_id INTEGER REFERENCES supply_presentations(id) ON DELETE SET NULL,
    presentation_name TEXT NOT NULL DEFAULT '',
    quantity REAL NOT NULL CHECK (quantity > 0),
    unit_factor REAL NOT NULL CHECK (unit_factor > 0),
    base_quantity REAL NOT NULL CHECK (base_quantity > 0),
    unit_cost REAL NOT NULL DEFAULT 0,
    line_cost REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_purchase_items_purchase
    ON purchase_items (purchase_id);

CREATE TABLE IF NOT EXISTS supply_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    supply_id INTEGER NOT NULL REFERENCES supplies(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('apertura', 'entrada', 'salida', 'ajuste')),
    quantity REAL NOT NULL,
    unit_cost REAL,
    total_cost REAL,
    purchase_id INTEGER REFERENCES purchases(id) ON DELETE CASCADE,
    purchase_item_id INTEGER REFERENCES purchase_items(id) ON DELETE CASCADE,
    source_type TEXT NOT NULL DEFAULT 'manual'
        CHECK (source_type IN ('manual', 'compra', 'vacunacion', 'apertura')),
    source_id INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_supply_movements_supply_date
    ON supply_movements (supply_id, date DESC, id DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_supply_movements_vaccination
    ON supply_movements (source_type, source_id)
    WHERE source_type = 'vacunacion';
"""


def _is_vercel() -> bool:
    return bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))


def _remote_config() -> tuple[str, str] | None:
    url = (os.environ.get("TURSO_DATABASE_URL") or "").strip()
    token = (os.environ.get("TURSO_AUTH_TOKEN") or "").strip()
    if url:
        if not token:
            raise ConfigError(
                "Falta la variable TURSO_AUTH_TOKEN. Créala junto a la base de "
                "datos en Turso y agrégala a las variables de entorno."
            )
        return url, token
    if _is_vercel():
        raise ConfigError(
            "Falta configurar la base de datos Turso. En Vercel define "
            "TURSO_DATABASE_URL y TURSO_AUTH_TOKEN (Turso Free, sin tarjeta)."
        )
    return None


def backend_name() -> str:
    try:
        return "Turso" if _remote_config() else "SQLite local"
    except ConfigError:
        return "Sin configurar"


def database_path() -> Path:
    configured = (os.environ.get("DATABASE_PATH") or "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).resolve().parent / "instance" / "ganaderia.db"


def connect():
    """Abre una conexión nueva. El llamador debe cerrarla."""
    remote = _remote_config()
    if remote:
        import turso_serverless

        url, token = remote
        connection = turso_serverless.connect(url, auth_token=token)
        connection.row_factory = turso_serverless.Row
        return connection

    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def _ensure_weight_photo_column(connection) -> None:
    """Migración idempotente para bases creadas antes de las fotos."""
    cursor = connection.execute("PRAGMA table_info(weights)")
    try:
        columns = {row[1] for row in cursor.fetchall()}
    finally:
        cursor.close()
    if "photo_url" not in columns:
        connection.execute(
            "ALTER TABLE weights ADD COLUMN photo_url TEXT NOT NULL DEFAULT ''"
        )
        connection.commit()


def _ensure_animal_entry_date_column(connection) -> None:
    """Migración idempotente para bases creadas antes de la fecha de ingreso."""
    cursor = connection.execute("PRAGMA table_info(animals)")
    try:
        columns = {row[1] for row in cursor.fetchall()}
    finally:
        cursor.close()
    if "entry_date" not in columns:
        connection.execute("ALTER TABLE animals ADD COLUMN entry_date TEXT")
        connection.commit()


def _ensure_vaccination_weight_id_column(connection) -> None:
    """Migración idempotente: varias vacunaciones ligadas a un mismo pesaje.

    Las vacunas creadas desde el antiguo plan de saneamiento (una sola por
    pesaje, enlazada por weight_sanitation.vaccination_id) se enlazan ahora
    mediante vaccinations.weight_id.
    """
    cursor = connection.execute("PRAGMA table_info(vaccinations)")
    try:
        columns = {row[1] for row in cursor.fetchall()}
    finally:
        cursor.close()
    if "weight_id" not in columns:
        connection.execute("ALTER TABLE vaccinations ADD COLUMN weight_id INTEGER")
        connection.commit()
    connection.execute(
        """
        UPDATE vaccinations
        SET weight_id = (
            SELECT s.weight_id FROM weight_sanitation s
            WHERE s.vaccination_id = vaccinations.id
            LIMIT 1
        )
        WHERE weight_id IS NULL
          AND EXISTS (
              SELECT 1 FROM weight_sanitation s
              WHERE s.vaccination_id = vaccinations.id
          )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_vaccinations_weight ON vaccinations (weight_id)"
    )
    connection.commit()


DEFAULT_PRODUCTS = (
    {
        "name": "Delcinfox",
        "aliases": "",
        "formula_type": "linear",
        "dose_ml": 1.0,
        "per_kg": 40.0,
        "options": "",
        "rounding": "integer",
    },
    {
        "name": "Imidocarb-LH",
        "aliases": "",
        "formula_type": "linear",
        "dose_ml": 2.5,
        "per_kg": 100.0,
        "options": "",
        "rounding": "integer",
    },
    {
        "name": "Oxitetraciclina",
        "aliases": "",
        "formula_type": "options",
        "dose_ml": None,
        "per_kg": None,
        "options": "15, 20",
        "rounding": "integer",
    },
)


def _seed_default_products(connection) -> None:
    """Crea el catálogo inicial y unifica variantes antiguas una sola vez.

    Si la tabla ya tiene productos no toca nada: así se respetan los cambios
    que haga el usuario desde la pantalla de Productos y fórmulas.
    """
    existing = connection.execute("SELECT COUNT(*) FROM products").fetchone()
    count = existing[0] if existing else 0
    if count:
        return
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for product in DEFAULT_PRODUCTS:
        connection.execute(
            """
            INSERT INTO products
                (name, aliases, formula_type, dose_ml, per_kg, options, rounding,
                 is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                product["name"],
                product["aliases"],
                product["formula_type"],
                product["dose_ml"],
                product["per_kg"],
                product["options"],
                product["rounding"],
                timestamp,
                timestamp,
            ),
        )
    _canonicalize_legacy_products(connection, timestamp)
    connection.commit()


def _canonicalize_legacy_products(connection, timestamp: str) -> None:
    """Renombra a su nombre canónico las variantes guardadas antes del catálogo."""
    import domain

    rows = connection.execute("SELECT * FROM products").fetchall()
    products = [
        {
            "id": row["id"] if hasattr(row, "keys") else row[0],
            "name": row["name"] if hasattr(row, "keys") else row[1],
            "aliases": row["aliases"] if hasattr(row, "keys") else row[2],
        }
        for row in rows
    ]
    for table, column in (
        ("vaccinations", "product"),
        ("weight_sanitation", "vaccine_product"),
    ):
        cursor = connection.execute(
            f"SELECT DISTINCT {column} AS value FROM {table} WHERE TRIM({column}) <> ''"
        )
        try:
            values = [row["value"] if hasattr(row, "keys") else row[0] for row in cursor.fetchall()]
        finally:
            cursor.close()
        for raw in values:
            canonical = domain.resolve_product_name(raw, products)
            if canonical and canonical != raw:
                connection.execute(
                    f"UPDATE {table} SET {column} = ? WHERE {column} = ?",
                    (canonical, raw),
                )


def init_db() -> None:
    """Crea las tablas e índices si aún no existen (idempotente)."""
    connection = connect()
    try:
        if not _remote_config():
            # WAL mejora la concurrencia local; en Turso no aplica.
            try:
                connection.execute("PRAGMA journal_mode = WAL")
            except Exception:
                pass
        connection.executescript(SCHEMA)
        connection.commit()
        _ensure_weight_photo_column(connection)
        _ensure_animal_entry_date_column(connection)
        _ensure_vaccination_weight_id_column(connection)
        _seed_default_products(connection)
    finally:
        connection.close()


def _row_to_dict(row) -> dict | None:
    if row is None:
        return None
    if isinstance(row, dict):
        return dict(row)
    keys = row.keys()
    return {key: row[key] for key in keys}


def fetch_all(connection, sql: str, params: tuple | list = ()) -> list[dict]:
    cursor = connection.execute(sql, params)
    try:
        return [_row_to_dict(row) for row in cursor.fetchall()]
    finally:
        cursor.close()


def fetch_one(connection, sql: str, params: tuple | list = ()) -> dict | None:
    cursor = connection.execute(sql, params)
    try:
        return _row_to_dict(cursor.fetchone())
    finally:
        cursor.close()


def execute_write(connection, sql: str, params: tuple | list = ()) -> int | None:
    """Ejecuta una escritura y confirma. Devuelve lastrowid si lo hay."""
    cursor = connection.execute(sql, params)
    try:
        rowid = cursor.lastrowid
    finally:
        cursor.close()
    connection.commit()
    return rowid
