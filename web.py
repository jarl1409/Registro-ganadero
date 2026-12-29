"""Aplicación Flask del cuaderno de ganado bovino."""

from __future__ import annotations

import csv
import io
import json
from datetime import date

from flask import (
    Flask,
    Response,
    abort,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

import db
import domain
import storage

NOTICES_OK = {
    "animal_creado": "Animal registrado correctamente.",
    "animal_actualizado": "Ficha del animal actualizada.",
    "animal_eliminado": "Animal eliminado del listado. Sus registros se conservan en el respaldo JSON.",
    "peso_creado": "Pesaje registrado.",
    "peso_actualizado": "Pesaje actualizado.",
    "peso_eliminado": "Pesaje eliminado.",
    "vacunacion_creada": "Vacunación registrada.",
    "vacunacion_actualizada": "Vacunación actualizada.",
    "vacunacion_eliminada": "Vacunación eliminada.",
    "producto_creado": "Producto agregado al catálogo.",
    "producto_actualizado": "Producto y fórmula actualizados.",
    "producto_estado": "Estado del producto actualizado.",
}

NOTICES_ERROR = {
    "peso_duplicado": "Ya existe un pesaje para ese animal en esa fecha. Edita el registro existente.",
    "datos_invalidos": "No se pudo completar la operación.",
}

INTEGRITY_ERRORS = db.DB_INTEGRITY_ERRORS


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _today_iso() -> str:
    return date.today().isoformat()


def _default_weight_form() -> dict:
    return {"date": _today_iso(), "kg": "", "operator": "", "notes": "", "photo_url": ""}


def _default_vaccination_form() -> dict:
    return {
        "date": _today_iso(),
        "product": "",
        "dose": "",
        "vaccine_lot": "",
        "operator": "",
        "next_due_date": "",
        "notes": "",
    }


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


def _catalog_products(conn) -> list[dict]:
    """Todos los productos del catálogo, incluidos los desactivados."""
    return db.fetch_all(
        conn,
        "SELECT * FROM products ORDER BY name COLLATE NOCASE ASC",
    )


def _products_with_description(conn) -> list[dict]:
    rows = _catalog_products(conn)
    for row in rows:
        row["description"] = domain.describe_product_formula(row)
    return rows


def _product_catalog_payload(conn) -> list[dict]:
    """Catálogo activo en formato JSON para calcular dosis sugeridas."""
    return [
        domain.product_formula_payload(product)
        for product in _catalog_products(conn)
        if product.get("is_active")
    ]


def _product_form_defaults() -> dict:
    return {
        "name": "",
        "aliases": "",
        "formula_type": "none",
        "dose_ml": "",
        "per_kg": "",
        "options": "",
        "rounding": "integer",
        "is_active": True,
    }


def _product_form_from_row(row: dict) -> dict:
    return {
        "name": row.get("name") or "",
        "aliases": row.get("aliases") or "",
        "formula_type": row.get("formula_type") or "none",
        "dose_ml": domain.format_ml_number(row.get("dose_ml")),
        "per_kg": domain.format_ml_number(row.get("per_kg")),
        "options": row.get("options") or "",
        "rounding": row.get("rounding") or "integer",
        "is_active": bool(row.get("is_active")),
    }


def _product_form_conflicts(
    data: dict, products: list[dict], current_id: int | None = None
) -> dict:
    """Evita nombres canónicos o alias repetidos entre productos."""
    errors: dict[str, str] = {}
    name_key = domain.normalize_product_key(data.get("name"))
    aliases = domain.parse_product_aliases(data.get("aliases"))
    alias_keys = {domain.normalize_product_key(alias): alias for alias in aliases}
    for product in products:
        if current_id is not None and product.get("id") == current_id:
            continue
        other_keys = {
            domain.normalize_product_key(product.get("name")): product.get("name")
        }
        for alias in domain.parse_product_aliases(product.get("aliases")):
            other_keys.setdefault(domain.normalize_product_key(alias), alias)
        if name_key:
            if domain.normalize_product_key(product.get("name")) == name_key:
                errors.setdefault(
                    "name", f"Ya existe un producto llamado «{product.get('name')}»."
                )
            elif name_key in other_keys:
                errors.setdefault(
                    "name",
                    f"«{data.get('name')}» ya es un alias de «{product.get('name')}».",
                )
        for key, alias in alias_keys.items():
            if key in other_keys:
                errors.setdefault(
                    "aliases",
                    f"El alias «{alias}» ya pertenece a «{product.get('name')}».",
                )
    return errors


def _canonicalize_stored_products(conn, timestamp: str) -> None:
    """Aplica alias y nombres canónicos a vacunaciones y resúmenes guardados."""
    products = _catalog_products(conn)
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
            canonical = domain.resolve_product_name(raw, products)
            if canonical and canonical != raw:
                db.execute_write(
                    conn,
                    f"UPDATE {table} SET {column} = ?, updated_at = ? WHERE {column} = ?",
                    (canonical, timestamp, raw),
                )


def _canonicalize_sanitation(conn, sanitation: dict) -> dict:
    products = _catalog_products(conn)
    for vaccine in sanitation.get("vaccines") or []:
        product = vaccine.get("product")
        if product:
            vaccine["product"] = domain.resolve_product_name(product, products)
    return sanitation


def _canonicalize_vaccination(conn, data: dict) -> dict:
    if data.get("product"):
        data["product"] = domain.resolve_product_name(
            data["product"], _catalog_products(conn)
        )
    return data


def _vaccine_suggestions(conn) -> list[str]:
    """Vacunas registradas y catálogo activo, únicos y sin «Vacunación»."""
    rows = db.fetch_all(
        conn,
        """
        SELECT product FROM vaccinations
        WHERE TRIM(product) <> ''
        ORDER BY updated_at DESC, id DESC
        """,
    )
    catalog = _catalog_products(conn)
    inactive_keys = {
        domain.normalize_product_key(product.get("name"))
        for product in catalog
        if not product.get("is_active")
    }
    seen: set[str] = set()
    names: list[str] = []
    for row in rows:
        name = domain.resolve_product_name(row.get("product"), catalog)
        key = domain.normalize_product_key(name)
        if not key or key == "vacunacion" or key in inactive_keys or key in seen:
            continue
        seen.add(key)
        names.append(name)
    for product in catalog:
        if not product.get("is_active"):
            continue
        name = domain.clean_line(product.get("name"), 120)
        key = domain.normalize_product_key(name)
        if not key or key in seen:
            continue
        seen.add(key)
        names.append(name)
    return names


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
        "weight_form": _default_weight_form(),
        "weight_errors": {},
        "sanitation_form": _default_sanitation_form(),
        "vaccination_form": _default_vaccination_form(),
        "vaccination_errors": {},
        "vaccine_suggestions": _vaccine_suggestions(conn),
        "product_catalog": _product_catalog_payload(conn),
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
        "vaccine_suggestions": _vaccine_suggestions(conn),
        "product_catalog": _product_catalog_payload(conn),
    }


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
    sanitation = _canonicalize_sanitation(conn, sanitation)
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
    # 4 MB: margen para una foto ya comprimida en el navegador (el límite de
    # cuerpo de una función en Vercel es 4,5 MB).
    app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True
    if test_config:
        app.config.update(test_config)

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
            "frame-ancestors 'self'; "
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
                    ORDER BY w.date DESC, w.id DESC LIMIT 1) AS latest_weight_date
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
        _, alerts = domain.calculate_reminders(alert_rows, today=date.today())
        next_by_animal: dict[int, dict] = {}
        for alert in alerts:
            next_by_animal.setdefault(alert["animal_id"], alert)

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
            "next_by_animal": next_by_animal,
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
            context = _animal_detail_context(
                conn,
                animal,
                weight_form=form,
                sanitation_form=sanitation,
                weight_errors=errors,
            )
            return render_template("animal_detail.html", **context), 422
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

        suggestions = _vaccine_suggestions(conn)
        catalog = _product_catalog_payload(conn)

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
                vaccine_suggestions=suggestions,
                product_catalog=catalog,
                errors={},
            )

        data, errors = domain.validate_weight_form(request.form)
        weight_date = None
        if "date" not in errors and data["date"]:
            weight_date = domain.parse_date(data["date"])
        sanitation, san_errors = domain.validate_sanitation_form(
            request.form, weight_date=weight_date
        )
        sanitation = _canonicalize_sanitation(conn, sanitation)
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
                    vaccine_suggestions=suggestions,
                    product_catalog=catalog,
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
                    vaccine_suggestions=suggestions,
                    product_catalog=catalog,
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
                    vaccine_suggestions=suggestions,
                    product_catalog=catalog,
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
        if weight.get("photo_url"):
            storage.delete_photo(weight["photo_url"])
        return redirect(
            url_for("animal_detail", animal_id=weight["animal_id"], ok="peso_eliminado")
            + "#pesos"
        )

    # ------------------------------------------------------------------
    # Vacunaciones
    # ------------------------------------------------------------------

    @app.post("/animales/<int:animal_id>/vacunaciones")
    def vaccination_create(animal_id: int):
        conn = _request_db()
        animal = _animal_or_404(conn, animal_id)
        data, errors = domain.validate_vaccination_form(request.form)
        data = _canonicalize_vaccination(conn, data)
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
        if errors:
            context = _animal_detail_context(
                conn, animal, vaccination_form=data, vaccination_errors=errors
            )
            return render_template("animal_detail.html", **context), 422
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

        suggestions = _vaccine_suggestions(conn)
        catalog = _product_catalog_payload(conn)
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
                vaccine_suggestions=suggestions,
                product_catalog=catalog,
                dose_weight_kg=dose_weight_kg,
            )

        data, errors = domain.validate_vaccination_form(request.form)
        data = _canonicalize_vaccination(conn, data)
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
                    vaccine_suggestions=suggestions,
                    product_catalog=catalog,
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
    # Productos y fórmulas
    # ------------------------------------------------------------------

    def _products_page(conn, **overrides):
        products = _products_with_description(conn)
        context = {
            "active": "productos",
            "products": products,
            "edit_forms": {
                product["id"]: _product_form_from_row(product)
                for product in products
            },
            "new_form": _product_form_defaults(),
            "new_errors": {},
            "edit_id": None,
            "edit_form": None,
            "edit_errors": {},
        }
        context.update(overrides)
        return render_template("products.html", **context)

    @app.get("/productos")
    def products():
        conn = _request_db()
        return _products_page(conn)

    @app.route("/productos/nuevo", methods=["GET", "POST"])
    def product_new():
        if request.method == "GET":
            return redirect(url_for("products") + "#nuevo-producto")
        conn = _request_db()
        data, errors = domain.validate_product_form(request.form)
        errors.update(_product_form_conflicts(data, _catalog_products(conn)))
        if errors:
            return _products_page(conn, new_form=data, new_errors=errors), 422
        timestamp = domain.now_iso()
        db.execute_write(
            conn,
            """
            INSERT INTO products
                (name, aliases, formula_type, dose_ml, per_kg, options, rounding,
                 is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["name"],
                data["aliases"],
                data["formula_type"],
                data["dose_ml"],
                data["per_kg"],
                data["options"],
                data["rounding"],
                int(data["is_active"]),
                timestamp,
                timestamp,
            ),
        )
        return redirect(url_for("products", ok="producto_creado"))

    @app.post("/productos/<int:product_id>/editar")
    def product_edit(product_id: int):
        conn = _request_db()
        product = db.fetch_one(conn, "SELECT * FROM products WHERE id = ?", (product_id,))
        if product is None:
            abort(404)
        data, errors = domain.validate_product_form(request.form)
        errors.update(
            _product_form_conflicts(data, _catalog_products(conn), product_id)
        )
        if errors:
            return (
                _products_page(
                    conn, edit_id=product_id, edit_form=data, edit_errors=errors
                ),
                422,
            )
        timestamp = domain.now_iso()
        db.execute_write(
            conn,
            """
            UPDATE products
            SET name = ?, aliases = ?, formula_type = ?, dose_ml = ?, per_kg = ?,
                options = ?, rounding = ?, is_active = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                data["name"],
                data["aliases"],
                data["formula_type"],
                data["dose_ml"],
                data["per_kg"],
                data["options"],
                data["rounding"],
                int(data["is_active"]),
                timestamp,
                product_id,
            ),
        )
        if product.get("name") != data["name"]:
            for table, column in (
                ("vaccinations", "product"),
                ("weight_sanitation", "vaccine_product"),
            ):
                db.execute_write(
                    conn,
                    f"UPDATE {table} SET {column} = ?, updated_at = ? WHERE {column} = ?",
                    (data["name"], timestamp, product.get("name")),
                )
        _canonicalize_stored_products(conn, timestamp)
        return redirect(url_for("products", ok="producto_actualizado"))

    @app.post("/productos/<int:product_id>/estado")
    def product_toggle(product_id: int):
        conn = _request_db()
        product = db.fetch_one(conn, "SELECT * FROM products WHERE id = ?", (product_id,))
        if product is None:
            abort(404)
        db.execute_write(
            conn,
            "UPDATE products SET is_active = ?, updated_at = ? WHERE id = ?",
            (0 if product.get("is_active") else 1, domain.now_iso(), product_id),
        )
        return redirect(url_for("products", ok="producto_estado"))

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
        }
        return _download_json(f"respaldo-ganaderia-{_today_iso()}.json", payload)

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

    return app
