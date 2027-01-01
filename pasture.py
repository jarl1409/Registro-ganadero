"""Reglas de negocio y cálculos del módulo Costos de producción de pasto."""

from __future__ import annotations

import json
import math
from datetime import date, timedelta

import db
import domain

COST_CENTERS = ("pasto", "pica", "cercas", "general")
PICA_KINDS = ("mantenimiento", "gasolina", "aceite", "otro")
FINANCE_CATEGORIES = ("salida", "cercas", "otro")
PRODUCT_UNITS = ("kg", "unidad", "L")
ALLOWED_SUPPLY_CATEGORIES = domain.SUPPLY_CATEGORIES


def month_of(value: object) -> str:
    text = str(value or "")[:10]
    return text[:7] if len(text) >= 7 and text[4] == "-" else ""


def month_bounds(month: str) -> tuple[str, str]:
    parsed = domain.parse_date(f"{month}-01")
    if parsed is None:
        today = date.today()
        parsed = today.replace(day=1)
    if parsed.month == 12:
        end = date(parsed.year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(parsed.year, parsed.month + 1, 1) - timedelta(days=1)
    return parsed.isoformat(), end.isoformat()


def current_month() -> str:
    return date.today().isoformat()[:7]


def month_label(month: str) -> str:
    parsed = domain.parse_date(f"{str(month or '')[:7]}-01")
    if parsed is None:
        return "—"
    names = (
        "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
        "agosto", "septiembre", "octubre", "noviembre", "diciembre",
    )
    return f"{names[parsed.month - 1]} de {parsed.year}"


def clean_actor(value: object) -> str:
    return domain.clean_line(value, 120) or domain.OPERADOR_POR_DEFECTO


def parse_money(value: object, *, allow_zero: bool = True) -> float | None:
    return domain.parse_supply_number(value, allow_zero=allow_zero)


def round_money(value: float) -> float:
    return round(float(value or 0), 2)


def audit(conn, entity: str, entity_id, action: str, actor: str, reason: str = "",
          before=None, after=None) -> None:
    conn.execute(
        """INSERT INTO operation_audit
           (entity, entity_id, action, actor, reason, before_json, after_json, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            entity,
            entity_id,
            action,
            clean_actor(actor),
            domain.clean_line(reason, 300),
            json.dumps(before, ensure_ascii=False) if before is not None else "",
            json.dumps(after, ensure_ascii=False) if after is not None else "",
            domain.now_iso(),
        ),
    )


def period_is_closed(conn, period: str) -> bool:
    row = db.fetch_one(
        conn,
        "SELECT status FROM pasture_period_closes WHERE period = ?",
        (period,),
    )
    return bool(row and row.get("status") == "closed")


def closed_periods_in(conn, dates: list[str]) -> list[str]:
    periods = sorted({month_of(value) for value in dates if month_of(value)})
    closed = []
    for period in periods:
        if period_is_closed(conn, period):
            closed.append(period)
    return closed


def ensure_periods_allowed(conn, dates: list[str], reason: str) -> str:
    closed = closed_periods_in(conn, dates)
    if closed and not domain.clean_line(reason, 300):
        return (
            "El periodo " + ", ".join(closed) +
            " está cerrado. Escribe un motivo de corrección o reábrelo desde el reporte mensual."
        )
    return ""


# ---------------------------------------------------------------------------
# Insumos, stock y costos
# ---------------------------------------------------------------------------


def supply_movements(conn, supply_id: int) -> list[dict]:
    return db.fetch_all(
        conn,
        "SELECT * FROM supply_movements WHERE supply_id = ? ORDER BY date ASC, id ASC",
        (supply_id,),
    )


def supply_snapshot(conn, supply_id: int) -> dict:
    snapshot = domain.calculate_supply_stock(supply_movements(conn, supply_id))
    return snapshot


def reference_unit_cost(conn, supply_id: int) -> float | None:
    """Costo promedio actual; si no hay movimientos con costo, última compra.

    Un costo 0 no se considera válido para valorizar producción: se exige
    costo manual explícito o una compra/unidad con precio mayor que 0.
    """
    snapshot = supply_snapshot(conn, supply_id)
    avg_cost = snapshot.get("avg_cost")
    if avg_cost is not None and float(avg_cost) > 0:
        return round(float(avg_cost), 6)
    row = db.fetch_one(
        conn,
        """
        SELECT i.line_cost, i.base_quantity
        FROM purchase_items i
        JOIN purchases p ON p.id = i.purchase_id
        WHERE i.supply_id = ? AND i.base_quantity > 0 AND i.line_cost > 0
        ORDER BY p.date DESC, i.id DESC
        LIMIT 1
        """,
        (supply_id,),
    )
    if row and row.get("base_quantity"):
        return round(float(row["line_cost"]) / float(row["base_quantity"]), 6)
    return None


def supply_catalog(conn) -> list[dict]:
    supplies = db.fetch_all(
        conn, "SELECT * FROM supplies ORDER BY name COLLATE NOCASE ASC"
    )
    presentations = db.fetch_all(
        conn, "SELECT * FROM supply_presentations ORDER BY name COLLATE NOCASE ASC"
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
    result = []
    for supply in supplies:
        snapshot = supply_snapshot(conn, supply["id"])
        avg_cost = snapshot.get("avg_cost")
        if avg_cost is not None and float(avg_cost) <= 0:
            avg_cost = None
        result.append(
            {
                "id": supply["id"],
                "name": supply["name"],
                "unit": supply["unit"],
                "category": supply["category"],
                "stock": snapshot["stock"],
                "avg_cost": avg_cost,
                "reference_cost": reference_unit_cost(conn, supply["id"]),
                "presentations": by_supply.get(supply["id"], []),
            }
        )
    return result


def supply_catalog_json(conn) -> str:
    return json.dumps(supply_catalog(conn), ensure_ascii=False)


# ---------------------------------------------------------------------------
# Lotes y cortes
# ---------------------------------------------------------------------------


def lot_or_404(conn, lot_id: int) -> dict:
    row = db.fetch_one(conn, "SELECT * FROM pasture_lots WHERE id = ?", (lot_id,))
    if row is None:
        from flask import abort

        abort(404)
    return row


def list_lots(conn, include_archived: bool = False) -> list[dict]:
    where = "" if include_archived else "WHERE active = 1"
    lots = db.fetch_all(
        conn,
        f"SELECT * FROM pasture_lots {where} ORDER BY id ASC",
    )
    for lot in lots:
        latest = db.fetch_one(
            conn,
            """SELECT * FROM pasture_cuts
               WHERE lot_id = ? AND status = 'active'
               ORDER BY date DESC, id DESC LIMIT 1""",
            (lot["id"],),
        )
        lot["last_cut"] = latest
        lot["kg_month"] = cut_kg_month(conn, lot["id"], current_month())
        lot["next_cut_date"] = latest.get("next_cut_date") if latest else None
        lot["open_cost"] = open_cycle_summary(conn, lot)
    return lots


def cut_kg(cut: dict) -> float:
    return round(float(cut.get("kg_green") or 0) * float(cut.get("conversion_factor") or 1), 4)


def rebuild_cycles(conn, lot_id: int, timestamp: str) -> None:
    cuts = db.fetch_all(
        conn,
        """SELECT * FROM pasture_cuts
           WHERE lot_id = ? AND status = 'active'
           ORDER BY date ASC, id ASC""",
        (lot_id,),
    )
    conn.execute("DELETE FROM pasture_cycles WHERE lot_id = ?", (lot_id,))
    previous = None
    for cut in cuts:
        conn.execute(
            """INSERT INTO pasture_cycles
               (lot_id, cut_id, previous_cut_date, cut_date, next_cut_date, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                lot_id,
                cut["id"],
                previous,
                cut["date"],
                cut.get("next_cut_date") or None,
                timestamp,
            ),
        )
        previous = cut["date"]


def cut_kg_month(conn, lot_id: int, period: str) -> float:
    start, end = month_bounds(period)
    rows = db.fetch_all(
        conn,
        """SELECT kg_green, conversion_factor FROM pasture_cuts
           WHERE lot_id = ? AND status = 'active' AND date >= ? AND date <= ?""",
        (lot_id, start, end),
    )
    return round(sum(cut_kg(row) for row in rows), 4)


def period_kg_by_lot(conn, period: str) -> dict[int, float]:
    start, end = month_bounds(period)
    rows = db.fetch_all(
        conn,
        """SELECT lot_id, kg_green, conversion_factor FROM pasture_cuts
           WHERE status = 'active' AND date >= ? AND date <= ?""",
        (start, end),
    )
    result: dict[int, float] = {}
    for row in rows:
        result[row["lot_id"]] = round(result.get(row["lot_id"], 0.0) + cut_kg(row), 4)
    return result


def applications_between(conn, lot_id: int, start: str | None, end: str) -> list[dict]:
    clauses = ["a.lot_id = ?", "a.status = 'active'", "a.date <= ?"]
    params: list = [lot_id, end]
    if start:
        clauses.append("a.date > ?")
        params.append(start)
    return db.fetch_all(
        conn,
        f"""SELECT a.*, COALESCE(SUM(i.total_cost), 0) AS input_cost,
                   COALESCE(SUM(i.base_quantity), 0) AS base_quantity
            FROM pasture_applications a
            LEFT JOIN pasture_application_items i ON i.application_id = a.id
            WHERE {' AND '.join(clauses)}
            GROUP BY a.id
            ORDER BY a.date DESC, a.id DESC""",
        tuple(params),
    )


def open_cycle_summary(conn, lot: dict) -> dict:
    latest = db.fetch_one(
        conn,
        """SELECT * FROM pasture_cuts
           WHERE lot_id = ? AND status = 'active'
           ORDER BY date DESC, id DESC LIMIT 1""",
        (lot["id"],),
    )
    start = latest["date"] if latest else None
    today = date.today().isoformat()
    apps = applications_between(conn, lot["id"], start, today)
    cost = round(sum(float(a.get("input_cost") or 0) for a in apps), 2)
    return {"start": start, "cost": cost, "applications": len(apps)}


# ---------------------------------------------------------------------------
# Pica pasto y prorrateo
# ---------------------------------------------------------------------------


def recalculate_pica_period(conn, period: str, timestamp: str | None = None) -> None:
    if not month_of(f"{period}-01"):
        return
    timestamp = timestamp or domain.now_iso()
    conn.execute("DELETE FROM pica_allocations WHERE period = ?", (period,))
    lots_kg = {lot_id: kg for lot_id, kg in period_kg_by_lot(conn, period).items() if kg > 0}
    total_kg = round(sum(lots_kg.values()), 4)
    if total_kg <= 0:
        return
    expenses = db.fetch_all(
        conn,
        "SELECT * FROM pica_expenses WHERE allocation_period = ? ORDER BY id ASC",
        (period,),
    )
    ordered_lots = sorted(lots_kg.items(), key=lambda item: (-item[1], item[0]))
    for expense in expenses:
        allocatable = round_money(
            float(expense["amount"]) * float(expense["allocation_percent"]) / 100.0
        )
        if allocatable <= 0:
            continue
        base_amounts = [
            (lot_id, kg, round_money(allocatable * kg / total_kg))
            for lot_id, kg in ordered_lots
        ]
        # El residuo de redondeo va al lote de mayor producción (primero).
        residual = round_money(allocatable - sum(item[2] for item in base_amounts))
        for index, (lot_id, kg, amount) in enumerate(base_amounts):
            if index == 0:
                amount = round_money(amount + residual)
            conn.execute(
                """INSERT INTO pica_allocations
                   (expense_id, period, lot_id, kg, amount, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (expense["id"], period, lot_id, kg, amount, timestamp),
            )


def recalculate_pica_periods(conn, periods, timestamp: str | None = None) -> None:
    for period in sorted({p for p in periods if p}):
        recalculate_pica_period(conn, period, timestamp)


def pending_pica_expenses(conn, period: str | None = None) -> list[dict]:
    clauses = ["NOT EXISTS (SELECT 1 FROM pica_allocations a WHERE a.expense_id = e.id)"]
    params: list = []
    if period:
        clauses.append("e.allocation_period = ?")
        params.append(period)
    return db.fetch_all(
        conn,
        f"""SELECT e.* FROM pica_expenses e
            WHERE {' AND '.join(clauses)}
            ORDER BY e.date ASC, e.id ASC""",
        tuple(params),
    )


def distribute_pending_pica(conn, target_period: str, actor: str, reason: str = "") -> list[str]:
    pending = db.fetch_all(
        conn,
        """SELECT e.* FROM pica_expenses e
           WHERE NOT EXISTS (SELECT 1 FROM pica_allocations a WHERE a.expense_id = e.id)
             AND e.allocation_period < ?
           ORDER BY e.id ASC""",
        (target_period,),
    )
    old_periods: set[str] = set()
    for expense in pending:
        old_periods.add(expense["allocation_period"])
        audit(
            conn, "pica_expense", expense["id"], "distribution_change", actor, reason,
            before={"allocation_period": expense["allocation_period"]},
            after={"allocation_period": target_period},
        )
        conn.execute(
            "UPDATE pica_expenses SET allocation_period = ?, updated_at = ? WHERE id = ?",
            (target_period, domain.now_iso(), expense["id"]),
        )
    old_periods.discard(target_period)
    recalculate_pica_periods(conn, old_periods | {target_period})
    return sorted(old_periods)


def clear_purchase_pica(conn, purchase_id: int) -> set[str]:
    rows = db.fetch_all(
        conn,
        "SELECT DISTINCT allocation_period FROM pica_expenses WHERE purchase_id = ? AND origin = 'compra'",
        (purchase_id,),
    )
    periods = {row["allocation_period"] for row in rows}
    conn.execute(
        "DELETE FROM pica_expenses WHERE purchase_id = ? AND origin = 'compra'",
        (purchase_id,),
    )
    return periods


def sync_purchase_pica(conn, purchase_id: int, purchase_date: str, supplier: str = "",
                       invoice_number: str = "") -> set[str]:
    old_periods = clear_purchase_pica(conn, purchase_id)
    timestamp = domain.now_iso()
    period = month_of(purchase_date)
    note = "Compra"
    if supplier:
        note += f" · {supplier}"
    if invoice_number:
        note += f" · Factura {invoice_number}"
    items = db.fetch_all(
        conn,
        """SELECT i.*, s.name AS supply_name FROM purchase_items i
           JOIN supplies s ON s.id = i.supply_id
           WHERE i.purchase_id = ? AND i.cost_center = 'pica' ORDER BY i.id ASC""",
        (purchase_id,),
    )
    for item in items:
        conn.execute(
            """INSERT INTO pica_expenses
               (date, kind, origin, amount, allocation_percent, allocation_period,
                purchase_id, purchase_item_id, notes, operator, created_at, updated_at)
               VALUES (?, 'otro', 'compra', ?, 100, ?, ?, ?, ?, ?, ?, ?)""",
            (
                purchase_date,
                round_money(item["line_cost"]),
                period,
                purchase_id,
                item["id"],
                f"{note} · {item['supply_name']}"[:500],
                "Sistema",
                timestamp,
                timestamp,
            ),
        )
    affected = old_periods | {period}
    recalculate_pica_periods(conn, affected, timestamp)
    return affected


# ---------------------------------------------------------------------------
# Reportes
# ---------------------------------------------------------------------------


def resolve_range(args) -> tuple[str, str, str, dict]:
    """Devuelve desde, hasta, etiqueta y filtros normalizados.

    Si se envían fechas Desde/Hasta válidas, el rango tiene prioridad sobre el
    mes (tal como indica el formulario). Si no hay fechas, se usa ?month y, si
    tampoco viene, el mes actual.
    """
    raw_month = domain.clean_line(args.get("month", ""), 7)
    valid_month = raw_month if raw_month and domain.parse_date(f"{raw_month}-01") else ""
    parsed_desde = domain.parse_input_date(domain.clean_line(args.get("desde", ""), 20))
    parsed_hasta = domain.parse_input_date(domain.clean_line(args.get("hasta", ""), 20))
    date_mode = bool(parsed_desde or parsed_hasta)
    if date_mode:
        base_month = valid_month or current_month()
        default_start, default_end = month_bounds(base_month)
        start = parsed_desde.isoformat() if parsed_desde else default_start
        end = parsed_hasta.isoformat() if parsed_hasta else default_end
        month_filter = ""
    else:
        base_month = valid_month or current_month()
        start, end = month_bounds(base_month)
        month_filter = base_month
    if start > end:
        start, end = end, start
    if start == end:
        label = domain.format_date(start)
    elif (
        start[:7] == end[:7]
        and start == month_bounds(start[:7])[0]
        and end == month_bounds(start[:7])[1]
    ):
        label = domain.format_date_long(start)
    else:
        label = f"{domain.format_date(start)} a {domain.format_date(end)}"
    filters = {
        "month": month_filter,
        "desde": start if date_mode else "",
        "hasta": end if date_mode else "",
    }
    return start, end, label, filters


def monthly_report(conn, start: str, end: str, label: str) -> dict:
    purchase_rows = db.fetch_all(
        conn,
        """
        SELECT i.*, p.date AS purchase_date, p.supplier, p.invoice_number,
               s.name AS supply_name, s.unit AS supply_unit
        FROM purchase_items i
        JOIN purchases p ON p.id = i.purchase_id
        JOIN supplies s ON s.id = i.supply_id
        WHERE p.date >= ? AND p.date <= ?
        ORDER BY p.date DESC, i.id DESC
        """,
        (start, end),
    )
    purchases_by_center: dict[str, float] = {}
    pasture_purchases = []
    for item in purchase_rows:
        center = item.get("cost_center") or "general"
        purchases_by_center[center] = round(
            purchases_by_center.get(center, 0.0) + float(item["line_cost"] or 0), 2
        )
        if center == "pasto":
            pasture_purchases.append(item)

    finance_rows = db.fetch_all(
        conn,
        "SELECT * FROM finance_movements WHERE date >= ? AND date <= ? ORDER BY date DESC, id DESC",
        (start, end),
    )
    finance_by_category: dict[str, float] = {}
    for row in finance_rows:
        cat = row["category"]
        finance_by_category[cat] = round(
            finance_by_category.get(cat, 0.0) + float(row["amount"] or 0), 2
        )

    pica_rows = db.fetch_all(
        conn,
        """SELECT e.*, s.name AS supply_name FROM pica_expenses e
           LEFT JOIN supplies s ON s.id = e.supply_id
           WHERE e.date >= ? AND e.date <= ? ORDER BY e.date DESC, e.id DESC""",
        (start, end),
    )
    pica_cash = round(
        sum(float(r["amount"]) for r in pica_rows if r["origin"] in ("directo", "compra")),
        2,
    )
    pica_stock_cost = round(
        sum(float(r["amount"]) for r in pica_rows if r["origin"] == "stock"),
        2,
    )
    pending_pica = db.fetch_all(
        conn,
        """SELECT e.* FROM pica_expenses e
           WHERE e.date >= ? AND e.date <= ?
             AND NOT EXISTS (SELECT 1 FROM pica_allocations a WHERE a.expense_id = e.id)
           ORDER BY e.date DESC, e.id DESC""",
        (start, end),
    )

    inflows = db.fetch_all(
        conn,
        """SELECT i.*, l.name AS lot_name FROM product_inflows i
           LEFT JOIN pasture_lots l ON l.id = i.lot_id
           WHERE i.date >= ? AND i.date <= ? ORDER BY i.date DESC, i.id DESC""",
        (start, end),
    )
    inflow_totals: dict[str, dict] = {}
    for row in inflows:
        key = row["unit"]
        entry = inflow_totals.setdefault(key, {"unit": key, "quantity": 0.0, "count": 0})
        entry["quantity"] = round(entry["quantity"] + float(row["quantity"]), 4)
        entry["count"] += 1

    purchases_pasto = round(purchases_by_center.get("pasto", 0.0), 2)
    purchases_cercas = round(purchases_by_center.get("cercas", 0.0), 2)
    salidas = round(
        finance_by_category.get("salida", 0.0) + finance_by_category.get("otro", 0.0), 2
    )
    cercas = round(purchases_cercas + finance_by_category.get("cercas", 0.0), 2)
    total_egresos = round(purchases_pasto + salidas + cercas + pica_cash, 2)

    closed = period_is_closed(conn, start[:7]) if start[:7] == end[:7] else False

    return {
        "start": start,
        "end": end,
        "label": label,
        "month": start[:7],
        "closed": closed,
        "purchases_pasto": purchases_pasto,
        "purchases_by_center": purchases_by_center,
        "pasture_purchases": pasture_purchases,
        "salidas": salidas,
        "cercas": cercas,
        "pica_cash": pica_cash,
        "pica_stock_cost": pica_stock_cost,
        "total_egresos": total_egresos,
        "finance_rows": finance_rows,
        "pica_rows": pica_rows,
        "pending_pica": pending_pica,
        "inflows": inflows,
        "inflow_totals": list(inflow_totals.values()),
    }


def pica_share_for_cycle(conn, lot_id: int, cut: dict, period: str) -> float:
    kg = cut_kg(cut)
    if kg <= 0:
        return 0.0
    lot_month_kg = cut_kg_month(conn, lot_id, period)
    if lot_month_kg <= 0:
        return 0.0
    row = db.fetch_one(
        conn,
        """SELECT COALESCE(SUM(amount), 0) AS total FROM pica_allocations
           WHERE lot_id = ? AND period = ?""",
        (lot_id, period),
    )
    allocation = float(row["total"] or 0) if row else 0.0
    return round_money(allocation * kg / lot_month_kg)


def cycle_report(conn, lot_id: int | None = None, cycle_id: int | None = None,
                 start: str | None = None, end: str | None = None) -> list[dict]:
    clauses = ["c.status = 'active'"]
    params: list = []
    if lot_id:
        clauses.append("cy.lot_id = ?")
        params.append(lot_id)
    if cycle_id:
        clauses.append("cy.id = ?")
        params.append(cycle_id)
    if start:
        clauses.append("cy.cut_date >= ?")
        params.append(start)
    if end:
        clauses.append("cy.cut_date <= ?")
        params.append(end)
    cycles = db.fetch_all(
        conn,
        f"""SELECT cy.*, c.kg_green, c.conversion_factor, c.operator, c.notes,
                   c.next_cut_date, l.name AS lot_name, l.area_m2
            FROM pasture_cycles cy
            JOIN pasture_cuts c ON c.id = cy.cut_id
            JOIN pasture_lots l ON l.id = cy.lot_id
            WHERE {' AND '.join(clauses)}
            ORDER BY cy.cut_date DESC, cy.id DESC""",
        tuple(params),
    )
    rows = []
    for cycle in cycles:
        kg = cut_kg(cycle)
        area = float(cycle.get("area_m2") or 0)
        apps = applications_between(conn, cycle["lot_id"], cycle["previous_cut_date"], cycle["cut_date"])
        input_cost = round(sum(float(a.get("input_cost") or 0) for a in apps), 2)
        pica_cost = pica_share_for_cycle(conn, cycle["lot_id"], cycle, month_of(cycle["cut_date"]))
        total_cost = round(input_cost + pica_cost, 2)
        cycle.update(
            {
                "kg": kg,
                "kg_per_m2": 0.0 if kg == 0 else (round(kg / area, 4) if area > 0 else None),
                "input_cost": input_cost,
                "pica_cost": pica_cost,
                "total_cost": total_cost,
                "cost_per_kg": round(total_cost / kg, 4) if kg > 0 else None,
                "area_m2": area,
                "applications_count": len(apps),
            }
        )
        rows.append(cycle)
    return rows


def upcoming_cuts(conn, limit: int = 8) -> list[dict]:
    rows = db.fetch_all(
        conn,
        """
        SELECT l.id, l.name, l.area_m2, c.date AS last_cut_date, c.next_cut_date
        FROM pasture_lots l
        JOIN pasture_cuts c ON c.id = (
            SELECT c2.id FROM pasture_cuts c2
            WHERE c2.lot_id = l.id AND c2.status = 'active'
            ORDER BY c2.date DESC, c2.id DESC LIMIT 1
        )
        WHERE l.active = 1 AND c.next_cut_date IS NOT NULL AND c.next_cut_date <> ''
        ORDER BY c.next_cut_date ASC, l.id ASC
        LIMIT ?
        """,
        (limit,),
    )
    today = date.today()
    for row in rows:
        parsed = domain.parse_date(row["next_cut_date"])
        row["days"] = (parsed - today).days if parsed else None
        if row["days"] is not None and row["days"] < 0:
            row["state"] = "overdue"
        elif row["days"] == 0:
            row["state"] = "today"
        elif row["days"] is not None and row["days"] <= 7:
            row["state"] = "soon"
        else:
            row["state"] = "ok"
    return rows
