"""Rutas del módulo Costos de producción de pasto."""

from __future__ import annotations

import csv
import io
import json
from datetime import date

from flask import (
    Blueprint,
    Response,
    abort,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

import db
import domain
import pasture

bp = Blueprint("pasture", __name__)


@bp.teardown_app_request
def _close_db(exception=None):
    conn = g.pop("pasture_db", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def _db():
    if "pasture_db" not in g:
        g.pasture_db = db.connect()
    return g.pasture_db


def _actor() -> str:
    return pasture.clean_actor(request.form.get("operator", ""))


def _reason() -> str:
    return domain.clean_line(
        request.form.get("correction_reason") or request.form.get("reason") or "", 300
    )


def _parse_date_field(value, *, allow_future: bool = False) -> tuple[str, str]:
    raw = domain.clean_line(value, 20)
    if not raw:
        return "", "La fecha es obligatoria."
    parsed = domain.parse_input_date(raw)
    if parsed is None:
        return "", "Usa una fecha válida (dd/mm/aaaa)."
    if not allow_future and parsed > date.today():
        return "", "La fecha no puede ser futura."
    return parsed.isoformat(), ""


def _parse_number(value, label: str, *, allow_zero: bool = False,
                 max_value: float = 100000000.0) -> tuple[float | None, str]:
    parsed = domain.parse_supply_number(value, allow_zero=allow_zero, max_value=max_value)
    if parsed is None:
        condition = "mayor o igual que 0" if allow_zero else "mayor que 0"
        return None, f"{label} debe ser un número {condition}."
    return parsed, ""


def _csv_response(filename: str, headers: list[str], rows: list[list]) -> Response:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(headers)
    writer.writerows(rows)
    response = Response("\ufeff" + buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _error_redirect(endpoint: str, code: str, **kwargs):
    return redirect(url_for(endpoint, error=code, **kwargs))


# ---------------------------------------------------------------------------
# Lotes
# ---------------------------------------------------------------------------


def _validate_lot(conn, form, current_id: int | None = None):
    data = {
        "name": domain.clean_line(form.get("name"), 120),
        "area_m2": 0.0,
        "notes": domain.clean_block(form.get("notes"), 500),
        "reason": _reason(),
    }
    errors: dict[str, str] = {}
    if not data["name"]:
        errors["name"] = "El nombre del lote es obligatorio."
    else:
        for row in db.fetch_all(conn, "SELECT id, name FROM pasture_lots"):
            if current_id is not None and row["id"] == current_id:
                continue
            if domain.normalize_product_key(row["name"]) == domain.normalize_product_key(data["name"]):
                errors["name"] = f"Ya existe un lote llamado «{row['name']}»."
                break
    area, area_error = _parse_number(form.get("area_m2"), "El área (m²)", allow_zero=True)
    if area_error:
        errors["area_m2"] = area_error
    else:
        data["area_m2"] = area
    return data, errors


@bp.get("/pastos")
def dashboard():
    conn = _db()
    show_archived = request.args.get("archivados") == "1"
    lots = pasture.list_lots(conn, include_archived=show_archived)
    active_lots = [lot for lot in lots if lot.get("active")]
    total_area = round(sum(float(l.get("area_m2") or 0) for l in active_lots), 2)
    total_open_cost = round(sum(float((l.get("open_cost") or {}).get("cost") or 0) for l in active_lots), 2)
    active_cuts = db.fetch_one(
        conn, "SELECT COUNT(*) AS n FROM pasture_cuts WHERE status = 'active'"
    )
    month = pasture.current_month()
    kg_month = round(sum(pasture.cut_kg_month(conn, l["id"], month) for l in active_lots), 2)
    context = {
        "active": "pasture",
        "tab": "resumen",
        "lots": lots,
        "active_count": len(active_lots),
        "show_archived": show_archived,
        "total_area": total_area,
        "total_open_cost": total_open_cost,
        "cuts_count": active_cuts["n"] if active_cuts else 0,
        "kg_month": kg_month,
        "month": month,
        "month_label": pasture.month_label(month),
        "upcoming": pasture.upcoming_cuts(conn, limit=10),
        "errors": {},
        "form": {"name": "", "area_m2": "", "notes": ""},
    }
    return render_template("pasture_dashboard.html", **context)


@bp.route("/pastos/lotes/nuevo", methods=["GET", "POST"])
def lot_new():
    conn = _db()
    if request.method == "GET":
        return render_template(
            "pasture_lot_form.html", active="pasture", tab="lotes", mode="new",
            lot=None, form={"name": "", "area_m2": "", "notes": ""}, errors={},
        )
    data, errors = _validate_lot(conn, request.form)
    if errors:
        return render_template(
            "pasture_lot_form.html", active="pasture", tab="lotes", mode="new",
            lot=None, form=data, errors=errors,
        ), 422
    timestamp = domain.now_iso()
    actor = _actor()
    with db.transaction(conn):
        cur = conn.execute(
            """INSERT INTO pasture_lots (name, area_m2, active, notes, created_at, updated_at)
               VALUES (?, ?, 1, ?, ?, ?)""",
            (data["name"], data["area_m2"], data["notes"], timestamp, timestamp),
        )
        lot_id = cur.lastrowid
        if data["area_m2"] > 0:
            conn.execute(
                """INSERT INTO pasture_lot_area_history
                   (lot_id, previous_area_m2, new_area_m2, changed_at, actor, reason)
                   VALUES (?, 0, ?, ?, ?, ?)""",
                (lot_id, data["area_m2"], timestamp, actor, data["reason"]),
            )
        pasture.audit(conn, "pasture_lot", lot_id, "create", actor, data["reason"], after=data)
    return redirect(url_for("pasture.lot_detail", lot_id=lot_id, ok="lote_creado"))


@bp.route("/pastos/lotes/<int:lot_id>/editar", methods=["GET", "POST"])
def lot_edit(lot_id: int):
    conn = _db()
    lot = pasture.lot_or_404(conn, lot_id)
    if request.method == "GET":
        return render_template(
            "pasture_lot_form.html", active="pasture", tab="lotes", mode="edit",
            lot=lot,
            form={"name": lot["name"], "area_m2": domain.format_number_input(lot["area_m2"]), "notes": lot["notes"]},
            errors={},
        )
    data, errors = _validate_lot(conn, request.form, current_id=lot_id)
    if errors:
        return render_template(
            "pasture_lot_form.html", active="pasture", tab="lotes", mode="edit",
            lot=lot, form=data, errors=errors,
        ), 422
    timestamp = domain.now_iso()
    actor = _actor()
    with db.transaction(conn):
        if abs(float(lot["area_m2"]) - data["area_m2"]) > 1e-9:
            conn.execute(
                """INSERT INTO pasture_lot_area_history
                   (lot_id, previous_area_m2, new_area_m2, changed_at, actor, reason)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (lot_id, lot["area_m2"], data["area_m2"], timestamp, actor, data["reason"]),
            )
        conn.execute(
            """UPDATE pasture_lots
               SET name = ?, area_m2 = ?, notes = ?, updated_at = ? WHERE id = ?""",
            (data["name"], data["area_m2"], data["notes"], timestamp, lot_id),
        )
        pasture.audit(conn, "pasture_lot", lot_id, "update", actor, data["reason"],
                      before={"name": lot["name"], "area_m2": lot["area_m2"], "notes": lot["notes"]},
                      after={"name": data["name"], "area_m2": data["area_m2"], "notes": data["notes"]})
    return redirect(url_for("pasture.lot_detail", lot_id=lot_id, ok="lote_actualizado"))


@bp.post("/pastos/lotes/<int:lot_id>/archivar")
def lot_archive(lot_id: int):
    conn = _db()
    lot = pasture.lot_or_404(conn, lot_id)
    target = 0 if lot["active"] else 1
    action = "archive" if target == 0 else "reactivate"
    actor = _actor()
    with db.transaction(conn):
        conn.execute(
            "UPDATE pasture_lots SET active = ?, updated_at = ? WHERE id = ?",
            (target, domain.now_iso(), lot_id),
        )
        pasture.audit(conn, "pasture_lot", lot_id, action, actor, _reason(),
                      before={"active": lot["active"]}, after={"active": target})
    return redirect(url_for("pasture.dashboard", ok="lote_archivado" if target == 0 else "lote_reactivado"))


@bp.get("/pastos/lotes/<int:lot_id>")
def lot_detail(lot_id: int):
    conn = _db()
    lot = pasture.lot_or_404(conn, lot_id)
    cycles = pasture.cycle_report(conn, lot_id=lot_id)
    latest_cut = db.fetch_one(
        conn,
        """SELECT * FROM pasture_cuts WHERE lot_id = ? AND status = 'active'
           ORDER BY date DESC, id DESC LIMIT 1""",
        (lot_id,),
    )
    applications = db.fetch_all(
        conn,
        """SELECT a.* FROM pasture_applications a
           WHERE a.lot_id = ? ORDER BY a.date DESC, a.id DESC LIMIT 60""",
        (lot_id,),
    )
    items_by_app: dict[int, list[dict]] = {}
    for app in applications:
        items_by_app[app["id"]] = db.fetch_all(
            conn,
            """SELECT i.*, s.name AS supply_name, s.unit AS supply_unit
               FROM pasture_application_items i
               JOIN supplies s ON s.id = i.supply_id
               WHERE i.application_id = ? ORDER BY i.id ASC""",
            (app["id"],),
        )
    cuts = db.fetch_all(
        conn,
        """SELECT * FROM pasture_cuts WHERE lot_id = ? AND status = 'active'
           ORDER BY date DESC, id DESC""",
        (lot_id,),
    )
    for cut in cuts:
        cut["kg"] = pasture.cut_kg(cut)
    area_history = db.fetch_all(
        conn,
        """SELECT * FROM pasture_lot_area_history WHERE lot_id = ?
           ORDER BY id DESC LIMIT 30""",
        (lot_id,),
    )
    pica_allocs = db.fetch_all(
        conn,
        """SELECT period, SUM(amount) AS amount, SUM(kg) AS kg
           FROM pica_allocations WHERE lot_id = ? GROUP BY period
           ORDER BY period DESC LIMIT 24""",
        (lot_id,),
    )
    open_summary = pasture.open_cycle_summary(conn, lot)
    return render_template(
        "pasture_lot_detail.html",
        active="pasture",
        tab="lotes",
        lot=lot,
        cycles=cycles,
        cuts=cuts,
        latest_cut=latest_cut,
        applications=applications,
        items_by_app=items_by_app,
        area_history=area_history,
        pica_allocs=pica_allocs,
        open_summary=open_summary,
        latest_application=applications[0] if applications else None,
    )


# ---------------------------------------------------------------------------
# Cortes
# ---------------------------------------------------------------------------


def _validate_cut(conn, form):
    data = {
        "lot_id": None,
        "date": "",
        "kg_green": 0.0,
        "conversion_factor": 1.0,
        "dry_matter_pct": None,
        "waste_pct": None,
        "next_cut_date": None,
        "operator": _actor(),
        "notes": domain.clean_block(form.get("notes"), 500),
        "reason": _reason(),
    }
    errors: dict[str, str] = {}
    lot_raw = (form.get("lot_id") or "").strip()
    if not lot_raw.isdigit():
        errors["lot_id"] = "Selecciona un lote."
    else:
        lot = db.fetch_one(conn, "SELECT id FROM pasture_lots WHERE id = ?", (int(lot_raw),))
        if lot is None:
            errors["lot_id"] = "El lote seleccionado no existe."
        else:
            data["lot_id"] = int(lot_raw)
    day, day_error = _parse_date_field(form.get("date"))
    if day_error:
        errors["date"] = day_error
    else:
        data["date"] = day
    kg, kg_error = _parse_number(form.get("kg_green"), "Los kg producidos", allow_zero=True)
    if kg_error:
        errors["kg_green"] = kg_error
    else:
        data["kg_green"] = kg
    factor_raw = domain.clean_line(form.get("conversion_factor"), 20)
    if factor_raw:
        factor, factor_error = _parse_number(factor_raw, "El factor de conversión")
        if factor_error:
            errors["conversion_factor"] = factor_error
        else:
            data["conversion_factor"] = factor
    for field, label in (("dry_matter_pct", "La materia seca (%)"), ("waste_pct", "La merma (%)")):
        raw = domain.clean_line(form.get(field), 20)
        if not raw:
            continue
        value, value_error = _parse_number(raw, label, allow_zero=True, max_value=100)
        if value_error:
            errors[field] = value_error
        else:
            data[field] = value
    next_raw = domain.clean_line(form.get("next_cut_date"), 20)
    if next_raw:
        next_date, next_error = _parse_date_field(next_raw, allow_future=True)
        if next_error:
            errors["next_cut_date"] = next_error
        elif data["date"] and next_date <= data["date"]:
            errors["next_cut_date"] = "El próximo corte debe ser posterior a la fecha del corte."
        else:
            data["next_cut_date"] = next_date
    return data, errors


def _cut_form_from_request(form):
    return {
        "lot_id": form.get("lot_id", ""),
        "date": form.get("date", ""),
        "kg_green": form.get("kg_green", ""),
        "conversion_factor": form.get("conversion_factor", "1") or "1",
        "dry_matter_pct": form.get("dry_matter_pct", ""),
        "waste_pct": form.get("waste_pct", ""),
        "next_cut_date": form.get("next_cut_date", ""),
        "operator": form.get("operator", ""),
        "notes": form.get("notes", ""),
        "correction_reason": form.get("correction_reason", ""),
    }


def _cut_form_context(conn, **overrides):
    context = {
        "active": "pasture",
        "tab": "cortes",
        "lots": pasture.list_lots(conn),
        "cut": None,
        "mode": "new",
        "form": {
            "lot_id": "", "date": date.today().isoformat(), "kg_green": "",
            "conversion_factor": "1", "dry_matter_pct": "", "waste_pct": "",
            "next_cut_date": "", "operator": "", "notes": "", "correction_reason": "",
        },
        "errors": {},
    }
    context.update(overrides)
    return context


@bp.route("/pastos/cortes/nuevo", methods=["GET", "POST"])
def cut_new():
    conn = _db()
    if request.method == "GET":
        form = _cut_form_context(conn)["form"]
        lot_id = request.args.get("lot", type=int)
        if lot_id:
            form["lot_id"] = lot_id
        return render_template("pasture_cut_form.html", **_cut_form_context(conn, form=form))
    data, errors = _validate_cut(conn, request.form)
    if not errors:
        closed_error = pasture.ensure_periods_allowed(conn, [data["date"]], data["reason"])
        if closed_error:
            errors["correction_reason"] = closed_error
    if errors:
        form = _cut_form_from_request(request.form)
        return render_template("pasture_cut_form.html", **_cut_form_context(conn, form=form, errors=errors)), 422
    timestamp = domain.now_iso()
    try:
        with db.transaction(conn):
            cur = conn.execute(
                """INSERT INTO pasture_cuts
                   (lot_id, date, kg_green, conversion_factor, dry_matter_pct, waste_pct,
                    next_cut_date, operator, notes, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)""",
                (
                    data["lot_id"], data["date"], data["kg_green"], data["conversion_factor"],
                    data["dry_matter_pct"], data["waste_pct"], data["next_cut_date"],
                    data["operator"], data["notes"], timestamp, timestamp,
                ),
            )
            cut_id = cur.lastrowid
            pasture.rebuild_cycles(conn, data["lot_id"], timestamp)
            pasture.recalculate_pica_period(conn, pasture.month_of(data["date"]), timestamp)
            pasture.audit(conn, "pasture_cut", cut_id, "create", data["operator"],
                          data["reason"], after={**data, "id": cut_id})
    except db.DB_INTEGRITY_ERRORS:
        conn.rollback()
        errors["date"] = "Ya existe un corte activo para ese lote en esa fecha."
        form = _cut_form_from_request(request.form)
        return render_template("pasture_cut_form.html", **_cut_form_context(conn, form=form, errors=errors)), 422
    return redirect(url_for("pasture.lot_detail", lot_id=data["lot_id"], ok="corte_creado"))


@bp.route("/pastos/cortes/<int:cut_id>/editar", methods=["GET", "POST"])
def cut_edit(cut_id: int):
    conn = _db()
    cut = db.fetch_one(conn, "SELECT * FROM pasture_cuts WHERE id = ?", (cut_id,))
    if cut is None:
        abort(404)
    if request.method == "GET":
        form = {
            "lot_id": cut["lot_id"],
            "date": cut["date"],
            "kg_green": domain.format_number_input(cut["kg_green"]),
            "conversion_factor": domain.format_number_input(cut["conversion_factor"]),
            "dry_matter_pct": domain.format_number_input(cut["dry_matter_pct"]) if cut.get("dry_matter_pct") is not None else "",
            "waste_pct": domain.format_number_input(cut["waste_pct"]) if cut.get("waste_pct") is not None else "",
            "next_cut_date": cut.get("next_cut_date") or "",
            "operator": cut.get("operator") or "",
            "notes": cut.get("notes") or "",
            "correction_reason": "",
        }
        return render_template(
            "pasture_cut_form.html",
            **_cut_form_context(conn, cut=cut, mode="edit", form=form),
        )
    data, errors = _validate_cut(conn, request.form)
    if not errors:
        closed_error = pasture.ensure_periods_allowed(
            conn, [cut["date"], data["date"]], data["reason"]
        )
        if closed_error:
            errors["correction_reason"] = closed_error
    if errors:
        form = _cut_form_from_request(request.form)
        return render_template(
            "pasture_cut_form.html",
            **_cut_form_context(conn, cut=cut, mode="edit", form=form, errors=errors),
        ), 422
    timestamp = domain.now_iso()
    old_month = pasture.month_of(cut["date"])
    new_month = pasture.month_of(data["date"])
    try:
        with db.transaction(conn):
            conn.execute(
                """UPDATE pasture_cuts
                   SET lot_id = ?, date = ?, kg_green = ?, conversion_factor = ?,
                       dry_matter_pct = ?, waste_pct = ?, next_cut_date = ?,
                       operator = ?, notes = ?, updated_at = ?
                   WHERE id = ?""",
                (
                    data["lot_id"], data["date"], data["kg_green"], data["conversion_factor"],
                    data["dry_matter_pct"], data["waste_pct"], data["next_cut_date"],
                    data["operator"], data["notes"], timestamp, cut_id,
                ),
            )
            pasture.rebuild_cycles(conn, data["lot_id"], timestamp)
            if cut["lot_id"] != data["lot_id"]:
                pasture.rebuild_cycles(conn, cut["lot_id"], timestamp)
            pasture.recalculate_pica_periods(conn, {old_month, new_month}, timestamp)
            pasture.audit(conn, "pasture_cut", cut_id, "update", data["operator"],
                          data["reason"], before=cut, after={**data, "id": cut_id})
    except db.DB_INTEGRITY_ERRORS:
        conn.rollback()
        errors["date"] = "Ya existe un corte activo para ese lote en esa fecha."
        form = _cut_form_from_request(request.form)
        return render_template(
            "pasture_cut_form.html",
            **_cut_form_context(conn, cut=cut, mode="edit", form=form, errors=errors),
        ), 422
    return redirect(url_for("pasture.lot_detail", lot_id=data["lot_id"], ok="corte_actualizado"))


@bp.post("/pastos/cortes/<int:cut_id>/eliminar")
def cut_delete(cut_id: int):
    conn = _db()
    cut = db.fetch_one(conn, "SELECT * FROM pasture_cuts WHERE id = ?", (cut_id,))
    if cut is None:
        abort(404)
    reason = _reason()
    closed_error = pasture.ensure_periods_allowed(conn, [cut["date"]], reason)
    if closed_error:
        return _error_redirect("pasture.lot_detail", "periodo_cerrado", lot_id=cut["lot_id"])
    if not reason:
        return _error_redirect("pasture.lot_detail", "motivo_requerido", lot_id=cut["lot_id"])
    timestamp = domain.now_iso()
    with db.transaction(conn):
        conn.execute("DELETE FROM pasture_cuts WHERE id = ?", (cut_id,))
        pasture.rebuild_cycles(conn, cut["lot_id"], timestamp)
        pasture.recalculate_pica_period(conn, pasture.month_of(cut["date"]), timestamp)
        pasture.audit(conn, "pasture_cut", cut_id, "delete", _actor(), reason, before=cut)
    return redirect(url_for("pasture.lot_detail", lot_id=cut["lot_id"], ok="corte_eliminado"))


@bp.get("/pastos/cortes")
def cuts_list():
    conn = _db()
    lot_id = request.args.get("lote", type=int)
    rows = pasture.cycle_report(conn, lot_id=lot_id)
    return render_template(
        "pasture_cuts.html", active="pasture", tab="cortes",
        cycles=rows, lots=pasture.list_lots(conn), lot_id=lot_id,
    )


# ---------------------------------------------------------------------------
# Aplicaciones
# ---------------------------------------------------------------------------


def _application_lines_from_form(conn, form, existing_items=None):
    existing_by_id = {
        item["id"]: item for item in (existing_items or []) if item.get("id") is not None
    }
    supplies = {
        row["id"]: row
        for row in db.fetch_all(conn, "SELECT * FROM supplies ORDER BY name COLLATE NOCASE")
    }
    presentations = {
        row["id"]: row for row in db.fetch_all(conn, "SELECT * FROM supply_presentations")
    }
    supply_ids = form.getlist("line_supply_id")
    presentation_ids = form.getlist("line_presentation_id")
    quantities = form.getlist("line_quantity")
    overrides = form.getlist("line_unit_cost")
    override_reasons = form.getlist("line_override_reason")
    item_ids = form.getlist("line_item_id")
    count = max(
        len(supply_ids), len(presentation_ids), len(quantities), len(overrides),
        len(override_reasons), len(item_ids),
    )
    lines: list[dict] = []
    errors: dict[str, str] = {}

    def value(values, index):
        return values[index] if index < len(values) else ""

    for index in range(count):
        supply_raw = (value(supply_ids, index) or "").strip()
        presentation_raw = (value(presentation_ids, index) or "").strip()
        quantity_raw = (value(quantities, index) or "").strip()
        override_raw = (value(overrides, index) or "").strip()
        override_reason = domain.clean_line(value(override_reasons, index), 200)
        item_raw = (value(item_ids, index) or "").strip()
        if not any([supply_raw, presentation_raw, quantity_raw, override_raw]):
            continue
        prefix = f"line_{index}_"
        line = {
            "item_id": int(item_raw) if item_raw.isdigit() and int(item_raw) in existing_by_id else None,
            "supply_id": None,
            "presentation_id": None,
            "presentation_name": "",
            "presentation_factor": 1.0,
            "quantity": None,
            "base_quantity": None,
            "unit_cost": None,
            "total_cost": 0.0,
            "cost_source": "promedio",
            "cost_override_reason": override_reason,
            "supply_name": "",
            "supply_unit": "",
            "quantity_raw": quantity_raw,
            "override_raw": override_raw,
            "override_reason": override_reason,
            "presentation_raw": presentation_raw,
        }
        if not supply_raw.isdigit() or int(supply_raw) not in supplies:
            errors[prefix + "supply_id"] = "Elige un insumo válido."
        else:
            supply = supplies[int(supply_raw)]
            line["supply_id"] = supply["id"]
            line["supply_name"] = supply["name"]
            line["supply_unit"] = supply["unit"]
            existing_item = existing_by_id.get(line["item_id"]) if line["item_id"] else None
            if existing_item is not None and existing_item.get("supply_id") != supply["id"]:
                line["item_id"] = None
                existing_item = None
            if presentation_raw:
                if not presentation_raw.isdigit() or int(presentation_raw) not in presentations:
                    errors[prefix + "presentation_id"] = "Presentación no válida."
                else:
                    presentation = presentations[int(presentation_raw)]
                    if presentation["supply_id"] != supply["id"]:
                        errors[prefix + "presentation_id"] = "La presentación no pertenece al insumo."
                    else:
                        line["presentation_id"] = presentation["id"]
                        line["presentation_name"] = presentation["name"]
                        line["presentation_factor"] = float(presentation["factor"])
            quantity, quantity_error = _parse_number(quantity_raw, "La cantidad")
            if quantity_error:
                errors[prefix + "quantity"] = quantity_error
            else:
                line["quantity"] = quantity
                line["base_quantity"] = round(quantity * line["presentation_factor"], 6)
            override_value = None
            if override_raw:
                override_value, override_error = _parse_number(
                    override_raw, "El costo manual por " + supply["unit"], allow_zero=False
                )
                if override_error:
                    errors[prefix + "unit_cost"] = override_error
                elif not override_reason:
                    errors[prefix + "override_reason"] = "Indica el motivo del costo manual."
                else:
                    line["unit_cost"] = override_value
                    line["cost_source"] = "manual"
            if line["unit_cost"] is None and not errors.get(prefix + "unit_cost"):
                existing_cost = None
                if existing_item is not None and existing_item.get("cost_source") != "manual":
                    existing_cost = existing_item.get("unit_cost")
                    if existing_cost is not None and float(existing_cost) > 0:
                        line["unit_cost"] = round(float(existing_cost), 6)
                        line["cost_source"] = existing_item.get("cost_source") or "promedio"
                if line["unit_cost"] is None:
                    snapshot = pasture.supply_snapshot(conn, supply["id"])
                    avg = snapshot.get("avg_cost")
                    if avg is not None and float(avg) > 0:
                        line["unit_cost"] = round(float(avg), 6)
                        line["cost_source"] = "promedio"
                    else:
                        reference = pasture.reference_unit_cost(conn, supply["id"])
                        if reference is not None and float(reference) > 0:
                            line["unit_cost"] = round(float(reference), 6)
                            line["cost_source"] = "referencial"
                        else:
                            errors[prefix + "unit_cost"] = (
                                "Este insumo no tiene costo promedio ni compras con precio. "
                                "Escribe un costo manual y su motivo."
                            )
            if line["unit_cost"] is not None and line["base_quantity"] is not None:
                line["total_cost"] = round(line["base_quantity"] * line["unit_cost"], 4)
        lines.append(line)
    if not lines:
        errors["_form"] = "Agrega al menos un insumo aplicado."
    return lines, errors


def _application_stock_conflicts(conn, lines: list[dict], existing_items=None) -> list[tuple[str, float]]:
    demand: dict[int, float] = {}
    for line in lines:
        if line.get("supply_id") and line.get("base_quantity"):
            demand[line["supply_id"]] = demand.get(line["supply_id"], 0.0) + float(line["base_quantity"])
    if existing_items:
        for item in existing_items:
            if item.get("supply_id") and item.get("base_quantity"):
                demand[item["supply_id"]] = demand.get(item["supply_id"], 0.0) - float(item["base_quantity"])
    conflicts = []
    for supply_id, delta in demand.items():
        if abs(delta) < 1e-9:
            continue
        supply = db.fetch_one(conn, "SELECT name FROM supplies WHERE id = ?", (supply_id,))
        if supply is None:
            continue
        current = pasture.supply_snapshot(conn, supply_id)["stock"]
        projected = round(current - delta, 4)
        if projected < -1e-6:
            conflicts.append((supply["name"], projected))
    return conflicts


def _application_form_context(conn, **overrides):
    catalog = pasture.supply_catalog(conn)
    context = {
        "active": "pasture",
        "tab": "aplicaciones",
        "lots": pasture.list_lots(conn),
        "application": None,
        "items": [],
        "mode": "new",
        "form": {
            "lot_id": request.args.get("lot", ""),
            "date": date.today().isoformat(),
            "operator": "",
            "notes": "",
            "allow_negative": False,
            "correction_reason": "",
        },
        "errors": {},
        "catalog": catalog,
        "catalog_json": json.dumps(catalog, ensure_ascii=False),
    }
    context.update(overrides)
    return context


def _application_form_data(form):
    return {
        "lot_id": form.get("lot_id", ""),
        "date": form.get("date", ""),
        "operator": form.get("operator", ""),
        "notes": form.get("notes", ""),
        "allow_negative": bool(form.get("allow_negative")),
        "correction_reason": form.get("correction_reason", ""),
    }


def _parse_application_header(conn, form):
    data = {
        "lot_id": None,
        "date": "",
        "operator": _actor(),
        "notes": domain.clean_block(form.get("notes"), 500),
        "allow_negative": bool(form.get("allow_negative")),
        "reason": _reason(),
    }
    errors: dict[str, str] = {}
    lot_raw = (form.get("lot_id") or "").strip()
    if not lot_raw.isdigit():
        errors["lot_id"] = "Selecciona un lote."
    else:
        lot = db.fetch_one(conn, "SELECT id FROM pasture_lots WHERE id = ?", (int(lot_raw),))
        if lot is None:
            errors["lot_id"] = "El lote no existe."
        else:
            data["lot_id"] = int(lot_raw)
    day, day_error = _parse_date_field(form.get("date"))
    if day_error:
        errors["date"] = day_error
    else:
        data["date"] = day
    return data, errors


@bp.get("/pastos/aplicaciones")
def applications_list():
    conn = _db()
    rows = db.fetch_all(
        conn,
        """SELECT a.*, l.name AS lot_name,
                  COALESCE((SELECT SUM(i.total_cost) FROM pasture_application_items i
                            WHERE i.application_id = a.id), 0) AS total_cost,
                  (SELECT COUNT(*) FROM pasture_application_items i
                   WHERE i.application_id = a.id) AS item_count
           FROM pasture_applications a
           JOIN pasture_lots l ON l.id = a.lot_id
           ORDER BY a.date DESC, a.id DESC LIMIT 150""",
    )
    return render_template(
        "pasture_applications.html", active="pasture", tab="aplicaciones",
        applications=rows, lots=pasture.list_lots(conn),
    )


@bp.route("/pastos/aplicaciones/nueva", methods=["GET", "POST"])
def application_new():
    conn = _db()
    if request.method == "GET":
        return render_template("pasture_application_form.html", **_application_form_context(conn))
    header, errors = _parse_application_header(conn, request.form)
    lines, line_errors = _application_lines_from_form(conn, request.form)
    errors.update(line_errors)
    if not errors:
        closed_error = pasture.ensure_periods_allowed(conn, [header["date"]], header["reason"])
        if closed_error:
            errors["correction_reason"] = closed_error
    if not errors and not header["allow_negative"]:
        conflicts = _application_stock_conflicts(conn, lines)
        if conflicts:
            errors["_form"] = (
                "La aplicación supera el stock actual de: " +
                ", ".join(f"{name} (quedaría {domain.format_quantity(qty)})" for name, qty in conflicts) +
                ". Marca la casilla para confirmar stock negativo."
            )
    if errors:
        context = _application_form_context(
            conn, form=_application_form_data(request.form), items=lines, errors=errors
        )
        return render_template("pasture_application_form.html", **context), 422
    timestamp = domain.now_iso()
    with db.transaction(conn):
        cur = conn.execute(
            """INSERT INTO pasture_applications
               (lot_id, date, operator, notes, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'active', ?, ?)""",
            (header["lot_id"], header["date"], header["operator"], header["notes"], timestamp, timestamp),
        )
        app_id = cur.lastrowid
        for line in lines:
            item_cur = conn.execute(
                """INSERT INTO pasture_application_items
                   (application_id, supply_id, presentation_id, presentation_name,
                    presentation_factor, quantity, base_quantity, unit_cost, total_cost,
                    cost_source, cost_override_reason, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    app_id, line["supply_id"], line["presentation_id"], line["presentation_name"],
                    line["presentation_factor"], line["quantity"], line["base_quantity"],
                    line["unit_cost"], line["total_cost"], line["cost_source"],
                    line["cost_override_reason"], timestamp, timestamp,
                ),
            )
            item_id = item_cur.lastrowid
            conn.execute(
                """INSERT INTO supply_movements
                   (supply_id, date, kind, quantity, unit_cost, total_cost,
                    source_type, source_id, notes, created_at, updated_at)
                   VALUES (?, ?, 'salida', ?, ?, ?, 'pasto_aplicacion', ?, ?, ?, ?)""",
                (
                    line["supply_id"], header["date"], -line["base_quantity"],
                    line["unit_cost"], line["total_cost"], item_id,
                    f"Pasto · {line['supply_name']} · aplicación #{app_id}"[:500],
                    timestamp, timestamp,
                ),
            )
        pasture.audit(conn, "pasture_application", app_id, "create", header["operator"],
                      header["reason"], after={"header": header, "items": [{k: v for k, v in l.items() if k in ("supply_id", "base_quantity", "unit_cost", "total_cost", "cost_source")} for l in lines]})
    return redirect(url_for("pasture.lot_detail", lot_id=header["lot_id"], ok="aplicacion_creada"))


@bp.route("/pastos/aplicaciones/<int:application_id>/editar", methods=["GET", "POST"])
def application_edit(application_id: int):
    conn = _db()
    application = db.fetch_one(conn, "SELECT * FROM pasture_applications WHERE id = ?", (application_id,))
    if application is None:
        abort(404)
    if application["status"] != "active":
        return _error_redirect("pasture.applications_list", "aplicacion_revertida")
    items = db.fetch_all(
        conn,
        """SELECT i.*, s.name AS supply_name, s.unit AS supply_unit
           FROM pasture_application_items i JOIN supplies s ON s.id = i.supply_id
           WHERE i.application_id = ? ORDER BY i.id ASC""",
        (application_id,),
    )
    if request.method == "GET":
        form = {
            "lot_id": application["lot_id"], "date": application["date"],
            "operator": application.get("operator") or "",
            "notes": application.get("notes") or "",
            "allow_negative": False, "correction_reason": "",
        }
        form_items = [
            {
                "item_id": item["id"],
                "supply_id": item["supply_id"],
                "presentation_id": item.get("presentation_id") or "",
                "quantity_raw": domain.format_number_input(item["quantity"]),
                "override_raw": domain.format_number_input(item["unit_cost"]) if item.get("cost_source") == "manual" else "",
                "override_reason": item.get("cost_override_reason") or "",
                "cost_source": item.get("cost_source") or "promedio",
                "unit_cost": item.get("unit_cost"),
                "base_quantity": item.get("base_quantity"),
            }
            for item in items
        ]
        return render_template(
            "pasture_application_form.html",
            **_application_form_context(conn, application=application, mode="edit", form=form, items=form_items),
        )
    header, errors = _parse_application_header(conn, request.form)
    lines, line_errors = _application_lines_from_form(conn, request.form, existing_items=items)
    errors.update(line_errors)
    if not errors:
        closed_error = pasture.ensure_periods_allowed(
            conn, [application["date"], header["date"]], header["reason"]
        )
        if closed_error:
            errors["correction_reason"] = closed_error
    if not errors and not header["allow_negative"]:
        conflicts = _application_stock_conflicts(conn, lines, existing_items=items)
        if conflicts:
            errors["_form"] = (
                "La edición supera el stock actual de: " +
                ", ".join(f"{name} (quedaría {domain.format_quantity(qty)})" for name, qty in conflicts) +
                ". Marca la casilla para confirmar stock negativo."
            )
    if errors:
        context = _application_form_context(
            conn, application=application, mode="edit",
            form=_application_form_data(request.form), items=lines, errors=errors,
        )
        return render_template("pasture_application_form.html", **context), 422
    timestamp = domain.now_iso()
    with db.transaction(conn):
        old_item_ids = [item["id"] for item in items]
        if old_item_ids:
            placeholders = ",".join("?" for _ in old_item_ids)
            conn.execute(
                f"""DELETE FROM supply_movements
                    WHERE source_type = 'pasto_aplicacion' AND source_id IN ({placeholders})""",
                tuple(old_item_ids),
            )
        conn.execute("DELETE FROM pasture_application_items WHERE application_id = ?", (application_id,))
        conn.execute(
            """UPDATE pasture_applications
               SET lot_id = ?, date = ?, operator = ?, notes = ?, updated_at = ? WHERE id = ?""",
            (header["lot_id"], header["date"], header["operator"], header["notes"], timestamp, application_id),
        )
        for line in lines:
            item_cur = conn.execute(
                """INSERT INTO pasture_application_items
                   (application_id, supply_id, presentation_id, presentation_name,
                    presentation_factor, quantity, base_quantity, unit_cost, total_cost,
                    cost_source, cost_override_reason, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    application_id, line["supply_id"], line["presentation_id"], line["presentation_name"],
                    line["presentation_factor"], line["quantity"], line["base_quantity"],
                    line["unit_cost"], line["total_cost"], line["cost_source"],
                    line["cost_override_reason"], timestamp, timestamp,
                ),
            )
            item_id = item_cur.lastrowid
            conn.execute(
                """INSERT INTO supply_movements
                   (supply_id, date, kind, quantity, unit_cost, total_cost,
                    source_type, source_id, notes, created_at, updated_at)
                   VALUES (?, ?, 'salida', ?, ?, ?, 'pasto_aplicacion', ?, ?, ?, ?)""",
                (
                    line["supply_id"], header["date"], -line["base_quantity"],
                    line["unit_cost"], line["total_cost"], item_id,
                    f"Pasto · {line['supply_name']} · aplicación #{application_id}"[:500],
                    timestamp, timestamp,
                ),
            )
        pasture.audit(
            conn, "pasture_application", application_id, "update", header["operator"],
            header["reason"], before={"header": application, "items": items},
            after={"header": header, "lines": [{k: v for k, v in l.items() if k in ("supply_id", "base_quantity", "unit_cost", "total_cost", "cost_source")} for l in lines]},
        )
    return redirect(url_for("pasture.lot_detail", lot_id=header["lot_id"], ok="aplicacion_actualizada"))


@bp.post("/pastos/aplicaciones/<int:application_id>/reversar")
def application_reverse(application_id: int):
    conn = _db()
    application = db.fetch_one(conn, "SELECT * FROM pasture_applications WHERE id = ?", (application_id,))
    if application is None:
        abort(404)
    if application["status"] != "active":
        return _error_redirect("pasture.applications_list", "aplicacion_revertida")
    reason = _reason()
    closed_error = pasture.ensure_periods_allowed(conn, [application["date"]], reason)
    if closed_error:
        return _error_redirect("pasture.lot_detail", "periodo_cerrado", lot_id=application["lot_id"])
    if not reason:
        return _error_redirect("pasture.lot_detail", "motivo_requerido", lot_id=application["lot_id"])
    items = db.fetch_all(
        conn, "SELECT * FROM pasture_application_items WHERE application_id = ? ORDER BY id", (application_id,)
    )
    timestamp = domain.now_iso()
    actor = _actor()
    with db.transaction(conn):
        conn.execute(
            """UPDATE pasture_applications
               SET status = 'reversed', reversal_reason = ?, reversed_at = ?,
                   reversed_by = ?, updated_at = ? WHERE id = ?""",
            (reason, timestamp, actor, timestamp, application_id),
        )
        for item in items:
            conn.execute(
                """INSERT INTO supply_movements
                   (supply_id, date, kind, quantity, unit_cost, total_cost,
                    source_type, source_id, notes, created_at, updated_at)
                   VALUES (?, ?, 'ajuste', ?, ?, ?, 'pasto_reverso', ?, ?, ?, ?)""",
                (
                    item["supply_id"], application["date"], item["base_quantity"],
                    item["unit_cost"], item["total_cost"], item["id"],
                    f"Reverso aplicación #{application_id}"[:500], timestamp, timestamp,
                ),
            )
        pasture.audit(conn, "pasture_application", application_id, "reverse", actor, reason,
                      before={"status": "active", "items": items}, after={"status": "reversed"})
    return redirect(url_for("pasture.lot_detail", lot_id=application["lot_id"], ok="aplicacion_revertida"))


# ---------------------------------------------------------------------------
# Pica pasto
# ---------------------------------------------------------------------------


def _pica_form_context(conn, **overrides):
    catalog = pasture.supply_catalog(conn)
    context = {
        "active": "pasture",
        "tab": "pica",
        "expense": None,
        "mode": "new",
        "supplies": db.fetch_all(conn, "SELECT * FROM supplies ORDER BY name COLLATE NOCASE"),
        "catalog": catalog,
        "catalog_json": json.dumps(catalog, ensure_ascii=False),
        "form": {
            "date": date.today().isoformat(), "kind": "gasolina", "origin": "directo",
            "amount": "", "allocation_percent": "100", "supply_id": "", "supply_quantity": "",
            "unit_cost": "", "notes": "", "operator": "", "allow_negative": False,
            "correction_reason": "",
        },
        "errors": {},
    }
    context.update(overrides)
    return context


def _parse_pica_form(conn, form, existing=None):
    data = {
        "date": "",
        "kind": domain.clean_line(form.get("kind"), 20) or "otro",
        "origin": domain.clean_line(form.get("origin"), 20) or "directo",
        "amount": None,
        "allocation_percent": 100.0,
        "supply_id": None,
        "supply_quantity": None,
        "unit_cost": None,
        "notes": domain.clean_block(form.get("notes"), 500),
        "operator": _actor(),
        "allow_negative": bool(form.get("allow_negative")),
        "reason": _reason(),
    }
    errors: dict[str, str] = {}
    if existing is not None and existing["origin"] == "compra":
        data["origin"] = "compra"
    if data["origin"] not in ("directo", "stock"):
        data["origin"] = "directo"
    if data["kind"] not in pasture.PICA_KINDS:
        data["kind"] = "otro"
    day, day_error = _parse_date_field(form.get("date"))
    if day_error:
        errors["date"] = day_error
    else:
        data["date"] = day
    percent, percent_error = _parse_number(form.get("allocation_percent") or "100", "% de imputación")
    if percent_error or (percent is not None and percent > 100):
        errors["allocation_percent"] = "El % de imputación debe ser mayor que 0 y hasta 100."
    else:
        data["allocation_percent"] = percent
    if data["origin"] == "directo":
        amount, amount_error = _parse_number(form.get("amount"), "El monto")
        if amount_error:
            errors["amount"] = amount_error
        else:
            data["amount"] = round(amount, 2)
    elif data["origin"] == "stock":
        supply_raw = (form.get("supply_id") or "").strip()
        supply = None
        if not supply_raw.isdigit():
            errors["supply_id"] = "Selecciona un insumo."
        else:
            supply = db.fetch_one(conn, "SELECT * FROM supplies WHERE id = ?", (int(supply_raw),))
            if supply is None:
                errors["supply_id"] = "El insumo no existe."
            else:
                data["supply_id"] = supply["id"]
        qty, qty_error = _parse_number(form.get("supply_quantity"), "La cantidad consumida")
        if qty_error:
            errors["supply_quantity"] = qty_error
        else:
            data["supply_quantity"] = qty
        if supply is not None and "supply_quantity" not in errors:
            unit_cost = pasture.reference_unit_cost(conn, supply["id"])
            override_raw = domain.clean_line(form.get("unit_cost"), 30)
            if override_raw:
                override, override_error = _parse_number(override_raw, "El costo unitario", allow_zero=False)
                if override_error:
                    errors["unit_cost"] = override_error
                else:
                    unit_cost = override
            if unit_cost is None:
                errors["unit_cost"] = "El insumo no tiene costo promedio ni compras. Escribe un costo unitario manual."
            else:
                data["unit_cost"] = round(float(unit_cost), 6)
                data["amount"] = round(qty * float(unit_cost), 2)
    else:
        data["amount"] = existing["amount"] if existing else 0.0
    return data, errors


def _pica_stock_check(conn, supply_id: int, quantity: float, existing=None, allow_negative: bool = False):
    current = pasture.supply_snapshot(conn, supply_id)["stock"]
    released = 0.0
    if existing and existing.get("origin") == "stock" and existing.get("supply_id") == supply_id:
        released = float(existing.get("supply_quantity") or 0)
    projected = round(current + released - quantity, 4)
    if projected < -1e-6 and not allow_negative:
        supply = db.fetch_one(conn, "SELECT name FROM supplies WHERE id = ?", (supply_id,))
        return (
            f"El consumo supera el stock de {supply['name'] if supply else 'insumo'} "
            f"(quedaría {domain.format_quantity(projected)}). Marca la casilla para confirmar stock negativo."
        )
    return ""


@bp.get("/pastos/pica")
def pica_list():
    conn = _db()
    raw_month = domain.clean_line(request.args.get("month", ""), 7)
    month = raw_month if domain.parse_date(f"{raw_month}-01") else pasture.current_month()
    start, end = pasture.month_bounds(month)
    expenses = db.fetch_all(
        conn,
        """SELECT e.*, s.name AS supply_name, s.unit AS supply_unit
           FROM pica_expenses e
           LEFT JOIN supplies s ON s.id = e.supply_id
           WHERE e.allocation_period = ?
           ORDER BY e.date DESC, e.id DESC""",
        (month,),
    )
    allocations_by_expense: dict[int, list[dict]] = {}
    for alloc in db.fetch_all(
        conn,
        """SELECT a.*, l.name AS lot_name FROM pica_allocations a
           JOIN pasture_lots l ON l.id = a.lot_id
           WHERE a.period = ? ORDER BY a.amount DESC""",
        (month,),
    ):
        allocations_by_expense.setdefault(alloc["expense_id"], []).append(alloc)
    pending = pasture.pending_pica_expenses(conn)
    period_kg = round(sum(pasture.period_kg_by_lot(conn, month).values()), 4)
    return render_template(
        "pasture_pica.html", active="pasture", tab="pica", month=month,
        month_label=pasture.month_label(month),
        expenses=expenses, allocations_by_expense=allocations_by_expense,
        pending=pending, period_kg=period_kg,
        form=_pica_form_context(conn)["form"],
    )


@bp.route("/pastos/pica/nueva", methods=["GET", "POST"])
def pica_new():
    conn = _db()
    if request.method == "GET":
        return render_template("pasture_pica_form.html", **_pica_form_context(conn))
    data, errors = _parse_pica_form(conn, request.form)
    if not errors:
        closed_error = pasture.ensure_periods_allowed(conn, [data["date"]], data["reason"])
        if closed_error:
            errors["correction_reason"] = closed_error
    if not errors and data["origin"] == "stock":
        stock_error = _pica_stock_check(
            conn, data["supply_id"], data["supply_quantity"], allow_negative=data["allow_negative"]
        )
        if stock_error:
            errors["_form"] = stock_error
    if errors:
        form = _pica_form_context(conn)["form"]
        form.update({
            "date": request.form.get("date", ""), "kind": request.form.get("kind", "otro"),
            "origin": request.form.get("origin", "directo"),
            "amount": request.form.get("amount", ""),
            "allocation_percent": request.form.get("allocation_percent", "100"),
            "supply_id": request.form.get("supply_id", ""),
            "supply_quantity": request.form.get("supply_quantity", ""),
            "unit_cost": request.form.get("unit_cost", ""),
            "notes": request.form.get("notes", ""),
            "operator": request.form.get("operator", ""),
            "allow_negative": bool(request.form.get("allow_negative")),
            "correction_reason": request.form.get("correction_reason", ""),
        })
        return render_template("pasture_pica_form.html", **_pica_form_context(conn, form=form, errors=errors)), 422
    timestamp = domain.now_iso()
    period = pasture.month_of(data["date"])
    with db.transaction(conn):
        cur = conn.execute(
            """INSERT INTO pica_expenses
               (date, kind, origin, amount, allocation_percent, allocation_period,
                supply_id, supply_quantity, unit_cost, notes, operator, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data["date"], data["kind"], data["origin"], data["amount"] or 0,
                data["allocation_percent"], period, data["supply_id"],
                data["supply_quantity"], data["unit_cost"], data["notes"],
                data["operator"], timestamp, timestamp,
            ),
        )
        expense_id = cur.lastrowid
        if data["origin"] == "stock":
            move_cur = conn.execute(
                """INSERT INTO supply_movements
                   (supply_id, date, kind, quantity, unit_cost, total_cost,
                    source_type, source_id, notes, created_at, updated_at)
                   VALUES (?, ?, 'salida', ?, ?, ?, 'pica_consumo', ?, ?, ?, ?)""",
                (
                    data["supply_id"], data["date"], -data["supply_quantity"],
                    data["unit_cost"], data["amount"],
                    expense_id, f"Pica pasto · gasto #{expense_id}"[:500],
                    timestamp, timestamp,
                ),
            )
            conn.execute(
                "UPDATE pica_expenses SET supply_movement_id = ? WHERE id = ?",
                (move_cur.lastrowid, expense_id),
            )
        pasture.recalculate_pica_period(conn, period, timestamp)
        pasture.audit(conn, "pica_expense", expense_id, "create", data["operator"],
                      data["reason"], after={**data, "id": expense_id})
    return redirect(url_for("pasture.pica_list", month=period, ok="pica_creado"))


@bp.route("/pastos/pica/<int:expense_id>/editar", methods=["GET", "POST"])
def pica_edit(expense_id: int):
    conn = _db()
    expense = db.fetch_one(conn, "SELECT * FROM pica_expenses WHERE id = ?", (expense_id,))
    if expense is None:
        abort(404)
    if request.method == "GET":
        form = {
            "date": expense["date"], "kind": expense["kind"], "origin": expense["origin"],
            "amount": domain.format_number_input(expense["amount"]),
            "allocation_percent": domain.format_number_input(expense["allocation_percent"]),
            "supply_id": expense.get("supply_id") or "",
            "supply_quantity": domain.format_number_input(expense.get("supply_quantity")) if expense.get("supply_quantity") is not None else "",
            "unit_cost": domain.format_number_input(expense.get("unit_cost")) if expense.get("unit_cost") is not None else "",
            "notes": expense.get("notes") or "", "operator": expense.get("operator") or "",
            "allow_negative": False, "correction_reason": "",
        }
        return render_template(
            "pasture_pica_form.html",
            **_pica_form_context(conn, expense=expense, mode="edit", form=form),
        )
    if expense["origin"] == "compra":
        # En compras solo se ajustan tipo, % de imputación y notas.
        data = {
            "date": expense["date"], "kind": domain.clean_line(request.form.get("kind"), 20) or "otro",
            "origin": "compra", "amount": expense["amount"],
            "allocation_percent": expense["allocation_percent"], "supply_id": None,
            "supply_quantity": None, "unit_cost": None,
            "notes": domain.clean_block(request.form.get("notes"), 500),
            "operator": _actor(), "allow_negative": False, "reason": _reason(),
        }
        errors: dict[str, str] = {}
        if data["kind"] not in pasture.PICA_KINDS:
            data["kind"] = "otro"
        percent, percent_error = _parse_number(request.form.get("allocation_percent") or "100", "% de imputación")
        if percent_error or (percent is not None and percent > 100):
            errors["allocation_percent"] = "El % de imputación debe ser mayor que 0 y hasta 100."
        else:
            data["allocation_percent"] = percent
        old_period = expense["allocation_period"]
        if not errors:
            closed_error = pasture.ensure_periods_allowed(
                conn, [expense["date"], f"{old_period}-01"], data["reason"]
            )
            if closed_error:
                errors["correction_reason"] = closed_error
        if errors:
            form = _pica_form_context(conn)["form"]
            form.update({
                "date": expense["date"], "kind": data["kind"], "origin": "compra",
                "amount": domain.format_number_input(expense["amount"]),
                "allocation_percent": request.form.get("allocation_percent", "100"),
                "notes": request.form.get("notes", ""), "operator": request.form.get("operator", ""),
                "correction_reason": request.form.get("correction_reason", ""),
            })
            return render_template(
                "pasture_pica_form.html",
                **_pica_form_context(conn, expense=expense, mode="edit", form=form, errors=errors),
            ), 422
        timestamp = domain.now_iso()
        with db.transaction(conn):
            conn.execute(
                """UPDATE pica_expenses SET kind = ?, allocation_percent = ?, notes = ?,
                   updated_at = ? WHERE id = ?""",
                (data["kind"], data["allocation_percent"], data["notes"], timestamp, expense_id),
            )
            pasture.recalculate_pica_period(conn, old_period, timestamp)
            pasture.audit(conn, "pica_expense", expense_id, "update", data["operator"],
                          data["reason"], before=expense, after={**expense, **data})
        return redirect(url_for("pasture.pica_list", month=old_period[:7], ok="pica_actualizado"))

    old_period = expense["allocation_period"]
    data, errors = _parse_pica_form(conn, request.form, existing=expense)
    if not errors:
        closed_error = pasture.ensure_periods_allowed(
            conn, [expense["date"], data["date"], f"{old_period}-01"], data["reason"]
        )
        if closed_error:
            errors["correction_reason"] = closed_error
    if not errors and data["origin"] == "stock":
        stock_error = _pica_stock_check(
            conn, data["supply_id"], data["supply_quantity"], existing=expense,
            allow_negative=data["allow_negative"],
        )
        if stock_error:
            errors["_form"] = stock_error
    if errors:
        form = _pica_form_context(conn)["form"]
        form.update({
            "date": request.form.get("date", ""), "kind": request.form.get("kind", "otro"),
            "origin": data["origin"], "amount": request.form.get("amount", ""),
            "allocation_percent": request.form.get("allocation_percent", "100"),
            "supply_id": request.form.get("supply_id", ""),
            "supply_quantity": request.form.get("supply_quantity", ""),
            "unit_cost": request.form.get("unit_cost", ""),
            "notes": request.form.get("notes", ""), "operator": request.form.get("operator", ""),
            "allow_negative": bool(request.form.get("allow_negative")),
            "correction_reason": request.form.get("correction_reason", ""),
        })
        return render_template(
            "pasture_pica_form.html",
            **_pica_form_context(conn, expense=expense, mode="edit", form=form, errors=errors),
        ), 422
    timestamp = domain.now_iso()
    new_period = pasture.month_of(data["date"])
    with db.transaction(conn):
        if expense.get("supply_movement_id"):
            conn.execute("DELETE FROM supply_movements WHERE id = ?", (expense["supply_movement_id"],))
        conn.execute(
            """UPDATE pica_expenses
               SET date = ?, kind = ?, origin = ?, amount = ?, allocation_percent = ?,
                   allocation_period = ?, supply_id = ?, supply_quantity = ?, unit_cost = ?,
                   supply_movement_id = NULL, notes = ?, operator = ?, updated_at = ?
               WHERE id = ?""",
            (
                data["date"], data["kind"], data["origin"], data["amount"] or 0,
                data["allocation_percent"], new_period, data["supply_id"],
                data["supply_quantity"], data["unit_cost"], data["notes"],
                data["operator"], timestamp, expense_id,
            ),
        )
        if data["origin"] == "stock":
            move_cur = conn.execute(
                """INSERT INTO supply_movements
                   (supply_id, date, kind, quantity, unit_cost, total_cost,
                    source_type, source_id, notes, created_at, updated_at)
                   VALUES (?, ?, 'salida', ?, ?, ?, 'pica_consumo', ?, ?, ?, ?)""",
                (
                    data["supply_id"], data["date"], -data["supply_quantity"],
                    data["unit_cost"], data["amount"], expense_id,
                    f"Pica pasto · gasto #{expense_id}"[:500], timestamp, timestamp,
                ),
            )
            conn.execute(
                "UPDATE pica_expenses SET supply_movement_id = ? WHERE id = ?",
                (move_cur.lastrowid, expense_id),
            )
        pasture.recalculate_pica_periods(conn, {old_period, new_period}, timestamp)
        pasture.audit(conn, "pica_expense", expense_id, "update", data["operator"],
                      data["reason"], before=expense, after={**data, "id": expense_id})
    return redirect(url_for("pasture.pica_list", month=new_period[:7], ok="pica_actualizado"))


@bp.post("/pastos/pica/<int:expense_id>/eliminar")
def pica_delete(expense_id: int):
    conn = _db()
    expense = db.fetch_one(conn, "SELECT * FROM pica_expenses WHERE id = ?", (expense_id,))
    if expense is None:
        abort(404)
    if expense["origin"] == "compra":
        return _error_redirect("pasture.pica_list", "pica_compra_protegida")
    reason = _reason()
    period = expense["allocation_period"]
    closed_error = pasture.ensure_periods_allowed(
        conn, [expense["date"], f"{period}-01"], reason
    )
    if closed_error:
        return _error_redirect("pasture.pica_list", "periodo_cerrado")
    if not reason:
        return _error_redirect("pasture.pica_list", "motivo_requerido")
    timestamp = domain.now_iso()
    with db.transaction(conn):
        if expense.get("supply_movement_id"):
            conn.execute("DELETE FROM supply_movements WHERE id = ?", (expense["supply_movement_id"],))
        conn.execute("DELETE FROM pica_expenses WHERE id = ?", (expense_id,))
        pasture.recalculate_pica_period(conn, period, timestamp)
        pasture.audit(conn, "pica_expense", expense_id, "delete", _actor(), reason, before=expense)
    return redirect(url_for("pasture.pica_list", month=period[:7], ok="pica_eliminado"))


@bp.post("/pastos/pica/pendientes/distribuir")
def pica_distribute_pending():
    conn = _db()
    target = domain.clean_line(request.form.get("period"), 7)
    if not domain.parse_date(f"{target}-01"):
        target = pasture.current_month()
    reason = _reason()
    if not reason:
        return _error_redirect("pasture.pica_list", "motivo_requerido", month=target)
    target_kg = round(sum(pasture.period_kg_by_lot(conn, target).values()), 4)
    if target_kg <= 0:
        return _error_redirect("pasture.pica_list", "pica_periodo_sin_kg", month=target)
    candidates = [
        expense for expense in pasture.pending_pica_expenses(conn)
        if (expense.get("allocation_period") or "") < target
    ]
    if not candidates:
        return _error_redirect("pasture.pica_list", "pica_sin_pendientes", month=target)
    actor = _actor()
    with db.transaction(conn):
        pasture.distribute_pending_pica(conn, target, actor, reason)
    return redirect(url_for("pasture.pica_list", month=target, ok="pica_pendientes_distribuidos"))


# ---------------------------------------------------------------------------
# Finanzas: egresos manuales y entradas de producto
# ---------------------------------------------------------------------------


@bp.get("/pastos/finanzas")
def finance_list():
    conn = _db()
    raw_month = domain.clean_line(request.args.get("month", ""), 7)
    month = raw_month if domain.parse_date(f"{raw_month}-01") else pasture.current_month()
    start, end = pasture.month_bounds(month)
    movements = db.fetch_all(
        conn,
        "SELECT * FROM finance_movements WHERE date >= ? AND date <= ? ORDER BY date DESC, id DESC",
        (start, end),
    )
    inflows = db.fetch_all(
        conn,
        """SELECT i.*, l.name AS lot_name FROM product_inflows i
           LEFT JOIN pasture_lots l ON l.id = i.lot_id
           WHERE i.date >= ? AND i.date <= ? ORDER BY i.date DESC, i.id DESC""",
        (start, end),
    )
    totals: dict[str, float] = {}
    for row in movements:
        totals[row["category"]] = round(totals.get(row["category"], 0.0) + float(row["amount"]), 2)
    return render_template(
        "pasture_finance.html", active="pasture", tab="finanzas", month=month,
        month_label=pasture.month_label(month),
        movements=movements, inflows=inflows, totals=totals,
        categories=pasture.FINANCE_CATEGORIES,
        lots=pasture.list_lots(conn),
        units=pasture.PRODUCT_UNITS,
    )


def _validate_finance_form(form):
    data = {
        "date": "", "category": domain.clean_line(form.get("category"), 20) or "salida",
        "amount": None, "description": domain.clean_block(form.get("description"), 300),
        "notes": domain.clean_block(form.get("notes"), 500),
        "operator": _actor(), "reason": _reason(),
    }
    errors: dict[str, str] = {}
    if data["category"] not in pasture.FINANCE_CATEGORIES:
        data["category"] = "salida"
    day, day_error = _parse_date_field(form.get("date"))
    if day_error:
        errors["date"] = day_error
    else:
        data["date"] = day
    amount, amount_error = _parse_number(form.get("amount"), "El monto")
    if amount_error:
        errors["amount"] = amount_error
    else:
        data["amount"] = round(amount, 2)
    if not data["description"]:
        errors["description"] = "Describe el egreso."
    return data, errors


@bp.route("/pastos/finanzas/egresos/nuevo", methods=["GET", "POST"])
def finance_new():
    conn = _db()
    if request.method == "GET":
        return render_template(
            "pasture_finance_form.html", active="pasture", tab="finanzas", mode="new",
            movement=None, form={"date": date.today().isoformat(), "category": "salida",
                                 "amount": "", "description": "", "notes": "",
                                 "operator": "", "correction_reason": ""},
            errors={}, categories=pasture.FINANCE_CATEGORIES,
        )
    data, errors = _validate_finance_form(request.form)
    if not errors:
        closed_error = pasture.ensure_periods_allowed(conn, [data["date"]], data["reason"])
        if closed_error:
            errors["correction_reason"] = closed_error
    if errors:
        form = {key: request.form.get(key, "") for key in ("date", "category", "amount", "description", "notes", "operator", "correction_reason")}
        return render_template(
            "pasture_finance_form.html", active="pasture", tab="finanzas", mode="new",
            movement=None, form=form, errors=errors, categories=pasture.FINANCE_CATEGORIES,
        ), 422
    timestamp = domain.now_iso()
    with db.transaction(conn):
        cur = conn.execute(
            """INSERT INTO finance_movements
               (date, category, amount, description, notes, operator, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (data["date"], data["category"], data["amount"], data["description"],
             data["notes"], data["operator"], timestamp, timestamp),
        )
        movement_id = cur.lastrowid
        pasture.audit(conn, "finance_movement", movement_id, "create", data["operator"],
                      data["reason"], after={**data, "id": movement_id})
    return redirect(url_for("pasture.finance_list", month=pasture.month_of(data["date"]), ok="egreso_creado"))


@bp.route("/pastos/finanzas/egresos/<int:movement_id>/editar", methods=["GET", "POST"])
def finance_edit(movement_id: int):
    conn = _db()
    movement = db.fetch_one(conn, "SELECT * FROM finance_movements WHERE id = ?", (movement_id,))
    if movement is None:
        abort(404)
    if request.method == "GET":
        form = {
            "date": movement["date"], "category": movement["category"],
            "amount": domain.format_number_input(movement["amount"]),
            "description": movement["description"], "notes": movement["notes"],
            "operator": movement["operator"], "correction_reason": "",
        }
        return render_template(
            "pasture_finance_form.html", active="pasture", tab="finanzas", mode="edit",
            movement=movement, form=form, errors={}, categories=pasture.FINANCE_CATEGORIES,
        )
    data, errors = _validate_finance_form(request.form)
    if not errors:
        closed_error = pasture.ensure_periods_allowed(conn, [movement["date"], data["date"]], data["reason"])
        if closed_error:
            errors["correction_reason"] = closed_error
    if errors:
        form = {key: request.form.get(key, "") for key in ("date", "category", "amount", "description", "notes", "operator", "correction_reason")}
        return render_template(
            "pasture_finance_form.html", active="pasture", tab="finanzas", mode="edit",
            movement=movement, form=form, errors=errors, categories=pasture.FINANCE_CATEGORIES,
        ), 422
    with db.transaction(conn):
        conn.execute(
            """UPDATE finance_movements
               SET date = ?, category = ?, amount = ?, description = ?, notes = ?,
                   operator = ?, updated_at = ? WHERE id = ?""",
            (data["date"], data["category"], data["amount"], data["description"],
             data["notes"], data["operator"], domain.now_iso(), movement_id),
        )
        pasture.audit(conn, "finance_movement", movement_id, "update", data["operator"],
                      data["reason"], before=movement, after={**data, "id": movement_id})
    return redirect(url_for("pasture.finance_list", month=pasture.month_of(data["date"]), ok="egreso_actualizado"))


@bp.post("/pastos/finanzas/egresos/<int:movement_id>/eliminar")
def finance_delete(movement_id: int):
    conn = _db()
    movement = db.fetch_one(conn, "SELECT * FROM finance_movements WHERE id = ?", (movement_id,))
    if movement is None:
        abort(404)
    reason = _reason()
    closed_error = pasture.ensure_periods_allowed(conn, [movement["date"]], reason)
    if closed_error:
        return _error_redirect("pasture.finance_list", "periodo_cerrado")
    if not reason:
        return _error_redirect("pasture.finance_list", "motivo_requerido")
    with db.transaction(conn):
        conn.execute("DELETE FROM finance_movements WHERE id = ?", (movement_id,))
        pasture.audit(conn, "finance_movement", movement_id, "delete", _actor(), reason, before=movement)
    return redirect(url_for("pasture.finance_list", month=pasture.month_of(movement["date"]), ok="egreso_eliminado"))


def _validate_inflow_form(conn, form):
    data = {
        "date": "", "product": domain.clean_line(form.get("product"), 120),
        "quantity": None, "unit": domain.clean_line(form.get("unit"), 20) or "kg",
        "lot_id": None, "notes": domain.clean_block(form.get("notes"), 500),
        "operator": _actor(), "reason": _reason(),
    }
    errors: dict[str, str] = {}
    day, day_error = _parse_date_field(form.get("date"))
    if day_error:
        errors["date"] = day_error
    else:
        data["date"] = day
    if not data["product"]:
        errors["product"] = "Indica el producto."
    if data["unit"] not in pasture.PRODUCT_UNITS:
        data["unit"] = "kg"
    qty, qty_error = _parse_number(form.get("quantity"), "La cantidad")
    if qty_error:
        errors["quantity"] = qty_error
    else:
        data["quantity"] = round(qty, 4)
    lot_raw = (form.get("lot_id") or "").strip()
    if lot_raw and lot_raw.isdigit():
        lot = db.fetch_one(conn, "SELECT id FROM pasture_lots WHERE id = ?", (int(lot_raw),))
        if lot:
            data["lot_id"] = lot["id"]
    return data, errors


@bp.route("/pastos/finanzas/ingresos/nuevo", methods=["GET", "POST"])
def inflow_new():
    conn = _db()
    if request.method == "GET":
        return render_template(
            "pasture_inflow_form.html", active="pasture", tab="finanzas", mode="new",
            inflow=None,
            form={"date": date.today().isoformat(), "product": "", "quantity": "", "unit": "kg",
                  "lot_id": "", "notes": "", "operator": "", "correction_reason": ""},
            errors={}, lots=pasture.list_lots(conn), units=pasture.PRODUCT_UNITS,
        )
    data, errors = _validate_inflow_form(conn, request.form)
    if not errors:
        closed_error = pasture.ensure_periods_allowed(conn, [data["date"]], data["reason"])
        if closed_error:
            errors["correction_reason"] = closed_error
    if errors:
        form = {key: request.form.get(key, "") for key in ("date", "product", "quantity", "unit", "lot_id", "notes", "operator", "correction_reason")}
        return render_template(
            "pasture_inflow_form.html", active="pasture", tab="finanzas", mode="new",
            inflow=None, form=form, errors=errors, lots=pasture.list_lots(conn),
            units=pasture.PRODUCT_UNITS,
        ), 422
    timestamp = domain.now_iso()
    with db.transaction(conn):
        cur = conn.execute(
            """INSERT INTO product_inflows
               (date, product, quantity, unit, lot_id, notes, operator, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (data["date"], data["product"], data["quantity"], data["unit"],
             data["lot_id"], data["notes"], data["operator"], timestamp, timestamp),
        )
        inflow_id = cur.lastrowid
        pasture.audit(conn, "product_inflow", inflow_id, "create", data["operator"],
                      data["reason"], after={**data, "id": inflow_id})
    return redirect(url_for("pasture.finance_list", month=pasture.month_of(data["date"]), ok="ingreso_creado"))


@bp.route("/pastos/finanzas/ingresos/<int:inflow_id>/editar", methods=["GET", "POST"])
def inflow_edit(inflow_id: int):
    conn = _db()
    inflow = db.fetch_one(conn, "SELECT * FROM product_inflows WHERE id = ?", (inflow_id,))
    if inflow is None:
        abort(404)
    if request.method == "GET":
        form = {
            "date": inflow["date"], "product": inflow["product"],
            "quantity": domain.format_number_input(inflow["quantity"]),
            "unit": inflow["unit"], "lot_id": inflow.get("lot_id") or "",
            "notes": inflow["notes"], "operator": inflow["operator"],
            "correction_reason": "",
        }
        return render_template(
            "pasture_inflow_form.html", active="pasture", tab="finanzas", mode="edit",
            inflow=inflow, form=form, errors={}, lots=pasture.list_lots(conn),
            units=pasture.PRODUCT_UNITS,
        )
    data, errors = _validate_inflow_form(conn, request.form)
    if not errors:
        closed_error = pasture.ensure_periods_allowed(conn, [inflow["date"], data["date"]], data["reason"])
        if closed_error:
            errors["correction_reason"] = closed_error
    if errors:
        form = {key: request.form.get(key, "") for key in ("date", "product", "quantity", "unit", "lot_id", "notes", "operator", "correction_reason")}
        return render_template(
            "pasture_inflow_form.html", active="pasture", tab="finanzas", mode="edit",
            inflow=inflow, form=form, errors=errors, lots=pasture.list_lots(conn),
            units=pasture.PRODUCT_UNITS,
        ), 422
    with db.transaction(conn):
        conn.execute(
            """UPDATE product_inflows
               SET date = ?, product = ?, quantity = ?, unit = ?, lot_id = ?, notes = ?,
                   operator = ?, updated_at = ? WHERE id = ?""",
            (data["date"], data["product"], data["quantity"], data["unit"], data["lot_id"],
             data["notes"], data["operator"], domain.now_iso(), inflow_id),
        )
        pasture.audit(conn, "product_inflow", inflow_id, "update", data["operator"],
                      data["reason"], before=inflow, after={**data, "id": inflow_id})
    return redirect(url_for("pasture.finance_list", month=pasture.month_of(data["date"]), ok="ingreso_actualizado"))


@bp.post("/pastos/finanzas/ingresos/<int:inflow_id>/eliminar")
def inflow_delete(inflow_id: int):
    conn = _db()
    inflow = db.fetch_one(conn, "SELECT * FROM product_inflows WHERE id = ?", (inflow_id,))
    if inflow is None:
        abort(404)
    reason = _reason()
    closed_error = pasture.ensure_periods_allowed(conn, [inflow["date"]], reason)
    if closed_error:
        return _error_redirect("pasture.finance_list", "periodo_cerrado")
    if not reason:
        return _error_redirect("pasture.finance_list", "motivo_requerido")
    with db.transaction(conn):
        conn.execute("DELETE FROM product_inflows WHERE id = ?", (inflow_id,))
        pasture.audit(conn, "product_inflow", inflow_id, "delete", _actor(), reason, before=inflow)
    return redirect(url_for("pasture.finance_list", month=pasture.month_of(inflow["date"]), ok="ingreso_eliminado"))


# ---------------------------------------------------------------------------
# Reportes y periodos
# ---------------------------------------------------------------------------


@bp.get("/pastos/reportes/mensual")
def report_monthly():
    conn = _db()
    start, end, label, filters = pasture.resolve_range(request.args)
    report = pasture.monthly_report(conn, start, end, label)
    report["all_inflows"] = report["inflows"]
    return render_template(
        "pasture_report_monthly.html",
        active="pasture",
        tab="reportes",
        report=report,
        month=report["month"],
        can_close=report["start"][:7] == report["end"][:7],
        filters=filters,
    )


@bp.get("/pastos/reportes/mensual.csv")
def report_monthly_csv():
    conn = _db()
    start, end, label, _filters = pasture.resolve_range(request.args)
    report = pasture.monthly_report(conn, start, end, label)
    rows = [
        ["Periodo", label, "", ""],
        ["Compras pasto", report["purchases_pasto"], "", ""],
        ["Salidas / egresos", report["salidas"], "", ""],
        ["Cercas", report["cercas"], "", ""],
        ["Pica pasto (caja)", report["pica_cash"], "", ""],
        ["Pica consumido de stock (costo)", report["pica_stock_cost"], "", ""],
        ["Total egresos", report["total_egresos"], "", ""],
        [],
        ["Compras de insumos de pasto", "", "", ""],
        ["Fecha", "Proveedor", "Insumo", "Monto"],
    ]
    for item in report["pasture_purchases"]:
        rows.append([item["purchase_date"], item.get("supplier") or "", item["supply_name"], item["line_cost"]])
    rows.append([])
    rows.append(["Salidas y gastos manuales", "", "", ""])
    rows.append(["Fecha", "Categoría", "Descripción", "Monto"])
    for item in report["finance_rows"]:
        rows.append([item["date"], item["category"], item["description"], item["amount"]])
    rows.append([])
    rows.append(["Pica pasto", "", "", ""])
    rows.append(["Fecha", "Origen", "Tipo", "Monto"])
    for item in report["pica_rows"]:
        rows.append([item["date"], item["origin"], item["kind"], item["amount"]])
    rows.append([])
    rows.append(["Entradas de producto (físico)", "", "", ""])
    rows.append(["Fecha", "Producto", "Cantidad", "Unidad"])
    for item in report["inflows"]:
        rows.append([item["date"], item["product"], item["quantity"], item["unit"]])
    return _csv_response(
        f"reporte-pasto-{start}-a-{end}.csv",
        ["Concepto", "Dato", "Detalle", "Valor"],
        rows,
    )


def _cycle_filters():
    raw_month = domain.clean_line(request.args.get("month", ""), 7)
    parsed_month = domain.parse_date(f"{raw_month}-01") if raw_month else None
    month = raw_month if parsed_month else ""
    parsed_start = domain.parse_input_date(domain.clean_line(request.args.get("desde", ""), 20))
    parsed_end = domain.parse_input_date(domain.clean_line(request.args.get("hasta", ""), 20))
    date_mode = bool(parsed_start or parsed_end)
    if date_mode:
        start = parsed_start.isoformat() if parsed_start else ""
        end = parsed_end.isoformat() if parsed_end else ""
        if start and end and start > end:
            start, end = end, start
        month_filter = ""
    elif month:
        start, end = pasture.month_bounds(month)
        month_filter = month
    else:
        start = end = ""
        month_filter = ""
    filters = {
        "month": month_filter,
        "desde": start if date_mode else "",
        "hasta": end if date_mode else "",
    }
    return start or None, end or None, filters


@bp.get("/pastos/reportes/ciclo")
def report_cycle():
    conn = _db()
    lot_id = request.args.get("lote", type=int)
    cycle_id = request.args.get("ciclo", type=int)
    start, end, filters = _cycle_filters()
    rows = pasture.cycle_report(conn, lot_id=lot_id, cycle_id=cycle_id, start=start, end=end)
    return render_template(
        "pasture_report_cycle.html", active="pasture", tab="reportes",
        cycles=rows, lots=pasture.list_lots(conn), lot_id=lot_id,
        cycle_id=cycle_id, filters=filters,
    )


@bp.get("/pastos/reportes/ciclo.csv")
def report_cycle_csv():
    conn = _db()
    start, end, _unused_filters = _cycle_filters()
    rows = pasture.cycle_report(
        conn,
        lot_id=request.args.get("lote", type=int),
        cycle_id=request.args.get("ciclo", type=int),
        start=start,
        end=end,
    )
    csv_rows = []
    for row in rows:
        csv_rows.append([
            row["lot_name"], row["previous_cut_date"] or "", row["cut_date"],
            row["kg"], row["area_m2"], row["kg_per_m2"] if row["kg_per_m2"] is not None else "",
            row["input_cost"], row["pica_cost"], row["total_cost"],
            row["cost_per_kg"] if row["cost_per_kg"] is not None else "",
        ])
    return _csv_response(
        "reporte-ciclos-pasto.csv",
        ["Lote", "Corte anterior", "Fecha corte", "Kg", "Área m²", "Kg/m²",
         "Costo insumos", "Costo pica", "Costo total", "Costo por kg"],
        csv_rows,
    )


@bp.post("/pastos/periodos/cerrar")
def period_close():
    conn = _db()
    period = domain.clean_line(request.form.get("period"), 7)
    if not domain.parse_date(f"{period}-01"):
        return _error_redirect("pasture.report_monthly", "periodo_invalido")
    actor = _actor()
    reason = _reason()
    with db.transaction(conn):
        conn.execute(
            """INSERT INTO pasture_period_closes (period, status, actor, reason, updated_at)
               VALUES (?, 'closed', ?, ?, ?)
               ON CONFLICT(period) DO UPDATE SET status = 'closed', actor = excluded.actor,
                   reason = excluded.reason, updated_at = excluded.updated_at""",
            (period, actor, reason, domain.now_iso()),
        )
        pasture.audit(conn, "period_close", None, "close", actor, reason, after={"period": period})
    return redirect(url_for("pasture.report_monthly", month=period, ok="periodo_cerrado"))


@bp.post("/pastos/periodos/reabrir")
def period_reopen():
    conn = _db()
    period = domain.clean_line(request.form.get("period"), 7)
    if not domain.parse_date(f"{period}-01"):
        return _error_redirect("pasture.report_monthly", "periodo_invalido")
    actor = _actor()
    reason = _reason()
    if not reason:
        return _error_redirect("pasture.report_monthly", "periodo_motivo_requerido", month=period)
    with db.transaction(conn):
        conn.execute(
            """INSERT INTO pasture_period_closes (period, status, actor, reason, updated_at)
               VALUES (?, 'open', ?, ?, ?)
               ON CONFLICT(period) DO UPDATE SET status = 'open', actor = excluded.actor,
                   reason = excluded.reason, updated_at = excluded.updated_at""",
            (period, actor, reason, domain.now_iso()),
        )
        pasture.audit(conn, "period_close", None, "reopen", actor, reason, before={"period": period})
    return redirect(url_for("pasture.report_monthly", month=period, ok="periodo_reabierto"))
