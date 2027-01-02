from __future__ import annotations

import re
from datetime import date, timedelta

import db
import pytest
from werkzeug.datastructures import MultiDict


def _rows(sql, params=()):
    conn = db.connect()
    try:
        return db.fetch_all(conn, sql, params)
    finally:
        conn.close()


def _one(sql, params=()):
    rows = _rows(sql, params)
    return rows[0] if rows else None


def _prev_dates():
    today = date.today()
    first = today.replace(day=1)
    prev_end = first - timedelta(days=1)
    prev_start = prev_end.replace(day=1)
    return {
        "month": prev_end.strftime("%Y-%m"),
        "d1": prev_start.isoformat(),
        "d5": prev_end.replace(day=5).isoformat(),
        "d6": prev_end.replace(day=6).isoformat(),
        "d10": prev_end.replace(day=10).isoformat(),
        "d12": prev_end.replace(day=12).isoformat(),
        "d15": prev_end.replace(day=15).isoformat(),
        "d20": prev_end.replace(day=20).isoformat(),
        "end": prev_end.isoformat(),
    }


def _create_lot(client, name: str, area: str = "1000"):
    response = client.post(
        "/pastos/lotes/nuevo",
        data={"name": name, "area_m2": area, "notes": "", "correction_reason": ""},
    )
    assert response.status_code == 302, response.get_data(as_text=True)
    match = re.search(r"/pastos/lotes/(\d+)", response.headers["Location"])
    assert match
    return int(match.group(1))


def _create_supply(client, name: str, *, category="Fertilizante", unit="kg", **extra):
    data = {
        "name": name,
        "category": category,
        "unit": unit,
        "min_stock": "",
        "notes": "",
        "formula_type": "none",
        "dose_ml": "",
        "per_kg": "",
        "options": "",
        "rounding": "integer",
        "initial_quantity": "",
        "initial_unit_cost": "",
        "initial_date": extra.pop("initial_date", date.today().isoformat()),
    }
    data.update(extra)
    response = client.post("/insumos/nuevo", data=data)
    assert response.status_code == 302, response.get_data(as_text=True)
    match = re.search(r"/insumos/(\d+)", response.headers["Location"])
    assert match
    return int(match.group(1))


def _purchase(client, *, date_iso, lines, total="", extra=None):
    form = MultiDict()
    form.add("date", date_iso)
    form.add("supplier", "Proveedor prueba")
    form.add("invoice_number", "F-1")
    form.add("total", total)
    form.add("notes", "")
    form.add("operator", "Tester")
    form.add("correction_reason", "")
    for line in lines:
        form.add("line_supply_id", str(line.get("supply_id", "")))
        form.add("line_presentation_id", str(line.get("presentation_id", "")))
        form.add("line_quantity", str(line.get("quantity", "")))
        form.add("line_unit_cost", str(line.get("line_cost", "")))
        form.add("line_cost_center", line.get("cost_center", ""))
        form.add("line_new_name", "")
        form.add("line_new_category", "Medicina")
        form.add("line_new_unit", "ml")
    if extra:
        for key, value in extra.items():
            form[key] = value
    return client.post("/insumos/compras/nueva", data=form)


def _apply(client, lot_id, date_iso, lines, **extra):
    form = MultiDict()
    form.add("lot_id", str(lot_id))
    form.add("date", date_iso)
    form.add("operator", "Tester")
    form.add("notes", "")
    for line in lines:
        form.add("line_item_id", str(line.get("item_id", "")))
        form.add("line_supply_id", str(line.get("supply_id", "")))
        form.add("line_presentation_id", str(line.get("presentation_id", "")))
        form.add("line_quantity", str(line.get("quantity", "")))
        form.add("line_unit_cost", str(line.get("unit_cost", "")))
        form.add("line_override_reason", line.get("reason", ""))
    for key, value in extra.items():
        form[key] = value
    return client.post("/pastos/fertilizaciones/nueva", data=form)


def _cut(client, lot_id, date_iso, kg, **extra):
    data = {
        "lot_id": str(lot_id),
        "date": date_iso,
        "kg_green": str(kg),
        "conversion_factor": "1",
        "next_cut_date": "",
        "operator": "Tester",
        "notes": "",
        "correction_reason": "",
    }
    data.update(extra)
    return client.post("/pastos/cortes/nuevo", data=data)


def _pica(client, date_iso, amount, **extra):
    data = {
        "date": date_iso,
        "kind": "gasolina",
        "origin": "directo",
        "amount": str(amount),
        "allocation_percent": "100",
        "notes": "",
        "operator": "Tester",
        "correction_reason": "",
    }
    data.update(extra)
    return client.post("/pastos/pica/nueva", data=data)


def test_pasture_lots_area_history_purchase_fertilizante_and_cost_center(client):
    dates = _prev_dates()
    # 20 lotes base disponibles al inicio.
    assert _one("SELECT COUNT(*) AS n FROM pasture_lots")["n"] == 20
    assert client.get("/pastos").status_code == 200

    lot_id = _create_lot(client, "Potrero Prueba", "1000")
    edited = client.post(
        f"/pastos/lotes/{lot_id}/editar",
        data={"name": "Potrero Prueba", "area_m2": "1250", "notes": "Ampliado", "correction_reason": "Toma de medidas"},
    )
    assert edited.status_code == 302
    history = _rows("SELECT * FROM pasture_lot_area_history WHERE lot_id = ? ORDER BY id", (lot_id,))
    assert [h["new_area_m2"] for h in history] == [1000.0, 1250.0]

    supply_id = _create_supply(client, "Urea 46%")
    pres = client.post(f"/insumos/{supply_id}/presentaciones", data={"name": "Bulto 50 kg", "factor": "50"})
    assert pres.status_code == 302
    pres_id = _one("SELECT id FROM supply_presentations WHERE supply_id = ?", (supply_id,))["id"]

    saved = _purchase(
        client,
        date_iso=dates["d10"],
        lines=[{"supply_id": supply_id, "presentation_id": pres_id, "quantity": 2, "line_cost": 300000}],
    )
    assert saved.status_code == 302, saved.get_data(as_text=True)
    item = _one("SELECT * FROM purchase_items ORDER BY id DESC LIMIT 1")
    assert item["cost_center"] == "pasto"
    assert item["base_quantity"] == 100.0
    assert item["line_cost"] == 300000.0

    # Un destino explícito manda sobre el automático.
    gas_id = _create_supply(client, "Gasolina prueba", category="Materiales", unit="L")
    saved2 = _purchase(
        client,
        date_iso=dates["d10"],
        lines=[{"supply_id": gas_id, "quantity": 5, "line_cost": 50000, "cost_center": "pica"}],
    )
    assert saved2.status_code == 302
    synced = _one("SELECT * FROM pica_expenses WHERE origin = 'compra' ORDER BY id DESC LIMIT 1")
    assert synced and synced["purchase_id"] and synced["amount"] == 50000.0
    purchase_id = synced["purchase_id"]

    # Invalidar el costo desde la factura no cambia el snapshot de la aplicación.
    app = _apply(client, lot_id, dates["d15"], [{"supply_id": supply_id, "presentation_id": pres_id, "quantity": 1}])
    assert app.status_code == 302, app.get_data(as_text=True)
    app_item = _one("SELECT * FROM pasture_application_items ORDER BY id DESC LIMIT 1")
    assert app_item["base_quantity"] == 50.0
    assert abs(app_item["unit_cost"] - 3000.0) < 1e-6
    assert app_item["cost_source"] == "promedio"

    edited_purchase = client.post(
        f"/insumos/compras/{_one('SELECT purchase_id FROM purchase_items WHERE cost_center = ? ORDER BY id LIMIT 1', ('pasto',))['purchase_id']}/editar",
        data=MultiDict([
            ("date", dates["d10"]), ("supplier", "Proveedor prueba"),
            ("invoice_number", "F-1"), ("total", "400000"), ("notes", ""),
            ("line_supply_id", str(supply_id)), ("line_presentation_id", str(pres_id)),
            ("line_quantity", "2"), ("line_unit_cost", "400000"), ("line_cost_center", "pasto"),
        ]),
    )
    assert edited_purchase.status_code == 302, edited_purchase.get_data(as_text=True)
    after_edit = _one("SELECT * FROM pasture_application_items ORDER BY id DESC LIMIT 1")
    assert after_edit["unit_cost"] == app_item["unit_cost"]
    assert after_edit["total_cost"] == app_item["total_cost"]
    # La sincronización de pica no duplica y el borrado de la compra limpia el gasto.
    assert _one("SELECT COUNT(*) AS n FROM pica_expenses WHERE purchase_id = ?", (purchase_id,))["n"] == 1
    removed = client.post(f"/insumos/compras/{purchase_id}/eliminar")
    assert removed.status_code == 302
    assert _one("SELECT COUNT(*) AS n FROM pica_expenses WHERE purchase_id = ?", (purchase_id,))["n"] == 0


def test_stock_application_confirmation_manual_cost_and_reversal(client):
    dates = _prev_dates()
    lot_id = _create_lot(client, "Potrero Stock")
    supply_id = _create_supply(
        client, "Fertilizante Stock", initial_quantity="10", initial_unit_cost="2000", initial_date=dates["d1"]
    )

    def stock():
        return round(sum(r["quantity"] for r in _rows("SELECT quantity FROM supply_movements WHERE supply_id = ?", (supply_id,))), 4)

    assert stock() == 10.0
    blocked = _apply(client, lot_id, dates["d5"], [{"supply_id": supply_id, "quantity": 20}])
    assert blocked.status_code == 422
    assert "supera el stock actual" in blocked.get_data(as_text=True)
    assert stock() == 10.0

    confirmed = _apply(client, lot_id, dates["d5"], [{"supply_id": supply_id, "quantity": 20}], allow_negative="1")
    assert confirmed.status_code == 302
    assert stock() == -10.0
    app_row = _one("SELECT * FROM pasture_applications ORDER BY id DESC LIMIT 1")
    move = _one("SELECT * FROM supply_movements WHERE source_type = 'pasto_aplicacion' ORDER BY id DESC LIMIT 1")
    assert move["quantity"] == -20.0 and move["supply_id"] == supply_id

    # Reverso: exige motivo, restaura stock con ajuste y queda auditado.
    no_reason = client.post(f"/pastos/fertilizaciones/{app_row['id']}/reversar", data={})
    assert no_reason.status_code == 302 and "error=motivo_requerido" in no_reason.headers["Location"]
    reversed_resp = client.post(
        f"/pastos/fertilizaciones/{app_row['id']}/reversar",
        data={"correction_reason": "Error de digitación", "operator": "Tester"},
    )
    assert reversed_resp.status_code == 302
    assert stock() == 10.0
    assert _one("SELECT status FROM pasture_applications WHERE id = ?", (app_row["id"],))["status"] == "reversed"
    rev_move = _one("SELECT * FROM supply_movements WHERE source_type = 'pasto_reverso' ORDER BY id DESC LIMIT 1")
    assert rev_move["quantity"] == 20.0 and rev_move["kind"] == "ajuste"
    audit_row = _one("SELECT * FROM operation_audit WHERE entity = 'pasture_application' AND action = 'reverse' ORDER BY id DESC LIMIT 1")
    assert audit_row["reason"] == "Error de digitación" and audit_row["actor"] == "Tester"

    # Insumo sin costo: no se permite $0 silencioso; exige costo manual y motivo.
    no_cost = _create_supply(client, "Sin Costo")
    missing = _apply(client, lot_id, dates["d6"], [{"supply_id": no_cost, "quantity": 2}])
    assert missing.status_code == 422
    assert "Escribe un costo manual" in missing.get_data(as_text=True)
    zero = _apply(client, lot_id, dates["d6"], [{"supply_id": no_cost, "quantity": 2, "unit_cost": "0", "reason": "x"}])
    assert zero.status_code == 422
    no_reason_cost = _apply(client, lot_id, dates["d6"], [{"supply_id": no_cost, "quantity": 2, "unit_cost": "1500"}])
    assert no_reason_cost.status_code == 422
    assert "Indica el motivo del costo manual" in no_reason_cost.get_data(as_text=True)
    manual = _apply(
        client, lot_id, dates["d6"],
        [{"supply_id": no_cost, "quantity": 2, "unit_cost": "1500", "reason": "Cotización local"}],
        allow_negative="1",
    )
    assert manual.status_code == 302
    manual_item = _one("SELECT * FROM pasture_application_items ORDER BY id DESC LIMIT 1")
    assert manual_item["cost_source"] == "manual"
    assert manual_item["unit_cost"] == 1500.0
    assert manual_item["cost_override_reason"] == "Cotización local"


def test_cuts_cycles_pica_proration_residue_zero_kg_and_pending(client):
    dates = _prev_dates()
    lot_a = _create_lot(client, "Potrero A", "500")
    lot_b = _create_lot(client, "Potrero B", "500")
    lot_c = _create_lot(client, "Potrero C", "500")
    lot_zero = _create_lot(client, "Potrero Cero", "500")

    assert _cut(client, lot_a, dates["d5"], 30).status_code == 302
    assert _cut(client, lot_a, dates["d20"], 70, next_cut_date=dates["end"]).status_code == 302
    assert _cut(client, lot_b, dates["d10"], 100).status_code == 302
    assert _cut(client, lot_c, dates["d15"], 100).status_code == 302
    assert _cut(client, lot_zero, dates["d15"], 0).status_code == 302

    cycles_a = _rows("SELECT * FROM pasture_cycles WHERE lot_id = ? ORDER BY cut_date", (lot_a,))
    assert [(c["previous_cut_date"], c["cut_date"]) for c in cycles_a] == [
        (None, dates["d5"]), (dates["d5"], dates["d20"])
    ]
    cycles_zero = _rows("SELECT * FROM pasture_cycles WHERE lot_id = ?", (lot_zero,))
    assert len(cycles_zero) == 1

    # Gasto de pica de 10 entre tres lotes con igual kg: residuo va al de mayor kg (primero).
    resp = _pica(client, dates["d5"], 10)
    assert resp.status_code == 302, resp.get_data(as_text=True)
    allocs = _rows("SELECT * FROM pica_allocations WHERE period = ? ORDER BY lot_id", (dates["month"],))
    assert len(allocs) == 3
    assert round(sum(a["amount"] for a in allocs), 2) == 10.0
    assert any(a["amount"] == 3.34 for a in allocs)
    assert sorted(a["amount"] for a in allocs) == [3.33, 3.33, 3.34]
    assert _rows("SELECT * FROM pica_allocations WHERE lot_id = ?", (lot_zero,)) == []

    # Reporte por ciclo: kg=0 => costo/kg None y kg/m2 0; lote A reparte pica entre sus dos cortes.
    from pasture import cycle_report
    conn = db.connect()
    try:
        report_a = cycle_report(conn, lot_id=lot_a)
        report_zero = cycle_report(conn, lot_id=lot_zero)
    finally:
        conn.close()
    # A tiene 100 kg del total de 300 kg (A 100 + B 100 + C 100) => recibe 3.34.
    assert round(sum(r["pica_cost"] for r in report_a), 2) == 3.34
    assert report_zero[0]["kg"] == 0
    assert report_zero[0]["cost_per_kg"] is None
    assert report_zero[0]["kg_per_m2"] == 0.0

    # Prorrateo con % imputación y sin kg en el mes: queda pendiente y se distribuye con auditoría.
    empty_month_date = (date.today().replace(day=1) - timedelta(days=60)).replace(day=10)
    empty_period = empty_month_date.strftime("%Y-%m")
    if empty_period == dates["month"]:
        empty_month_date = empty_month_date.replace(day=10)
    pending_resp = _pica(client, empty_month_date.isoformat(), 50, allocation_percent="50")
    assert pending_resp.status_code == 302
    pending_expense = _one("SELECT * FROM pica_expenses ORDER BY id DESC LIMIT 1")
    assert _rows("SELECT * FROM pica_allocations WHERE expense_id = ?", (pending_expense["id"],)) == []

    # Distribuir a un mes sin kg se rechaza; a un mes con producción se reparte y audita.
    no_kg = client.post(
        "/pastos/pica/pendientes/distribuir",
        data={"period": empty_period, "correction_reason": "Sin base", "operator": "Tester"},
    )
    assert "error=pica_periodo_sin_kg" in no_kg.headers["Location"]
    distributed = client.post(
        "/pastos/pica/pendientes/distribuir",
        data={"period": dates["month"], "correction_reason": "Primer corte", "operator": "Tester"},
    )
    assert distributed.status_code == 302
    assert "ok=pica_pendientes_distribuidos" in distributed.headers["Location"]
    after = _one("SELECT * FROM pica_expenses WHERE id = ?", (pending_expense["id"],))
    assert after["allocation_period"] == dates["month"]
    allocs2 = _rows("SELECT * FROM pica_allocations WHERE expense_id = ?", (pending_expense["id"],))
    assert round(sum(a["amount"] for a in allocs2), 2) == 25.0  # 50% de 50
    dist_audit = _one("SELECT * FROM operation_audit WHERE action = 'distribution_change' ORDER BY id DESC LIMIT 1")
    assert dist_audit["reason"] == "Primer corte"

    # Consumo de pica desde stock: mueve inventario y calcula costo.
    supply_id = _create_supply(
        client, "Aceite pica", category="Materiales", unit="L",
        initial_quantity="4", initial_unit_cost="10000", initial_date=dates["d1"],
    )
    stock_pica = _pica(
        client, dates["d5"], "", origin="stock", supply_id=supply_id,
        supply_quantity="1", allocation_percent="100",
    )
    assert stock_pica.status_code == 302, stock_pica.get_data(as_text=True)
    exp = _one("SELECT * FROM pica_expenses WHERE origin = 'stock' ORDER BY id DESC LIMIT 1")
    assert exp["amount"] == 10000.0 and exp["unit_cost"] == 10000.0
    move = _one("SELECT * FROM supply_movements WHERE source_type = 'pica_consumo' ORDER BY id DESC LIMIT 1")
    assert move["quantity"] == -1.0
    blocked = _pica(
        client, dates["d6"], "", origin="stock", supply_id=supply_id,
        supply_quantity="10",
    )
    assert blocked.status_code == 422 and "supera el stock" in blocked.get_data(as_text=True)


def test_reports_csv_and_period_close(client):
    dates = _prev_dates()
    lot_id = _create_lot(client, "Potrero Reporte")
    fert_id = _create_supply(client, "Abono Reporte")

    saved = _purchase(
        client,
        date_iso=dates["d10"],
        lines=[
            {"supply_id": fert_id, "quantity": 2, "line_cost": 2000, "cost_center": "pasto"},
        ],
    )
    assert saved.status_code == 302

    cercas_purchase = _purchase(
        client,
        date_iso=dates["d10"],
        lines=[{"supply_id": fert_id, "quantity": 1, "line_cost": 500, "cost_center": "cercas"}],
    )
    assert cercas_purchase.status_code == 302

    pica_purchase = _purchase(
        client,
        date_iso=dates["d10"],
        lines=[{"supply_id": fert_id, "quantity": 1, "line_cost": 400, "cost_center": "pica"}],
    )
    assert pica_purchase.status_code == 302
    _cut(client, lot_id, dates["d15"], 100)

    report = client.get(f"/pastos/reportes/mensual?month={dates['month']}")
    assert report.status_code == 200
    html = report.get_data(as_text=True)
    assert "Abono Reporte" in html and "Compras de pasto" in html
    assert "/pastos/finanzas" not in html

    from pasture import monthly_report
    conn = db.connect()
    try:
        data = monthly_report(conn, dates["d1"], dates["end"], "Periodo prueba")
    finally:
        conn.close()
    assert data["purchases_pasto"] == 2000.0
    assert data["cercas"] == 500.0
    assert data["pica_cash"] == 400.0
    assert data["total_egresos"] == 2900.0

    csv_month = client.get(f"/pastos/reportes/mensual.csv?month={dates['month']}")
    assert csv_month.status_code == 200
    assert "Compras pasto" in csv_month.get_data(as_text=True)
    csv_cycle = client.get(f"/pastos/reportes/ciclo.csv?lote={lot_id}")
    assert csv_cycle.status_code == 200
    assert "Costo por kg" in csv_cycle.get_data(as_text=True)
    assert client.get(f"/pastos/reportes/ciclo?lote={lot_id}").status_code == 200

    # Rango Desde/Hasta tiene prioridad sobre el mes en el reporte mensual.
    ranged = client.get(f"/pastos/reportes/mensual?month=1999-01&desde={dates['d1']}&hasta={dates['end']}")
    assert ranged.status_code == 200
    assert "Abono Reporte" in ranged.get_data(as_text=True)

    # Cierre de periodo: bloquea mutaciones sin motivo y permite corregir con motivo.
    close = client.post(
        "/pastos/periodos/cerrar",
        data={"period": dates["month"], "operator": "Tester", "correction_reason": "Conciliado"},
    )
    assert close.status_code == 302
    blocked_cut = _cut(client, lot_id, dates["d20"], 10)
    assert blocked_cut.status_code == 422
    assert "está cerrado" in blocked_cut.get_data(as_text=True)
    blocked_app = _apply(client, lot_id, dates["d20"], [{"supply_id": fert_id, "quantity": 1}])
    assert blocked_app.status_code == 422
    blocked_purchase = _purchase(
        client, date_iso=dates["d20"],
        lines=[{"supply_id": fert_id, "quantity": 1, "line_cost": 100, "cost_center": "pasto"}],
    )
    assert blocked_purchase.status_code == 422
    allowed_cut = _cut(
        client, lot_id, dates["d20"], 10,
        correction_reason="Ajuste autorizado", operator="Tester",
    )
    assert allowed_cut.status_code == 302
    reopen_no_reason = client.post("/pastos/periodos/reabrir", data={"period": dates["month"]})
    assert "error=periodo_motivo_requerido" in reopen_no_reason.headers["Location"]
    reopen = client.post(
        "/pastos/periodos/reabrir",
        data={"period": dates["month"], "operator": "Tester", "correction_reason": "Corrección pendiente"},
    )
    assert reopen.status_code == 302 and "ok=periodo_reabierto" in reopen.headers["Location"]
    audit = _rows("SELECT * FROM operation_audit WHERE entity = 'period_close' ORDER BY id")
    assert [a["action"] for a in audit] == ["close", "reopen"]


def test_pasture_pages_and_edit_forms_render(client):
    dates = _prev_dates()
    lot_id = _create_lot(client, "Potrero Render", "800")
    supply_id = _create_supply(
        client, "Urea Render", initial_quantity="5", initial_unit_cost="1000", initial_date=dates["d1"]
    )
    purchase_resp = _purchase(
        client, date_iso=dates["d10"],
        lines=[{"supply_id": supply_id, "quantity": 1, "line_cost": 1000, "cost_center": "pasto"}],
    )
    assert purchase_resp.status_code == 302
    pica_purchase = _purchase(
        client, date_iso=dates["d10"],
        lines=[{"supply_id": supply_id, "quantity": 1, "line_cost": 1000, "cost_center": "pica"}],
    )
    assert pica_purchase.status_code == 302
    app_resp = _apply(client, lot_id, dates["d12"], [{"supply_id": supply_id, "quantity": 1}])
    assert app_resp.status_code == 302
    cut_resp = _cut(client, lot_id, dates["d15"], 100, next_cut_date=dates["d20"])
    assert cut_resp.status_code == 302
    cut_id = _one("SELECT id FROM pasture_cuts WHERE lot_id = ? ORDER BY id DESC LIMIT 1", (lot_id,))["id"]
    app_id = _one("SELECT id FROM pasture_applications WHERE lot_id = ? ORDER BY id DESC LIMIT 1", (lot_id,))["id"]
    pica_resp = _pica(client, dates["d5"], 500)
    assert pica_resp.status_code == 302
    pica_id = _one("SELECT id FROM pica_expenses WHERE origin = 'directo' ORDER BY id DESC LIMIT 1")["id"]
    compra_pica_id = _one("SELECT id FROM pica_expenses WHERE origin = 'compra' ORDER BY id DESC LIMIT 1")["id"]
    urls = [
        "/",
        "/pastos",
        "/pastos?archivados=1",
        "/pastos/lotes/nuevo",
        f"/pastos/lotes/{lot_id}",
        f"/pastos/lotes/{lot_id}/editar",
        "/pastos/cortes",
        f"/pastos/cortes/nuevo?lot={lot_id}",
        f"/pastos/cortes/{cut_id}/editar",
        "/pastos/fertilizaciones",
        f"/pastos/fertilizaciones/nueva?lot={lot_id}",
        f"/pastos/fertilizaciones/{app_id}/editar",
        f"/pastos/pica?month={dates['month']}",
        "/pastos/pica/nueva",
        f"/pastos/pica/{pica_id}/editar",
        f"/pastos/pica/{compra_pica_id}/editar",
        f"/pastos/reportes/mensual?month={dates['month']}",
        f"/pastos/reportes/mensual.csv?month={dates['month']}",
        f"/pastos/reportes/ciclo?lote={lot_id}",
        f"/pastos/reportes/ciclo.csv?lote={lot_id}",
    ]
    for url in urls:
        response = client.get(url)
        assert response.status_code == 200, f"{url} -> {response.status_code}"


def test_pasture_legacy_application_urls_redirect(client):
    legacy = client.get("/pastos/aplicaciones?x=1")
    assert legacy.status_code == 301
    assert legacy.headers["Location"].endswith("/pastos/fertilizaciones?x=1")
    new = client.get("/pastos/aplicaciones/nueva")
    assert new.status_code == 308
    assert new.headers["Location"].endswith("/pastos/fertilizaciones/nueva")


def test_lot_mobile_cards_and_fertilizer_cost_breakdown(client):
    dates = _prev_dates()
    lot_id = _create_lot(client, "Potrero Desglose", "1000")
    supply_id = _create_supply(
        client, "Fertilizante Desglose", initial_quantity="10", initial_unit_cost="2500", initial_date=dates["d1"]
    )
    cut_resp = _cut(client, lot_id, dates["d5"], 100, next_cut_date=dates["d20"])
    assert cut_resp.status_code == 302
    app_resp = _apply(client, lot_id, dates["d10"], [{"supply_id": supply_id, "quantity": 2}])
    assert app_resp.status_code == 302

    dashboard = client.get("/pastos").get_data(as_text=True)
    assert "pasture-lot-cards" in dashboard
    assert "pasture-lot-table-wrap" in dashboard
    assert "pasture-lot-card__name" in dashboard
    assert "Próximo corte" in dashboard

    detail = client.get(f"/pastos/lotes/{lot_id}").get_data(as_text=True)
    assert "Costo fertilizantes ciclo abierto" in detail
    assert "Fertilizantes aplicados" in detail
    assert "Fertilizante Desglose" in detail
    assert "Costo unitario ($)" in detail
    assert "$ 5.000,00" in detail or "5.000,00" in detail
    assert "Al registrar el próximo corte" in detail


@pytest.mark.parametrize(
    ("url", "tab"),
    [
        ("/pastos", "resumen"),
        ("/pastos/cortes", "cortes"),
        ("/pastos/fertilizaciones", "aplicaciones"),
        ("/pastos/pica", "pica"),
        ("/pastos/reportes/mensual", "reportes"),
    ],
)
def test_pasture_tabs_mark_current_page(client, url, tab):
    response = client.get(url)
    assert response.status_code == 200
    bar = response.get_data(as_text=True).split('class="pasture-tabs"', 1)[1].split("</div>", 1)[0]
    current = re.findall(r'data-pasture-tab="(\w+)" aria-current="page"', bar)
    assert current == [tab]
    assert bar.count("is-active") == 1
