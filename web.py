"""Aplicación Flask del cuaderno de ganado bovino."""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import os
from datetime import date, timedelta
from urllib.parse import urlsplit

from flask import (
    Flask,
    Response,
    abort,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    send_from_directory,
    url_for,
)

import db
import domain
import pasture
import pasture_web
import storage

NOTICES_OK = {
    "animal_creado": "Animal registrado correctamente.",
    "animal_actualizado": "Ficha del animal actualizada.",
    "animal_eliminado": "Animal eliminado del listado. Sus registros se conservan en el respaldo JSON.",
    "peso_creado": "Pesaje registrado.",
    "peso_actualizado": "Pesaje actualizado.",
    "peso_eliminado": "Pesaje eliminado.",
    "vacunacion_creada": "Vacunación registrada.",
    "vacunaciones_creadas": "Vacunaciones registradas.",
    "vacunacion_actualizada": "Vacunación actualizada.",
    "vacunacion_eliminada": "Vacunación eliminada.",
    "dosis_actualizada": "Fórmula de dosis actualizada.",
    "insumo_creado": "Insumo creado con su stock inicial.",
    "insumo_actualizado": "Insumo actualizado.",
    "insumo_eliminado": "Insumo eliminado.",
    "presentacion_creada": "Presentación agregada.",
    "presentacion_eliminada": "Presentación eliminada.",
    "movimiento_creado": "Movimiento registrado.",
    "movimiento_eliminado": "Movimiento eliminado y stock recalculado.",
    "compra_creada": "Compra registrada; el stock y los costos se actualizaron.",
    "compra_actualizada": "Compra actualizada; el stock y los costos se recalcularon.",
    "compra_eliminada": "Compra eliminada; el stock se revirtió.",
    "lote_creado": "Lote creado.",
    "lote_actualizado": "Lote actualizado.",
    "lote_archivado": "Lote archivado.",
    "lote_reactivado": "Lote reactivado.",
    "corte_creado": "Corte registrado y ciclo actualizado.",
    "corte_actualizado": "Corte actualizado.",
    "corte_eliminado": "Corte eliminado.",
    "aplicacion_creada": "Aplicación registrada y stock descontado.",
    "aplicacion_actualizada": "Aplicación actualizada y stock recalculado.",
    "aplicacion_revertida": "Aplicación revertida y stock restaurado.",
    "pica_creado": "Gasto de pica pasto registrado.",
    "pica_actualizado": "Gasto de pica pasto actualizado.",
    "pica_eliminado": "Gasto de pica pasto eliminado.",
    "pica_pendientes_distribuidos": "Gastos pendientes distribuidos en el periodo.",
    "egreso_creado": "Egreso registrado.",
    "egreso_actualizado": "Egreso actualizado.",
    "egreso_eliminado": "Egreso eliminado.",
    "ingreso_creado": "Entrada de producto registrada.",
    "ingreso_actualizado": "Entrada de producto actualizada.",
    "ingreso_eliminado": "Entrada de producto eliminada.",
    "periodo_cerrado": "Periodo cerrado.",
    "periodo_reabierto": "Periodo reabierto.",
}

NOTICES_ERROR = {
    "peso_duplicado": "Ya existe un pesaje para ese animal en esa fecha. Edita el registro existente.",
    "datos_invalidos": "No se pudo completar la operación.",
}

NOTICES_ERROR.update(
    {
        "insumo_con_movimientos": "No se puede eliminar un insumo con movimientos o compras asociadas.",
        "movimiento_protegido": "Ese movimiento se gestiona desde su vacunación o compra de origen.",
        "compra_stock_negativo": "No se eliminó la compra porque el stock quedaría negativo en algún insumo. Ajusta primero el stock.",
        "periodo_cerrado": "El periodo está cerrado. Reábrelo con un motivo desde el reporte mensual o registra la corrección con un motivo.",
        "periodo_motivo_requerido": "Indica un motivo para reabrir el periodo.",
        "periodo_invalido": "Periodo no válido.",
        "pica_compra_protegida": "Este gasto de pica proviene de una compra: edítalo o elimínalo desde la factura.",
        "pica_periodo_sin_kg": "El periodo elegido no tiene kg cortados; elige un mes con producción para prorratear.",
        "pica_sin_pendientes": "No hay gastos pendientes anteriores a ese periodo para distribuir.",
        "aplicacion_revertida": "La aplicación ya está revertida o no admite esa acción.",
        "motivo_requerido": "Indica un motivo para eliminar, revertir o corregir este registro.",
    }
)

INTEGRITY_ERRORS = db.DB_INTEGRITY_ERRORS


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _today_iso() -> str:
    return date.today().isoformat()


def _default_weight_form() -> dict:
    return {"date": _today_iso(), "kg": "", "operator": "", "notes": "", "photo_url": ""}


def _empty_vaccine_form_row() -> dict:
    return {
        "product": "",
        "dose": "",
        "lot": "",
        "next_due_date": "",
        "next_due_error": False,
    }


def _default_sanitation_form() -> dict:
    return {
        "vaccinated": False,
        "vaccines": [_empty_vaccine_form_row()],
        "grub_removal": False,
        "grub_product": "",
        "fly_bath": False,
        "fly_product": "",
    }


def _sanitation_form_from_row(row: dict | None, vaccinations: list | None = None) -> dict:
    if not row:
        return _default_sanitation_form()
    vaccines = [
        {
            "product": v.get("product") or "",
            "dose": v.get("dose") or "",
            "lot": v.get("vaccine_lot") or "",
            "next_due_date": v.get("next_due_date") or "",
            "next_due_error": False,
        }
        for v in (vaccinations or [])
    ]
    if not vaccines and row.get("vaccinated"):
        # Compatibilidad con filas antiguas que aún no tienen vacunas enlazadas.
        vaccines.append(
            {
                "product": row.get("vaccine_product") or "",
                "dose": row.get("vaccine_dose") or "",
                "lot": row.get("vaccine_lot") or "",
                "next_due_date": row.get("vaccine_next_due_date") or "",
                "next_due_error": False,
            }
        )
    if not vaccines:
        vaccines.append(_empty_vaccine_form_row())
    return {
        "vaccinated": bool(row.get("vaccinated")),
        "vaccines": vaccines,
        "grub_removal": bool(row.get("grub_removal")),
        "grub_product": row.get("grub_product") or "",
        "fly_bath": bool(row.get("fly_bath")),
        "fly_product": row.get("fly_product") or "",
    }


def _sanitation_active(sanitation: dict) -> bool:
    return bool(
        sanitation.get("vaccinated")
        or sanitation.get("grub_removal")
        or sanitation.get("fly_bath")
    )


SANITATION_NOTE = "Plan de saneamiento (pesaje)"


def _weight_vaccinations(conn, weight_id: int) -> list:
    return db.fetch_all(
        conn,
        "SELECT * FROM vaccinations WHERE weight_id = ? ORDER BY id ASC",
        (weight_id,),
    )


def _dose_catalog_supplies(conn) -> list[dict]:
    return db.fetch_all(
        conn,
        """SELECT * FROM supplies
           WHERE category = 'Medicina' AND unit IN ('ml', 'L')
             AND formula_type <> 'none'
           ORDER BY name COLLATE NOCASE ASC""",
    )


def _dose_catalog_payload(conn) -> list[dict]:
    return [domain.product_formula_payload(supply) for supply in _dose_catalog_supplies(conn)]


def _canonicalize_stored_products(conn, timestamp: str) -> None:
    """Normaliza vacunaciones y saneamientos contra nombres de insumos."""
    supplies = db.fetch_all(conn, "SELECT name FROM supplies")
    for table, column in (
        ("vaccinations", "product"),
        ("weight_sanitation", "vaccine_product"),
    ):
        rows = db.fetch_all(
            conn,
            f"SELECT DISTINCT {column} AS value FROM {table} WHERE TRIM({column}) <> ''",
        )
        for row in rows:
            raw = row.get("value")
            canonical = domain.resolve_product_name(raw, supplies)
            if canonical and canonical != raw:
                db.execute_write(
                    conn,
                    f"UPDATE {table} SET {column} = ?, updated_at = ? WHERE {column} = ?",
                    (canonical, timestamp, raw),
                )


def _canonicalize_sanitation(conn, sanitation: dict) -> tuple[dict, dict[str, str]]:
    if not sanitation.get("vaccinated"):
        return sanitation, {}

    supplies = _medicine_supplies(conn)
    valid_products = {
        domain.normalize_product_key(supply.get("name")): supply.get("name")
        for supply in supplies
    }
    selected_count = 0
    for vaccine in sanitation.get("vaccines") or []:
        product = (vaccine.get("product") or "").strip()
        has_other_data = any(
            (vaccine.get(key) or "").strip()
            for key in ("dose", "lot", "next_due_date")
        )
        if not product and not has_other_data:
            continue
        canonical = valid_products.get(domain.normalize_product_key(product))
        if canonical:
            vaccine["product"] = canonical
            selected_count += 1
        else:
            return sanitation, {
                "san_vaccine_product": "Elige una vacuna de los insumos de categoría Medicina."
            }
    if not selected_count:
        return sanitation, {
            "san_vaccine_product": "Elige al menos un insumo de categoría Medicina."
        }
    return sanitation, {}


def _medicine_supplies(conn) -> list[dict]:
    return db.fetch_all(
        conn,
        "SELECT id, name, unit FROM supplies WHERE category = 'Medicina' ORDER BY name COLLATE NOCASE ASC",
    )


def _canonicalize_vaccination(conn, data: dict) -> tuple[dict, bool]:
    supplies = _medicine_supplies(conn)
    canonical = domain.resolve_product_name(data.get("product"), supplies)
    data["product"] = canonical
    allowed = any(
        domain.normalize_product_key(supply.get("name"))
        == domain.normalize_product_key(canonical)
        for supply in supplies
    )
    return data, allowed


def _pending_animals_for_date(conn, weight_date: str) -> list[dict]:
    """Animales activos que aún no tienen pesaje en la fecha indicada."""
    return db.fetch_all(
        conn,
        """
        SELECT a.id, a.ear_tag, a.name
        FROM animals a
        WHERE a.is_deleted = 0 AND a.status = 'Activo'
          AND NOT EXISTS (
              SELECT 1 FROM weights w
              WHERE w.animal_id = a.id AND w.date = ?
          )
        ORDER BY a.id ASC
        """,
        (weight_date,),
    )
    animals.sort(key=lambda item: domain.animal_ear_tag_sort_key(item.get("ear_tag")))


# ---------------------------------------------------------------------------
# Insumos: stock, costos, presentaciones y sincronización con vacunaciones
# ---------------------------------------------------------------------------


def _supply_or_404(conn, supply_id: int) -> dict:
    supply = db.fetch_one(conn, "SELECT * FROM supplies WHERE id = ?", (supply_id,))
    if supply is None:
        abort(404)
    return supply


def _supply_movements(conn, supply_id: int) -> list[dict]:
    return db.fetch_all(
        conn,
        """
        SELECT m.*, p.supplier AS purchase_supplier,
               p.invoice_number AS purchase_invoice
        FROM supply_movements m
        LEFT JOIN purchases p ON p.id = m.purchase_id
        WHERE m.supply_id = ?
        ORDER BY m.date ASC,
                 CASE m.kind
                     WHEN 'apertura' THEN 0
                     WHEN 'ajuste' THEN 1
                     WHEN 'entrada' THEN 2
                     WHEN 'salida' THEN 3
                     ELSE 4
                 END ASC,
                 m.id ASC
        """,
        (supply_id,),
    )


def _supply_snapshot(conn, supply: dict) -> dict:
    movements = _supply_movements(conn, supply["id"])
    snapshot = domain.calculate_supply_stock(movements)
    snapshot["status"] = domain.supply_status(
        snapshot["stock"], supply.get("min_stock")
    )
    snapshot["movements_count"] = len(movements)
    return snapshot


def _supplies_overview(conn, q: str = "", categoria: str = "") -> list[dict]:
    supplies = db.fetch_all(conn, "SELECT * FROM supplies ORDER BY name COLLATE NOCASE ASC")
    movements_by_supply: dict[int, list[dict]] = {}
    for movement in db.fetch_all(
        conn, "SELECT * FROM supply_movements ORDER BY date DESC, id DESC"
    ):
        movements_by_supply.setdefault(movement["supply_id"], []).append(movement)

    query = domain.normalize_search_text(q)
    category = domain.clean_line(categoria, 20)
    result: list[dict] = []
    for supply in supplies:
        if category and category != "Todas" and supply["category"] != category:
            continue
        if query:
            haystack = domain.normalize_search_text(
                " ".join(
                    [
                        supply.get("name") or "",
                        supply.get("category") or "",
                        supply.get("notes") or "",
                    ]
                )
            )
            if query not in haystack:
                continue
        movements = movements_by_supply.get(supply["id"], [])
        snapshot = domain.calculate_supply_stock(movements)
        snapshot["status"] = domain.supply_status(
            snapshot["stock"], supply.get("min_stock")
        )
        snapshot["movements_count"] = len(movements)
        supply["formula_description"] = domain.describe_product_formula(supply)
        supply["snapshot"] = snapshot
        result.append(supply)
    return result


def _low_stock_supplies(conn) -> list[dict]:
    low = []
    for supply in _supplies_overview(conn):
        if supply["snapshot"]["status"] in ("low", "out"):
            low.append(supply)
    low.sort(
        key=lambda item: (
            0 if item["snapshot"]["status"] == "out" else 1,
            item["name"].lower(),
        )
    )
    return low


def _supply_history_consumption(conn, name: str, unit: str) -> dict:
    """Consumo histórico de vacunaciones que coinciden con un insumo."""
    empty = {"total": 0.0, "count": 0, "earliest_date": "", "rows": []}
    key = domain.normalize_product_key(name)
    if not key:
        return empty
    supplies = db.fetch_all(conn, "SELECT name FROM supplies")
    rows = db.fetch_all(
        conn,
        """
        SELECT v.id, v.animal_id, v.date, v.product, v.dose
        FROM vaccinations v
        WHERE TRIM(v.product) <> ''
        ORDER BY v.date ASC, v.id ASC
        """,
    )
    total = 0.0
    count = 0
    earliest = ""
    detail = []
    for row in rows:
        if domain.normalize_product_key(
            domain.resolve_product_name(row["product"], supplies)
        ) != key:
            continue
        quantity = domain.dose_in_supply_unit(row.get("dose"), unit)
        if quantity is None:
            continue
        total += quantity
        count += 1
        earliest = earliest or row["date"]
        detail.append(
            {
                "date": row["date"],
                "dose": row.get("dose") or "",
                "quantity": quantity,
            }
        )
    return {
        "total": round(total, 4),
        "count": count,
        "earliest_date": earliest,
        "rows": detail,
    }


def _sync_vaccination_movements(conn) -> None:
    """Mantiene una salida de insumo por cada vacunación con dosis convertible.

    Si el nombre coincide con un insumo Medicina en ml o L y la dosis es numérica,
    crea o actualiza su salida automática. Si no
    aplica, elimina la salida automática previa. Las salidas manuales no se tocan.
    """
    timestamp = domain.now_iso()
    supplies = db.fetch_all(
        conn,
        "SELECT * FROM supplies WHERE category = 'Medicina' AND unit IN ('ml', 'L')",
    )
    supply_by_product_key: dict[str, dict] = {}
    for supply in supplies:
        key = domain.normalize_product_key(supply.get("name"))
        if key:
            supply_by_product_key[key] = supply

    existing = {
        row["source_id"]: row
        for row in db.fetch_all(
            conn,
            "SELECT * FROM supply_movements WHERE source_type = 'vacunacion'",
        )
    }
    vaccinations = db.fetch_all(
        conn,
        """
        SELECT v.id, v.animal_id, v.date, v.product, v.dose,
               a.ear_tag, a.name AS animal_name
        FROM vaccinations v
        LEFT JOIN animals a ON a.id = v.animal_id
        ORDER BY v.date ASC, v.id ASC
        """,
    )
    seen_ids: set[int] = set()
    for vaccination in vaccinations:
        vaccination_id = vaccination["id"]
        seen_ids.add(vaccination_id)
        key = domain.normalize_product_key(
            domain.resolve_product_name(vaccination.get("product"), supplies)
        )
        supply = supply_by_product_key.get(key)
        quantity = None
        if supply and supply.get("unit") in ("ml", "L"):
            quantity = domain.dose_in_supply_unit(
                vaccination.get("dose"), supply["unit"]
            )
        if not supply or quantity is None:
            if vaccination_id in existing:
                db.execute_write(
                    conn,
                    "DELETE FROM supply_movements WHERE id = ?",
                    (existing[vaccination_id]["id"],),
                )
            continue
        notes = "Vacunación"
        ear_tag = vaccination.get("ear_tag") or ""
        if ear_tag:
            notes += f" · {ear_tag}"
        animal_name = (vaccination.get("animal_name") or "").strip()
        if animal_name:
            notes += f" {animal_name}"
        notes = notes[:500]
        if vaccination_id in existing:
            db.execute_write(
                conn,
                """
                UPDATE supply_movements
                SET supply_id = ?, date = ?, quantity = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    supply["id"],
                    vaccination["date"],
                    -quantity,
                    notes,
                    timestamp,
                    existing[vaccination_id]["id"],
                ),
            )
        else:
            db.execute_write(
                conn,
                """
                INSERT INTO supply_movements
                    (supply_id, date, kind, quantity, source_type, source_id,
                     notes, created_at, updated_at)
                VALUES (?, ?, 'salida', ?, 'vacunacion', ?, ?, ?, ?)
                """,
                (
                    supply["id"],
                    vaccination["date"],
                    -quantity,
                    vaccination_id,
                    notes,
                    timestamp,
                    timestamp,
                ),
            )
    for source_id, movement in existing.items():
        if source_id not in seen_ids:
            db.execute_write(
                conn, "DELETE FROM supply_movements WHERE id = ?", (movement["id"],)
            )


def _supply_form_defaults() -> dict:
    return {
        "name": "",
        "category": "Medicina",
        "unit": "ml",
        "min_stock": "",
        "formula_type": "none",
        "dose_ml": "",
        "per_kg": "",
        "options": "",
        "rounding": "integer",
        "notes": "",
        "initial_quantity": "",
        "initial_unit_cost": "",
        "initial_date": _today_iso(),
    }


def _supply_form_from_row(row: dict) -> dict:
    return {
        "name": row.get("name") or "",
        "category": row.get("category") or "Medicina",
        "unit": row.get("unit") or "ml",
        "min_stock": domain.format_number_input(row.get("min_stock")) if row.get("min_stock") else "",
        "formula_type": row.get("formula_type") or "none",
        "dose_ml": domain.format_ml_number(row.get("dose_ml")),
        "per_kg": domain.format_ml_number(row.get("per_kg")),
        "options": row.get("options") or "",
        "rounding": row.get("rounding") or "integer",
        "notes": row.get("notes") or "",
        "initial_quantity": "",
        "initial_unit_cost": "",
        "initial_date": _today_iso(),
    }


def _supply_conflicts(
    conn, name: str, current_id: int | None = None
) -> dict:
    key = domain.normalize_product_key(name)
    if not key:
        return {}
    for row in db.fetch_all(conn, "SELECT id, name FROM supplies"):
        if current_id is not None and row["id"] == current_id:
            continue
        if domain.normalize_product_key(row["name"]) == key:
            return {"name": f"Ya existe un insumo llamado «{row['name']}»."}
    return {}


def _supply_catalog_payload(conn) -> list[dict]:
    supplies = db.fetch_all(
        conn, "SELECT * FROM supplies ORDER BY name COLLATE NOCASE ASC"
    )
    presentations = db.fetch_all(
        conn,
        "SELECT * FROM supply_presentations ORDER BY name COLLATE NOCASE ASC",
    )
    by_supply: dict[int, list[dict]] = {}
    for presentation in presentations:
        by_supply.setdefault(presentation["supply_id"], []).append(
            {
                "id": presentation["id"],
                "name": presentation["name"],
                "factor": presentation["factor"],
            }
        )
    return [
        {
            "id": supply["id"],
            "name": supply["name"],
            "unit": supply["unit"],
            "category": supply["category"],
            "presentations": by_supply.get(supply["id"], []),
        }
        for supply in supplies
    ]


def _purchase_or_404(conn, purchase_id: int) -> dict:
    purchase = db.fetch_one(
        conn, "SELECT * FROM purchases WHERE id = ?", (purchase_id,)
    )
    if purchase is None:
        abort(404)
    return purchase


def _purchase_items(conn, purchase_id: int) -> list[dict]:
    return db.fetch_all(
        conn,
        """
        SELECT i.*, s.name AS supply_name, s.unit AS supply_unit, s.category AS supply_category
        FROM purchase_items i
        JOIN supplies s ON s.id = i.supply_id
        WHERE i.purchase_id = ?
        ORDER BY i.id ASC
        """,
        (purchase_id,),
    )


def _default_purchase_form() -> dict:
    return {
        "date": _today_iso(),
        "supplier": "",
        "invoice_number": "",
        "total": "",
        "notes": "",
        "photo_url": "",
        "operator": "",
        "correction_reason": "",
    }


def _purchase_actor() -> str:
    return pasture.clean_actor(request.form.get("operator", ""))


def _purchase_reason() -> str:
    return domain.clean_line(
        request.form.get("correction_reason") or request.form.get("reason") or "", 300
    )


def _default_purchase_line() -> dict:
    return {
        "supply_id": "",
        "presentation_id": "",
        "quantity_raw": "",
        "unit_cost_raw": "",
        "new_name": "",
        "new_category": "Medicina",
        "new_unit": "ml",
        "is_new": False,
        "cost_center": "",
    }


def _purchase_lines_from_form(conn, form) -> tuple[list[dict], dict, dict]:
    """Lee y valida las líneas de una compra (insumos existentes o nuevos)."""
    headers = form.getlist("line_supply_id")
    presentations = form.getlist("line_presentation_id")
    quantities = form.getlist("line_quantity")
    costs = form.getlist("line_unit_cost")
    new_names = form.getlist("line_new_name")
    new_categories = form.getlist("line_new_category")
    new_units = form.getlist("line_new_unit")
    cost_centers = form.getlist("line_cost_center")
    count = max(
        len(headers),
        len(presentations),
        len(quantities),
        len(costs),
        len(new_names),
        len(new_categories),
        len(new_units),
        len(cost_centers),
    )
    supplies = db.fetch_all(conn, "SELECT * FROM supplies")
    supply_by_id = {row["id"]: row for row in supplies}
    presentation_by_id = {
        row["id"]: row
        for row in db.fetch_all(conn, "SELECT * FROM supply_presentations")
    }
    existing_keys = {
        domain.normalize_product_key(row["name"]): row["name"] for row in supplies
    }
    lines: list[dict] = []
    errors: dict[str, str] = {}
    for index in range(count):
        def value(values):
            return values[index] if index < len(values) else ""

        supply_raw = (value(headers) or "").strip()
        presentation_raw = (value(presentations) or "").strip()
        quantity_raw = (value(quantities) or "").strip()
        cost_raw = (value(costs) or "").strip()
        new_name = domain.clean_line(value(new_names), 120)
        new_category = domain.clean_line(value(new_categories), 20) or "Medicina"
        new_unit = domain.clean_line(value(new_units), 10) or "ml"
        cost_center_raw = domain.clean_line(value(cost_centers), 20)
        is_new = supply_raw == "__new__" or (not supply_raw and bool(new_name))
        completely_empty = not any(
            [supply_raw, presentation_raw, quantity_raw, cost_raw, new_name]
        )
        if completely_empty:
            continue
        line = {
            "supply_id": "",
            "presentation_id": "",
            "quantity_raw": quantity_raw,
            "unit_cost_raw": cost_raw,
            "new_name": new_name,
            "new_category": new_category,
            "new_unit": new_unit,
            "is_new": is_new,
            "supply_name": "",
            "supply_unit": "",
            "presentation_name": "",
            "unit_factor": 1.0,
            "cost_center": cost_center_raw if cost_center_raw in pasture.COST_CENTERS else "",
        }
        line_errors: dict[str, str] = {}
        supply_data = None
        category_for_center = ""
        if is_new:
            if not new_name:
                line_errors["supply_id"] = "Escribe el nombre del insumo nuevo."
            if new_category not in domain.SUPPLY_CATEGORIES:
                new_category = "Medicina"
            if new_unit not in domain.SUPPLY_UNITS:
                new_unit = "ml"
            key = domain.normalize_product_key(new_name)
            if new_name and key in existing_keys:
                line_errors["new_name"] = (
                    f"Ya existe un insumo llamado «{existing_keys[key]}»."
                )
            elif new_name and key in {
                domain.normalize_product_key(line["supply_name"]): True
                for line in lines
                if line.get("supply_name")
            }:
                line_errors["new_name"] = "Ese insumo nuevo está repetido en las líneas."
            if new_name:
                existing_keys.setdefault(key, new_name)
                line["supply_name"] = new_name
                line["supply_unit"] = new_unit
                supply_data = {
                    "name": new_name,
                    "category": new_category,
                    "unit": new_unit,
                }
                category_for_center = new_category
        else:
            if not supply_raw.isdigit() or int(supply_raw) not in supply_by_id:
                line_errors["supply_id"] = "Selecciona un insumo válido."
            else:
                supply = supply_by_id[int(supply_raw)]
                line["supply_id"] = supply["id"]
                line["supply_name"] = supply["name"]
                line["supply_unit"] = supply["unit"]
                category_for_center = supply["category"]
                if presentation_raw:
                    if not presentation_raw.isdigit():
                        line_errors["presentation_id"] = "Presentación no válida."
                    else:
                        presentation = presentation_by_id.get(int(presentation_raw))
                        if presentation is None or presentation["supply_id"] != supply["id"]:
                            line_errors["presentation_id"] = "La presentación no pertenece al insumo."
                        else:
                            line["presentation_id"] = presentation["id"]
                            line["presentation_name"] = presentation["name"]
                            line["unit_factor"] = float(presentation["factor"])
                else:
                    line["presentation_id"] = ""
        if not line["cost_center"]:
            line["cost_center"] = "pasto" if category_for_center == "Fertilizante" else "general"
        quantity = domain.parse_supply_number(quantity_raw)
        if quantity is None:
            line_errors["quantity"] = "Cantidad mayor que 0."
        line_cost = domain.parse_supply_number(cost_raw, allow_zero=True)
        if line_cost is None:
            line_errors["unit_cost"] = "Costo total mayor o igual que 0."
        line["quantity"] = quantity
        line["supply_data"] = supply_data
        if quantity is not None and line_cost is not None:
            line["line_cost"] = round(line_cost, 4)
            line["base_quantity"] = round(quantity * line["unit_factor"], 6)
            line["unit_cost"] = (
                round(line["line_cost"] / quantity, 8) if quantity else 0.0
            )
            line["unit_cost_base"] = (
                round(line["line_cost"] / line["base_quantity"], 8)
                if line["base_quantity"]
                else 0.0
            )
        else:
            line["line_cost"] = 0.0
            line["base_quantity"] = 0.0
            line["unit_cost"] = 0.0
            line["unit_cost_base"] = 0.0
        for field, message in line_errors.items():
            errors[f"line_{len(lines)}_{field}"] = message
        lines.append(line)
    if not lines:
        errors["lines"] = "Agrega al menos una línea de producto a la compra."
    return lines, errors, {}


def _parse_purchase_header(form) -> tuple[dict, dict]:
    data = {
        "date": domain.clean_line(form.get("date"), 20),
        "supplier": domain.clean_line(form.get("supplier"), 120),
        "invoice_number": domain.clean_line(form.get("invoice_number"), 60),
        "total": None,
        "total_raw": domain.clean_line(form.get("total"), 30),
        "notes": domain.clean_block(form.get("notes"), 500),
    }
    errors: dict[str, str] = {}
    if not data["date"]:
        errors["date"] = "La fecha es obligatoria."
    else:
        parsed = domain.parse_input_date(data["date"])
        if parsed is None:
            errors["date"] = "Usa una fecha válida (dd/mm/aaaa)."
        elif parsed > date.today():
            errors["date"] = "La fecha de la compra no puede ser futura."
        else:
            data["date"] = parsed.isoformat()
    if data["total_raw"]:
        total = domain.parse_supply_number(data["total_raw"], allow_zero=True)
        if total is None:
            errors["total"] = "El total de la factura debe ser un número mayor o igual que 0."
        else:
            data["total"] = total
    return data, errors


def _purchase_form_context(conn, *, form=None, lines=None, errors=None, purchase=None, mode="new"):
    return {
        "purchase": purchase,
        "mode": mode,
        "form": form or _default_purchase_form(),
        "lines": lines if lines else [_default_purchase_line()],
        "errors": errors or {},
        "supply_catalog": _supply_catalog_payload(conn),
        "supply_catalog_json": _supply_catalog_payload(conn),
    }


def _supply_stock_now(conn, supply_id: int) -> float:
    rows = db.fetch_all(
        conn,
        "SELECT quantity FROM supply_movements WHERE supply_id = ?",
        (supply_id,),
    )
    return domain.calculate_supply_stock(rows)["stock"]


def _purchase_change_negatives(
    conn, purchase_id: int | None, lines: list[dict] | None
) -> list[tuple[str, float]]:
    """Insumos cuyo stock quedaría negativo al editar o eliminar una compra.

    lines=None significa eliminar la compra. Para editar se descuentan los
    movimientos antiguos y se suman las cantidades base de las líneas nuevas.
    """
    affected: dict[int, float] = {}
    if purchase_id is not None:
        for row in db.fetch_all(
            conn,
            """
            SELECT supply_id, SUM(quantity) AS qty
            FROM supply_movements
            WHERE purchase_id = ?
            GROUP BY supply_id
            """,
            (purchase_id,),
        ):
            affected[row["supply_id"]] = affected.get(row["supply_id"], 0.0) - float(
                row.get("qty") or 0
            )
    if lines is not None:
        for line in lines:
            supply_id = line.get("supply_id")
            if not supply_id or line.get("supply_data"):
                continue
            affected[supply_id] = affected.get(supply_id, 0.0) + float(
                line.get("base_quantity") or 0
            )
    negatives = []
    for supply_id, delta in affected.items():
        if abs(delta) < 1e-9:
            continue
        current = _supply_stock_now(conn, supply_id)
        projected = round(current + delta, 4)
        if projected < -1e-6:
            supply = db.fetch_one(conn, "SELECT name FROM supplies WHERE id = ?", (supply_id,))
            name = supply["name"] if supply else f"Insumo {supply_id}"
            negatives.append((name, projected))
    return negatives


def _save_purchase_lines(
    conn, purchase_id: int, purchase_date: str, lines: list[dict],
    supplier: str, timestamp: str
) -> None:
    note = "Compra"
    if supplier:
        note += f" · {supplier}"
    for line in lines:
        supply_id = line["supply_id"]
        if line.get("supply_data"):
            supply_data = line["supply_data"]
            supply_id = db.execute_write(
                conn,
                """
                INSERT INTO supplies
                    (name, category, unit, min_stock, formula_type, dose_ml,
                     per_kg, options, rounding, notes,
                     created_at, updated_at)
                VALUES (?, ?, ?, 0, 'none', NULL, NULL, '', 'integer', '', ?, ?)
                """,
                (
                    supply_data["name"],
                    supply_data["category"],
                    supply_data["unit"],
                    timestamp,
                    timestamp,
                ),
            )
        presentation_id = line.get("presentation_id") or None
        item_id = db.execute_write(
            conn,
            """
            INSERT INTO purchase_items
                (purchase_id, supply_id, presentation_id, presentation_name,
                 quantity, unit_factor, base_quantity, unit_cost, line_cost,
                 cost_center, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                purchase_id,
                supply_id,
                presentation_id,
                line.get("presentation_name") or "",
                line["quantity"],
                line["unit_factor"],
                line["base_quantity"],
                line["unit_cost"],
                line["line_cost"],
                line.get("cost_center") or "general",
                timestamp,
                timestamp,
            ),
        )
        db.execute_write(
            conn,
            """
            INSERT INTO supply_movements
                (supply_id, date, kind, quantity, unit_cost, total_cost,
                 purchase_id, purchase_item_id, source_type, source_id, notes,
                 created_at, updated_at)
            VALUES (?, ?, 'entrada', ?, ?, ?, ?, ?, 'compra', ?, ?, ?, ?)
            """,
            (
                supply_id,
                purchase_date,
                line["base_quantity"],
                line["unit_cost_base"],
                line["line_cost"],
                purchase_id,
                item_id,
                purchase_id,
                note[:500],
                timestamp,
                timestamp,
            ),
        )


def _sanitation_desired_vaccines(sanitation: dict) -> list[dict]:
    if not sanitation.get("vaccinated"):
        return []
    desired = []
    for vaccine in sanitation.get("vaccines") or []:
        if not any(
            (vaccine.get(key) or "").strip()
            for key in ("product", "dose", "lot", "next_due_date")
        ):
            continue
        desired.append(
            {
                "product": (vaccine.get("product") or "").strip() or "Vacunación",
                "dose": vaccine.get("dose") or "",
                "lot": vaccine.get("lot") or "",
                "next_due_date": vaccine.get("next_due_date") or None,
            }
        )
    if not desired:
        desired.append(
            {
                "product": "Vacunación",
                "dose": "",
                "lot": "",
                "next_due_date": None,
            }
        )
    return desired


def _sync_sanitation(
    conn,
    animal_id: int,
    weight_id: int,
    weight_date: str,
    operator: str,
    sanitation: dict,
    timestamp: str,
    existing_row: dict | None = None,
) -> None:
    """Guarda el saneamiento y sincroniza todas las vacunas ligadas al pesaje."""
    row = existing_row
    if row is None:
        row = db.fetch_one(
            conn,
            "SELECT * FROM weight_sanitation WHERE weight_id = ?",
            (weight_id,),
        )
    legacy_id = row.get("vaccination_id") if row else None

    if not _sanitation_active(sanitation):
        db.execute_write(
            conn,
            "DELETE FROM vaccinations WHERE animal_id = ? AND weight_id = ?",
            (animal_id, weight_id),
        )
        if legacy_id:
            db.execute_write(
                conn,
                "DELETE FROM vaccinations WHERE id = ? AND animal_id = ?",
                (legacy_id, animal_id),
            )
        if row:
            db.execute_write(
                conn,
                "DELETE FROM weight_sanitation WHERE weight_id = ?",
                (weight_id,),
            )
        return

    existing = db.fetch_all(
        conn,
        """
        SELECT * FROM vaccinations
        WHERE animal_id = ? AND (weight_id = ? OR id = ?)
        ORDER BY id ASC
        """,
        (animal_id, weight_id, legacy_id or -1),
    )
    desired = _sanitation_desired_vaccines(sanitation)
    linked_id = None

    for index, vaccine in enumerate(desired):
        if index < len(existing):
            vaccination_id = existing[index]["id"]
            db.execute_write(
                conn,
                """
                UPDATE vaccinations
                SET date = ?, product = ?, dose = ?, vaccine_lot = ?,
                    operator = ?, next_due_date = ?, notes = ?, weight_id = ?,
                    updated_at = ?
                WHERE id = ? AND animal_id = ?
                """,
                (
                    weight_date,
                    vaccine["product"],
                    vaccine["dose"],
                    vaccine["lot"],
                    operator,
                    vaccine["next_due_date"],
                    SANITATION_NOTE,
                    weight_id,
                    timestamp,
                    vaccination_id,
                    animal_id,
                ),
            )
        else:
            vaccination_id = db.execute_write(
                conn,
                """
                INSERT INTO vaccinations
                    (animal_id, date, product, dose, vaccine_lot, operator,
                     next_due_date, notes, weight_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    animal_id,
                    weight_date,
                    vaccine["product"],
                    vaccine["dose"],
                    vaccine["lot"],
                    operator,
                    vaccine["next_due_date"],
                    SANITATION_NOTE,
                    weight_id,
                    timestamp,
                    timestamp,
                ),
            )
        if index == 0:
            linked_id = vaccination_id

    for extra in existing[len(desired):]:
        db.execute_write(
            conn,
            "DELETE FROM vaccinations WHERE id = ? AND animal_id = ?",
            (extra["id"], animal_id),
        )

    first = desired[0] if desired else None
    values = (
        int(bool(desired)),
        first["product"] if first else "",
        first["dose"] if first else "",
        first["lot"] if first else "",
        first["next_due_date"] if first else None,
        int(sanitation["grub_removal"]),
        sanitation["grub_product"],
        int(sanitation["fly_bath"]),
        sanitation["fly_product"],
        linked_id,
    )
    if row:
        db.execute_write(
            conn,
            """
            UPDATE weight_sanitation
            SET vaccinated = ?, vaccine_product = ?, vaccine_dose = ?,
                vaccine_lot = ?, vaccine_next_due_date = ?, grub_removal = ?,
                grub_product = ?, fly_bath = ?, fly_product = ?,
                vaccination_id = ?, updated_at = ?
            WHERE weight_id = ?
            """,
            values + (timestamp, weight_id),
        )
    else:
        db.execute_write(
            conn,
            """
            INSERT INTO weight_sanitation
                (weight_id, animal_id, vaccinated, vaccine_product, vaccine_dose,
                 vaccine_lot, vaccine_next_due_date, grub_removal, grub_product,
                 fly_bath, fly_product, vaccination_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (weight_id, animal_id) + values + (timestamp, timestamp),
        )


def _refresh_sanitation_vaccine_summary(conn, weight_id: int, timestamp: str) -> None:
    """Recalcula el resumen de vacunación de un pesaje tras editar/eliminar una dosis."""
    row = db.fetch_one(
        conn,
        "SELECT * FROM weight_sanitation WHERE weight_id = ?",
        (weight_id,),
    )
    if not row:
        return
    vaccines = _weight_vaccinations(conn, weight_id)
    if vaccines:
        first = vaccines[0]
        db.execute_write(
            conn,
            """
            UPDATE weight_sanitation
            SET vaccinated = 1, vaccine_product = ?, vaccine_dose = ?,
                vaccine_lot = ?, vaccine_next_due_date = ?, vaccination_id = ?,
                updated_at = ?
            WHERE weight_id = ?
            """,
            (
                first.get("product") or "Vacunación",
                first.get("dose") or "",
                first.get("vaccine_lot") or "",
                first.get("next_due_date") or None,
                first["id"],
                timestamp,
                weight_id,
            ),
        )
    elif row.get("grub_removal") or row.get("fly_bath"):
        db.execute_write(
            conn,
            """
            UPDATE weight_sanitation
            SET vaccination_id = NULL, vaccinated = 0,
                vaccine_product = '', vaccine_dose = '', vaccine_lot = '',
                vaccine_next_due_date = NULL, updated_at = ?
            WHERE weight_id = ?
            """,
            (timestamp, weight_id),
        )
    else:
        db.execute_write(
            conn,
            "DELETE FROM weight_sanitation WHERE weight_id = ?",
            (weight_id,),
        )


def _request_db():
    if "db" not in g:
        g.db = db.connect()
    return g.db


def _animal_or_404(conn, animal_id: int) -> dict:
    animal = db.fetch_one(
        conn,
        "SELECT * FROM animals WHERE id = ? AND is_deleted = 0",
        (animal_id,),
    )
    if animal is None:
        abort(404)
    return animal


def _weight_or_404(conn, weight_id: int) -> dict:
    weight = db.fetch_one(
        conn,
        """
        SELECT w.*, a.ear_tag, a.name AS animal_name, a.is_deleted AS animal_deleted
        FROM weights w
        JOIN animals a ON a.id = w.animal_id
        WHERE w.id = ?
        """,
        (weight_id,),
    )
    if weight is None or weight["animal_deleted"]:
        abort(404)
    return weight


def _vaccination_or_404(conn, vaccination_id: int) -> dict:
    vaccination = db.fetch_one(
        conn,
        """
        SELECT v.*, a.ear_tag, a.name AS animal_name, a.is_deleted AS animal_deleted
        FROM vaccinations v
        JOIN animals a ON a.id = v.animal_id
        WHERE v.id = ?
        """,
        (vaccination_id,),
    )
    if vaccination is None or vaccination["animal_deleted"]:
        abort(404)
    return vaccination


def _animal_detail_context(conn, animal: dict, **overrides) -> dict:
    weights_raw = db.fetch_all(
        conn,
        "SELECT * FROM weights WHERE animal_id = ? ORDER BY date DESC, id DESC",
        (animal["id"],),
    )
    metrics = domain.calculate_weight_metrics(weights_raw, today=date.today())
    vaccination_rows = db.fetch_all(
        conn,
        "SELECT * FROM vaccinations WHERE animal_id = ? ORDER BY date DESC, id DESC",
        (animal["id"],),
    )
    vaccinations, alerts = domain.calculate_reminders(
        vaccination_rows, today=date.today()
    )
    sanitation_rows = db.fetch_all(
        conn,
        "SELECT * FROM weight_sanitation WHERE animal_id = ?",
        (animal["id"],),
    )
    sanitation_by_weight = {row["weight_id"]: row for row in sanitation_rows}
    vaccinations_by_weight: dict[int, list] = {}
    for vaccination in vaccination_rows:
        weight_ref = vaccination.get("weight_id")
        if weight_ref:
            vaccinations_by_weight.setdefault(weight_ref, []).append(vaccination)
    for row in metrics["rows_asc"]:
        row["sanitation"] = sanitation_by_weight.get(row["id"])
        linked = vaccinations_by_weight.get(row["id"], [])
        linked.sort(key=lambda item: item["id"])
        row["vaccinations"] = linked
    chart_data = {
        "labels": [domain.format_date_short(w["date"]) for w in metrics["rows_asc"]],
        "full_labels": [domain.format_date_medium(w["date"]) for w in metrics["rows_asc"]],
        "values": [w["kg"] for w in metrics["rows_asc"]],
    }
    gallery = [
        {
            "id": w["id"],
            "date": w["date"],
            "kg": w["kg"],
            "photo_url": w["photo_url"],
            "operator": w["operator"],
            "notes": w["notes"],
        }
        for w in metrics["rows_asc"]
        if w.get("photo_url")
    ]

    context = {
        "active": "animals",
        "animal": animal,
        "weights": metrics["rows_desc"],
        "metrics": metrics,
        "gallery": gallery,
        "vaccinations": vaccinations,
        "alerts": alerts,
        "chart_data": chart_data,
        "medicine_supplies": _medicine_supplies(conn),
        "dose_catalog": _dose_catalog_payload(conn),
        "dose_weight_kg": metrics["last"]["kg"] if metrics["last"] else "",
    }
    context.update(overrides)
    return context


def _quick_weight_context(
    conn, animal: dict, *, form: dict | None = None, errors: dict | None = None,
    saved_weight: dict | None = None, sanitation_form: dict | None = None,
) -> dict:
    weights_raw = db.fetch_all(
        conn,
        "SELECT * FROM weights WHERE animal_id = ? ORDER BY date DESC, id DESC",
        (animal["id"],),
    )
    metrics = domain.calculate_weight_metrics(weights_raw, today=date.today())
    saved_sanitation = None
    saved_vaccinations = []
    pending_animals: list[dict] = []
    if saved_weight:
        saved_sanitation = db.fetch_one(
            conn,
            "SELECT * FROM weight_sanitation WHERE weight_id = ?",
            (saved_weight["id"],),
        )
        saved_vaccinations = _weight_vaccinations(conn, saved_weight["id"])
        pending_animals = _pending_animals_for_date(conn, saved_weight["date"])
    return {
        "active": "animals",
        "animal": animal,
        "metrics": metrics,
        "form": form or _default_weight_form(),
        "errors": errors or {},
        "saved_weight": saved_weight,
        "saved_sanitation": saved_sanitation,
        "saved_vaccinations": saved_vaccinations,
        "pending_animals": pending_animals,
        "sanitation_form": sanitation_form or _default_sanitation_form(),
        "medicine_supplies": _medicine_supplies(conn),
        "dose_catalog": _dose_catalog_payload(conn),
    }


def _empty_batch_vaccine_row() -> dict:
    return {
        "product": "",
        "dose": "",
        "lot": "",
        "next_due_date": "",
        "next_due_error": False,
        "errors": {},
    }


def _quick_vaccination_context(
    conn,
    animal: dict,
    *,
    form: dict | None = None,
    rows: list[dict] | None = None,
    errors: dict | None = None,
) -> dict:
    last_vaccination = db.fetch_one(
        conn,
        """
        SELECT * FROM vaccinations
        WHERE animal_id = ?
        ORDER BY date DESC, id DESC
        LIMIT 1
        """,
        (animal["id"],),
    )
    latest_weight = db.fetch_one(
        conn,
        """
        SELECT kg FROM weights
        WHERE animal_id = ?
        ORDER BY date DESC, id DESC
        LIMIT 1
        """,
        (animal["id"],),
    )
    return {
        "active": "animals",
        "animal": animal,
        "form": form or {"date": _today_iso(), "operator": "", "notes": ""},
        "rows": rows if rows is not None else [_empty_batch_vaccine_row()],
        "errors": errors or {},
        "last_vaccination": last_vaccination,
        "medicine_supplies": _medicine_supplies(conn),
        "dose_catalog": _dose_catalog_payload(conn),
        "dose_weight_kg": latest_weight["kg"] if latest_weight else "",
    }


def _store_new_vaccinations(
    conn, animal_id: int, form
) -> tuple[dict, dict, list[int]]:
    """Valida y guarda varias vacunaciones en un mismo registro rápido."""
    data, errors = domain.validate_vaccination_batch_form(form)
    supplies = _medicine_supplies(conn)
    valid_products = {
        domain.normalize_product_key(supply.get("name")): supply.get("name")
        for supply in supplies
    }
    active_rows: list[dict] = []
    for index, row in enumerate(data["rows"]):
        if not any(
            (row.get(key) or "").strip()
            for key in ("product", "dose", "lot", "next_due_date")
        ):
            continue
        canonical = valid_products.get(
            domain.normalize_product_key(row.get("product"))
        )
        if canonical:
            row["product"] = canonical
        else:
            row["errors"]["product"] = (
                "Elige un insumo existente de categoría Medicina."
            )
            errors[f"row_{index}_product"] = row["errors"]["product"]
        active_rows.append(row)

    new_ids: list[int] = []
    if not errors and active_rows:
        timestamp = domain.now_iso()
        for row in active_rows:
            new_ids.append(
                db.execute_write(
                    conn,
                    """
                    INSERT INTO vaccinations
                        (animal_id, date, product, dose, vaccine_lot, operator,
                         next_due_date, notes, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        animal_id,
                        data["date"],
                        row["product"],
                        row["dose"],
                        row["lot"],
                        data["operator"],
                        row["next_due_date"] or None,
                        data["notes"],
                        timestamp,
                        timestamp,
                    ),
                )
            )
        if new_ids:
            _sync_vaccination_movements(conn)
    return data, errors, new_ids


def _store_new_weight(
    conn, animal_id: int, form, files
) -> tuple[dict, dict, dict, int | None]:
    """Valida y guarda un pesaje nuevo, su foto y el plan de saneamiento."""
    data, errors = domain.validate_weight_form(form)
    weight_date = None
    if "date" not in errors and data["date"]:
        weight_date = domain.parse_date(data["date"])
    sanitation, san_errors = domain.validate_sanitation_form(
        form, weight_date=weight_date
    )
    sanitation, medicine_errors = _canonicalize_sanitation(conn, sanitation)
    san_errors.update(medicine_errors)
    errors.update(san_errors)
    photo = None
    if not errors:
        try:
            photo = storage.read_photo(files.get("photo"))
        except storage.PhotoError as exc:
            errors["photo"] = str(exc)
    new_id = None
    if not errors:
        timestamp = domain.now_iso()
        photo_url = ""
        if photo is not None:
            try:
                photo_url = storage.save_photo(photo, animal_id)
            except storage.StorageError as exc:
                errors["photo"] = str(exc)
        if not errors:
            try:
                new_id = db.execute_write(
                    conn,
                    """
                    INSERT INTO weights
                        (animal_id, date, kg, operator, notes, photo_url,
                         created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        animal_id,
                        data["date"],
                        data["kg"],
                        data["operator"],
                        data["notes"],
                        photo_url,
                        timestamp,
                        timestamp,
                    ),
                )
            except INTEGRITY_ERRORS:
                conn.rollback()
                if photo_url:
                    storage.delete_photo(photo_url)
                errors["date"] = (
                    "Ya existe un pesaje para ese día. Edita el registro existente."
                )
            else:
                if new_id and _sanitation_active(sanitation):
                    _sync_sanitation(
                        conn,
                        animal_id,
                        new_id,
                        data["date"],
                        data["operator"],
                        sanitation,
                        timestamp,
                    )
                if new_id:
                    _sync_vaccination_movements(conn)
    return data, sanitation, errors, new_id


def _csv_response(filename: str, headers: list[str], rows: list[list]) -> Response:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(headers)
    writer.writerows(rows)
    payload = "\ufeff" + buffer.getvalue()
    response = Response(payload, content_type="text/csv; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _download_json(filename: str, payload: dict) -> Response:
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    response = Response(body, content_type="application/json; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


# ---------------------------------------------------------------------------
# Aplicación
# ---------------------------------------------------------------------------


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder="public", static_url_path="")
    app.json.ensure_ascii = False
    edit_password = os.environ.get("APP_EDIT_PASSWORD")
    app.config.update(
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or edit_password,
        EDIT_PASSWORD=edit_password,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV")),
    )
    app.permanent_session_lifetime = timedelta(hours=12)
    # 4 MB: margen para una foto ya comprimida en el navegador (el límite de
    # cuerpo de una función en Vercel es 4,5 MB).
    app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True
    if test_config:
        app.config.update(test_config)
    if app.config.get("EDIT_PASSWORD") and not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = app.config["EDIT_PASSWORD"]

    def edit_auth_configured() -> bool:
        return bool(app.config.get("EDIT_PASSWORD"))

    def edit_auth_marker() -> str:
        password = app.config.get("EDIT_PASSWORD")
        secret = app.config.get("SECRET_KEY")
        if not password or not secret:
            return ""
        return hmac.new(
            str(secret).encode("utf-8"),
            ("ganaderia-edit:" + str(password)).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def is_edit_authenticated() -> bool:
        marker = edit_auth_marker()
        stored = session.get("edit_auth_marker") if marker else ""
        return bool(stored and hmac.compare_digest(str(stored), marker))

    def safe_local_target(candidate: str | None) -> str:
        if not candidate or "\\" in candidate:
            return url_for("dashboard")
        parsed = urlsplit(candidate)
        if parsed.scheme or parsed.netloc:
            if parsed.scheme not in ("http", "https") or parsed.netloc.lower() != request.host.lower():
                return url_for("dashboard")
        if not parsed.path.startswith("/") or parsed.path.startswith("//"):
            return url_for("dashboard")
        return parsed.path + (f"?{parsed.query}" if parsed.query else "") + (
            f"#{parsed.fragment}" if parsed.fragment else ""
        )

    @app.before_request
    def require_edit_authentication():
        if request.method in ("GET", "HEAD", "OPTIONS") or request.endpoint in {
            "edit_login",
            "edit_logout",
        }:
            return None
        if not edit_auth_configured():
            return (
                render_template(
                    "error.html",
                    active=None,
                    code=503,
                    title="Falta configurar la contraseña de edición",
                    message="Las acciones que cambian datos están bloqueadas hasta configurar APP_EDIT_PASSWORD en Vercel.",
                    hint="Agrega la variable de entorno en el proyecto y vuelve a desplegar.",
                ),
                503,
            )
        if not is_edit_authenticated():
            target = safe_local_target(request.referrer)
            return redirect(url_for("edit_login", next=target))
        return None

    def request_idempotency_key() -> str:
        key = (
            request.headers.get("X-Idempotency-Key")
            or request.form.get("idempotency_key")
            or ""
        ).strip()
        if not (6 <= len(key) <= 100):
            return ""
        if not all(char.isalnum() or char in "-_.:" for char in key):
            return ""
        return key

    @app.before_request
    def replay_idempotent_request():
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None
        key = request_idempotency_key()
        if not key:
            return None
        g.idempotency_key = key
        try:
            conn = _request_db()
        except db.ConfigError:
            return None
        record = db.fetch_one(
            conn,
            "SELECT * FROM idempotency_keys WHERE key = ?",
            (key,),
        )
        if record is None:
            return None
        if record["method"] != request.method or record["path"] != request.path:
            return ("", 409)
        g.idempotency_replay = True
        if record["location"]:
            status = record["status"] if 300 <= record["status"] < 400 else 302
            return redirect(record["location"], code=status)
        return ("", record["status"] or 204)

    @app.after_request
    def store_idempotent_response(response):
        key = getattr(g, "idempotency_key", "")
        if not key or getattr(g, "idempotency_replay", False):
            return response
        if response.status_code >= 400:
            return response
        location = response.headers.get("Location", "")
        if 300 <= response.status_code < 400:
            target = urlsplit(location).path if location else ""
            if not target or target in ("/acceso-edicion", "/salir-edicion"):
                return response
        try:
            conn = _request_db()
            db.execute_write(
                conn,
                """
                INSERT OR IGNORE INTO idempotency_keys
                    (key, method, path, status, location, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    request.method,
                    request.path,
                    response.status_code,
                    location,
                    domain.now_iso(),
                ),
            )
        except Exception:
            pass
        return response

    try:
        db.init_db()
    except db.ConfigError:
        # Se muestra una página explicando qué variables faltan.
        pass

    app.jinja_env.filters.update(
        fecha=domain.format_date,
        fecha_corta=domain.format_date_short,
        fecha_media=domain.format_date_medium,
        fecha_larga=domain.format_date_long,
        fecha_input=domain.date_to_input,
        fecha_iso=domain.date_to_iso_input,
        num=domain.format_number,
        cantidad=domain.format_quantity,
        signo=domain.format_signed,
        edad=domain.age_short,
        edad_larga=domain.age_long,
    )

    @app.teardown_appcontext
    def close_db(exception=None):
        conn = g.pop("db", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    @app.context_processor
    def inject_globals():
        def static_asset(filename: str) -> str:
            if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"):
                return "/" + filename.lstrip("/")
            return url_for("static", filename=filename)

        notices = []
        ok_code = request.args.get("ok", "")
        error_code = request.args.get("error", "")
        if ok_code in NOTICES_OK and not (
            request.endpoint == "weight_quick" and request.args.get("pesado")
        ):
            notices.append({"kind": "success", "message": NOTICES_OK[ok_code]})
        if error_code in NOTICES_ERROR:
            notices.append({"kind": "error", "message": NOTICES_ERROR[error_code]})
        return {
            "notices": notices,
            "today_iso": _today_iso(),
            "today_long": domain.format_date_long(date.today()),
            "backend_label": db.backend_name(),
            "storage_label": storage.backend_name(),
            "static_asset": static_asset,
            "edit_auth_configured": edit_auth_configured(),
            "edit_authenticated": is_edit_authenticated() if edit_auth_configured() else False,
        }

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'self'; form-action 'self'; "
            "frame-ancestors 'self'; worker-src 'self'; "
            "img-src 'self' data: blob: https://*.public.blob.vercel-storage.com; "
            "style-src 'self'; script-src 'self'; font-src 'self'; connect-src 'self'",
        )
        if request.endpoint != "static":
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    # ------------------------------------------------------------------
    # Errores
    # ------------------------------------------------------------------

    @app.errorhandler(db.ConfigError)
    def handle_config_error(error):
        return (
            render_template(
                "error.html",
                active=None,
                code=503,
                title="Falta configurar la base de datos",
                message=str(error),
                hint=(
                    "En Vercel agrega TURSO_DATABASE_URL y TURSO_AUTH_TOKEN en "
                    "Settings → Environment Variables y vuelve a desplegar. "
                    "En local no necesitas configurar nada: se usa SQLite."
                ),
            ),
            503,
        )

    @app.errorhandler(404)
    def handle_not_found(error):
        return (
            render_template(
                "error.html",
                active=None,
                code=404,
                title="No encontramos esa página",
                message="El enlace no existe o el animal fue eliminado del listado.",
                hint="Vuelve al panel o consulta el listado de animales activos.",
            ),
            404,
        )

    @app.errorhandler(413)
    def handle_too_large(error):
        return (
            render_template(
                "error.html",
                active=None,
                code=413,
                title="La foto es demasiado grande",
                message="El archivo supera el tamaño máximo permitido (4 MB).",
                hint="Vuelve atrás y elige una foto más pequeña o vuelve a intentarlo: el navegador la reduce automáticamente.",
            ),
            413,
        )

    @app.errorhandler(500)
    def handle_server_error(error):
        return (
            render_template(
                "error.html",
                active=None,
                code=500,
                title="Algo salió mal",
                message="No pudimos completar la operación. Intenta de nuevo en unos segundos.",
                hint="Si el problema continúa, revisa los registros del despliegue.",
            ),
            500,
        )

    @app.route("/acceso-edicion", methods=["GET", "POST"])
    def edit_login():
        target = safe_local_target(request.values.get("next"))
        if not edit_auth_configured():
            return (
                render_template(
                    "edit_login.html",
                    active=None,
                    error="El administrador todavía no configuró la contraseña de edición en Vercel.",
                    next_target=target,
                    auth_unconfigured=True,
                ),
                503,
            )
        if is_edit_authenticated():
            return redirect(target)
        error = ""
        if request.method == "POST":
            submitted = request.form.get("password", "")
            if hmac.compare_digest(submitted, str(app.config["EDIT_PASSWORD"])):
                session.clear()
                session.permanent = True
                session["edit_auth_marker"] = edit_auth_marker()
                return redirect(target)
            error = "La contraseña no coincide."
        return (
            render_template(
                "edit_login.html",
                active=None,
                error=error,
                next_target=target,
                auth_unconfigured=False,
            ),
            401 if error else 200,
        )

    @app.post("/salir-edicion")
    def edit_logout():
        if app.secret_key:
            session.clear()
        return redirect(url_for("dashboard"))

    # ------------------------------------------------------------------
    # Panel
    # ------------------------------------------------------------------

    @app.get("/")
    def dashboard():
        conn = _request_db()
        today = date.today()

        active_count = db.fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM animals WHERE is_deleted = 0 AND status = 'Activo'",
        )["n"]
        total_animals = db.fetch_one(
            conn, "SELECT COUNT(*) AS n FROM animals WHERE is_deleted = 0"
        )["n"]
        weights_count = db.fetch_one(
            conn,
            """
            SELECT COUNT(*) AS n
            FROM weights w JOIN animals a ON a.id = w.animal_id
            WHERE a.is_deleted = 0
            """,
        )["n"]
        vaccinations_count = db.fetch_one(
            conn,
            """
            SELECT COUNT(*) AS n
            FROM vaccinations v JOIN animals a ON a.id = v.animal_id
            WHERE a.is_deleted = 0
            """,
        )["n"]
        herd_weights = db.fetch_all(
            conn,
            """
            SELECT w.animal_id, w.id, w.date, w.kg
            FROM weights w
            JOIN animals a ON a.id = w.animal_id
            WHERE a.is_deleted = 0 AND a.status = 'Activo'
            ORDER BY w.animal_id ASC, w.date ASC, w.id ASC
            """,
        )
        herd_summary = domain.calculate_herd_weight_summary(herd_weights)

        alert_rows = db.fetch_all(
            conn,
            """
            SELECT v.id, v.animal_id, v.date, v.product, v.next_due_date,
                   a.ear_tag, a.name AS animal_name
            FROM vaccinations v
            JOIN animals a ON a.id = v.animal_id
            WHERE a.is_deleted = 0 AND a.status = 'Activo'
            ORDER BY v.date DESC, v.id DESC
            """,
        )
        _, alerts = domain.calculate_reminders(alert_rows, today=today)
        counts = domain.reminder_counts(alerts)

        recent_weights = db.fetch_all(
            conn,
            """
            SELECT w.id, w.date, w.kg, w.operator, w.created_at,
                   a.id AS animal_id, a.ear_tag, a.name AS animal_name
            FROM weights w
            JOIN animals a ON a.id = w.animal_id
            WHERE a.is_deleted = 0
            ORDER BY w.date DESC, w.id DESC
            LIMIT 6
            """,
        )
        recent_vaccinations = db.fetch_all(
            conn,
            """
            SELECT v.id, v.date, v.product, v.dose, v.operator, v.created_at,
                   a.id AS animal_id, a.ear_tag, a.name AS animal_name
            FROM vaccinations v
            JOIN animals a ON a.id = v.animal_id
            WHERE a.is_deleted = 0
            ORDER BY v.date DESC, v.id DESC
            LIMIT 6
            """,
        )

        activity = []
        for row in recent_weights:
            activity.append(
                {
                    "type": "peso",
                    "date": row["date"],
                    "created_at": row["created_at"] or "",
                    "sort_id": row["id"],
                    "animal_id": row["animal_id"],
                    "ear_tag": row["ear_tag"],
                    "animal_name": row["animal_name"],
                    "title": "Pesaje registrado",
                    "detail": f"{domain.format_number(row['kg'], 1)} kg",
                    "operator": row["operator"],
                }
            )
        for row in recent_vaccinations:
            detail = row["product"]
            if row["dose"]:
                detail = f"{detail} · {row['dose']}"
            activity.append(
                {
                    "type": "vacunacion",
                    "date": row["date"],
                    "created_at": row["created_at"] or "",
                    "sort_id": row["id"],
                    "animal_id": row["animal_id"],
                    "ear_tag": row["ear_tag"],
                    "animal_name": row["animal_name"],
                    "title": "Vacunación aplicada",
                    "detail": detail,
                    "operator": row["operator"],
                }
            )
        activity.sort(
            key=lambda item: (item["date"], item["created_at"], item["sort_id"]),
            reverse=True,
        )
        activity = activity[:8]

        return render_template(
            "dashboard.html",
            active="dashboard",
            stats={
                "active": active_count,
                "total_animals": total_animals,
                "weights": weights_count,
                "vaccinations": vaccinations_count,
            },
            alerts=alerts,
            alert_counts=counts,
            activity=activity,
            herd_summary=herd_summary,
            low_stock_supplies=_low_stock_supplies(conn),
            upcoming_cuts=pasture.upcoming_cuts(conn, limit=6),
        )

    # ------------------------------------------------------------------
    # Animales
    # ------------------------------------------------------------------

    @app.get("/animales")
    def animals_list():
        conn = _request_db()
        q = domain.clean_line(request.args.get("q", ""), 100)
        estado = request.args.get("estado", "Activo")
        if estado not in domain.FILTROS_ESTADO:
            estado = "Activo"

        status_counts = {name: 0 for name in domain.ESTADOS}
        for row in db.fetch_all(
            conn,
            """
            SELECT status, COUNT(*) AS n
            FROM animals
            WHERE is_deleted = 0
            GROUP BY status
            """,
        ):
            if row["status"] in status_counts:
                status_counts[row["status"]] = row["n"]
        total_all = sum(status_counts.values())

        where = ["a.is_deleted = 0"]
        params: list = []
        if estado != "Todos":
            where.append("a.status = ?")
            params.append(estado)
        animals = db.fetch_all(
            conn,
            f"""
            SELECT a.*,
                   (SELECT w.kg FROM weights w
                    WHERE w.animal_id = a.id
                    ORDER BY w.date DESC, w.id DESC LIMIT 1) AS latest_weight,
                   (SELECT w.date FROM weights w
                    WHERE w.animal_id = a.id
                    ORDER BY w.date DESC, w.id DESC LIMIT 1) AS latest_weight_date,
                   (SELECT w.kg FROM weights w
                    WHERE w.animal_id = a.id
                    ORDER BY w.date ASC, w.id ASC LIMIT 1) AS first_weight,
                   (SELECT w.date FROM weights w
                    WHERE w.animal_id = a.id
                    ORDER BY w.date ASC, w.id ASC LIMIT 1) AS first_weight_date
            FROM animals a
            WHERE {' AND '.join(where)}
            ORDER BY a.id ASC
            """,
            params,
        )
        animals.sort(key=lambda animal: domain.animal_ear_tag_sort_key(animal.get("ear_tag")))
        if q:
            scored = []
            for animal in animals:
                score = domain.animal_search_score(animal, q)
                if score:
                    scored.append((score, animal))
            scored.sort(key=lambda item: item[0], reverse=True)
            animals = [animal for _, animal in scored]
        animals = animals[:1000]
        for animal in animals:
            animal["gain"] = domain.calculate_weight_gain(
                animal.get("first_weight"),
                animal.get("first_weight_date"),
                animal.get("latest_weight"),
                animal.get("latest_weight_date"),
            )

        template = (
            "_animals_results.html"
            if request.args.get("fragment") == "1"
            else "animals.html"
        )
        context = {
            "animals": animals,
            "estado": estado,
            "q": q,
            "status_counts": status_counts,
            "total_all": total_all,
        }
        if template == "animals.html":
            context["active"] = "animals"
        return render_template(template, **context)

    @app.route("/animales/nuevo", methods=["GET", "POST"])
    def animal_new():
        conn = _request_db()
        if request.method == "GET":
            form = {
                "ear_tag": "",
                "name": "",
                "sex": "",
                "breed": "",
                "birth_date": "",
                "entry_date": domain.format_date(date.today()),
                "lot": "",
                "status": "Activo",
                "notes": "",
            }
            return render_template(
                "animal_form.html", active="animals", mode="new", form=form, errors={}
            )

        data, errors = domain.validate_animal_form(request.form)
        if not errors:
            duplicate = db.fetch_one(
                conn,
                "SELECT id FROM animals WHERE is_deleted = 0 AND ear_tag = ?",
                (data["ear_tag"],),
            )
            if duplicate:
                errors["ear_tag"] = "Ya existe un animal activo con ese arete."
        if errors:
            return (
                render_template(
                    "animal_form.html", active="animals", mode="new", form=data, errors=errors
                ),
                422,
            )

        timestamp = domain.now_iso()
        try:
            new_id = db.execute_write(
                conn,
                """
                INSERT INTO animals
                    (ear_tag, name, sex, breed, birth_date, entry_date, lot,
                     status, notes, is_deleted, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    data["ear_tag"],
                    data["name"],
                    data["sex"],
                    data["breed"],
                    data["birth_date"] or None,
                    data["entry_date"] or None,
                    data["lot"],
                    data["status"],
                    data["notes"],
                    timestamp,
                    timestamp,
                ),
            )
        except INTEGRITY_ERRORS:
            conn.rollback()
            errors["ear_tag"] = "Ya existe un animal activo con ese arete."
            return (
                render_template(
                    "animal_form.html", active="animals", mode="new", form=data, errors=errors
                ),
                422,
            )

        if not new_id:
            found = db.fetch_one(
                conn,
                "SELECT id FROM animals WHERE is_deleted = 0 AND ear_tag = ?",
                (data["ear_tag"],),
            )
            new_id = found["id"] if found else None
        if not new_id:
            return redirect(url_for("animals_list"))
        return redirect(url_for("animal_detail", animal_id=new_id, ok="animal_creado"))

    @app.route("/animales/<int:animal_id>/editar", methods=["GET", "POST"])
    def animal_edit(animal_id: int):
        conn = _request_db()
        animal = _animal_or_404(conn, animal_id)

        if request.method == "GET":
            form = {
                "ear_tag": animal["ear_tag"],
                "name": animal["name"],
                "sex": animal["sex"],
                "breed": animal["breed"],
                "birth_date": domain.date_to_input(animal["birth_date"]),
                "entry_date": domain.date_to_input(animal.get("entry_date")),
                "lot": animal["lot"],
                "status": animal["status"],
                "notes": animal["notes"],
            }
            return render_template(
                "animal_form.html",
                active="animals",
                mode="edit",
                form=form,
                errors={},
                animal=animal,
            )

        data, errors = domain.validate_animal_form(request.form)
        if not errors:
            duplicate = db.fetch_one(
                conn,
                """
                SELECT id FROM animals
                WHERE is_deleted = 0 AND ear_tag = ? AND id <> ?
                """,
                (data["ear_tag"], animal_id),
            )
            if duplicate:
                errors["ear_tag"] = "Ya existe otro animal activo con ese arete."
        if errors:
            return (
                render_template(
                    "animal_form.html",
                    active="animals",
                    mode="edit",
                    form=data,
                    errors=errors,
                    animal=animal,
                ),
                422,
            )

        try:
            db.execute_write(
                conn,
                """
                UPDATE animals
                SET ear_tag = ?, name = ?, sex = ?, breed = ?, birth_date = ?,
                    entry_date = ?, lot = ?, status = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    data["ear_tag"],
                    data["name"],
                    data["sex"],
                    data["breed"],
                    data["birth_date"] or None,
                    data["entry_date"] or None,
                    data["lot"],
                    data["status"],
                    data["notes"],
                    domain.now_iso(),
                    animal_id,
                ),
            )
        except INTEGRITY_ERRORS:
            conn.rollback()
            errors["ear_tag"] = "Ya existe otro animal activo con ese arete."
            return (
                render_template(
                    "animal_form.html",
                    active="animals",
                    mode="edit",
                    form=data,
                    errors=errors,
                    animal=animal,
                ),
                422,
            )

        return redirect(url_for("animal_detail", animal_id=animal_id, ok="animal_actualizado"))

    @app.post("/animales/<int:animal_id>/eliminar")
    def animal_delete(animal_id: int):
        conn = _request_db()
        _animal_or_404(conn, animal_id)
        db.execute_write(
            conn,
            "UPDATE animals SET is_deleted = 1, updated_at = ? WHERE id = ?",
            (domain.now_iso(), animal_id),
        )
        return redirect(url_for("animals_list", estado="Todos", ok="animal_eliminado"))

    @app.get("/animales/<int:animal_id>")
    def animal_detail(animal_id: int):
        conn = _request_db()
        animal = _animal_or_404(conn, animal_id)
        context = _animal_detail_context(conn, animal)
        return render_template("animal_detail.html", **context)

    # ------------------------------------------------------------------
    # Pesajes
    # ------------------------------------------------------------------

    @app.get("/animales/<int:animal_id>/pesar")
    def weight_quick(animal_id: int):
        conn = _request_db()
        animal = _animal_or_404(conn, animal_id)
        saved_weight = None
        if request.args.get("ok") == "peso_creado":
            saved_id = request.args.get("pesado", type=int)
            if saved_id:
                saved_weight = db.fetch_one(
                    conn,
                    "SELECT * FROM weights WHERE id = ? AND animal_id = ?",
                    (saved_id, animal_id),
                )
        context = _quick_weight_context(conn, animal, saved_weight=saved_weight)
        return render_template("weight_quick.html", **context)

    @app.post("/animales/<int:animal_id>/pesar")
    def weight_quick_create(animal_id: int):
        conn = _request_db()
        animal = _animal_or_404(conn, animal_id)
        data, sanitation, errors, new_id = _store_new_weight(
            conn, animal_id, request.form, request.files
        )
        if errors:
            context = _quick_weight_context(
                conn,
                animal,
                form={**data, "photo_url": ""},
                sanitation_form=sanitation,
                errors=errors,
            )
            return render_template("weight_quick.html", **context), 422
        return redirect(
            url_for("weight_quick", animal_id=animal_id, ok="peso_creado", pesado=new_id)
        )

    @app.post("/animales/<int:animal_id>/pesos")
    def weight_create(animal_id: int):
        conn = _request_db()
        animal = _animal_or_404(conn, animal_id)
        data, sanitation, errors, _ = _store_new_weight(
            conn, animal_id, request.form, request.files
        )
        if errors:
            form = {**data, "photo_url": ""}
            context = _quick_weight_context(
                conn,
                animal,
                form=form,
                sanitation_form=sanitation,
                errors=errors,
            )
            return render_template("weight_quick.html", **context), 422
        return redirect(
            url_for("animal_detail", animal_id=animal_id, ok="peso_creado") + "#pesos"
        )

    @app.route("/pesos/<int:weight_id>/editar", methods=["GET", "POST"])
    def weight_edit(weight_id: int):
        conn = _request_db()
        weight = _weight_or_404(conn, weight_id)
        animal_ref = {
            "id": weight["animal_id"],
            "ear_tag": weight["ear_tag"],
            "name": weight["animal_name"],
        }
        existing_sanitation = db.fetch_one(
            conn,
            "SELECT * FROM weight_sanitation WHERE weight_id = ?",
            (weight_id,),
        )

        medicine_supplies = _medicine_supplies(conn)
        catalog = _dose_catalog_payload(conn)

        if request.method == "GET":
            form = {
                "date": weight["date"],
                "kg": weight["kg"],
                "operator": weight["operator"],
                "notes": weight["notes"],
                "photo_url": weight.get("photo_url") or "",
            }
            return render_template(
                "weight_form.html",
                active="animals",
                weight=weight,
                animal=animal_ref,
                form=form,
                sanitation_form=_sanitation_form_from_row(
                    existing_sanitation, _weight_vaccinations(conn, weight_id)
                ),
                medicine_supplies=medicine_supplies,
                dose_catalog=catalog,
                errors={},
            )

        data, errors = domain.validate_weight_form(request.form)
        weight_date = None
        if "date" not in errors and data["date"]:
            weight_date = domain.parse_date(data["date"])
        sanitation, san_errors = domain.validate_sanitation_form(
            request.form, weight_date=weight_date
        )
        sanitation, medicine_errors = _canonicalize_sanitation(conn, sanitation)
        san_errors.update(medicine_errors)
        errors.update(san_errors)
        photo = None
        if not errors:
            try:
                photo = storage.read_photo(request.files.get("photo"))
            except storage.PhotoError as exc:
                errors["photo"] = str(exc)
        if not errors:
            duplicate = db.fetch_one(
                conn,
                "SELECT id FROM weights WHERE animal_id = ? AND date = ? AND id <> ?",
                (weight["animal_id"], data["date"], weight_id),
            )
            if duplicate:
                errors["date"] = "Ya existe otro pesaje para ese animal en esa fecha."
        if errors:
            weight_view = {**weight, **data, "id": weight_id}
            return (
                render_template(
                    "weight_form.html",
                    active="animals",
                    weight=weight_view,
                    animal=animal_ref,
                    form={**data, "photo_url": weight.get("photo_url") or ""},
                    sanitation_form=sanitation,
                    medicine_supplies=medicine_supplies,
                    dose_catalog=catalog,
                    errors=errors,
                ),
                422,
            )

        old_photo = weight.get("photo_url") or ""
        new_photo = old_photo
        uploaded_url = ""
        if photo is not None:
            try:
                uploaded_url = storage.save_photo(photo, weight["animal_id"])
            except storage.StorageError as exc:
                errors["photo"] = str(exc)
            else:
                new_photo = uploaded_url
        elif request.form.get("remove_photo"):
            new_photo = ""

        if errors:
            weight_view = {**weight, **data, "id": weight_id}
            return (
                render_template(
                    "weight_form.html",
                    active="animals",
                    weight=weight_view,
                    animal=animal_ref,
                    form={**data, "photo_url": old_photo},
                    sanitation_form=sanitation,
                    medicine_supplies=medicine_supplies,
                    dose_catalog=catalog,
                    errors=errors,
                ),
                422,
            )

        timestamp = domain.now_iso()
        try:
            db.execute_write(
                conn,
                """
                UPDATE weights
                SET date = ?, kg = ?, operator = ?, notes = ?, photo_url = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    data["date"],
                    data["kg"],
                    data["operator"],
                    data["notes"],
                    new_photo,
                    timestamp,
                    weight_id,
                ),
            )
        except INTEGRITY_ERRORS:
            conn.rollback()
            if uploaded_url:
                storage.delete_photo(uploaded_url)
            errors["date"] = "Ya existe otro pesaje para ese animal en esa fecha."
            weight_view = {**weight, **data, "id": weight_id}
            return (
                render_template(
                    "weight_form.html",
                    active="animals",
                    weight=weight_view,
                    animal=animal_ref,
                    form={**data, "photo_url": old_photo},
                    sanitation_form=sanitation,
                    medicine_supplies=medicine_supplies,
                    dose_catalog=catalog,
                    errors=errors,
                ),
                422,
            )

        _sync_sanitation(
            conn,
            weight["animal_id"],
            weight_id,
            data["date"],
            data["operator"],
            sanitation,
            timestamp,
            existing_row=existing_sanitation,
        )
        _sync_vaccination_movements(conn)
        if old_photo and old_photo != new_photo:
            storage.delete_photo(old_photo)
        return redirect(
            url_for("animal_detail", animal_id=weight["animal_id"], ok="peso_actualizado")
            + "#pesos"
        )

    @app.post("/pesos/<int:weight_id>/eliminar")
    def weight_delete(weight_id: int):
        conn = _request_db()
        weight = _weight_or_404(conn, weight_id)
        sanitation = db.fetch_one(
            conn,
            "SELECT * FROM weight_sanitation WHERE weight_id = ?",
            (weight_id,),
        )
        db.execute_write(
            conn,
            "DELETE FROM vaccinations WHERE animal_id = ? AND weight_id = ?",
            (weight["animal_id"], weight_id),
        )
        if sanitation and sanitation.get("vaccination_id"):
            db.execute_write(
                conn,
                "DELETE FROM vaccinations WHERE id = ? AND animal_id = ?",
                (sanitation["vaccination_id"], weight["animal_id"]),
            )
        db.execute_write(
            conn, "DELETE FROM weight_sanitation WHERE weight_id = ?", (weight_id,)
        )
        db.execute_write(conn, "DELETE FROM weights WHERE id = ?", (weight_id,))
        _sync_vaccination_movements(conn)
        if weight.get("photo_url"):
            storage.delete_photo(weight["photo_url"])
        return redirect(
            url_for("animal_detail", animal_id=weight["animal_id"], ok="peso_eliminado")
            + "#pesos"
        )

    # ------------------------------------------------------------------
    # Vacunaciones
    # ------------------------------------------------------------------

    @app.route("/animales/<int:animal_id>/vacunar", methods=["GET", "POST"])
    def vaccination_quick(animal_id: int):
        conn = _request_db()
        animal = _animal_or_404(conn, animal_id)
        if request.method == "POST":
            data, errors, new_ids = _store_new_vaccinations(
                conn, animal_id, request.form
            )
            if errors:
                context = _quick_vaccination_context(
                    conn,
                    animal,
                    form={
                        "date": data["date"],
                        "operator": data["operator"],
                        "notes": data["notes"],
                    },
                    rows=data["rows"],
                    errors=errors,
                )
                return render_template("vaccination_quick.html", **context), 422
            ok_key = (
                "vacunaciones_creadas"
                if len(new_ids) > 1
                else "vacunacion_creada"
            )
            return redirect(
                url_for("animal_detail", animal_id=animal_id, ok=ok_key)
                + "#sanidad"
            )
        context = _quick_vaccination_context(conn, animal)
        return render_template("vaccination_quick.html", **context)

    @app.post("/animales/<int:animal_id>/vacunaciones")
    def vaccination_create(animal_id: int):
        conn = _request_db()
        animal = _animal_or_404(conn, animal_id)
        data, errors = domain.validate_vaccination_form(request.form)
        data, medicine_product_valid = _canonicalize_vaccination(conn, data)
        if data["product"] and not medicine_product_valid:
            errors["product"] = "Elige un insumo existente de categoría Medicina."
        if not errors:
            timestamp = domain.now_iso()
            db.execute_write(
                conn,
                """
                INSERT INTO vaccinations
                    (animal_id, date, product, dose, vaccine_lot, operator,
                     next_due_date, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    animal_id,
                    data["date"],
                    data["product"],
                    data["dose"],
                    data["vaccine_lot"],
                    data["operator"],
                    data["next_due_date"],
                    data["notes"],
                    timestamp,
                    timestamp,
                ),
            )
            _sync_vaccination_movements(conn)
        if errors:
            row = {
                "product": data["product"],
                "dose": data["dose"],
                "lot": data["vaccine_lot"],
                "next_due_date": data["next_due_date"],
                "next_due_error": bool(errors.get("next_due_date")),
                "errors": {},
            }
            if errors.get("product"):
                row["errors"]["product"] = errors["product"]
            if errors.get("next_due_date"):
                row["errors"]["next_due"] = errors["next_due_date"]
            context = _quick_vaccination_context(
                conn,
                animal,
                form={
                    "date": data["date"],
                    "operator": data["operator"],
                    "notes": data["notes"],
                },
                rows=[row],
                errors=errors,
            )
            return render_template("vaccination_quick.html", **context), 422
        return redirect(
            url_for("animal_detail", animal_id=animal_id, ok="vacunacion_creada")
            + "#sanidad"
        )

    @app.route("/vacunaciones/<int:vaccination_id>/editar", methods=["GET", "POST"])
    def vaccination_edit(vaccination_id: int):
        conn = _request_db()
        vaccination = _vaccination_or_404(conn, vaccination_id)
        animal_ref = {
            "id": vaccination["animal_id"],
            "ear_tag": vaccination["ear_tag"],
            "name": vaccination["animal_name"],
        }

        medicine_supplies = _medicine_supplies(conn)
        catalog = _dose_catalog_payload(conn)
        latest_weight = db.fetch_one(
            conn,
            """
            SELECT kg FROM weights
            WHERE animal_id = ?
            ORDER BY date DESC, id DESC
            LIMIT 1
            """,
            (vaccination["animal_id"],),
        )
        dose_weight_kg = latest_weight["kg"] if latest_weight else ""
        if request.method == "GET":
            form = {
                "date": vaccination["date"],
                "product": vaccination["product"],
                "dose": vaccination["dose"],
                "vaccine_lot": vaccination["vaccine_lot"],
                "operator": vaccination["operator"],
                "next_due_date": vaccination["next_due_date"] or "",
                "notes": vaccination["notes"],
            }
            return render_template(
                "vaccination_form.html",
                active="animals",
                vaccination=vaccination,
                animal=animal_ref,
                form=form,
                errors={},
                medicine_supplies=medicine_supplies,
                dose_catalog=catalog,
                dose_weight_kg=dose_weight_kg,
            )

        data, errors = domain.validate_vaccination_form(request.form)
        data, medicine_product_valid = _canonicalize_vaccination(conn, data)
        if data["product"] and not medicine_product_valid:
            errors["product"] = "Elige un insumo existente de categoría Medicina."
        if errors:
            vaccination_view = {**vaccination, **data, "id": vaccination_id}
            return (
                render_template(
                    "vaccination_form.html",
                    active="animals",
                    vaccination=vaccination_view,
                    animal=animal_ref,
                    form=data,
                    errors=errors,
                    medicine_supplies=medicine_supplies,
                    dose_catalog=catalog,
                    dose_weight_kg=dose_weight_kg,
                ),
                422,
            )

        timestamp = domain.now_iso()
        db.execute_write(
            conn,
            """
            UPDATE vaccinations
            SET date = ?, product = ?, dose = ?, vaccine_lot = ?, operator = ?,
                next_due_date = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                data["date"],
                data["product"],
                data["dose"],
                data["vaccine_lot"],
                data["operator"],
                data["next_due_date"],
                data["notes"],
                timestamp,
                vaccination_id,
            ),
        )
        _sync_vaccination_movements(conn)
        if vaccination.get("weight_id"):
            _refresh_sanitation_vaccine_summary(
                conn, vaccination["weight_id"], timestamp
            )
        elif db.fetch_one(
            conn,
            "SELECT id FROM weight_sanitation WHERE vaccination_id = ?",
            (vaccination_id,),
        ):
            db.execute_write(
                conn,
                """
                UPDATE weight_sanitation
                SET vaccinated = 1, vaccine_product = ?, vaccine_dose = ?,
                    vaccine_lot = ?, vaccine_next_due_date = ?, updated_at = ?
                WHERE vaccination_id = ?
                """,
                (
                    data["product"] or "Vacunación",
                    data["dose"],
                    data["vaccine_lot"],
                    data["next_due_date"],
                    timestamp,
                    vaccination_id,
                ),
            )
        return redirect(
            url_for(
                "animal_detail", animal_id=vaccination["animal_id"], ok="vacunacion_actualizada"
            )
            + "#sanidad"
        )

    @app.post("/vacunaciones/<int:vaccination_id>/eliminar")
    def vaccination_delete(vaccination_id: int):
        conn = _request_db()
        vaccination = _vaccination_or_404(conn, vaccination_id)
        linked_rows = []
        seen_ids: set[int] = set()
        if vaccination.get("weight_id"):
            row = db.fetch_one(
                conn,
                "SELECT * FROM weight_sanitation WHERE weight_id = ?",
                (vaccination["weight_id"],),
            )
            if row:
                linked_rows.append(row)
                seen_ids.add(row["id"])
        for row in db.fetch_all(
            conn,
            "SELECT * FROM weight_sanitation WHERE vaccination_id = ?",
            (vaccination_id,),
        ):
            if row["id"] not in seen_ids:
                linked_rows.append(row)
                seen_ids.add(row["id"])
        db.execute_write(
            conn, "DELETE FROM vaccinations WHERE id = ?", (vaccination_id,)
        )
        _sync_vaccination_movements(conn)
        timestamp = domain.now_iso()
        for row in linked_rows:
            weight_ref = row.get("weight_id")
            if weight_ref and db.fetch_one(
                conn,
                "SELECT id FROM vaccinations WHERE weight_id = ? LIMIT 1",
                (weight_ref,),
            ):
                _refresh_sanitation_vaccine_summary(conn, weight_ref, timestamp)
            elif row["grub_removal"] or row["fly_bath"]:
                db.execute_write(
                    conn,
                    """
                    UPDATE weight_sanitation
                    SET vaccination_id = NULL, vaccinated = 0,
                        vaccine_product = '', vaccine_dose = '', vaccine_lot = '',
                        vaccine_next_due_date = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (timestamp, row["id"]),
                )
            else:
                db.execute_write(
                    conn,
                    "DELETE FROM weight_sanitation WHERE id = ?",
                    (row["id"],),
                )
        return redirect(
            url_for(
                "animal_detail", animal_id=vaccination["animal_id"], ok="vacunacion_eliminada"
            )
            + "#sanidad"
        )

    # ------------------------------------------------------------------
    # Editor de dosis por insumo
    # ------------------------------------------------------------------

    def _dose_page(conn, **overrides):
        supplies = db.fetch_all(
            conn,
            """SELECT * FROM supplies
               WHERE category = 'Medicina' AND unit IN ('ml', 'L')
                 AND formula_type <> 'none'
               ORDER BY name COLLATE NOCASE ASC""",
        )
        supplies_without_dose = db.fetch_all(
            conn,
            """SELECT id, name, category, unit FROM supplies
               WHERE category = 'Medicina' AND unit IN ('ml', 'L')
                 AND formula_type = 'none'
               ORDER BY name COLLATE NOCASE ASC""",
        )
        for supply in supplies:
            supply["description"] = domain.describe_product_formula(supply)
            supply["dose_form"] = {
                "formula_type": supply.get("formula_type") or "none",
                "dose_ml": domain.format_ml_number(supply.get("dose_ml")),
                "per_kg": domain.format_ml_number(supply.get("per_kg")),
                "options": supply.get("options") or "",
                "rounding": supply.get("rounding") or "integer",
            }
        context = {
            "active": "dosis",
            "supplies": supplies,
            "supplies_without_dose": supplies_without_dose,
            "edit_id": None,
            "errors": {},
            "new_errors": {},
            "new_form": {
                "supply_id": "",
                "formula_type": "linear",
                "dose_ml": "",
                "per_kg": "",
                "options": "",
                "rounding": "integer",
            },
        }
        context.update(overrides)
        return render_template("doses.html", **context)

    @app.get("/dosis")
    def doses():
        return _dose_page(_request_db())

    @app.post("/dosis/nueva")
    def dose_new():
        conn = _request_db()
        supply_id = request.form.get("supply_id", type=int)
        supply = db.fetch_one(conn, "SELECT * FROM supplies WHERE id = ?", (supply_id,)) if supply_id else None
        data, errors = domain.validate_formula_fields(request.form)
        if supply is None or supply.get("category") != "Medicina" or supply.get("unit") not in ("ml", "L"):
            errors["supply_id"] = "Selecciona un insumo de Medicina con unidad ml o L."
        elif supply.get("formula_type") != "none":
            errors["supply_id"] = "Ese insumo ya tiene una fórmula de dosis."
        if data["formula_type"] == "none":
            errors["formula_type"] = "Elige una fórmula proporcional o de opciones fijas."
        form = {
            **data,
            "supply_id": str(supply_id or ""),
            "dose_ml": domain.format_ml_number(data["dose_ml"]),
            "per_kg": domain.format_ml_number(data["per_kg"]),
        }
        if errors:
            return _dose_page(conn, new_form=form, new_errors=errors), 422
        timestamp = domain.now_iso()
        db.execute_write(
            conn,
            """UPDATE supplies SET formula_type = ?, dose_ml = ?, per_kg = ?,
               options = ?, rounding = ?, updated_at = ? WHERE id = ?""",
            (data["formula_type"], data["dose_ml"], data["per_kg"], data["options"], data["rounding"], timestamp, supply_id),
        )
        return redirect(url_for("doses", ok="dosis_actualizada") + f"#insumo-{supply_id}")

    @app.post("/dosis/<int:supply_id>")
    def dose_edit(supply_id: int):
        conn = _request_db()
        supply = _supply_or_404(conn, supply_id)
        if supply.get("category") != "Medicina" or supply.get("unit") not in ("ml", "L"):
            abort(400)
        data, errors = domain.validate_formula_fields(request.form)
        if errors:
            form = {
                "formula_type": data["formula_type"],
                "dose_ml": domain.format_ml_number(data["dose_ml"]),
                "per_kg": domain.format_ml_number(data["per_kg"]),
                "options": data["options"],
                "rounding": data["rounding"],
            }
            return _dose_page(conn, edit_id=supply_id, edit_form=form, errors=errors), 422
        db.execute_write(
            conn,
            """UPDATE supplies SET formula_type = ?, dose_ml = ?, per_kg = ?,
               options = ?, rounding = ?, updated_at = ? WHERE id = ?""",
            (data["formula_type"], data["dose_ml"], data["per_kg"], data["options"], data["rounding"], domain.now_iso(), supply_id),
        )
        return redirect(url_for("doses", ok="dosis_actualizada") + f"#insumo-{supply_id}")

    # ------------------------------------------------------------------
    # Insumos
    # ------------------------------------------------------------------

    def _insumo_detail_context(conn, supply: dict, **overrides) -> dict:
        supply["formula_description"] = domain.describe_product_formula(supply)
        movements = _supply_movements(conn, supply["id"])
        snapshot = domain.calculate_supply_stock(movements)
        snapshot["status"] = domain.supply_status(
            snapshot["stock"], supply.get("min_stock")
        )
        snapshot["movements_count"] = len(movements)
        today = date.today()
        default_start = today.replace(day=1).isoformat()
        default_end = today.isoformat()
        start_raw = domain.clean_line(request.args.get("desde"), 20)
        end_raw = domain.clean_line(request.args.get("hasta"), 20)
        start_date = domain.parse_input_date(start_raw)
        end_date = domain.parse_input_date(end_raw)
        start_iso = start_date.isoformat() if start_date else default_start
        end_iso = end_date.isoformat() if end_date else default_end
        period_quantity = domain.calculate_supply_consumption(
            movements, start_iso, end_iso
        )
        period_cost = (
            period_quantity * snapshot["avg_cost"]
            if snapshot.get("avg_cost") is not None
            else None
        )
        context = {
            "active": "insumos",
            "supply": supply,
            "snapshot": snapshot,
            "movements": movements,
            "presentations": db.fetch_all(
                conn,
                "SELECT * FROM supply_presentations WHERE supply_id = ? ORDER BY name COLLATE NOCASE ASC",
                (supply["id"],),
            ),
            "period_start": start_iso,
            "period_end": end_iso,
            "period_quantity": period_quantity,
            "period_cost": period_cost,
            "movement_form": {
                "date": today.isoformat(),
                "quantity": "",
                "notes": "",
                "allow_negative": False,
            },
            "movement_errors": {},
            "adjust_form": {"date": today.isoformat(), "counted_stock": "", "notes": ""},
            "adjust_errors": {},
            "presentation_form": {"name": "", "factor": ""},
            "presentation_errors": {},
        }
        context.update(overrides)
        return context

    def _supply_form_page(conn, **overrides):
        context = {
            "active": "insumos",
            "mode": "new",
            "supply": None,
            "form": _supply_form_defaults(),
            "errors": {},
            "history": None,
            "categories": domain.SUPPLY_CATEGORIES,
            "units": domain.SUPPLY_UNITS,
        }
        context.update(overrides)
        return render_template("insumo_form.html", **context)

    @app.get("/insumos")
    def insumos():
        conn = _request_db()
        q = domain.clean_line(request.args.get("q", ""), 100)
        categoria = domain.clean_line(request.args.get("categoria", ""), 20)
        if categoria and categoria not in domain.SUPPLY_CATEGORIES:
            categoria = ""
        supplies = _supplies_overview(conn, q, categoria)
        recent_purchases = db.fetch_all(
            conn,
            """
            SELECT p.*, (SELECT COUNT(*) FROM purchase_items i WHERE i.purchase_id = p.id) AS item_count
            FROM purchases p
            ORDER BY p.date DESC, p.id DESC
            LIMIT 5
            """,
        )
        return render_template(
            "insumos.html",
            active="insumos",
            supplies=supplies,
            categories=domain.SUPPLY_CATEGORIES,
            q=q,
            categoria=categoria,
            recent_purchases=recent_purchases,
        )

    @app.route("/insumos/nuevo", methods=["GET", "POST"])
    def insumo_new():
        conn = _request_db()
        if request.method == "GET":
            return _supply_form_page(conn, form=_supply_form_defaults())
        data, errors = domain.validate_supply_form(request.form)
        errors.update(_supply_conflicts(conn, data["name"]))
        history = (
            _supply_history_consumption(conn, data["name"], data["unit"])
            if data["category"] == "Medicina" and data["unit"] in ("ml", "L")
            else {"total": 0.0, "count": 0, "earliest_date": "", "rows": []}
        )
        if history["total"] > 0:
            initial = data.get("initial_quantity")
            if initial is None:
                errors["initial_quantity"] = (
                    "Indica el stock inicial: hay "
                    f"{domain.format_quantity(history['total'])} {data['unit']} "
                    f"consumidos en {history['count']} vacunación(es) registradas."
                )
            elif initial < history["total"]:
                errors["initial_quantity"] = (
                    "El consumo histórico de vacunaciones es "
                    f"{domain.format_quantity(history['total'])} {data['unit']}; "
                    "el stock inicial debe ser al menos esa cantidad."
                )
            earliest = domain.parse_date(history["earliest_date"])
            if earliest and data.get("initial_quantity") and data.get("initial_date") and data["initial_date"] > earliest.isoformat():
                errors["initial_date"] = (
                    "Debe ser anterior o igual a la primera vacunación histórica ("
                    f"{domain.format_date(earliest.isoformat())})."
                )
        if errors:
            return _supply_form_page(conn, form=data, errors=errors, history=history), 422
        timestamp = domain.now_iso()
        supply_id = db.execute_write(
            conn,
            """INSERT INTO supplies
               (name, category, unit, min_stock, formula_type, dose_ml, per_kg,
                options, rounding, notes, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (data["name"], data["category"], data["unit"], data["min_stock"],
             data["formula_type"], data["dose_ml"], data["per_kg"], data["options"],
             data["rounding"], data["notes"], timestamp, timestamp),
        )
        if data.get("initial_quantity") and data["initial_quantity"] > 0:
            unit_cost = data.get("initial_unit_cost")
            total_cost = round(data["initial_quantity"] * unit_cost, 4) if unit_cost is not None else None
            db.execute_write(
                conn,
                """INSERT INTO supply_movements
                   (supply_id, date, kind, quantity, unit_cost, total_cost,
                    source_type, notes, created_at, updated_at)
                   VALUES (?, ?, 'apertura', ?, ?, ?, 'apertura', 'Stock inicial', ?, ?)""",
                (supply_id, data["initial_date"], data["initial_quantity"], unit_cost,
                 total_cost, timestamp, timestamp),
            )
        _sync_vaccination_movements(conn)
        return redirect(url_for("insumo_detail", supply_id=supply_id, ok="insumo_creado"))

    @app.route("/insumos/<int:supply_id>/editar", methods=["GET", "POST"])
    def insumo_edit(supply_id: int):
        conn = _request_db()
        supply = _supply_or_404(conn, supply_id)
        snapshot = _supply_snapshot(conn, supply)
        if request.method == "GET":
            return _supply_form_page(
                conn, mode="edit", supply=supply,
                form=_supply_form_from_row(supply), snapshot=snapshot,
            )
        data, errors = domain.validate_supply_form(request.form)
        errors.update(_supply_conflicts(conn, data["name"], current_id=supply_id))
        movements_count = snapshot["movements_count"]
        if data["unit"] != supply["unit"] and movements_count:
            errors["unit"] = "No puedes cambiar la unidad base de un insumo con movimientos registrados."
        if errors:
            return _supply_form_page(
                conn, mode="edit", supply=supply, form=data, errors=errors, snapshot=snapshot
            ), 422
        timestamp = domain.now_iso()
        db.execute_write(
            conn,
            """UPDATE supplies
               SET name = ?, category = ?, unit = ?, min_stock = ?, formula_type = ?,
                   dose_ml = ?, per_kg = ?, options = ?, rounding = ?, notes = ?, updated_at = ?
               WHERE id = ?""",
            (data["name"], data["category"], data["unit"], data["min_stock"],
             data["formula_type"], data["dose_ml"], data["per_kg"], data["options"],
             data["rounding"], data["notes"], timestamp, supply_id),
        )
        if domain.normalize_product_key(supply["name"]) != domain.normalize_product_key(data["name"]):
            old_key = domain.normalize_product_key(supply["name"])
            for table, column in (("vaccinations", "product"), ("weight_sanitation", "vaccine_product")):
                rows = db.fetch_all(conn, f"SELECT DISTINCT {column} AS value FROM {table} WHERE TRIM({column}) <> ''")
                for row in rows:
                    raw = row.get("value")
                    if domain.normalize_product_key(raw) == old_key:
                        db.execute_write(conn, f"UPDATE {table} SET {column} = ?, updated_at = ? WHERE {column} = ?", (data["name"], timestamp, raw))
        _canonicalize_stored_products(conn, timestamp)
        _sync_vaccination_movements(conn)
        return redirect(url_for("insumo_detail", supply_id=supply_id, ok="insumo_actualizado"))

    @app.post("/insumos/<int:supply_id>/eliminar")
    def insumo_delete(supply_id: int):
        conn = _request_db()
        _supply_or_404(conn, supply_id)
        movements = db.fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM supply_movements WHERE supply_id = ?",
            (supply_id,),
        )["n"]
        items = db.fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM purchase_items WHERE supply_id = ?",
            (supply_id,),
        )["n"]
        if movements or items:
            return redirect(
                url_for("insumo_detail", supply_id=supply_id, error="insumo_con_movimientos")
            )
        db.execute_write(
            conn, "DELETE FROM supply_presentations WHERE supply_id = ?", (supply_id,)
        )
        db.execute_write(conn, "DELETE FROM supplies WHERE id = ?", (supply_id,))
        return redirect(url_for("insumos", ok="insumo_eliminado"))

    @app.get("/insumos/<int:supply_id>")
    def insumo_detail(supply_id: int):
        conn = _request_db()
        supply = _supply_or_404(conn, supply_id)
        context = _insumo_detail_context(conn, supply)
        return render_template("insumo_detail.html", **context)

    @app.post("/insumos/<int:supply_id>/salidas")
    def insumo_salida_create(supply_id: int):
        conn = _request_db()
        supply = _supply_or_404(conn, supply_id)
        data, errors = domain.validate_manual_movement_form(request.form)
        allow_negative = bool(request.form.get("allow_negative"))
        if not errors:
            current = _supply_stock_now(conn, supply_id)
            projected = round(current - data["quantity"], 4)
            if projected < -1e-6 and not allow_negative:
                errors["quantity"] = (
                    f"La salida supera el stock actual ({domain.format_quantity(current)} "
                    f"{supply['unit']}) y dejaría {domain.format_quantity(projected)} "
                    f"{supply['unit']}. Marca la casilla para confirmar stock negativo."
                )
        if errors:
            context = _insumo_detail_context(
                conn,
                supply,
                movement_form={
                    "date": domain.clean_line(request.form.get("date"), 20),
                    "quantity": domain.clean_line(request.form.get("quantity"), 30),
                    "notes": domain.clean_line(request.form.get("notes"), 500),
                    "allow_negative": allow_negative,
                },
                movement_errors=errors,
            )
            return render_template("insumo_detail.html", **context), 422
        timestamp = domain.now_iso()
        db.execute_write(
            conn,
            """
            INSERT INTO supply_movements
                (supply_id, date, kind, quantity, source_type, notes,
                 created_at, updated_at)
            VALUES (?, ?, 'salida', ?, 'manual', ?, ?, ?)
            """,
            (
                supply_id,
                data["date"],
                -data["quantity"],
                data["notes"] or "Salida manual",
                timestamp,
                timestamp,
            ),
        )
        return redirect(
            url_for("insumo_detail", supply_id=supply_id, ok="movimiento_creado")
            + "#movimientos"
        )

    @app.post("/insumos/<int:supply_id>/ajustes")
    def insumo_ajuste_create(supply_id: int):
        conn = _request_db()
        supply = _supply_or_404(conn, supply_id)
        data, errors = domain.validate_manual_movement_form(
            {**request.form, "quantity": request.form.get("counted_stock", "")},
            need_quantity=False,
        )
        counted = domain.parse_supply_number(
            request.form.get("counted_stock"), allow_zero=True
        )
        if counted is None:
            errors["counted_stock"] = "Indica el stock contado (mayor o igual que 0)."
        if errors:
            context = _insumo_detail_context(
                conn,
                supply,
                adjust_form={
                    "date": domain.clean_line(request.form.get("date"), 20),
                    "counted_stock": domain.clean_line(request.form.get("counted_stock"), 30),
                    "notes": domain.clean_line(request.form.get("notes"), 500),
                },
                adjust_errors=errors,
            )
            return render_template("insumo_detail.html", **context), 422
        movements = _supply_movements(conn, supply_id)
        current = domain.calculate_supply_stock(movements)["stock"]
        delta = round(counted - current, 4)
        if abs(delta) < 1e-9:
            context = _insumo_detail_context(
                conn,
                supply,
                adjust_form={
                    "date": data["date"],
                    "counted_stock": domain.clean_line(request.form.get("counted_stock"), 30),
                    "notes": data["notes"],
                },
                adjust_errors={
                    "counted_stock": f"El stock contado coincide con el actual ({domain.format_quantity(current)} {supply['unit']})."
                },
            )
            return render_template("insumo_detail.html", **context), 422
        timestamp = domain.now_iso()
        notes = data["notes"] or (
            f"Ajuste a stock contado: {domain.format_quantity(counted)} {supply['unit']}"
        )
        db.execute_write(
            conn,
            """
            INSERT INTO supply_movements
                (supply_id, date, kind, quantity, source_type, notes,
                 created_at, updated_at)
            VALUES (?, ?, 'ajuste', ?, 'manual', ?, ?, ?)
            """,
            (supply_id, data["date"], delta, notes, timestamp, timestamp),
        )
        return redirect(
            url_for("insumo_detail", supply_id=supply_id, ok="movimiento_creado")
            + "#movimientos"
        )

    @app.post("/insumos/<int:supply_id>/presentaciones")
    def insumo_presentation_create(supply_id: int):
        conn = _request_db()
        supply = _supply_or_404(conn, supply_id)
        data, errors = domain.validate_presentation_form(request.form)
        if not errors:
            key = domain.normalize_product_key(data["name"])
            for row in db.fetch_all(
                conn,
                "SELECT name FROM supply_presentations WHERE supply_id = ?",
                (supply_id,),
            ):
                if domain.normalize_product_key(row["name"]) == key:
                    errors["name"] = "Ya existe una presentación con ese nombre."
                    break
        if errors:
            context = _insumo_detail_context(
                conn,
                supply,
                presentation_form={
                    "name": domain.clean_line(request.form.get("name"), 80),
                    "factor": domain.clean_line(request.form.get("factor"), 30),
                },
                presentation_errors=errors,
            )
            return render_template("insumo_detail.html", **context), 422
        timestamp = domain.now_iso()
        db.execute_write(
            conn,
            """
            INSERT INTO supply_presentations
                (supply_id, name, factor, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (supply_id, data["name"], data["factor"], timestamp, timestamp),
        )
        return redirect(
            url_for("insumo_detail", supply_id=supply_id, ok="presentacion_creada")
            + "#presentaciones"
        )

    @app.post("/insumos/presentaciones/<int:presentation_id>/eliminar")
    def insumo_presentation_delete(presentation_id: int):
        conn = _request_db()
        presentation = db.fetch_one(
            conn,
            "SELECT * FROM supply_presentations WHERE id = ?",
            (presentation_id,),
        )
        if presentation is None:
            abort(404)
        db.execute_write(
            conn,
            "UPDATE purchase_items SET presentation_id = NULL WHERE presentation_id = ?",
            (presentation_id,),
        )
        db.execute_write(
            conn,
            "DELETE FROM supply_presentations WHERE id = ?",
            (presentation_id,),
        )
        return redirect(
            url_for(
                "insumo_detail",
                supply_id=presentation["supply_id"],
                ok="presentacion_eliminada",
            )
            + "#presentaciones"
        )

    @app.post("/insumos/movimientos/<int:movement_id>/eliminar")
    def insumo_movement_delete(movement_id: int):
        conn = _request_db()
        movement = db.fetch_one(
            conn, "SELECT * FROM supply_movements WHERE id = ?", (movement_id,)
        )
        if movement is None:
            abort(404)
        if movement["source_type"] != "manual" or movement["kind"] not in (
            "salida",
            "ajuste",
        ):
            return redirect(
                url_for(
                    "insumo_detail",
                    supply_id=movement["supply_id"],
                    error="movimiento_protegido",
                )
            )
        db.execute_write(
            conn, "DELETE FROM supply_movements WHERE id = ?", (movement_id,)
        )
        return redirect(
            url_for(
                "insumo_detail",
                supply_id=movement["supply_id"],
                ok="movimiento_eliminado",
            )
            + "#movimientos"
        )

    # ------------------------------------------------------------------
    # Compras de insumos (facturas con varias líneas)
    # ------------------------------------------------------------------

    @app.get("/insumos/compras")
    def compras():
        conn = _request_db()
        purchases = db.fetch_all(
            conn,
            """
            SELECT p.*,
                   (SELECT COUNT(*) FROM purchase_items i WHERE i.purchase_id = p.id) AS item_count
            FROM purchases p
            ORDER BY p.date DESC, p.id DESC
            """,
        )
        return render_template("compras.html", active="insumos", purchases=purchases)

    @app.route("/insumos/compras/nueva", methods=["GET", "POST"])
    def purchase_new():
        conn = _request_db()
        if request.method == "GET":
            lines = None
            supply_id = request.args.get("insumo", type=int)
            if supply_id:
                supply = db.fetch_one(
                    conn, "SELECT * FROM supplies WHERE id = ?", (supply_id,)
                )
                if supply is not None:
                    line = _default_purchase_line()
                    line["supply_id"] = supply["id"]
                    line["supply_name"] = supply["name"]
                    line["supply_unit"] = supply["unit"]
                    lines = [line]
            return render_template(
                "compra_form.html",
                **_purchase_form_context(conn, purchase=None, mode="new", lines=lines),
            )
        header, errors = _parse_purchase_header(request.form)
        lines, line_errors, _ = _purchase_lines_from_form(conn, request.form)
        errors.update(line_errors)
        photo = None
        try:
            photo = storage.read_photo(request.files.get("photo"))
        except storage.PhotoError as exc:
            errors["photo"] = str(exc)
        valid_lines = bool(lines) and all(
            line.get("quantity") is not None
            and line.get("unit_cost") is not None
            and not errors.get(f"line_{index}_supply_id")
            and not errors.get(f"line_{index}_new_name")
            and not errors.get(f"line_{index}_presentation_id")
            for index, line in enumerate(lines)
        )
        computed_total = round(sum(line.get("line_cost") or 0 for line in lines), 2)
        if valid_lines and "total" not in errors:
            if header["total"] is None:
                header["total"] = computed_total
            elif abs(header["total"] - computed_total) > 0.009:
                errors["total"] = (
                    f"La suma de las líneas ({domain.format_number(computed_total, 2)}) "
                    "no coincide con el total de la factura "
                    f"({domain.format_number(header['total'], 2)})."
                )
        purchase_reason = _purchase_reason()
        if header["date"]:
            closed_error = pasture.ensure_periods_allowed(conn, [header["date"]], purchase_reason)
            if closed_error:
                errors["correction_reason"] = closed_error
        form_view = {
            "date": header["date"] or domain.clean_line(request.form.get("date"), 20),
            "supplier": header["supplier"],
            "invoice_number": header["invoice_number"],
            "total": header["total_raw"] if header["total_raw"] else (str(computed_total) if computed_total else ""),
            "notes": header["notes"],
            "photo_url": "",
            "operator": request.form.get("operator", ""),
            "correction_reason": request.form.get("correction_reason", ""),
        }
        if errors:
            return (
                render_template(
                    "compra_form.html",
                    **_purchase_form_context(
                        conn,
                        purchase=None,
                        mode="new",
                        form=form_view,
                        lines=lines or [_default_purchase_line()],
                        errors=errors,
                    ),
                ),
                422,
            )
        timestamp = domain.now_iso()
        purchase_id = db.execute_write(
            conn,
            """
            INSERT INTO purchases
                (date, supplier, invoice_number, total, photo_url, notes,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, '', ?, ?, ?)
            """,
            (
                header["date"],
                header["supplier"],
                header["invoice_number"],
                header["total"] or computed_total,
                header["notes"],
                timestamp,
                timestamp,
            ),
        )
        photo_url = ""
        if photo is not None:
            try:
                photo_url = storage.save_purchase_photo(photo, purchase_id)
            except storage.StorageError as exc:
                db.execute_write(conn, "DELETE FROM purchases WHERE id = ?", (purchase_id,))
                errors["photo"] = str(exc)
                return (
                    render_template(
                        "compra_form.html",
                        **_purchase_form_context(
                            conn,
                            purchase=None,
                            mode="new",
                            form=form_view,
                            lines=lines,
                            errors=errors,
                        ),
                    ),
                    422,
                )
            db.execute_write(
                conn,
                "UPDATE purchases SET photo_url = ? WHERE id = ?",
                (photo_url, purchase_id),
            )
        _save_purchase_lines(
            conn,
            purchase_id,
            header["date"],
            lines,
            header["supplier"],
            timestamp,
        )
        pasture.sync_purchase_pica(
            conn, purchase_id, header["date"], header["supplier"], header["invoice_number"]
        )
        pasture.audit(
            conn, "purchase", purchase_id, "create", _purchase_actor(), purchase_reason,
            after={"date": header["date"], "supplier": header["supplier"],
                   "total": header["total"], "lines": len(lines),
                   "cost_centers": [line.get("cost_center") for line in lines]},
        )
        conn.commit()
        return redirect(url_for("purchase_detail", purchase_id=purchase_id, ok="compra_creada"))

    def _purchase_lines_from_items(conn, purchase_id: int) -> list[dict]:
        lines = []
        for item in _purchase_items(conn, purchase_id):
            lines.append(
                {
                    "supply_id": item["supply_id"],
                    "presentation_id": item.get("presentation_id") or "",
                    "quantity_raw": domain.format_number_input(item["quantity"]),
                    "unit_cost_raw": domain.format_number_input(item["line_cost"]),
                    "new_name": "",
                    "new_category": "Medicina",
                    "new_unit": "ml",
                    "is_new": False,
                    "supply_name": item["supply_name"],
                    "supply_unit": item["supply_unit"],
                    "presentation_name": item.get("presentation_name") or "",
                    "unit_factor": item.get("unit_factor") or 1.0,
                    "cost_center": item.get("cost_center") or "general",
                    "supply_data": None,
                }
            )
        return lines or [_default_purchase_line()]

    @app.get("/insumos/compras/<int:purchase_id>")
    def purchase_detail(purchase_id: int):
        conn = _request_db()
        purchase = _purchase_or_404(conn, purchase_id)
        items = _purchase_items(conn, purchase_id)
        return render_template(
            "compra_detail.html",
            active="insumos",
            purchase=purchase,
            items=items,
            computed_total=round(sum(item["line_cost"] for item in items), 2),
        )

    @app.route("/insumos/compras/<int:purchase_id>/editar", methods=["GET", "POST"])
    def purchase_edit(purchase_id: int):
        conn = _request_db()
        purchase = _purchase_or_404(conn, purchase_id)
        if request.method == "GET":
            form = {
                "date": purchase["date"],
                "supplier": purchase["supplier"],
                "invoice_number": purchase["invoice_number"],
                "total": domain.format_quantity(purchase["total"]),
                "notes": purchase["notes"],
                "photo_url": purchase.get("photo_url") or "",
                "operator": "",
                "correction_reason": "",
            }
            return render_template(
                "compra_form.html",
                **_purchase_form_context(
                    conn,
                    purchase=purchase,
                    mode="edit",
                    form=form,
                    lines=_purchase_lines_from_items(conn, purchase_id),
                ),
            )
        header, errors = _parse_purchase_header(request.form)
        lines, line_errors, _ = _purchase_lines_from_form(conn, request.form)
        errors.update(line_errors)
        photo = None
        try:
            photo = storage.read_photo(request.files.get("photo"))
        except storage.PhotoError as exc:
            errors["photo"] = str(exc)
        valid_lines = bool(lines) and all(
            line.get("quantity") is not None
            and line.get("unit_cost") is not None
            and not errors.get(f"line_{index}_supply_id")
            and not errors.get(f"line_{index}_new_name")
            and not errors.get(f"line_{index}_presentation_id")
            for index, line in enumerate(lines)
        )
        computed_total = round(sum(line.get("line_cost") or 0 for line in lines), 2)
        if valid_lines and "total" not in errors:
            if header["total"] is None:
                header["total"] = computed_total
            elif abs(header["total"] - computed_total) > 0.009:
                errors["total"] = (
                    f"La suma de las líneas ({domain.format_number(computed_total, 2)}) "
                    "no coincide con el total de la factura "
                    f"({domain.format_number(header['total'], 2)})."
                )
        purchase_reason = _purchase_reason()
        closed_error = pasture.ensure_periods_allowed(
            conn, [purchase["date"], header["date"]], purchase_reason
        )
        if closed_error:
            errors["correction_reason"] = closed_error
        form_view = {
            "date": header["date"] or domain.clean_line(request.form.get("date"), 20),
            "supplier": header["supplier"],
            "invoice_number": header["invoice_number"],
            "total": header["total_raw"] if header["total_raw"] else (str(computed_total) if computed_total else ""),
            "notes": header["notes"],
            "photo_url": purchase.get("photo_url") or "",
            "operator": request.form.get("operator", ""),
            "correction_reason": request.form.get("correction_reason", ""),
        }
        if errors:
            return (
                render_template(
                    "compra_form.html",
                    **_purchase_form_context(
                        conn,
                        purchase=purchase,
                        mode="edit",
                        form=form_view,
                        lines=lines or _purchase_lines_from_items(conn, purchase_id),
                        errors=errors,
                    ),
                ),
                422,
            )
        old_photo = purchase.get("photo_url") or ""
        uploaded_url = ""
        if photo is not None:
            try:
                uploaded_url = storage.save_purchase_photo(photo, purchase_id)
            except storage.StorageError as exc:
                errors["photo"] = str(exc)
                return (
                    render_template(
                        "compra_form.html",
                        **_purchase_form_context(
                            conn,
                            purchase=purchase,
                            mode="edit",
                            form=form_view,
                            lines=lines,
                            errors=errors,
                        ),
                    ),
                    422,
                )
        new_photo = old_photo
        if uploaded_url:
            new_photo = uploaded_url
        elif request.form.get("remove_photo"):
            new_photo = ""
        negatives = _purchase_change_negatives(conn, purchase_id, lines)
        if negatives:
            if uploaded_url:
                storage.delete_photo(uploaded_url)
            errors["_form"] = (
                "La compra dejaría stock negativo en: "
                + ", ".join(
                    f"{name} ({domain.format_quantity(qty)})"
                    for name, qty in negatives
                )
                + ". Ajusta las cantidades o registra antes una salida/ajuste que lo explique."
            )
            return (
                render_template(
                    "compra_form.html",
                    **_purchase_form_context(
                        conn,
                        purchase=purchase,
                        mode="edit",
                        form=form_view,
                        lines=lines,
                        errors=errors,
                    ),
                ),
                422,
            )
        timestamp = domain.now_iso()
        db.execute_write(
            conn,
            """
            UPDATE purchases
            SET date = ?, supplier = ?, invoice_number = ?, total = ?,
                photo_url = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                header["date"],
                header["supplier"],
                header["invoice_number"],
                header["total"] or computed_total,
                new_photo,
                header["notes"],
                timestamp,
                purchase_id,
            ),
        )
        old_pica_periods = pasture.clear_purchase_pica(conn, purchase_id)
        conn.commit()
        db.execute_write(
            conn, "DELETE FROM supply_movements WHERE purchase_id = ?", (purchase_id,)
        )
        db.execute_write(
            conn, "DELETE FROM purchase_items WHERE purchase_id = ?", (purchase_id,)
        )
        _save_purchase_lines(
            conn,
            purchase_id,
            header["date"],
            lines,
            header["supplier"],
            timestamp,
        )
        pasture.sync_purchase_pica(
            conn, purchase_id, header["date"], header["supplier"], header["invoice_number"]
        )
        pasture.recalculate_pica_periods(conn, old_pica_periods)
        pasture.audit(
            conn, "purchase", purchase_id, "update", _purchase_actor(), purchase_reason,
            before={"date": purchase["date"], "supplier": purchase["supplier"],
                    "total": purchase["total"], "invoice_number": purchase["invoice_number"]},
            after={"date": header["date"], "supplier": header["supplier"],
                   "total": header["total"], "invoice_number": header["invoice_number"],
                   "cost_centers": [line.get("cost_center") for line in lines]},
        )
        conn.commit()
        if old_photo and old_photo != new_photo:
            storage.delete_photo(old_photo)
        return redirect(url_for("purchase_detail", purchase_id=purchase_id, ok="compra_actualizada"))

    @app.post("/insumos/compras/<int:purchase_id>/eliminar")
    def purchase_delete(purchase_id: int):
        conn = _request_db()
        purchase = _purchase_or_404(conn, purchase_id)
        purchase_reason = _purchase_reason()
        closed_error = pasture.ensure_periods_allowed(
            conn, [purchase["date"]], purchase_reason
        )
        if closed_error:
            return redirect(
                url_for("purchase_detail", purchase_id=purchase_id, error="periodo_cerrado")
            )
        if _purchase_change_negatives(conn, purchase_id, None):
            return redirect(
                url_for("purchase_detail", purchase_id=purchase_id, error="compra_stock_negativo")
            )
        old_pica_periods = pasture.clear_purchase_pica(conn, purchase_id)
        conn.commit()
        db.execute_write(
            conn, "DELETE FROM supply_movements WHERE purchase_id = ?", (purchase_id,)
        )
        db.execute_write(
            conn, "DELETE FROM purchase_items WHERE purchase_id = ?", (purchase_id,)
        )
        db.execute_write(conn, "DELETE FROM purchases WHERE id = ?", (purchase_id,))
        pasture.recalculate_pica_periods(conn, old_pica_periods)
        pasture.audit(
            conn, "purchase", purchase_id, "delete", _purchase_actor(), purchase_reason,
            before={"date": purchase["date"], "supplier": purchase["supplier"],
                    "total": purchase["total"], "invoice_number": purchase["invoice_number"]},
        )
        conn.commit()
        if purchase.get("photo_url"):
            storage.delete_photo(purchase["photo_url"])
        return redirect(url_for("compras", ok="compra_eliminada"))

    # ------------------------------------------------------------------
    # Datos, exportaciones y salud
    # ------------------------------------------------------------------

    @app.get("/datos")
    def datos():
        conn = _request_db()
        counts = {
            "animals": db.fetch_one(
                conn, "SELECT COUNT(*) AS n FROM animals WHERE is_deleted = 0"
            )["n"],
            "weights": db.fetch_one(
                conn,
                """
                SELECT COUNT(*) AS n FROM weights w
                JOIN animals a ON a.id = w.animal_id WHERE a.is_deleted = 0
                """,
            )["n"],
            "vaccinations": db.fetch_one(
                conn,
                """
                SELECT COUNT(*) AS n FROM vaccinations v
                JOIN animals a ON a.id = v.animal_id WHERE a.is_deleted = 0
                """,
            )["n"],
            "archived": db.fetch_one(
                conn, "SELECT COUNT(*) AS n FROM animals WHERE is_deleted = 1"
            )["n"],
            "photos": db.fetch_one(
                conn,
                """
                SELECT COUNT(*) AS n FROM weights w
                JOIN animals a ON a.id = w.animal_id
                WHERE a.is_deleted = 0 AND w.photo_url <> ''
                """,
            )["n"],
            "supplies": db.fetch_one(
                conn, "SELECT COUNT(*) AS n FROM supplies"
            )["n"],
            "purchases": db.fetch_one(
                conn, "SELECT COUNT(*) AS n FROM purchases"
            )["n"],
        }
        return render_template("datos.html", active="datos", counts=counts)

    @app.get("/exportar/animales.csv")
    def export_animals_csv():
        conn = _request_db()
        rows = db.fetch_all(
            conn,
            """
            SELECT a.*,
                   (SELECT w.kg FROM weights w WHERE w.animal_id = a.id
                    ORDER BY w.date DESC, w.id DESC LIMIT 1) AS latest_weight,
                   (SELECT w.date FROM weights w WHERE w.animal_id = a.id
                    ORDER BY w.date DESC, w.id DESC LIMIT 1) AS latest_weight_date
            FROM animals a
            WHERE a.is_deleted = 0
            ORDER BY a.ear_tag COLLATE NOCASE ASC
            """,
        )
        export_rows = [
            [
                row["id"],
                row["ear_tag"],
                row["name"],
                row["sex"],
                row["breed"],
                domain.format_date(row["birth_date"]) if row["birth_date"] else "",
                domain.format_date(row["entry_date"]) if row.get("entry_date") else "",
                row["lot"],
                row["status"],
                domain.format_number(row["latest_weight"], 2)
                if row["latest_weight"] is not None
                else "",
                domain.format_date(row["latest_weight_date"])
                if row["latest_weight_date"]
                else "",
                row["notes"],
            ]
            for row in rows
        ]
        filename = f"animales-{_today_iso()}.csv"
        return _csv_response(
            filename,
            [
                "ID",
                "Arete",
                "Nombre",
                "Sexo",
                "Raza",
                "Fecha de nacimiento",
                "Fecha de ingreso",
                "Lote",
                "Estado",
                "Último peso (kg)",
                "Fecha último peso",
                "Notas",
            ],
            export_rows,
        )

    @app.get("/exportar/pesajes.csv")
    def export_weights_csv():
        conn = _request_db()
        rows = db.fetch_all(
            conn,
            """
            SELECT w.*, a.ear_tag, a.name AS animal_name,
                   s.vaccinated, s.vaccine_product, s.vaccine_next_due_date,
                   s.grub_removal, s.grub_product, s.fly_bath, s.fly_product
            FROM weights w
            JOIN animals a ON a.id = w.animal_id
            LEFT JOIN weight_sanitation s ON s.weight_id = w.id
            WHERE a.is_deleted = 0
            ORDER BY a.ear_tag COLLATE NOCASE ASC, w.date ASC, w.id ASC
            """,
        )
        vaccination_rows = db.fetch_all(
            conn,
            "SELECT * FROM vaccinations WHERE weight_id IS NOT NULL ORDER BY id ASC",
        )
        vaccinations_by_weight: dict[int, list] = {}
        for vaccination in vaccination_rows:
            vaccinations_by_weight.setdefault(vaccination["weight_id"], []).append(
                vaccination
            )
        export_rows = []
        for row in rows:
            vaccines = vaccinations_by_weight.get(row["id"], [])
            if not vaccines and row["vaccinated"]:
                # Compatibilidad con saneamientos antiguos sin vacunas enlazadas.
                vaccines = [
                    {
                        "product": row["vaccine_product"] or "Vacunación",
                        "next_due_date": row["vaccine_next_due_date"],
                    }
                ]
            if len(vaccines) > 1:
                vaccine_flag = f"Sí ({len(vaccines)} dosis)"
                products_text = " | ".join(
                    v["product"] or "Vacunación" for v in vaccines
                )
                due_parts = []
                for vaccine in vaccines:
                    due = (
                        domain.format_date(vaccine["next_due_date"])
                        if vaccine["next_due_date"]
                        else "—"
                    )
                    due_parts.append(f"{vaccine['product'] or 'Vacunación'}: {due}")
                next_due_text = " | ".join(due_parts)
            else:
                vaccine_flag = "Sí" if vaccines else "No"
                products_text = (
                    (vaccines[0]["product"] or "Vacunación") if vaccines else ""
                )
                next_due_text = (
                    domain.format_date(vaccines[0]["next_due_date"])
                    if vaccines and vaccines[0]["next_due_date"]
                    else ""
                )
            export_rows.append(
                [
                    row["ear_tag"],
                    row["animal_name"],
                    domain.format_date(row["date"]),
                    domain.format_number(row["kg"], 2),
                    row["operator"],
                    row["notes"],
                    vaccine_flag,
                    products_text,
                    next_due_text,
                    "Sí" if row["grub_removal"] else "No",
                    row["grub_product"] or "",
                    "Sí" if row["fly_bath"] else "No",
                    row["fly_product"] or "",
                    row["photo_url"] or "",
                ]
            )
        filename = f"pesajes-{_today_iso()}.csv"
        return _csv_response(
            filename,
            [
                "Arete",
                "Nombre",
                "Fecha",
                "Peso (kg)",
                "Operador",
                "Notas",
                "Vacunación",
                "Producto vacuna",
                "Próxima dosis",
                "Saca de nuches",
                "Producto nuches",
                "Baño moscas/tábanos",
                "Producto baño",
                "Foto (URL)",
            ],
            export_rows,
        )

    @app.get("/exportar/vacunaciones.csv")
    def export_vaccinations_csv():
        conn = _request_db()
        rows = db.fetch_all(
            conn,
            """
            SELECT v.*, a.ear_tag, a.name AS animal_name
            FROM vaccinations v
            JOIN animals a ON a.id = v.animal_id
            WHERE a.is_deleted = 0
            ORDER BY a.ear_tag COLLATE NOCASE ASC, v.date ASC, v.id ASC
            """,
        )
        export_rows = [
            [
                row["ear_tag"],
                row["animal_name"],
                domain.format_date(row["date"]),
                row["product"],
                row["dose"],
                row["vaccine_lot"],
                row["operator"],
                domain.format_date(row["next_due_date"]) if row["next_due_date"] else "",
                row["notes"],
            ]
            for row in rows
        ]
        filename = f"vacunaciones-{_today_iso()}.csv"
        return _csv_response(
            filename,
            [
                "Arete",
                "Nombre",
                "Fecha",
                "Producto",
                "Dosis",
                "Lote de vacuna",
                "Operador",
                "Próxima dosis",
                "Notas",
            ],
            export_rows,
        )

    @app.get("/exportar/respaldo.json")
    def export_backup_json():
        conn = _request_db()
        payload = {
            "generado_en": domain.now_iso(),
            "version": 1,
            "animales": db.fetch_all(conn, "SELECT * FROM animals ORDER BY id"),
            "pesajes": db.fetch_all(conn, "SELECT * FROM weights ORDER BY id"),
            "vacunaciones": db.fetch_all(
                conn, "SELECT * FROM vaccinations ORDER BY id"
            ),
            "saneamiento": db.fetch_all(
                conn, "SELECT * FROM weight_sanitation ORDER BY id"
            ),
            "insumos": db.fetch_all(
                conn,
                """SELECT id, name, category, unit, min_stock, formula_type, dose_ml,
                          per_kg, options, rounding, notes, created_at, updated_at
                   FROM supplies ORDER BY id""",
            ),
            "insumos_presentaciones": db.fetch_all(
                conn, "SELECT * FROM supply_presentations ORDER BY id"
            ),
            "compras": db.fetch_all(conn, "SELECT * FROM purchases ORDER BY id"),
            "compras_lineas": db.fetch_all(
                conn, "SELECT * FROM purchase_items ORDER BY id"
            ),
            "insumos_movimientos": db.fetch_all(
                conn, "SELECT * FROM supply_movements ORDER BY id"
            ),
        }
        return _download_json(f"respaldo-ganaderia-{_today_iso()}.json", payload)

    @app.get("/offline/prefetch.json")
    def offline_prefetch():
        conn = _request_db()
        animal_rows = db.fetch_all(
            conn,
            """
            SELECT id FROM animals
            WHERE is_deleted = 0
            ORDER BY id ASC
            LIMIT 300
            """,
        )
        urls = [url_for("animals_list"), url_for("animals_list", estado="Activo")]
        for row in animal_rows:
            urls.append(url_for("weight_quick", animal_id=row["id"]))
            urls.append(url_for("vaccination_quick", animal_id=row["id"]))
        return jsonify({"urls": urls})

    @app.get("/salud")
    def health():
        try:
            conn = db.connect()
            try:
                conn.execute("SELECT 1").fetchall()
            finally:
                conn.close()
            return jsonify(status="ok", database=db.backend_name()), 200
        except Exception:
            return jsonify(status="error", database=db.backend_name()), 503

    @app.get("/medios/<path:path>")
    def local_media(path: str):
        """Fotos guardadas en disco (solo desarrollo local; en Vercel van a Blob)."""
        return send_from_directory(
            storage.uploads_dir(), path, max_age=31536000
        )

    @app.get("/favicon.ico")
    def favicon():
        return redirect(url_for("static", filename="favicon.svg"))

    app.register_blueprint(pasture_web.bp)

    return app
