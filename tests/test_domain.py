from __future__ import annotations

from datetime import date

import pytest

from domain import (
    age_info,
    animal_ear_tag_sort_key,
    animal_search_score,
    age_short,
    calculate_herd_weight_summary,
    calculate_reminders,
    calculate_supply_consumption,
    calculate_supply_stock,
    calculate_weight_gain,
    calculate_weight_metrics,
    describe_product_formula,
    dose_in_supply_unit,
    format_date,
    format_date_long,
    format_date_medium,
    format_number,
    format_number_input,
    format_quantity,
    format_signed,
    normalize_search_text,
    parse_date,
    parse_dose_ml,
    parse_kg,
    product_formula_payload,
    reminder_counts,
    resolve_product_name,
    suggest_dose_ml,
    supply_status,
    validate_animal_form,
    validate_manual_movement_form,
    validate_presentation_form,
    validate_formula_fields,
    validate_supply_form,
    validate_vaccination_form,
    validate_weight_form,
)


def test_format_dates_and_numbers():
    assert parse_date("2026-12-28") == date(2026, 12, 28)
    assert parse_date("2026-2-8") is None
    assert parse_date("2026-02-30") is None
    assert parse_date(None) is None

    assert format_date("2026-12-28") == "28/12/2026"
    assert format_date_long("2026-12-28") == "28 de diciembre de 2026"
    assert format_date_medium("2026-01-02") == "02 ene 2026"
    assert format_date(None) == "—"

    assert format_number(1234.5, 1) == "1.234,5"
    assert format_number(0.0, 2) == "0,00"
    assert format_number(None) == "—"
    assert format_number("no-numero") == "—"

    assert format_signed(10.0, 1) == "+10,0"
    assert format_signed(-2.5, 2) == "−2,50"
    assert format_signed(0, 1) == "0,0"
    assert format_signed(None) == "—"


def test_age_calculation():
    today = date(2026, 12, 28)
    info = age_info("2024-12-28", today=today)
    assert info["years"] == 2
    assert info["months"] == 24
    assert info["short"] == "2 a"
    assert info["long"] == "2 años"

    info = age_info("2024-09-15", today=today)
    assert info["short"] == "2 a 3 m"
    assert info["long"] == "2 años y 3 meses"

    assert age_short("2026-11-20", today=today) == "1 mes"
    assert age_short("2026-12-20", today=today) == "8 días"
    assert age_short("2026-12-27", today=today) == "1 día"
    assert age_short("2027-01-01", today=today) == "—"
    assert age_short(None, today=today) == "—"


def test_weight_metrics_with_unordered_rows():
    weights = [
        {"id": 2, "date": "2026-01-11", "kg": 310.0},
        {"id": 3, "date": "2026-01-21", "kg": 308.0},
        {"id": 1, "date": "2026-01-01", "kg": 300.0},
    ]
    metrics = calculate_weight_metrics(weights)

    assert [row["date"] for row in metrics["rows_asc"]] == [
        "2026-01-01",
        "2026-01-11",
        "2026-01-21",
    ]
    assert [row["date"] for row in metrics["rows_desc"]] == [
        "2026-01-21",
        "2026-01-11",
        "2026-01-01",
    ]

    first, second, third = metrics["rows_asc"]
    assert first["diff"] is None and first["adg"] is None
    assert second["diff"] == 10.0
    assert second["days_since_prev"] == 10
    assert second["adg"] == 1.0
    assert third["diff"] == -2.0
    assert third["adg"] == -0.2

    assert metrics["total_gain"] == 8.0
    assert metrics["span_days"] == 20
    assert metrics["avg_daily_gain"] == 0.4
    assert metrics["count"] == 3


def test_weight_metrics_empty_and_single():
    empty = calculate_weight_metrics([])
    assert empty["count"] == 0
    assert empty["first"] is None
    assert empty["total_gain"] is None

    single = calculate_weight_metrics(
        [{"id": 1, "date": "2026-01-01", "kg": 300.0}]
    )
    assert single["count"] == 1
    assert single["last"]["kg"] == 300.0
    assert single["total_gain"] is None
    assert single["avg_daily_gain"] is None


def test_reminders_only_latest_product_and_alert_window():
    today = date(2026, 12, 28)
    rows = [
        # Producto A: la dosis más reciente está vencida; la antigua se ignora.
        {"id": 1, "animal_id": 1, "date": "2026-01-01", "product": "Aftosa", "next_due_date": "2026-12-31"},
        {"id": 2, "animal_id": 1, "date": "2026-06-01", "product": "aftosa", "next_due_date": "2026-12-20"},
        # Producto B: vence dentro de 8 días.
        {"id": 3, "animal_id": 1, "date": "2026-11-01", "product": "Clostridial", "next_due_date": "2027-01-05"},
        # Producto C: vence hoy.
        {"id": 4, "animal_id": 2, "date": "2026-11-01", "product": "Rabia", "next_due_date": "2026-12-28"},
        # Producto D: falta más de 30 días, no entra en alertas.
        {"id": 5, "animal_id": 2, "date": "2026-11-01", "product": "Leptospira", "next_due_date": "2027-03-01"},
        # Producto E: la dosis más reciente no tiene próxima fecha; la antigua no debe sonar.
        {"id": 6, "animal_id": 3, "date": "2025-01-01", "product": "Brucelosis", "next_due_date": "2025-02-01"},
        {"id": 7, "animal_id": 3, "date": "2026-01-01", "product": "Brucelosis", "next_due_date": None},
    ]
    enriched, alerts = calculate_reminders(rows, today=today)

    by_id = {row["id"]: row for row in enriched}
    assert by_id[1]["reminder_state"] is None
    assert by_id[2]["reminder_state"] == "overdue"
    assert by_id[2]["reminder_days"] == -8
    assert by_id[2]["reminder_label"] == "Vencida hace 8 días"
    assert by_id[3]["reminder_state"] == "soon"
    assert by_id[3]["reminder_label"] == "Vence en 8 días"
    assert by_id[4]["reminder_state"] == "today"
    assert by_id[4]["reminder_label"] == "Vence hoy"
    assert by_id[5]["reminder_state"] == "later"
    assert by_id[5]["reminder_label"] == "Vence el 01/03/2027"
    assert by_id[6]["reminder_state"] is None
    assert by_id[7]["reminder_state"] is None

    assert [alert["id"] for alert in alerts] == [2, 4, 3]
    assert reminder_counts(alerts) == {
        "overdue": 1,
        "today": 1,
        "soon": 1,
        "total": 3,
    }


def test_reminder_labels_singular_day():
    today = date(2026, 12, 28)
    _, alerts = calculate_reminders(
        [
            {"id": 1, "animal_id": 1, "date": "2026-12-01", "product": "A", "next_due_date": "2026-12-27"},
            {"id": 2, "animal_id": 2, "date": "2026-12-01", "product": "B", "next_due_date": "2026-12-29"},
        ],
        today=today,
    )
    assert [a["reminder_label"] for a in alerts] == [
        "Vencida hace 1 día",
        "Vence en 1 día",
    ]


def test_validate_animal_form():
    data, errors = validate_animal_form(
        {
            "ear_tag": "  a-001 ",
            "name": "  Lucero   del   Norte ",
            "sex": "Hembra",
            "breed": "Brahman",
            "birth_date": "",
            "lot": "Norte",
            "status": "Activo",
            "notes": "Primera línea\nSegunda línea",
        }
    )
    assert errors == {}
    assert data["ear_tag"] == "A-001"
    assert data["name"] == "Lucero del Norte"
    assert data["birth_date"] == ""
    assert data["notes"] == "Primera línea\nSegunda línea"

    data, errors = validate_animal_form(
        {"ear_tag": "", "sex": "Otro", "birth_date": "2999-01-01", "status": "Perdido"}
    )
    assert set(errors) == {"ear_tag", "sex", "status", "birth_date"}
    assert "futura" in errors["birth_date"]


def test_validate_weight_form():
    data, errors = validate_weight_form(
        {"date": "2020-01-15", "kg": "452,5", "operator": " ", "notes": "ok"}
    )
    assert errors == {}
    assert data["kg"] == 452.5
    assert data["operator"] == "Sin identificar"

    for bad_kg in ("", "abc", "0", "-5", "3001", "nan", "inf"):
        _, errors = validate_weight_form(
            {"date": "2020-01-15", "kg": bad_kg, "operator": "", "notes": ""}
        )
        assert "kg" in errors, bad_kg

    _, errors = validate_weight_form(
        {"date": "2999-01-01", "kg": "400", "operator": "", "notes": ""}
    )
    assert "futura" in errors["date"]
    assert parse_kg("1.234,5") is None
    assert parse_kg("3000") == 3000.0


def test_validate_vaccination_form():
    data, errors = validate_vaccination_form(
        {
            "date": "2020-05-01",
            "product": " Fiebre aftosa ",
            "dose": "2 ml",
            "vaccine_lot": "L-1",
            "operator": "Luis",
            "next_due_date": "2020-11-01",
            "notes": "Refuerzo",
        }
    )
    assert errors == {}
    assert data["product"] == "Fiebre aftosa"
    assert data["dose"] == "2 ml"
    assert data["next_due_date"] == "2020-11-01"

    for raw, expected in (("2", "2 ml"), ("2,5", "2,5 ml"), ("3.5", "3.5 ml"), ("", "")):
        data, errors = validate_vaccination_form(
            {"date": "2020-05-01", "product": "X", "dose": raw, "operator": ""}
        )
        assert errors == {}
        assert data["dose"] == expected

    data, errors = validate_vaccination_form(
        {
            "date": "2020-05-01",
            "product": "",
            "operator": "",
            "next_due_date": "2020-04-01",
        }
    )
    assert "product" in errors
    assert "anterior" in errors["next_due_date"]

    _, errors = validate_vaccination_form(
        {"date": "2999-01-01", "product": "X", "next_due_date": "2020-01-01"}
    )
    assert "futura" in errors["date"]

    data, errors = validate_vaccination_form(
        {
            "date": "2020-05-01",
            "product": "X",
            "operator": "",
            "next_due_date": "",
        }
    )
    assert errors == {}
    assert data["next_due_date"] is None
    assert data["operator"] == "Sin identificar"


def test_animal_search_score_ranks_closest_and_ignores_accents():
    lulu = {"ear_tag": "1", "name": "Lulu", "breed": "Angus", "lot": "Norte"}
    lucero = {"ear_tag": "2", "name": "Lucero", "breed": "Brahman", "lot": "Sur"}
    jose = {"ear_tag": "A-003", "name": "José", "breed": "Holstein", "lot": "Este"}

    assert normalize_search_text("  José   BRAHMAN ") == "jose brahman"
    assert animal_search_score(lulu, "lu") > animal_search_score(lucero, "lu")
    assert animal_search_score(lulu, "LULU") == 100
    assert animal_search_score(lulu, "ll") > 0
    assert animal_search_score(jose, "jose") == 100
    assert animal_search_score(lucero, "lro") > 0
    assert animal_search_score(jose, "lucero norte") == 0
    assert animal_search_score(jose, "jose este") > 0
    assert animal_search_score(jose, "%") == 0
    assert animal_search_score(jose, "") == 0


def test_product_formulas_suggest_doses_with_integer_rounding():
    delcinfox = {
        "name": "Delcinfox",
        "formula_type": "linear",
        "dose_ml": 1.0,
        "per_kg": 40.0,
        "options": "",
        "rounding": "integer",
    }
    imidocarb = {
        "name": "Imidocarb-LH",
        "formula_type": "linear",
        "dose_ml": 2.5,
        "per_kg": 100.0,
        "options": "",
        "rounding": "integer",
    }
    oxitetraciclina = {
        "name": "Oxitetraciclina",
        "formula_type": "options",
        "dose_ml": None,
        "per_kg": None,
        "options": "15, 20",
        "rounding": "integer",
    }

    assert suggest_dose_ml(delcinfox, 129.5) == [3.0]
    assert suggest_dose_ml(delcinfox, 190.5) == [5.0]
    # 100 kg en Delcinfox da 2,5 ml y se redondea hacia arriba a ml enteros.
    assert suggest_dose_ml(delcinfox, 100) == [3.0]
    # Dosis mínima de 1 ml si hay peso positivo.
    assert suggest_dose_ml(delcinfox, 10) == [1.0]
    assert suggest_dose_ml(delcinfox, "") == []
    assert suggest_dose_ml(delcinfox, 0) == []

    assert suggest_dose_ml(imidocarb, 129.5) == [3.0]
    assert suggest_dose_ml(imidocarb, 190.5) == [5.0]
    assert suggest_dose_ml(oxitetraciclina, "") == [15.0, 20.0]
    assert suggest_dose_ml(oxitetraciclina, 175) == [15.0, 20.0]

    half = {**delcinfox, "rounding": "half"}
    assert suggest_dose_ml(half, 90) == [2.5]
    decimal = {**delcinfox, "rounding": "decimal"}
    assert suggest_dose_ml(decimal, 129.5) == [3.2]

    assert describe_product_formula(delcinfox) == "1 ml por cada 40 kg"
    assert describe_product_formula(oxitetraciclina) == "Dosis fija: 15 ml / 20 ml"
    payload = product_formula_payload(imidocarb)
    assert payload["type"] == "linear"
    assert payload["dose_ml"] == 2.5
    assert payload["per_kg"] == 100.0
    assert payload["keys"] == ["imidocarblh"]


def test_product_names_resolve_without_aliases_and_free_text_is_preserved():
    products = [
        {"name": "Delcinfox"},
        {"name": "Imidocarb-LH"},
        {"name": "Oxitetraciclina"},
    ]
    assert resolve_product_name("delcinfox", products) == "Delcinfox"
    assert resolve_product_name(" DELCINFOX ", products) == "Delcinfox"
    assert resolve_product_name("imidocarb-lh", products) == "Imidocarb-LH"
    assert resolve_product_name(" IMIDOCARB - LH ", products) == "Imidocarb-LH"
    assert resolve_product_name("Oxitetraciclina", products) == "Oxitetraciclina"
    # Los antiguos alias ya no se resuelven: el texto libre se guarda tal cual.
    assert resolve_product_name("Delcifox", products) == "Delcifox"
    assert resolve_product_name("Imidocorb", products) == "Imidocorb"
    assert resolve_product_name("Oxitretraciclina", products) == "Oxitretraciclina"
    assert resolve_product_name("Ivermectina", products) == "Ivermectina"
    assert resolve_product_name("Vacunación", products) == "Vacunación"


def test_validate_formula_fields_covers_formula_types():
    data, errors = validate_formula_fields(
        {
            "formula_type": "linear",
            "dose_ml": "1",
            "per_kg": "40",
            "options": "",
            "rounding": "integer",
        }
    )
    assert errors == {}
    assert data["dose_ml"] == 1.0
    assert data["per_kg"] == 40.0

    data, errors = validate_formula_fields(
        {
            "formula_type": "options",
            "dose_ml": "",
            "per_kg": "",
            "options": "15, 20, 15",
            "rounding": "integer",
        }
    )
    assert errors == {}
    assert data["options"] == "15, 20"

    _, errors = validate_formula_fields(
        {
            "formula_type": "linear",
            "dose_ml": "0",
            "per_kg": "abc",
        }
    )
    assert "dose_ml" in errors
    assert "per_kg" in errors

    _, errors = validate_formula_fields({"formula_type": "options", "options": "15, abc"})
    assert "options" in errors


def test_animal_ear_tag_natural_sort_order():
    tags = ["10", "2", "A-10", "1", "A-2", "13", "A-1"]
    assert sorted(tags, key=animal_ear_tag_sort_key) == [
        "1",
        "2",
        "10",
        "13",
        "A-1",
        "A-2",
        "A-10",
    ]


def test_herd_weight_summary_uses_first_and_last_weight_per_animal():
    weights = [
        {"id": 1, "animal_id": 1, "date": "2026-08-26", "kg": 117.0},
        {"id": 5, "animal_id": 1, "date": "2026-12-28", "kg": 197.0},
        {"id": 2, "animal_id": 2, "date": "2026-05-19", "kg": 134.0},
        {"id": 6, "animal_id": 2, "date": "2026-12-20", "kg": 150.0},
        {"id": 7, "animal_id": 2, "date": "2026-12-28", "kg": 147.0},
        # Un pesaje antiguo con id menor no debe ganarle a una fecha más reciente.
        {"id": 9, "animal_id": 3, "date": "2026-12-28", "kg": 200.0},
        {"id": 8, "animal_id": 3, "date": "2026-06-01", "kg": 120.0},
    ]
    summary = calculate_herd_weight_summary(weights)
    assert summary["count"] == 3
    assert summary["initial_kg"] == 371.0
    assert summary["current_kg"] == 544.0
    assert summary["gain_kg"] == 173.0
    assert summary["average_current_kg"] == pytest.approx(544.0 / 3)
    assert summary["average_gain_kg"] == pytest.approx(173.0 / 3)
    assert summary["gain_percent"] == pytest.approx(173.0 / 371.0 * 100)

    empty = calculate_herd_weight_summary([])
    assert empty == {
        "count": 0,
        "initial_kg": None,
        "current_kg": None,
        "gain_kg": None,
        "gain_percent": None,
        "average_current_kg": None,
        "average_gain_kg": None,
    }

    single = calculate_herd_weight_summary(
        [{"id": 1, "animal_id": 1, "date": "2026-08-26", "kg": 117.0}]
    )
    assert single["count"] == 1
    assert single["initial_kg"] == 117.0
    assert single["current_kg"] == 117.0
    assert single["gain_kg"] == 0.0
    assert single["gain_percent"] == 0.0
    assert single["average_gain_kg"] == 0.0


def test_calculate_weight_gain_uses_first_and_last_weighing_dates():
    gain = calculate_weight_gain(117, "2026-08-26", 129.5, "2026-12-28")
    assert gain["gain_kg"] == pytest.approx(12.5)
    assert gain["days"] == 124
    assert gain["daily_gain_kg"] == pytest.approx(12.5 / 124)

    negative = calculate_weight_gain(134, "2026-05-19", 120, "2026-12-28")
    assert negative["gain_kg"] == pytest.approx(-14.0)
    assert negative["daily_gain_kg"] < 0

    single = calculate_weight_gain(117, "2026-08-26", 117, "2026-08-26")
    assert single["gain_kg"] == 0.0
    assert single["days"] == 0
    assert single["daily_gain_kg"] is None

    assert calculate_weight_gain(None, None, None, None) is None


def test_supply_units_doses_and_stock_costs():
    assert parse_dose_ml("5 ml") == 5.0
    assert parse_dose_ml("2,5") == 2.5
    assert parse_dose_ml("10 CC") == 10.0
    assert parse_dose_ml("3 dosis") is None
    assert parse_dose_ml("") is None
    assert parse_dose_ml("0") is None

    assert dose_in_supply_unit("5 ml", "ml") == 5.0
    assert dose_in_supply_unit("5 ml", "L") == 0.005
    assert dose_in_supply_unit("5 ml", "kg") is None

    assert format_quantity(12.5) == "12,5"
    assert format_quantity(10.0) == "10"
    assert format_number_input(12.5) == "12.5"
    assert format_number_input(10.0) == "10"
    assert format_number_input(None) == ""

    movements = [
        {"kind": "apertura", "quantity": 10.0, "unit_cost": 100.0, "total_cost": 1000.0},
        {"kind": "entrada", "quantity": 5.0, "unit_cost": 160.0, "total_cost": 800.0},
        {"kind": "salida", "quantity": -4.0, "date": "2026-01-10"},
        {"kind": "salida", "quantity": -2.0, "date": "2026-02-03"},
        {"kind": "ajuste", "quantity": 1.0, "date": "2026-02-05"},
    ]
    snapshot = calculate_supply_stock(movements)
    assert snapshot["stock"] == 10.0
    assert snapshot["avg_cost"] == 120.0
    assert snapshot["stock_value"] == 1200.0
    assert calculate_supply_consumption(movements) == 6.0
    assert calculate_supply_consumption(movements, "2026-02-01", "2026-02-28") == 2.0
    assert calculate_supply_consumption(movements, "2026-03-01", "") == 0.0

    # Sin entradas no hay costo promedio; una entrada por costo unitario se usa igual.
    only_sale = calculate_supply_stock([{"kind": "salida", "quantity": -3.0}])
    assert only_sale["stock"] == -3.0
    assert only_sale["avg_cost"] is None
    assert only_sale["stock_value"] is None
    by_unit = calculate_supply_stock(
        [{"kind": "entrada", "quantity": 4.0, "unit_cost": 25.0}]
    )
    assert by_unit["avg_cost"] == 25.0
    assert by_unit["stock_value"] == 100.0

    assert supply_status(0, 5) == "out"
    assert supply_status(3, 5) == "low"
    assert supply_status(5, 5) == "ok"
    assert supply_status(8, 0) == "ok"


def test_supply_form_validators():
    data, errors = validate_supply_form(
        {
            "name": "  Sal mineral ",
            "category": "Alimento",
            "unit": "kg",
            "min_stock": "12,5",
            "notes": "Para el lote Norte",
            "initial_quantity": "100",
            "initial_unit_cost": "1.500",
            "initial_date": "01/02/2026",
        }
    )
    assert errors == {}
    assert data["name"] == "Sal mineral"
    assert data["category"] == "Alimento"
    assert data["unit"] == "kg"
    assert data["min_stock"] == 12.5
    assert data["initial_quantity"] == 100.0
    assert data["initial_unit_cost"] == 1500.0
    assert data["initial_date"] == "2026-02-01"
    assert data["formula_type"] == "none"
    assert data["options"] == ""

    data, errors = validate_supply_form({
        "name": "Delcinfox", "category": "Medicina", "unit": "ml",
        "formula_type": "linear", "dose_ml": "1", "per_kg": "40",
        "rounding": "half",
    })
    assert errors == {}
    assert data["formula_type"] == "linear"
    assert data["dose_ml"] == 1.0 and data["per_kg"] == 40.0
    assert data["rounding"] == "half"

    _, errors = validate_supply_form({
        "name": "Delcinfox", "category": "Medicina", "unit": "ml",
        "formula_type": "linear",
    })
    assert "dose_ml" in errors and "per_kg" in errors

    data, errors = validate_supply_form({
        "name": "Harina", "category": "Alimento", "unit": "kg",
        "formula_type": "linear", "dose_ml": "1", "per_kg": "40",
    })
    assert errors == {}
    assert data["formula_type"] == "none"
    assert data["dose_ml"] is None

    _, errors = validate_supply_form(
        {
            "name": "",
            "category": "Inventada",
            "unit": "tonelada",
            "min_stock": "abc",
            "initial_quantity": "5",
            "initial_unit_cost": "x",
            "initial_date": "01/01/2999",
        }
    )
    assert "name" in errors
    assert "min_stock" in errors
    assert "initial_unit_cost" in errors
    assert "initial_date" in errors

    data, errors = validate_presentation_form({"name": "Bulto 50 kg", "factor": "50"})
    assert errors == {}
    assert data["factor"] == 50.0
    _, errors = validate_presentation_form({"name": "", "factor": "0"})
    assert "name" in errors and "factor" in errors

    data, errors = validate_manual_movement_form(
        {"date": "01/02/2026", "quantity": "2,5", "notes": "Saneamiento"}
    )
    assert errors == {}
    assert data["quantity"] == 2.5
    assert data["date"] == "2026-02-01"

    _, errors = validate_manual_movement_form(
        {"date": "01/01/2999", "quantity": "0", "notes": ""}
    )
    assert "date" in errors and "quantity" in errors

    data, errors = validate_manual_movement_form(
        {"date": "01/02/2026", "notes": ""}, need_quantity=False
    )
    assert errors == {}
    assert data["quantity"] is None
