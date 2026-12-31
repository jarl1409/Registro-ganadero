from __future__ import annotations

import csv
import html as html_lib
import io
import json
import re

from werkzeug.datastructures import MultiDict

from conftest import animal_id_from, human_date, offset_iso, today_iso


def body(response) -> str:
    return response.get_data(as_text=True)


def catalog_from_page(markup: str) -> list[dict]:
    match = re.search(
        r'id="catalogo-dosis" data-catalogo="([^"]*)"', markup
    )
    if not match:
        return []
    return json.loads(html_lib.unescape(match.group(1)))


def test_empty_dashboard_health_assets_and_security_headers(client):
    response = client.get("/")
    assert response.status_code == 200
    html = body(response)
    assert "Resumen de la finca" in html
    assert "Peso del hato" not in html
    assert "Empieza con tu primer animal" in html
    assert "Registrar mi primer animal" in html
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Content-Security-Policy"].startswith("default-src 'self'")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert "camera=(self)" in response.headers["Permissions-Policy"]
    assert "media-src 'self' blob:" in response.headers["Content-Security-Policy"]

    health = client.get("/salud")
    assert health.status_code == 200
    assert health.get_json() == {"status": "ok", "database": "SQLite local"}

    assert client.get("/css/app.css").status_code == 200
    assert client.get("/js/app.js").status_code == 200
    chart = client.get("/js/chart.umd.min.js")
    assert chart.status_code == 200
    assert len(chart.data) > 100000

    favicon = client.get("/favicon.ico")
    assert favicon.status_code == 302
    assert favicon.headers["Location"].endswith("/favicon.svg")

    missing = client.get("/ruta-que-no-existe")
    assert missing.status_code == 404
    assert "No encontramos esa página" in body(missing)


def test_shared_edit_auth_keeps_reads_open_and_protects_mutations(app):
    public = app.test_client()
    dashboard = public.get("/")
    assert dashboard.status_code == 200
    assert 'href="/acceso-edicion?next=/"' in body(dashboard)
    assert public.get("/exportar/respaldo.json").status_code == 200

    blocked = public.post("/animales/nuevo", data={"ear_tag": "A-901"})
    assert blocked.status_code == 302
    assert blocked.headers["Location"].startswith("/acceso-edicion?")
    assert _backup(public)["animales"] == []

    wrong = public.post("/acceso-edicion", data={"password": "incorrecta", "next": "/"})
    assert wrong.status_code == 401
    assert "no coincide" in body(wrong)

    logged_in = public.post(
        "/acceso-edicion",
        data={"password": "test-shared-edit-password", "next": "/dosis"},
    )
    assert logged_in.status_code == 302
    assert logged_in.headers["Location"] == "/dosis"
    created = public.post(
        "/animales/nuevo",
        data={
            "ear_tag": "A-901", "name": "Brisa", "sex": "Hembra",
            "breed": "Brahman", "birth_date": "", "entry_date": "",
            "lot": "", "status": "Activo", "notes": "",
        },
    )
    assert created.status_code == 302
    assert len(_backup(public)["animales"]) == 1

    logged_out = public.post("/salir-edicion")
    assert logged_out.status_code == 302
    assert public.post("/animales/1/eliminar").status_code == 302


def test_edit_auth_fails_closed_when_password_is_not_configured(app):
    unconfigured = app.test_client()
    app.config["EDIT_PASSWORD"] = ""
    assert unconfigured.get("/").status_code == 200
    blocked = unconfigured.post("/dosis/nueva", data={"supply_id": "1"})
    assert blocked.status_code == 503
    assert "APP_EDIT_PASSWORD" in body(blocked)


def test_create_animal_and_view_detail(client, add_animal):
    response = add_animal(
        " a-001 ",
        name="Lucero",
        sex="Hembra",
        breed="Brahman",
        birth_date="2024-12-28",
        lot="Norte",
        notes="Tranquila, buena madre.",
    )
    assert response.status_code == 302
    animal_id = animal_id_from(response)

    page = client.get(response.headers["Location"])
    assert page.status_code == 200
    html = body(page)
    for text in [
        "A-001",
        "Lucero",
        "Brahman",
        "Hembra",
        "Lote Norte",
        "28/12/2024",
        "Tranquila, buena madre.",
        "Animal registrado correctamente.",
        "Registrar peso",
        "Registrar vacunación",
        "Sin pesajes registrados",
    ]:
        assert text in html
    assert f'href="/animales/{animal_id}/vacunar"' in html
    assert f'href="/animales/{animal_id}/pesar"' in html
    assert html.index("Indicadores del animal") < html.index("animal-quick-actions") < html.index('id="sanidad"')
    assert html.index('id="sanidad"') < html.index('id="pesos"') < html.index("Curva de peso")

    listing = client.get("/animales")
    listing_html = body(listing)
    assert listing.status_code == 200
    assert "A-001" in listing_html
    assert "Lucero" in listing_html
    assert "Sin pesajes" in listing_html


def test_animal_validation_duplicates_and_edit(client, add_animal):
    first = add_animal("A-001")
    first_id = animal_id_from(first)

    duplicate = add_animal("a-001", name="Otra")
    assert duplicate.status_code == 422
    assert "Ya existe un animal activo con ese arete." in body(duplicate)

    invalid = client.post(
        "/animales/nuevo",
        data={
            "ear_tag": "",
            "sex": "",
            "status": "Activo",
            "birth_date": "2999-01-01",
        },
    )
    assert invalid.status_code == 422
    invalid_html = body(invalid)
    assert "El arete es obligatorio." in invalid_html
    assert "Selecciona el sexo del animal." in invalid_html
    assert "La fecha de nacimiento no puede ser futura." in invalid_html

    second = add_animal("B-002", name="Tornado", sex="Macho")
    second_id = animal_id_from(second)

    # Editar B-002 con el arete de A-001 debe fallar.
    collision = client.post(
        f"/animales/{second_id}/editar",
        data={
            "ear_tag": "A-001",
            "name": "Tornado",
            "sex": "Macho",
            "breed": "Angus",
            "birth_date": "",
            "lot": "Sur",
            "status": "Activo",
            "notes": "",
        },
    )
    assert collision.status_code == 422
    assert "Ya existe otro animal activo con ese arete." in body(collision)

    edit_page = client.get(f"/animales/{second_id}/editar")
    assert edit_page.status_code == 200
    assert "Editar ficha" in body(edit_page)
    assert 'value="B-002"' in body(edit_page)

    updated = client.post(
        f"/animales/{second_id}/editar",
        data={
            "ear_tag": "B-002",
            "name": "Tornado II",
            "sex": "Macho",
            "breed": "Angus",
            "birth_date": "2023-03-10",
            "lot": "Sur",
            "status": "Vendido",
            "notes": "Vendido en feria.",
        },
    )
    assert updated.status_code == 302
    detail = client.get(updated.headers["Location"])
    assert detail.status_code == 200
    html = body(detail)
    assert "Tornado II" in html
    assert "Vendido" in html
    assert "Angus" in html
    assert "Ficha del animal actualizada." in html
    assert "Vendido en feria." in html
    assert first_id != second_id


def test_animal_delete_is_soft_and_tag_can_be_reused(client, add_animal):
    _ensure_medicine_supplies(client, "Aftosa")
    first = add_animal("A-001", name="Lucero")
    first_id = animal_id_from(first)

    weight = client.post(
        f"/animales/{first_id}/pesos",
        data={"date": offset_iso(-5), "kg": "320", "operator": "Ana", "notes": ""},
    )
    assert weight.status_code == 302
    vaccine = client.post(
        f"/animales/{first_id}/vacunaciones",
        data={
            "date": offset_iso(-5),
            "product": "Aftosa",
            "dose": "2 ml",
            "vaccine_lot": "",
            "operator": "Ana",
            "next_due_date": "",
            "notes": "",
        },
    )
    assert vaccine.status_code == 302

    deleted = client.post(f"/animales/{first_id}/eliminar")
    assert deleted.status_code == 302
    listing = client.get(deleted.headers["Location"])
    assert "Animal eliminado del listado" in body(listing)
    assert "A-001" not in body(listing)

    gone = client.get(f"/animales/{first_id}")
    assert gone.status_code == 404
    assert "No encontramos esa página" in body(gone)

    # El arete se puede volver a usar en un animal nuevo.
    reused = add_animal("A-001", name="Nueva Lucero")
    assert reused.status_code == 302
    new_id = animal_id_from(reused)
    assert new_id != first_id
    new_detail = client.get(reused.headers["Location"])
    assert "Nueva Lucero" in body(new_detail)

    # El respaldo incluye al animal archivado y todos sus registros.
    backup = client.get("/exportar/respaldo.json")
    assert backup.status_code == 200
    payload = json.loads(backup.get_data(as_text=True))
    assert payload["version"] == 1
    assert "generado_en" in payload
    assert len(payload["animales"]) == 2
    archived = next(a for a in payload["animales"] if a["id"] == first_id)
    assert archived["is_deleted"] == 1
    assert len(payload["pesajes"]) == 1
    assert payload["pesajes"][0]["animal_id"] == first_id
    assert len(payload["vacunaciones"]) == 1
    assert payload["vacunaciones"][0]["animal_id"] == first_id

    # El CSV de animales solo muestra al activo.
    csv_response = client.get("/exportar/animales.csv")
    rows = list(csv.reader(io.StringIO(csv_response.get_data(as_text=True).lstrip("\ufeff")), delimiter=";"))
    assert len(rows) == 2
    assert rows[1][1] == "A-001"
    assert rows[1][2] == "Nueva Lucero"


def test_weight_flow(client, add_animal):
    animal = add_animal("A-001")
    animal_id = animal_id_from(animal)
    base = f"/animales/{animal_id}"

    first = client.post(
        f"{base}/pesos",
        data={"date": offset_iso(-10), "kg": "300", "operator": "", "notes": "Inicial"},
    )
    assert first.status_code == 302
    page = client.get(first.headers["Location"])
    html = body(page)
    assert "Pesaje registrado." in html
    assert "300,0" in html
    assert "Sin identificar" in html
    assert "Primer pesaje" in html

    second = client.post(
        f"{base}/pesos",
        data={"date": today_iso(), "kg": "310,0", "operator": "Ana", "notes": ""},
    )
    assert second.status_code == 302
    html = body(client.get(second.headers["Location"]))
    assert "+10,0" in html
    assert "+1,00" in html
    assert "310,0" in html
    assert "10 días de control" in html
    assert 'id="weightChart"' in html
    assert "Ana" in html

    # Un segundo pesaje del mismo día se rechaza y no se guarda.
    duplicate = client.post(
        f"{base}/pesos",
        data={"date": today_iso(), "kg": "400", "operator": "Ana", "notes": ""},
    )
    assert duplicate.status_code == 422
    assert "Ya existe un pesaje para ese día." in body(duplicate)
    weights_csv = client.get("/exportar/pesajes.csv").get_data(as_text=True)
    rows = list(csv.reader(io.StringIO(weights_csv.lstrip("\ufeff")), delimiter=";"))
    assert len(rows) == 3
    assert rows[2][3] == "310,00"

    invalid_kg = client.post(
        f"{base}/pesos",
        data={"date": offset_iso(-1), "kg": "abc", "operator": "", "notes": ""},
    )
    assert invalid_kg.status_code == 422
    assert "Ingresa un peso válido en kg" in body(invalid_kg)

    future = client.post(
        f"{base}/pesos",
        data={"date": offset_iso(1), "kg": "350", "operator": "", "notes": ""},
    )
    assert future.status_code == 422
    assert "La fecha del pesaje no puede ser futura." in body(future)

    # Editar el pesaje más reciente (id mayor).
    detail_html = body(client.get(base))
    weight_ids = [int(x) for x in re.findall(r"/pesos/(\d+)/editar", detail_html)]
    assert len(weight_ids) == 2
    newest_id, oldest_id = weight_ids

    edit_page = client.get(f"/pesos/{newest_id}/editar")
    assert edit_page.status_code == 200
    assert "Editar pesaje" in body(edit_page)
    assert 'value="310.0"' in body(edit_page)

    edited = client.post(
        f"/pesos/{newest_id}/editar",
        data={"date": today_iso(), "kg": "315", "operator": "Ana", "notes": "Corregido"},
    )
    assert edited.status_code == 302
    html = body(client.get(edited.headers["Location"]))
    assert "Pesaje actualizado." in html
    assert "+15,0" in html
    assert "+1,50" in html
    assert "Corregido" in html

    collision = client.post(
        f"/pesos/{newest_id}/editar",
        data={"date": offset_iso(-10), "kg": "315", "operator": "Ana", "notes": ""},
    )
    assert collision.status_code == 422
    assert "Ya existe otro pesaje para ese animal en esa fecha." in body(collision)

    deleted = client.post(f"/pesos/{oldest_id}/eliminar")
    assert deleted.status_code == 302
    html = body(client.get(deleted.headers["Location"]))
    assert "Pesaje eliminado." in html
    assert "Primer pesaje" in html
    weights_csv = client.get("/exportar/pesajes.csv").get_data(as_text=True)
    rows = list(csv.reader(io.StringIO(weights_csv.lstrip("\ufeff")), delimiter=";"))
    assert len(rows) == 2
    assert rows[1][3] == "315,00"


def test_quick_weight_flow(client, add_animal):
    animal_id = animal_id_from(add_animal("A-001", name="Lucero"))
    other_id = animal_id_from(add_animal("B-002", name="Tornado"))
    base = f"/animales/{animal_id}"

    detail_html = body(client.get(base))
    assert "Registrar peso" in detail_html
    assert f"/animales/{animal_id}/pesar" in detail_html
    assert "mobile-weigh-bar" not in detail_html

    listing = body(client.get("/animales"))
    assert "animal-cards" in listing
    assert f"/animales/{animal_id}/pesar" in listing
    assert f"/animales/{other_id}/pesar" in listing

    form_page = client.get(f"{base}/pesar")
    assert form_page.status_code == 200
    html = body(form_page)
    assert "Pesaje rápido" in html
    assert "Lucero" in html
    assert "Sin pesajes previos" in html
    assert 'name="kg"' in html
    assert "Guardar pesaje" in html
    assert 'data-quick-date' in html
    assert "Tomar foto" in html and "Galería" in html

    created = client.post(
        f"{base}/pesar",
        data={
            "date": today_iso(),
            "kg": "412,5",
            "operator": "Ana",
            "notes": "Báscula del corral",
            "photo": (io.BytesIO(PNG_BYTES), "foto.png"),
        },
        content_type="multipart/form-data",
    )
    assert created.status_code == 302
    location = created.headers["Location"]
    assert "ok=peso_creado" in location
    assert "pesado=" in location
    success = body(client.get(location))
    assert "Pesaje registrado" in success
    assert "412,5" in success
    assert "Báscula del corral" not in success
    assert "Ana" in success
    assert "Pesar otro" not in success
    assert "¿Cuál pesamos ahora?" in success
    assert "1 animal activo sin pesaje" in success
    assert f'/animales/{other_id}/pesar' in success
    assert 'data-search="B-002 Tornado"' in success
    assert 'data-search="A-001 Lucero"' not in success
    assert "data-pending-search" not in success
    assert "Volver a la lista" in success
    assert re.search(r"/medios/pesajes/\d+/[0-9a-f]+\.png", success)
    # El aviso flotante no se duplica con la tarjeta de éxito.
    assert "notice--success" not in success
    assert 'class="notice ' not in success

    backup = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert len(backup["pesajes"]) == 1
    assert backup["pesajes"][0]["kg"] == 412.5
    assert backup["pesajes"][0]["operator"] == "Ana"
    assert backup["pesajes"][0]["photo_url"]

    # El éxito solo se muestra si el pesaje pertenece al animal de la ruta.
    wrong = body(client.get(f"/animales/{other_id}/pesar?ok=peso_creado&pesado=9999"))
    assert "Pesaje registrado" not in wrong
    assert "Guardar pesaje" in wrong

    # Duplicado: error 422 y conserva peso, operador, notas y fecha.
    duplicate = client.post(
        f"{base}/pesar",
        data={
            "date": today_iso(),
            "kg": "399",
            "operator": "Luis",
            "notes": "Repetido",
        },
    )
    assert duplicate.status_code == 422
    dup_html = body(duplicate)
    assert "Ya existe un pesaje para ese día." in dup_html
    assert 'value="399.0"' in dup_html
    assert 'value="Luis"' in dup_html
    assert "Repetido" in dup_html
    assert "Guardar pesaje" in dup_html

    # Foto inválida: error 422, conserva el peso y no guarda un pesaje nuevo.
    offset = offset_iso(-1)
    invalid_photo = client.post(
        f"{base}/pesar",
        data={
            "date": offset,
            "kg": "410",
            "operator": "Ana",
            "notes": "Otra nota",
            "photo": (io.BytesIO(b"no es imagen"), "malo.png"),
        },
        content_type="multipart/form-data",
    )
    assert invalid_photo.status_code == 422
    invalid_html = body(invalid_photo)
    assert "Formato de foto no admitido." in invalid_html
    assert 'value="410.0"' in invalid_html
    assert "Otra nota" in invalid_html
    backup = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert len(backup["pesajes"]) == 1

    # Peso inválido y fecha futura también conservan el formulario.
    bad_kg = client.post(
        f"{base}/pesar",
        data={"date": offset, "kg": "abc", "operator": "", "notes": ""},
    )
    assert bad_kg.status_code == 422
    assert "Ingresa un peso válido en kg" in body(bad_kg)
    assert 'value="abc"' in body(bad_kg)

    future = client.post(
        f"{base}/pesar",
        data={"date": offset_iso(1), "kg": "350", "operator": "", "notes": ""},
    )
    assert future.status_code == 422
    assert "La fecha del pesaje no puede ser futura." in body(future)

    # El flujo clásico de la ficha sigue funcionando.
    classic = client.post(
        f"{base}/pesos",
        data={"date": offset, "kg": "405", "operator": "Ana", "notes": ""},
    )
    assert classic.status_code == 302
    assert "ok=peso_creado" in classic.headers["Location"]
    backup = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert len(backup["pesajes"]) == 2


def test_quick_vaccination_multiple_vaccines_and_validation(client, add_animal):
    _ensure_medicine_supplies(client, "Fiebre aftosa", "Clostridial")
    _create_supply(client, name="Sal mineral", category="Alimento", unit="kg")
    animal = animal_id_from(add_animal("A-060", name="Nube"))
    base = f"/animales/{animal}"

    page = body(client.get(f"{base}/vacunar"))
    assert "Registro sanitario rápido" in page
    assert "Guardar vacunación" in page
    assert "Agregar otra vacuna" in page
    assert 'name="vaccine_product"' in page
    assert 'option value="Fiebre aftosa"' in page
    assert "Sal mineral" not in page

    applied = offset_iso(-2)
    due = offset_iso(20)
    created = client.post(
        f"{base}/vacunar",
        data=MultiDict([
            ("date", applied),
            ("operator", "Ana"),
            ("notes", "Jornada de vacunación"),
            ("vaccine_product", "Fiebre aftosa"),
            ("vaccine_dose", "2"),
            ("vaccine_lot", "L-1"),
            ("vaccine_next_due", due),
            ("vaccine_product", "Clostridial"),
            ("vaccine_dose", "3 ml"),
            ("vaccine_lot", "L-2"),
            ("vaccine_next_due", ""),
            ("vaccine_product", ""),
            ("vaccine_dose", ""),
            ("vaccine_lot", ""),
            ("vaccine_next_due", ""),
        ]),
    )
    assert created.status_code == 302
    location = created.headers["Location"]
    assert "ok=vacunaciones_creadas" in location
    assert location.endswith("#sanidad")
    detail = body(client.get(location))
    assert "Vacunaciones registradas." in detail
    assert "Fiebre aftosa" in detail
    assert "Clostridial" in detail

    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    vaccinations = payload["vacunaciones"]
    assert [v["product"] for v in vaccinations] == ["Fiebre aftosa", "Clostridial"]
    assert [v["dose"] for v in vaccinations] == ["2 ml", "3 ml"]
    assert [v["vaccine_lot"] for v in vaccinations] == ["L-1", "L-2"]
    assert [v["next_due_date"] for v in vaccinations] == [due, None]
    assert all(v["date"] == applied for v in vaccinations)
    assert all(v["operator"] == "Ana" for v in vaccinations)
    assert all(v["notes"] == "Jornada de vacunación" for v in vaccinations)
    assert all(v.get("weight_id") is None for v in vaccinations)

    empty = client.post(
        f"{base}/vacunar",
        data=MultiDict([
            ("date", applied),
            ("operator", "Ana"),
            ("notes", ""),
            ("vaccine_product", ""),
            ("vaccine_dose", ""),
            ("vaccine_lot", ""),
            ("vaccine_next_due", ""),
        ]),
    )
    assert empty.status_code == 422
    assert "Agrega al menos una vacuna." in body(empty)

    invalid = client.post(
        f"{base}/vacunar",
        data=MultiDict([
            ("date", applied),
            ("operator", "Luis"),
            ("notes", "Revisar"),
            ("vaccine_product", "Fiebre aftosa"),
            ("vaccine_dose", "2"),
            ("vaccine_lot", "L-9"),
            ("vaccine_next_due", offset_iso(-10)),
            ("vaccine_product", "Sal mineral"),
            ("vaccine_dose", "1 ml"),
            ("vaccine_lot", "L-10"),
            ("vaccine_next_due", ""),
        ]),
    )
    assert invalid.status_code == 422
    invalid_html = body(invalid)
    assert "La próxima dosis no puede ser anterior a la vacunación." in invalid_html
    assert "Elige un insumo existente de categoría Medicina." in invalid_html
    assert 'value="L-9"' in invalid_html
    assert 'value="L-10"' in invalid_html
    assert 'value="Luis"' in invalid_html
    assert "Revisar" in invalid_html
    assert invalid_html.count('name="vaccine_product"') >= 2

    future = client.post(
        f"{base}/vacunar",
        data={
            "date": offset_iso(1),
            "operator": "Ana",
            "notes": "",
            "vaccine_product": "Clostridial",
            "vaccine_dose": "",
            "vaccine_lot": "",
            "vaccine_next_due": "",
        },
    )
    assert future.status_code == 422
    assert "La fecha de vacunación no puede ser futura." in body(future)

    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert len(payload["vacunaciones"]) == 2


def test_vaccination_flow_reminders_edit_and_delete(client, add_animal):
    _ensure_medicine_supplies(client, "Fiebre aftosa", "Clostridial")
    animal_a = animal_id_from(add_animal("A-001"))
    animal_b = animal_id_from(add_animal("A-002"))
    base_a = f"/animales/{animal_a}"
    base_b = f"/animales/{animal_b}"

    first = client.post(
        f"{base_a}/vacunaciones",
        data={
            "date": offset_iso(-5),
            "product": "Fiebre aftosa",
            "dose": "2 ml",
            "vaccine_lot": "L-1",
            "operator": "Luis",
            "next_due_date": offset_iso(-1),
            "notes": "Refuerzo anual",
        },
    )
    assert first.status_code == 302
    html = body(client.get(first.headers["Location"]))
    assert "Vacunación registrada." in html
    assert "Fiebre aftosa" in html
    assert "Vencida hace 1 día" in html
    assert "Lote L-1" in html
    assert "2 ml" in html
    assert "Luis" in html

    dashboard = body(client.get("/"))
    assert "Fiebre aftosa" in dashboard
    assert "A-001" in dashboard
    assert "Vencida hace 1 día" in dashboard

    soon = client.post(
        f"{base_b}/vacunaciones",
        data={
            "date": offset_iso(-2),
            "product": "Clostridial",
            "dose": "",
            "vaccine_lot": "",
            "operator": "Luis",
            "next_due_date": offset_iso(10),
            "notes": "",
        },
    )
    assert soon.status_code == 302
    dashboard = body(client.get("/"))
    assert "Clostridial" in dashboard
    assert "Vence en 10 días" in dashboard

    # Una dosis más reciente del mismo producto (sin mayúsculas/distinción) silencia el aviso anterior.
    newer = client.post(
        f"{base_a}/vacunaciones",
        data={
            "date": offset_iso(-1),
            "product": "FIEBRE AFTOSA",
            "dose": "2 ml",
            "vaccine_lot": "L-2",
            "operator": "Luis",
            "next_due_date": "",
            "notes": "Dosis anual",
        },
    )
    assert newer.status_code == 302
    html = body(client.get(f"{base_a}"))
    assert "Vencida hace 1 día" not in html
    dashboard = body(client.get("/"))
    assert "Vencida hace 1 día" not in dashboard
    assert "Clostridial" in dashboard

    detail_html = body(client.get(base_a))
    vaccination_ids = [int(x) for x in re.findall(r"/vacunaciones/(\d+)/editar", detail_html)]
    assert len(vaccination_ids) == 2
    newest_id, oldest_id = vaccination_ids

    edit_page = client.get(f"/vacunaciones/{newest_id}/editar")
    assert edit_page.status_code == 200
    assert "Editar vacunación" in body(edit_page)
    assert 'value="Fiebre aftosa" selected' in body(edit_page)

    invalid_edit = client.post(
        f"/vacunaciones/{newest_id}/editar",
        data={
            "date": offset_iso(-1),
            "product": "Fiebre aftosa",
            "dose": "2 ml",
            "vaccine_lot": "L-2",
            "operator": "Luis",
            "next_due_date": offset_iso(-3),
            "notes": "",
        },
    )
    assert invalid_edit.status_code == 422
    assert "no puede ser anterior a la vacunación" in body(invalid_edit)

    edited = client.post(
        f"/vacunaciones/{newest_id}/editar",
        data={
            "date": offset_iso(-1),
            "product": "Fiebre aftosa",
            "dose": "2 ml",
            "vaccine_lot": "L-2",
            "operator": "Luis",
            "next_due_date": offset_iso(5),
            "notes": "Dosis anual",
        },
    )
    assert edited.status_code == 302
    html = body(client.get(edited.headers["Location"]))
    assert "Vacunación actualizada." in html
    assert "Vence en 5 días" in html

    invalid = client.post(
        f"{base_a}/vacunaciones",
        data={
            "date": offset_iso(1),
            "product": "",
            "dose": "",
            "vaccine_lot": "",
            "operator": "",
            "next_due_date": "",
            "notes": "",
        },
    )
    assert invalid.status_code == 422
    invalid_html = body(invalid)
    assert "La fecha de vacunación no puede ser futura." in invalid_html
    assert "El producto o vacuna es obligatorio." in invalid_html

    deleted = client.post(f"/vacunaciones/{oldest_id}/eliminar")
    assert deleted.status_code == 302
    html = body(client.get(deleted.headers["Location"]))
    assert "Vacunación eliminada." in html
    assert "Vence en 5 días" in html

    csv_text = client.get("/exportar/vacunaciones.csv").get_data(as_text=True)
    rows = list(csv.reader(io.StringIO(csv_text.lstrip("\ufeff")), delimiter=";"))
    assert len(rows) == 3  # cabecera + A-001 + A-002
    assert rows[0][0] == "Arete"
    assert rows[1][0] == "A-001"
    assert rows[1][3] == "Fiebre aftosa"
    assert rows[1][7].count("/") == 2


def test_list_live_search_fragment_ranks_closest_matches(client, add_animal):
    animal_id_from(add_animal("A-001", name="Lucero", breed="Brahman", lot="Norte"))
    animal_id_from(add_animal("A-002", name="Lulu", breed="Angus", lot="Sur"))
    animal_id_from(add_animal("A-003", name="José", breed="Holstein", lot="Este"))

    page = body(client.get("/animales", query_string={"estado": "Todos", "q": "lu"}))
    assert "A-001" in page and "A-002" in page
    assert "A-003" not in page
    assert page.index("A-002") < page.index("A-001")

    accents = body(client.get("/animales", query_string={"estado": "Todos", "q": "jose"}))
    assert "A-003" in accents
    assert "A-001" not in accents

    fuzzy = body(client.get("/animales", query_string={"estado": "Todos", "q": "lro"}))
    assert "A-001" in fuzzy
    assert "A-002" not in fuzzy

    fragment_response = client.get(
        "/animales", query_string={"estado": "Todos", "q": "lul", "fragment": "1"}
    )
    fragment = body(fragment_response)
    assert "A-002" in fragment
    assert "A-001" not in fragment
    assert "<html" not in fragment.lower()
    assert "data-live-results" not in fragment
    assert 'data-live-search' in body(client.get("/animales", query_string={"estado": "Todos"}))


def test_list_filters_search_and_dashboard_activity(client, add_animal):
    _ensure_medicine_supplies(client, "Rabia")
    a = animal_id_from(
        add_animal("A-001", name="Lucero", breed="Brahman", lot="Norte", status="Activo")
    )
    animal_id_from(add_animal("B-002", name="Tornado", breed="Angus", lot="Sur", status="Vendido"))
    animal_id_from(add_animal("C-003", name="Estrella", breed="Holstein", lot="Norte", status="Fallecido"))

    default = body(client.get("/animales"))
    assert "A-001" in default
    assert "B-002" not in default
    assert "C-003" not in default

    todos = body(client.get("/animales", query_string={"estado": "Todos"}))
    for tag in ("A-001", "B-002", "C-003"):
        assert tag in todos

    vendidos = body(client.get("/animales", query_string={"estado": "Vendido"}))
    assert "B-002" in vendidos
    assert "A-001" not in vendidos

    search = body(client.get("/animales", query_string={"estado": "Todos", "q": "brahman"}))
    assert "A-001" in search
    assert "B-002" not in search
    assert "C-003" not in search

    search_lot = body(client.get("/animales", query_string={"estado": "Todos", "q": "norte"}))
    assert "A-001" in search_lot
    assert "C-003" in search_lot
    assert "B-002" not in search_lot

    wildcard = body(client.get("/animales", query_string={"estado": "Todos", "q": "%"}))
    assert "Sin resultados" in wildcard
    assert "A-001" not in wildcard

    client.post(
        f"/animales/{a}/pesos",
        data={"date": offset_iso(-1), "kg": "330", "operator": "Ana", "notes": ""},
    )
    client.post(
        f"/animales/{a}/vacunaciones",
        data={
            "date": offset_iso(-1),
            "product": "Rabia",
            "dose": "",
            "vaccine_lot": "",
            "operator": "Ana",
            "next_due_date": offset_iso(12),
            "notes": "",
        },
    )

    listing = body(client.get("/animales"))
    assert "330,0 kg" in listing
    assert "Sin variación" in listing
    assert "Vence en 12 días" not in listing

    dashboard = body(client.get("/"))
    assert "Pesaje registrado" in dashboard
    assert "Vacunación aplicada" in dashboard
    assert "Rabia" in dashboard
    assert "Vence en 12 días" in dashboard


def test_unknown_records_return_404(client, add_animal):
    assert client.get("/animales/999").status_code == 404
    assert client.get("/animales/999/editar").status_code == 404
    assert client.post("/animales/999/pesos", data={"date": today_iso(), "kg": "300"}).status_code == 404
    assert client.get("/pesos/999/editar").status_code == 404
    assert client.post("/pesos/999/eliminar").status_code == 404
    assert client.get("/vacunaciones/999/editar").status_code == 404
    assert client.post("/vacunaciones/999/eliminar").status_code == 404

    animal_id = animal_id_from(add_animal("A-001"))
    assert client.get(f"/animales/{animal_id}/editar").status_code == 200
    assert client.post("/animales/999/eliminar").status_code == 404


def test_datos_page_and_csv_headers(client, add_animal):
    _ensure_medicine_supplies(client, "Aftosa")
    animal_id = animal_id_from(add_animal("A-001", name="Lucero", breed="Brahman"))
    client.post(
        f"/animales/{animal_id}/pesos",
        data={"date": offset_iso(-3), "kg": "300", "operator": "Ana", "notes": "Nota; con punto y coma"},
    )
    client.post(
        f"/animales/{animal_id}/vacunaciones",
        data={
            "date": offset_iso(-3),
            "product": "Aftosa",
            "dose": "2 ml",
            "vaccine_lot": "L-9",
            "operator": "Ana",
            "next_due_date": "",
            "notes": "",
        },
    )

    page = client.get("/datos")
    assert page.status_code == 200
    html = body(page)
    assert "Datos y respaldo" in html
    assert "Respaldo JSON" in html
    assert "SQLite local" in html
    assert "1 animales" in html

    animals_csv = client.get("/exportar/animales.csv")
    assert animals_csv.status_code == 200
    assert animals_csv.headers["Content-Disposition"].startswith('attachment; filename="animales-')
    assert "text/csv" in animals_csv.headers["Content-Type"]
    assert animals_csv.data.startswith(b"\xef\xbb\xbf")
    first_line = animals_csv.get_data(as_text=True).lstrip("\ufeff").splitlines()[0]
    assert first_line.startswith("ID;Arete;Nombre;Sexo;Raza;")
    assert "Último peso (kg)" in first_line

    weights_csv = client.get("/exportar/pesajes.csv")
    assert weights_csv.status_code == 200
    rows = list(csv.reader(io.StringIO(weights_csv.get_data(as_text=True).lstrip("\ufeff")), delimiter=";"))
    assert rows[0] == [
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
    ]
    assert rows[1][3] == "300,00"
    assert rows[1][5] == "Nota; con punto y coma"
    assert rows[1][6:13] == ["No", "", "", "No", "", "No", ""]
    assert rows[1][13] == ""

    backup = client.get("/exportar/respaldo.json")
    assert backup.status_code == 200
    assert backup.headers["Content-Disposition"].startswith('attachment; filename="respaldo-ganaderia-')
    payload = json.loads(backup.get_data(as_text=True))
    assert set(payload) == {
        "generado_en",
        "version",
        "animales",
        "pesajes",
        "vacunaciones",
        "saneamiento",
        "insumos",
        "insumos_presentaciones",
        "compras",
        "compras_lineas",
        "insumos_movimientos",
    }
    assert payload["pesajes"][0]["kg"] == 300.0
    assert payload["vacunaciones"][0]["next_due_date"] is None


def test_vercel_without_turso_config_shows_helpful_error(monkeypatch, tmp_path):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "never-used.db"))
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)

    from web import create_app

    app = create_app({"TESTING": True})
    client = app.test_client()

    response = client.get("/")
    assert response.status_code == 503
    html = body(response)
    assert "Falta configurar la base de datos" in html
    assert "TURSO_DATABASE_URL" in html
    assert "TURSO_AUTH_TOKEN" in html
    assert "SQLite" in html

    health = client.get("/salud")
    assert health.status_code == 503
    assert health.get_json() == {"status": "error", "database": "Sin configurar"}

    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://ejemplo.turso.io")
    app = create_app({"TESTING": True})
    response = app.test_client().get("/")
    assert response.status_code == 503
    assert "TURSO_AUTH_TOKEN" in body(response)


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 48
JPG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 48


def _post_weight(client, animal_id, date, kg, photo=None, filename="foto.png", **extra):
    data = {"date": date, "kg": kg, "operator": "Ana", "notes": "", **extra}
    if photo is not None:
        data["photo"] = (io.BytesIO(photo), filename)
    return client.post(
        f"/animales/{animal_id}/pesos", data=data, content_type="multipart/form-data"
    )


def _post_weight_edit(client, weight_id, date, kg, photo=None, filename="foto.png", **extra):
    data = {"date": date, "kg": kg, "operator": "Ana", "notes": "", **extra}
    if photo is not None:
        data["photo"] = (io.BytesIO(photo), filename)
    return client.post(
        f"/pesos/{weight_id}/editar", data=data, content_type="multipart/form-data"
    )


def test_weight_photo_create_gallery_edit_and_delete(client, add_animal):
    animal_id = animal_id_from(add_animal("A-001", name="Lucero"))
    base = f"/animales/{animal_id}"
    day1 = offset_iso(-8)
    day2 = offset_iso(-2)

    created = _post_weight(client, animal_id, day1, "300", photo=PNG_BYTES)
    assert created.status_code == 302
    page = client.get(created.headers["Location"])
    html = body(page)
    assert "Pesaje registrado." in html
    assert "Galería de evolución" in html
    assert "1 foto" in html
    urls = set(re.findall(r"/medios/pesajes/\d+/[0-9a-f]+\.png", html))
    assert len(urls) == 1
    photo_url = urls.pop()
    assert page.headers["Content-Security-Policy"].count("blob.vercel-storage.com") == 1

    served = client.get(photo_url)
    assert served.status_code == 200
    assert served.data == PNG_BYTES

    # El respaldo y el CSV incluyen el enlace de la foto.
    backup = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert backup["pesajes"][0]["photo_url"] == photo_url
    csv_text = client.get("/exportar/pesajes.csv").get_data(as_text=True)
    rows = list(csv.reader(io.StringIO(csv_text.lstrip("\ufeff")), delimiter=";"))
    assert rows[0][-1] == "Foto (URL)"
    assert rows[1][-1] == photo_url

    detail_html = body(client.get(base))
    weight_id = int(re.search(r"/pesos/(\d+)/editar", detail_html).group(1))

    # Un archivo que no es imagen se rechaza y no crea el pesaje.
    invalid = _post_weight(
        client, animal_id, day2, "320", photo=b"esto no es una imagen", filename="malo.png"
    )
    assert invalid.status_code == 422
    assert "Formato de foto no admitido. Usa JPG, PNG o WebP." in body(invalid)
    backup = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert len(backup["pesajes"]) == 1

    edit_page = body(client.get(f"/pesos/{weight_id}/editar"))
    assert "Quitar la foto actual" in edit_page
    assert photo_url in edit_page
    assert 'enctype="multipart/form-data"' in edit_page

    # Editar sin tocar la foto la conserva.
    kept = _post_weight_edit(client, weight_id, day1, "305", notes="Corregido")
    assert kept.status_code == 302
    backup = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert backup["pesajes"][0]["photo_url"] == photo_url
    assert backup["pesajes"][0]["kg"] == 305.0

    # Error al subir una foto nueva no pisa la existente.
    bad_edit = _post_weight_edit(client, weight_id, day1, "305", photo=b"texto")
    assert bad_edit.status_code == 422
    assert "Formato de foto no admitido." in body(bad_edit)
    assert client.get(photo_url).status_code == 200

    # Subir una foto nueva reemplaza la anterior y borra el archivo viejo.
    replaced = _post_weight_edit(client, weight_id, day1, "305", photo=JPG_BYTES, filename="nueva.jpg")
    assert replaced.status_code == 302
    backup = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    new_url = backup["pesajes"][0]["photo_url"]
    assert new_url != photo_url
    assert new_url.endswith(".jpg")
    assert client.get(new_url).status_code == 200
    assert client.get(photo_url).status_code == 404

    # Quitar la foto la elimina del registro y del almacenamiento.
    removed = _post_weight_edit(client, weight_id, day1, "305", remove_photo="1")
    assert removed.status_code == 302
    backup = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert backup["pesajes"][0]["photo_url"] == ""
    assert client.get(new_url).status_code == 404
    html = body(client.get(removed.headers["Location"]))
    assert "Galería de evolución" not in html
    assert "Quitar la foto actual" not in body(client.get(f"/pesos/{weight_id}/editar"))

    # Al eliminar un pesaje con foto se borra también la imagen.
    second = _post_weight(client, animal_id, day2, "325", photo=PNG_BYTES)
    assert second.status_code == 302
    urls = set(
        re.findall(
            r"/medios/pesajes/\d+/[0-9a-f]+\.png",
            body(client.get(base)),
        )
    )
    assert len(urls) == 1
    orphan_url = urls.pop()
    ids = [int(x) for x in re.findall(r"/pesos/(\d+)/editar", body(client.get(base)))]
    deleted = client.post(f"/pesos/{ids[0]}/eliminar")
    assert deleted.status_code == 302
    assert client.get(orphan_url).status_code == 404
    backup = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert len(backup["pesajes"]) == 1
    assert backup["pesajes"][0]["photo_url"] == ""


def test_datos_page_reports_photos(client, add_animal):
    animal_id = animal_id_from(add_animal("A-001"))
    _post_weight(client, animal_id, offset_iso(-1), "310", photo=PNG_BYTES)
    html = body(client.get("/datos"))
    assert "Archivos locales · 1 foto" in html
    assert "<strong>1</strong> fotos" in html


def test_init_db_migrates_old_weights_table(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_ENV", raising=False)
    db_path = tmp_path / "antigua.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE weights (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            animal_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            kg REAL NOT NULL,
            operator TEXT NOT NULL DEFAULT 'Sin identificar',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (animal_id, date)
        );
        """
    )
    conn.close()
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    import db

    db.init_db()
    db.init_db()  # idempotente
    conn = sqlite3.connect(db_path)
    try:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(weights)")]
    finally:
        conn.close()
    assert "photo_url" in columns
    import db as db_module  # noqa: F401

    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    finally:
        conn.close()
    assert "weight_sanitation" in tables


def test_animal_entry_and_birth_dates_accept_dd_mm_yyyy(client, add_animal):
    created = add_animal(
        "A-010",
        name="Canela",
        birth_date="28/12/2024",
        entry_date="5/1/2025",
    )
    assert created.status_code == 302
    animal_id = animal_id_from(created)
    html = body(client.get(f"/animales/{animal_id}"))
    assert human_date("2024-12-28") in html
    assert "5 de enero de 2025" in html
    assert "Ingreso a la finca" in html

    edit_page = body(client.get(f"/animales/{animal_id}/editar"))
    assert 'value="28/12/2024"' in edit_page
    assert 'value="05/01/2025"' in edit_page
    assert 'data-date-input' in edit_page
    assert 'placeholder="dd/mm/aaaa"' in edit_page

    # Formato ISO sigue funcionando y el ingreso queda opcional.
    created_iso = add_animal("A-011", birth_date="2024-06-01", entry_date="")
    assert created_iso.status_code == 302
    animal_iso = animal_id_from(created_iso)
    edit_iso = body(client.get(f"/animales/{animal_iso}/editar"))
    assert 'value="01/06/2024"' in edit_iso
    assert 'name="entry_date"' in edit_iso

    bad_birth = add_animal("A-012", birth_date="31/02/2024")
    assert bad_birth.status_code == 422
    assert "Usa una fecha válida (dd/mm/aaaa)." in body(bad_birth)

    future_birth = add_animal("A-013", birth_date="01/01/2999")
    assert future_birth.status_code == 422
    assert "La fecha de nacimiento no puede ser futura." in body(future_birth)

    future_entry = add_animal("A-014", entry_date="01/01/2999")
    assert future_entry.status_code == 422
    assert "La fecha de ingreso no puede ser futura." in body(future_entry)

    before_birth = add_animal(
        "A-015", birth_date="10/05/2025", entry_date="09/05/2025"
    )
    assert before_birth.status_code == 422
    assert "La fecha de ingreso no puede ser anterior al nacimiento." in body(
        before_birth
    )

    # Un animal nuevo propone la fecha de hoy como ingreso.
    new_form = body(client.get("/animales/nuevo"))
    assert 'name="entry_date"' in new_form
    assert human_date(today_iso()) in new_form

    # Editar permite cambiar el ingreso y guarda en ISO.
    updated = client.post(
        f"/animales/{animal_id}/editar",
        data={
            "ear_tag": "A-010",
            "name": "Canela",
            "sex": "Hembra",
            "breed": "Brahman",
            "birth_date": "28/12/2024",
            "entry_date": "07/02/2025",
            "lot": "Norte",
            "status": "Activo",
            "notes": "",
        },
    )
    assert updated.status_code == 302
    assert "7 de febrero de 2025" in body(client.get(updated.headers["Location"]))
    animals_csv = (
        client.get("/exportar/animales.csv").get_data(as_text=True).lstrip("\ufeff")
    )
    rows = list(csv.reader(io.StringIO(animals_csv), delimiter=";"))
    header = rows[0]
    entry_index = header.index("Fecha de ingreso")
    assert rows[1][entry_index] == human_date("2025-02-07")


def test_weight_sanitation_links_vaccination_and_syncs_on_edit_and_delete(
    client, add_animal
):
    _ensure_medicine_supplies(client, "Aftosa")
    animal_id = animal_id_from(add_animal("A-020", name="Luna"))
    base = f"/animales/{animal_id}"
    weight_date = offset_iso(-2)
    next_due = offset_iso(18)

    created = client.post(
        f"{base}/pesar",
        data={
            "date": weight_date,
            "kg": "280,5",
            "operator": "Ana",
            "notes": "",
            "san_vaccination": "1",
            "san_vaccine_product": "Aftosa",
            "san_vaccine_next_due": next_due,
            "san_vaccine_dose": "2 ml",
            "san_vaccine_lot": "L-7",
            "san_nuches": "1",
            "san_nuches_product": "Ivermectina",
            "san_fly_bath": "1",
            "san_fly_product": "Cipermetrina",
        },
    )
    assert created.status_code == 302
    quick_page = body(client.get(created.headers["Location"]))
    assert "Vacunación" in quick_page
    assert "Saca de nuches: Ivermectina" in quick_page
    assert "Baño moscas/tábanos: Cipermetrina" in quick_page

    detail = body(client.get(base))
    assert "Vacunación" in detail
    assert "Saca de nuches: Ivermectina" in detail
    assert "Baño moscas/tábanos: Cipermetrina" in detail
    # La vacunación ligada aparece en el historial sanitario con producto por defecto.
    vac_page = body(client.get(f"{base}#sanidad"))
    assert "Vacunación" in vac_page
    assert "L-7" in vac_page
    assert "Vence en 18 días" in vac_page or "Vence en 17 días" in vac_page

    # CSV de pesajes y respaldo incluyen el saneamiento y la vacunación ligada.
    csv_text = client.get("/exportar/pesajes.csv").get_data(as_text=True)
    rows = list(csv.reader(io.StringIO(csv_text.lstrip("\ufeff")), delimiter=";"))
    assert rows[1][6] == "Sí"
    assert rows[1][7] == "Aftosa"
    assert rows[1][8] == human_date(next_due)
    assert rows[1][9] == "Sí"
    assert rows[1][10] == "Ivermectina"
    assert rows[1][11] == "Sí"
    assert rows[1][12] == "Cipermetrina"

    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert len(payload["saneamiento"]) == 1
    san = payload["saneamiento"][0]
    assert san["vaccinated"] == 1
    assert san["vaccine_dose"] == "2 ml"
    assert san["vaccination_id"] is not None
    assert len(payload["vacunaciones"]) == 1
    vaccination = payload["vacunaciones"][0]
    assert vaccination["product"] == "Aftosa"
    assert vaccination["dose"] == "2 ml"
    assert vaccination["vaccine_lot"] == "L-7"
    assert vaccination["next_due_date"] == next_due
    assert vaccination["id"] == san["vaccination_id"]

    weight_id = int(re.search(r"/pesos/(\d+)/editar", detail).group(1))

    # Editar pesaje actualiza la vacunación ligada y quita la vacunación si se desmarca.
    edited = client.post(
        f"/pesos/{weight_id}/editar",
        data={
            "date": weight_date,
            "kg": "285",
            "operator": "Luis",
            "notes": "Con saneamiento",
            "san_vaccination": "1",
            "san_vaccine_product": "Aftosa",
            "san_vaccine_next_due": offset_iso(30),
            "san_vaccine_dose": "3 ml",
            "san_vaccine_lot": "L-8",
            "san_nuches": "1",
            "san_nuches_product": "Ivermectina",
        },
    )
    assert edited.status_code == 302
    edited_html = body(client.get(edited.headers["Location"]))
    assert "Vacunación: Aftosa" in edited_html
    assert "Saca de nuches: Ivermectina" in edited_html
    assert "Baño moscas/tábanos" not in edited_html
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert len(payload["saneamiento"]) == 1
    assert payload["saneamiento"][0]["vaccination_id"] == vaccination["id"]
    assert payload["saneamiento"][0]["grub_removal"] == 1
    assert payload["saneamiento"][0]["fly_bath"] == 0
    assert payload["vacunaciones"][0]["product"] == "Aftosa"
    assert payload["vacunaciones"][0]["dose"] == "3 ml"
    assert payload["vacunaciones"][0]["operator"] == "Luis"
    assert payload["vacunaciones"][0]["next_due_date"] == offset_iso(30)

    edit_page = body(client.get(f"/pesos/{weight_id}/editar"))
    assert 'value="Aftosa"' in edit_page
    assert 'value="Ivermectina"' in edit_page

    # Desmarcar vacunación elimina el registro ligado, conserva el resto del saneamiento.
    unlinked = client.post(
        f"/pesos/{weight_id}/editar",
        data={
            "date": weight_date,
            "kg": "285",
            "operator": "Luis",
            "notes": "",
            "san_nuches": "1",
            "san_nuches_product": "Ivermectina",
        },
    )
    assert unlinked.status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert payload["vacunaciones"] == []
    assert len(payload["saneamiento"]) == 1
    assert payload["saneamiento"][0]["vaccinated"] == 0
    assert payload["saneamiento"][0]["vaccination_id"] is None
    assert "Vacunación:" not in body(client.get(unlinked.headers["Location"]))

    # Volver a marcar vacunación crea una nueva vacunación ligada.
    relinked = client.post(
        f"/pesos/{weight_id}/editar",
        data={
            "date": weight_date,
            "kg": "285",
            "operator": "Luis",
            "notes": "",
            "san_vaccination": "1",
            "san_vaccine_product": "Aftosa",
        },
    )
    assert relinked.status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert len(payload["vacunaciones"]) == 1
    assert payload["vacunaciones"][0]["product"] == "Aftosa"
    assert payload["saneamiento"][0]["vaccination_id"] == payload["vacunaciones"][0]["id"]

    # Eliminar el pesaje elimina también la vacunación ligada y el saneamiento.
    deleted = client.post(f"/pesos/{weight_id}/eliminar")
    assert deleted.status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert payload["pesajes"] == []
    assert payload["vacunaciones"] == []
    assert payload["saneamiento"] == []


def test_weight_sanitation_validation_and_quick_errors(client, add_animal):
    animal_id = animal_id_from(add_animal("A-030"))
    base = f"/animales/{animal_id}"
    weight_date = offset_iso(-1)

    bad_due = client.post(
        f"{base}/pesar",
        data={
            "date": weight_date,
            "kg": "300",
            "operator": "Ana",
            "san_vaccination": "1",
            "san_vaccine_next_due": offset_iso(-5),
        },
    )
    assert bad_due.status_code == 422
    bad_html = body(bad_due)
    assert "La próxima dosis no puede ser anterior al pesaje." in bad_html
    assert 'data-quick-error="san_vaccine_next_due"' in bad_html
    assert 'value="300' in bad_html
    assert 'name="san_vaccination"' in bad_html
    # No se guardó nada.
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert payload["pesajes"] == []
    assert payload["vacunaciones"] == []

    invalid_due = client.post(
        f"{base}/pesos",
        data={
            "date": weight_date,
            "kg": "300",
            "operator": "Ana",
            "san_vaccination": "1",
            "san_vaccine_next_due": "31/02/2026",
        },
    )
    assert invalid_due.status_code == 422
    assert "Usa una fecha válida (dd/mm/aaaa)." in body(invalid_due)

    # Sin vacunación marcada la fecha de próxima dosis no bloquea.
    created = client.post(
        f"{base}/pesar",
        data={
            "date": weight_date,
            "kg": "301",
            "operator": "Ana",
            "san_vaccination": "",
            "san_vaccine_next_due": "no-es-fecha",
            "san_fly_bath": "1",
        },
    )
    assert created.status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert payload["vacunaciones"] == []
    assert payload["saneamiento"][0]["fly_bath"] == 1
    assert payload["saneamiento"][0]["vaccinated"] == 0
    assert payload["saneamiento"][0]["vaccine_next_due_date"] is None

    # Quitar todo el saneamiento al editar limpia la fila.
    detail = body(client.get(base))
    weight_id = int(re.search(r"/pesos/(\d+)/editar", detail).group(1))
    cleared = client.post(
        f"/pesos/{weight_id}/editar",
        data={"date": weight_date, "kg": "301", "operator": "Ana", "notes": ""},
    )
    assert cleared.status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert payload["saneamiento"] == []


def test_weight_sanitation_supports_multiple_vaccines(client, add_animal):
    _ensure_medicine_supplies(
        client, "Fiebre aftosa", "Brucelosis", "Brucelosis B", "Aftosa Plus", "Carbunco"
    )
    animal_id = animal_id_from(add_animal("A-021", name="Nube"))
    base = f"/animales/{animal_id}"
    weight_date = offset_iso(-3)
    due_a = offset_iso(10)
    due_b = offset_iso(25)

    form = [
        ("date", weight_date),
        ("kg", "310,5"),
        ("operator", "Ana"),
        ("notes", ""),
        ("san_vaccination", "1"),
        ("san_vaccine_product", "Fiebre aftosa"),
        ("san_vaccine_dose", "2 ml"),
        ("san_vaccine_lot", "L-1"),
        ("san_vaccine_next_due", due_a),
        ("san_vaccine_product", "Brucelosis"),
        ("san_vaccine_dose", "1 ml"),
        ("san_vaccine_lot", "L-2"),
        ("san_vaccine_next_due", due_b),
        ("san_vaccine_product", ""),
        ("san_vaccine_dose", ""),
        ("san_vaccine_lot", ""),
        ("san_vaccine_next_due", ""),
        ("san_nuches", "1"),
        ("san_nuches_product", "Ivermectina"),
    ]
    created = client.post(f"{base}/pesar", data=MultiDict(form))
    assert created.status_code == 302
    quick_page = body(client.get(created.headers["Location"]))
    assert "Vacunación: Fiebre aftosa · 2 ml" in quick_page
    assert "Vacunación: Brucelosis · 1 ml" in quick_page
    assert "Saca de nuches: Ivermectina" in quick_page

    detail = body(client.get(base))
    assert "Vacunación: Fiebre aftosa · 2 ml" in detail
    assert "Vacunación: Brucelosis · 1 ml" in detail
    weight_id = int(re.search(r"/pesos/(\d+)/editar", detail).group(1))

    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    vaccinations = payload["vacunaciones"]
    assert [v["product"] for v in vaccinations] == ["Fiebre aftosa", "Brucelosis"]
    assert [v["dose"] for v in vaccinations] == ["2 ml", "1 ml"]
    assert [v["vaccine_lot"] for v in vaccinations] == ["L-1", "L-2"]
    assert [v["next_due_date"] for v in vaccinations] == [due_a, due_b]
    assert all(v["weight_id"] == weight_id for v in vaccinations)
    assert all(v["notes"] == "Plan de saneamiento (pesaje)" for v in vaccinations)
    first_id, second_id = (v["id"] for v in vaccinations)
    san = payload["saneamiento"][0]
    assert san["vaccinated"] == 1
    assert san["vaccine_product"] == "Fiebre aftosa"
    assert san["vaccination_id"] == first_id
    assert san["grub_removal"] == 1

    edit_page = body(client.get(f"/pesos/{weight_id}/editar"))
    assert 'value="Fiebre aftosa"' in edit_page
    assert 'value="Brucelosis"' in edit_page
    assert 'value="L-1"' in edit_page
    assert 'value="L-2"' in edit_page

    # Editar una vacuna desde Vacunaciones actualiza el registro y conserva el resumen.
    edited_second = client.post(
        f"/vacunaciones/{second_id}/editar",
        data={
            "date": weight_date,
            "product": "Brucelosis B",
            "dose": "1.5 ml",
            "vaccine_lot": "L-2B",
            "operator": "Luis",
            "next_due_date": due_b,
            "notes": "Plan de saneamiento (pesaje)",
        },
    )
    assert edited_second.status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert [v["product"] for v in payload["vacunaciones"]] == [
        "Fiebre aftosa",
        "Brucelosis B",
    ]
    assert payload["saneamiento"][0]["vaccine_product"] == "Fiebre aftosa"

    edited_first = client.post(
        f"/vacunaciones/{first_id}/editar",
        data={
            "date": weight_date,
            "product": "Aftosa Plus",
            "dose": "2.5 ml",
            "vaccine_lot": "L-1B",
            "operator": "Luis",
            "next_due_date": due_a,
            "notes": "Plan de saneamiento (pesaje)",
        },
    )
    assert edited_first.status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert [v["product"] for v in payload["vacunaciones"]] == [
        "Aftosa Plus",
        "Brucelosis B",
    ]
    assert payload["saneamiento"][0]["vaccine_product"] == "Aftosa Plus"
    assert payload["saneamiento"][0]["vaccine_dose"] == "2.5 ml"

    # Eliminar una de varias vacunas mantiene el saneamiento con la restante.
    deleted_first = client.post(f"/vacunaciones/{first_id}/eliminar")
    assert deleted_first.status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert [v["id"] for v in payload["vacunaciones"]] == [second_id]
    san = payload["saneamiento"][0]
    assert san["vaccinated"] == 1
    assert san["vaccine_product"] == "Brucelosis B"
    assert san["vaccination_id"] == second_id
    assert san["grub_removal"] == 1
    assert "Vacunación: Aftosa Plus" not in body(client.get(base))

    # Editar el pesaje agrega otra vacuna y conserva la existente.
    updated = client.post(
        f"/pesos/{weight_id}/editar",
        data=MultiDict([
            ("date", weight_date),
            ("kg", "312"),
            ("operator", "Luis"),
            ("notes", "Dos vacunas"),
            ("san_vaccination", "1"),
            ("san_vaccine_product", "Brucelosis B"),
            ("san_vaccine_dose", "1.5 ml"),
            ("san_vaccine_lot", "L-2B"),
            ("san_vaccine_next_due", due_b),
            ("san_vaccine_product", "Carbunco"),
            ("san_vaccine_dose", "1 ml"),
            ("san_vaccine_lot", "L-3"),
            ("san_vaccine_next_due", due_a),
            ("san_nuches", "1"),
            ("san_nuches_product", "Ivermectina"),
        ]),
    )
    assert updated.status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert [v["product"] for v in payload["vacunaciones"]] == [
        "Brucelosis B",
        "Carbunco",
    ]
    assert payload["vacunaciones"][0]["id"] == second_id
    assert all(v["weight_id"] == weight_id for v in payload["vacunaciones"])
    assert payload["saneamiento"][0]["vaccine_product"] == "Brucelosis B"
    third_id = payload["vacunaciones"][1]["id"]

    csv_text = client.get("/exportar/pesajes.csv").get_data(as_text=True)
    rows = list(csv.reader(io.StringIO(csv_text.lstrip("\ufeff")), delimiter=";"))
    assert rows[1][6] == "Sí (2 dosis)"
    assert rows[1][7] == "Brucelosis B | Carbunco"
    assert rows[1][8] == (
        f"Brucelosis B: {human_date(due_b)} | Carbunco: {human_date(due_a)}"
    )
    assert rows[1][9] == "Sí"
    assert rows[1][10] == "Ivermectina"

    # Al eliminar la última vacuna queda solo el resto del saneamiento.
    assert client.post(f"/vacunaciones/{third_id}/eliminar").status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert [v["id"] for v in payload["vacunaciones"]] == [second_id]
    assert payload["saneamiento"][0]["vaccine_product"] == "Brucelosis B"
    assert client.post(f"/vacunaciones/{second_id}/eliminar").status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert payload["vacunaciones"] == []
    assert len(payload["saneamiento"]) == 1
    san = payload["saneamiento"][0]
    assert san["vaccinated"] == 0
    assert san["vaccine_product"] == ""
    assert san["vaccination_id"] is None
    assert san["grub_removal"] == 1

    # Eliminar el pesaje borra el saneamiento restante.
    assert client.post(f"/pesos/{weight_id}/eliminar").status_code == 302
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert payload["pesajes"] == []
    assert payload["saneamiento"] == []


def test_multiple_vaccines_validate_each_next_due(client, add_animal):
    _ensure_medicine_supplies(client, "Aftosa", "Brucelosis")
    animal_id = animal_id_from(add_animal("A-022"))
    base = f"/animales/{animal_id}"
    weight_date = offset_iso(-2)
    valid_due = offset_iso(5)
    invalid_due = client.post(
        f"{base}/pesar",
        data=MultiDict([
            ("date", weight_date),
            ("kg", "300"),
            ("operator", "Ana"),
            ("san_vaccination", "1"),
            ("san_vaccine_product", "Aftosa"),
            ("san_vaccine_next_due", valid_due),
            ("san_vaccine_product", "Brucelosis"),
            ("san_vaccine_next_due", offset_iso(-10)),
        ]),
    )
    assert invalid_due.status_code == 422
    html = body(invalid_due)
    assert "La próxima dosis no puede ser anterior al pesaje." in html
    assert 'value="Aftosa"' in html
    assert 'value="Brucelosis"' in html
    assert f'value="{valid_due}"' in html
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    assert payload["pesajes"] == []
    assert payload["vacunaciones"] == []


def test_init_db_migrates_single_vaccination_link_to_weight_id(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_ENV", raising=False)
    db_path = tmp_path / "vacunas-antiguas.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE vaccinations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            animal_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            product TEXT NOT NULL,
            dose TEXT NOT NULL DEFAULT '',
            vaccine_lot TEXT NOT NULL DEFAULT '',
            operator TEXT NOT NULL DEFAULT 'Sin identificar',
            next_due_date TEXT,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE weight_sanitation (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            weight_id INTEGER NOT NULL UNIQUE,
            animal_id INTEGER NOT NULL,
            vaccinated INTEGER NOT NULL DEFAULT 0,
            vaccine_product TEXT NOT NULL DEFAULT '',
            vaccine_dose TEXT NOT NULL DEFAULT '',
            vaccine_lot TEXT NOT NULL DEFAULT '',
            vaccine_next_due_date TEXT,
            grub_removal INTEGER NOT NULL DEFAULT 0,
            grub_product TEXT NOT NULL DEFAULT '',
            fly_bath INTEGER NOT NULL DEFAULT 0,
            fly_product TEXT NOT NULL DEFAULT '',
            vaccination_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO vaccinations
            (animal_id, date, product, created_at, updated_at)
        VALUES (1, '2026-01-10', 'Aftosa', '2026-01-10T10:00:00Z', '2026-01-10T10:00:00Z');
        INSERT INTO weight_sanitation
            (weight_id, animal_id, vaccinated, vaccination_id, created_at, updated_at)
        VALUES (9, 1, 1, 1, '2026-01-10T10:00:00Z', '2026-01-10T10:00:00Z');
        """
    )
    conn.close()
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    import db

    db.init_db()
    db.init_db()  # idempotente
    conn = sqlite3.connect(db_path)
    try:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(vaccinations)")]
        weight_ref = conn.execute(
            "SELECT weight_id FROM vaccinations WHERE id = 1"
        ).fetchone()[0]
    finally:
        conn.close()
    assert "weight_id" in columns
    assert weight_ref == 9


def test_quick_weight_renders_sanitation_component(client, add_animal):
    animal_id = animal_id_from(add_animal("A-040", name="Estrella"))
    html = body(client.get(f"/animales/{animal_id}/pesar"))
    assert "Plan de saneamiento" in html
    assert 'name="san_vaccination"' in html
    assert 'name="san_nuches"' in html
    assert 'name="san_fly_bath"' in html
    assert 'name="san_vaccine_next_due"' in html
    detail = body(client.get(f"/animales/{animal_id}"))
    assert "Plan de saneamiento" not in detail
    assert 'aria-labelledby="titulo-nuevo-pesaje"' not in detail
    assert 'aria-labelledby="titulo-nueva-vacunacion"' not in detail
    vaccinate = body(client.get(f"/animales/{animal_id}/vacunar"))
    assert "Registro sanitario rápido" in vaccinate
    assert 'name="vaccine_product"' in vaccinate
    assert "Agregar otra vacuna" in vaccinate
    edit = body(client.get(f"/animales/{animal_id}/editar"))
    assert 'data-date-input' in edit
    assert "calendar" not in edit.lower() or "date-input__picker" in edit


def test_quick_weight_pending_animals_next_and_all_done(client, add_animal):
    first = animal_id_from(add_animal("A-001", name="Lucero"))
    second = animal_id_from(add_animal("B-002", name="Tornado"))
    third = animal_id_from(add_animal("C-003", name="Estrella"))
    sold = animal_id_from(add_animal("D-004", name="Canela", status="Vendido"))
    today = today_iso()

    created = client.post(
        f"/animales/{first}/pesar",
        data={"date": today, "kg": "410", "operator": "Ana", "notes": ""},
    )
    assert created.status_code == 302
    success = body(client.get(created.headers["Location"]))
    assert "¿Cuál pesamos ahora?" in success
    assert "2 animales activos sin pesaje" in success
    assert "data-pending-search" in success
    assert 'data-search="B-002 Tornado"' in success
    assert 'data-search="C-003 Estrella"' in success
    assert 'data-search="A-001 Lucero"' not in success
    assert 'data-search="D-004 Canela"' not in success
    assert f'href="/animales/{second}/pesar"' in success
    assert f'href="/animales/{third}/pesar"' in success
    assert f'href="/animales/{sold}/pesar"' not in success

    # El siguiente pendiente se abre en su pesaje rápido.
    next_form = body(client.get(f"/animales/{second}/pesar"))
    assert "Pesaje rápido" in next_form
    assert "Tornado" in next_form

    client.post(
        f"/animales/{second}/pesar",
        data={"date": today, "kg": "420", "operator": "Ana", "notes": ""},
    )
    last = body(
        client.get(
            f"/animales/{second}/pesar?ok=peso_creado&pesado="
            + str(
                json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))[
                    "pesajes"
                ][-1]["id"]
            )
        )
    )
    assert "1 animal activo sin pesaje" in last
    assert 'data-search="C-003 Estrella"' in last
    assert "data-pending-search" not in last

    client.post(
        f"/animales/{third}/pesar",
        data={"date": today, "kg": "430", "operator": "Ana", "notes": ""},
    )
    done = body(
        client.get(
            f"/animales/{third}/pesar?ok=peso_creado&pesado="
            + str(
                json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))[
                    "pesajes"
                ][-1]["id"]
            )
        )
    )
    assert "Todos los animales están pesados para esta fecha." in done
    assert 'data-pending-list' not in done
    assert "Volver a la lista" in done


def test_vaccination_selection_only_offers_medicine_supplies(client, add_animal):
    _ensure_medicine_supplies(client, "Fiebre aftosa", "Clostridial")
    _create_supply(client, name="Sal mineral", category="Alimento", unit="kg")
    animal = animal_id_from(add_animal("A-050", name="Nube"))
    base = f"/animales/{animal}"
    response = client.post(
        f"{base}/vacunaciones",
        data={
            "date": offset_iso(-2),
            "product": "fiebre AFTOSA",
            "dose": "",
            "vaccine_lot": "",
            "operator": "",
            "next_due_date": "",
            "notes": "",
        },
    )
    assert response.status_code == 302
    invalid = client.post(
        f"{base}/vacunaciones",
        data={
            "date": offset_iso(-1),
            "product": "Sal mineral",
            "dose": "",
            "vaccine_lot": "",
            "operator": "",
            "next_due_date": "",
            "notes": "",
        },
    )
    assert invalid.status_code == 422
    assert "categoría Medicina" in body(invalid)

    detail = body(client.get(f"{base}/vacunar"))
    assert 'name="vaccine_product" data-product-input' in detail
    assert 'option value="Fiebre aftosa"' in detail
    assert 'option value="Clostridial"' in detail
    assert "Sal mineral" not in detail
    assert "vacunas-existentes" not in detail

    quick = body(client.get(f"{base}/pesar"))
    assert 'name="san_vaccine_product" data-product-input' in quick
    assert 'option value="Fiebre aftosa"' in quick
    assert "Sal mineral" not in quick

    backup = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    vaccination_ids = [v["id"] for v in backup["vacunaciones"]]
    newest = max(vaccination_ids)
    edit_vaccine = body(client.get(f"/vacunaciones/{newest}/editar"))
    assert '<select id="edit-vacuna-product" name="product" required' in edit_vaccine
    assert 'option value="Clostridial"' in edit_vaccine

    weight = client.post(
        f"{base}/pesos",
        data={
            "date": offset_iso(-1),
            "kg": "300",
            "operator": "Ana",
            "notes": "",
        },
    )
    assert weight.status_code == 302
    weight_id = int(re.search(r"/pesos/(\d+)/editar", body(client.get(weight.headers["Location"]))).group(1))
    edit_weight = body(client.get(f"/pesos/{weight_id}/editar"))
    assert 'name="san_vaccine_product" data-product-input' in edit_weight


def test_dose_editor_catalog_and_embeddable_catalog(client, add_animal):
    _create_supply(client, name="Delcinfox", formula_type="linear", dose_ml="1", per_kg="40")
    _create_supply(client, name="Imidocarb-LH", formula_type="linear", dose_ml="2.5", per_kg="100")
    _create_supply(client, name="Oxitetraciclina", formula_type="options", options="15, 20")
    _create_supply(client, name="Vacuna nueva")
    _create_supply(client, name="Sal mineral", category="Alimento", unit="kg")

    page = client.get("/dosis")
    assert page.status_code == 200
    markup = body(page)
    assert "Dosis de insumos" in markup
    assert "Delcinfox" in markup and "Imidocarb-LH" in markup
    assert "Oxitetraciclina" in markup and "1 ml por cada 40 kg" in markup
    assert "Dosis fija: 15 ml / 20 ml" in markup
    assert markup.count('class="card product-card product-card--accordion') == 3
    assert "Vacuna nueva" in markup
    assert "data-dose-modal-open" in markup
    assert "data-dose-supply-search" in markup
    assert 'name="dosis-por-insumo"' in markup
    assert client.get("/productos").status_code == 404
    assert 'href="/dosis"' in markup
    assert "Sal mineral" not in markup

    animal = animal_id_from(
        client.post("/animales/nuevo", data={
            "ear_tag": "A-100", "name": "Luna", "sex": "Hembra",
            "breed": "Brahman", "birth_date": "2024-12-28", "lot": "Norte",
            "status": "Activo", "notes": "",
        })
    )
    quick = body(client.get(f"/animales/{animal}/pesar"))
    catalog = catalog_from_page(quick)
    by_name = {item["name"]: item for item in catalog}
    assert by_name["Delcinfox"]["type"] == "linear"
    assert by_name["Delcinfox"]["dose_ml"] == 1.0
    assert by_name["Delcinfox"]["per_kg"] == 40.0
    assert by_name["Imidocarb-LH"]["dose_ml"] == 2.5
    assert by_name["Oxitetraciclina"]["options"] == [15.0, 20.0]
    assert "data-dose-weight-input" in quick
    assert 'data-product-input' in quick
    assert 'data-dose-input' in quick
    assert 'data-dose-suggestions' in quick


def test_sanitation_and_vaccination_save_names_case_insensitively(client, add_animal):
    for name in ("Delcinfox", "Imidocarb-LH", "Oxitetraciclina", "Ivermectina"):
        _create_supply(client, name=name, initial_quantity="100", initial_date=offset_iso(-10))
    animal = animal_id_from(add_animal("A-101", name="Canela"))
    quick = client.post(
        f"/animales/{animal}/pesar",
        data={
            "date": offset_iso(-1), "kg": "190.5", "operator": "Ana", "notes": "",
            "san_vaccination": "1",
            "san_vaccine_product": ["delcinfox", "Imidocarb-lh", "oxitetraciclina", "Ivermectina"],
            "san_vaccine_dose": ["5", "5", "20", "2"],
            "san_vaccine_lot": ["", "", "", ""],
            "san_vaccine_next_due": ["", "", "", ""],
        },
    )
    assert quick.status_code == 302
    payload = _backup(client)
    products = [v["product"] for v in payload["vacunaciones"]]
    assert products == ["Delcinfox", "Imidocarb-LH", "Oxitetraciclina", "Ivermectina"]
    assert payload["saneamiento"][0]["vaccine_product"] == "Delcinfox"
    assert payload["vacunaciones"][0]["dose"] == "5 ml"

    vaccination_id = payload["vacunaciones"][0]["id"]
    edited = client.post(f"/vacunaciones/{vaccination_id}/editar", data={
        "date": offset_iso(-1), "product": "DELCINFOX", "dose": "4",
        "vaccine_lot": "", "operator": "Ana", "next_due_date": "", "notes": "",
    })
    assert edited.status_code == 302
    updated = _backup(client)
    assert updated["vacunaciones"][0]["product"] == "Delcinfox"
    assert updated["vacunaciones"][0]["dose"] == "4 ml"
    assert updated["saneamiento"][0]["vaccine_product"] == "Delcinfox"
    detail = body(client.get(f"/animales/{animal}/vacunar"))
    assert 'option value="Delcinfox"' in detail
    assert 'option value="Ivermectina"' in detail
    assert "data-dose-weight=" in detail


def test_supply_formula_edit_rename_and_validation(client, add_animal):
    created = _create_supply(
        client, name="Imidocarb-LH", formula_type="linear", dose_ml="2.5",
        per_kg="100", initial_quantity="100", initial_date=offset_iso(-10),
    )
    supply_id = _supply_id_from(created)
    animal = animal_id_from(add_animal("A-102", name="Rayo"))
    vaccination = client.post(f"/animales/{animal}/vacunaciones", data={
        "date": offset_iso(-1), "product": "imidocarb-lh", "dose": "5",
        "vaccine_lot": "", "operator": "Ana", "next_due_date": "", "notes": "",
    })
    assert vaccination.status_code == 302
    backup = _backup(client)
    vaccination_id = backup["vacunaciones"][0]["id"]
    assert backup["insumos_movimientos"][-1]["quantity"] == -5.0

    edited = client.post(f"/insumos/{supply_id}/editar", data={
        "name": "Imidocarb Plus", "category": "Medicina", "unit": "ml",
        "min_stock": "", "formula_type": "linear", "dose_ml": "3",
        "per_kg": "100", "options": "", "rounding": "integer", "notes": "",
    })
    assert edited.status_code == 302
    backup = _backup(client)
    assert backup["vacunaciones"][0]["product"] == "Imidocarb Plus"
    out = [m for m in backup["insumos_movimientos"] if m["source_type"] == "vacunacion"]
    assert len(out) == 1 and out[0]["quantity"] == -5.0

    dose_update = client.post(f"/dosis/{supply_id}", data={
        "formula_type": "options", "rounding": "half", "options": "6, 8",
        "dose_ml": "", "per_kg": "",
    })
    assert dose_update.status_code == 302
    saved_supply = next(s for s in _backup(client)["insumos"] if s["id"] == supply_id)
    assert saved_supply["formula_type"] == "options"
    assert saved_supply["options"] == "6, 8"

    none = client.post(f"/dosis/{supply_id}", data={
        "formula_type": "none", "rounding": "integer", "dose_ml": "",
        "per_kg": "", "options": "",
    })
    assert none.status_code == 302
    page = body(client.get("/dosis"))
    assert f'id="insumo-{supply_id}"' not in page
    assert "Imidocarb Plus · ml" in page
    catalog = catalog_from_page(body(client.get(f"/animales/{animal}/pesar")))
    assert "Imidocarb Plus" not in [item["name"] for item in catalog]

    added = client.post("/dosis/nueva", data={
        "supply_id": str(supply_id), "formula_type": "linear",
        "dose_ml": "1", "per_kg": "50", "options": "", "rounding": "integer",
    })
    assert added.status_code == 302
    page = body(client.get("/dosis"))
    assert f'id="insumo-{supply_id}"' in page
    saved_supply = next(s for s in _backup(client)["insumos"] if s["id"] == supply_id)
    assert saved_supply["formula_type"] == "linear"
    assert saved_supply["dose_ml"] == 1.0

    invalid = _create_supply(client, name="Vacuna inválida", formula_type="linear")
    assert invalid.status_code == 422
    assert "obligatorio" in body(invalid)
    non_medicine = _create_supply(
        client, name="Harina", category="Alimento", unit="kg",
        formula_type="linear", dose_ml="1", per_kg="40",
    )
    assert non_medicine.status_code == 302
    saved = next(s for s in _backup(client)["insumos"] if s["name"] == "Harina")
    assert saved["formula_type"] == "none"
    duplicate = _create_supply(client, name="imidocarb plus")
    assert duplicate.status_code == 422
    assert "Ya existe un insumo" in body(duplicate)


def test_vaccination_forms_receive_weight_and_dose_hooks(client, add_animal):
    _ensure_medicine_supplies(client, "Delcinfox")
    animal = animal_id_from(add_animal("A-103", name="Nube"))
    client.post(
        f"/animales/{animal}/pesar",
        data={
            "date": offset_iso(-2),
            "kg": "129.5",
            "operator": "Ana",
            "notes": "",
        },
    )
    detail = body(client.get(f"/animales/{animal}/vacunar"))
    assert 'data-vaccine-block data-dose-weight="129.5"' in detail
    assert 'data-dose-field' in detail
    assert 'data-dose-suggestions' in detail

    client.post(
        f"/animales/{animal}/vacunaciones",
        data={
            "date": offset_iso(-1),
            "product": "Delcinfox",
            "dose": "3",
            "vaccine_lot": "",
            "operator": "Ana",
            "next_due_date": "",
            "notes": "",
        },
    )
    payload = json.loads(client.get("/exportar/respaldo.json").get_data(as_text=True))
    vaccination_id = payload["vacunaciones"][0]["id"]
    edit_vaccine = body(client.get(f"/vacunaciones/{vaccination_id}/editar"))
    assert 'data-vaccine-block data-dose-weight="129.5"' in edit_vaccine
    assert 'data-product-input' in edit_vaccine

    weight_id = payload["pesajes"][0]["id"]
    edit_weight = body(client.get(f"/pesos/{weight_id}/editar"))
    assert "data-dose-weight-input" in edit_weight
    assert 'data-vaccine-block' in edit_weight


def test_animals_list_sorted_naturally_by_ear_tag(client, add_animal):
    for tag in ("10", "2", "1", "13"):
        assert add_animal(tag, name=f"Animal {tag}").status_code == 302
    listing = body(client.get("/animales"))
    positions = [listing.index(f'<span class="tag">{tag}</span>') for tag in ("1", "2", "10", "13")]
    assert positions == sorted(positions)
    # También en la búsqueda instantánea y con todos los estados.
    filtered = body(client.get("/animales?estado=Todos"))
    positions_filtered = [
        filtered.index(f'<span class="tag">{tag}</span>') for tag in ("1", "2", "10", "13")
    ]
    assert positions_filtered == sorted(positions_filtered)


def test_dashboard_shows_general_herd_weight_summary(client, add_animal):
    active_one = animal_id_from(add_animal("A-001", name="Lulu"))
    active_two = animal_id_from(add_animal("A-002", name="Gyr"))
    sold = animal_id_from(add_animal("A-003", name="Vendida", status="Vendido"))

    for animal_id, rows in (
        (active_one, ((offset_iso(-120), "100"), (offset_iso(-1), "130"))),
        (active_two, ((offset_iso(-150), "134"), (offset_iso(-1), "147"))),
        (sold, ((offset_iso(-120), "200"), (offset_iso(-1), "300"))),
    ):
        for day, kg in rows:
            response = client.post(
                f"/animales/{animal_id}/pesos",
                data={"date": day, "kg": kg, "operator": "Ana", "notes": ""},
            )
            assert response.status_code == 302

    dashboard = body(client.get("/"))
    match = re.search(r'<section class="card herd-card".*?</section>', dashboard, re.S)
    assert match, "No se encontró la sección Peso del hato"
    herd = match.group(0)
    assert "Peso del hato" in herd
    assert "Kilos actuales" in herd
    assert "Peso inicial" in herd
    assert "Ganancia total" in herd
    assert "Promedio por animal" in herd
    # Solo los dos animales activos: 130 + 147 = 277; 100 + 134 = 234.
    assert "277,0" in herd
    assert "234,0" in herd
    assert "+43,0" in herd
    assert "138,5" in herd
    assert "+21,5" in herd
    assert "+18,4" in herd
    assert "2 animales activos con pesaje" in herd
    assert "300,0" not in herd
    # El desglose por lote queda pendiente: no se muestra en el tablero.
    assert "Por lote" not in dashboard
    assert "Lote 1" not in dashboard


def test_animals_list_shows_gain_and_days_instead_of_vaccine(client, add_animal):
    gain_id = animal_id_from(add_animal("A-001", name="Ganancia"))
    loss_id = animal_id_from(add_animal("A-002", name="Bajó"))
    single_id = animal_id_from(add_animal("A-003", name="Un solo pesaje"))
    animal_id_from(add_animal("A-004", name="Sin pesajes"))

    for animal_id, rows in (
        (gain_id, ((offset_iso(-126), "117"), (offset_iso(-1), "129.5"))),
        (loss_id, ((offset_iso(-126), "134"), (offset_iso(-1), "120"))),
        (single_id, ((offset_iso(-5), "150"),)),
    ):
        for day, kg in rows:
            response = client.post(
                f"/animales/{animal_id}/pesos",
                data={"date": day, "kg": kg, "operator": "Ana", "notes": ""},
            )
            assert response.status_code == 302

    listing = body(client.get("/animales"))
    assert '<th scope="col">Ganancia</th>' in listing
    assert '<th scope="col">Vacuna</th>' not in listing
    assert "<dt>Vacuna</dt>" not in listing
    assert "su último peso y su ganancia" in listing
    # +12,5 kg en 125 días; -14,0 kg en 125 días.
    assert "+12,5 kg" in listing
    assert "+0,10 kg/día · 125 días" in listing
    assert "−14,0 kg" in listing
    assert "−0,11 kg/día · 125 días" in listing
    assert "text-up" in listing
    assert "text-down" in listing
    assert "Sin variación" in listing
    assert "Sin pesajes" in listing
    assert "Sin registro" not in listing


# ---------------------------------------------------------------------------
# Insumos, compras y movimientos
# ---------------------------------------------------------------------------


def _supply_id_from(response) -> int:
    location = response.headers["Location"]
    match = re.search(r"/insumos/(\d+)", location)
    assert match, f"Sin id de insumo en {location!r}"
    return int(match.group(1))


def _purchase_id_from(response) -> int:
    location = response.headers["Location"]
    match = re.search(r"/insumos/compras/(\d+)", location)
    assert match, f"Sin id de compra en {location!r}"
    return int(match.group(1))


def _backup(client) -> dict:
    response = client.get("/exportar/respaldo.json")
    assert response.status_code == 200
    return json.loads(response.get_data(as_text=True))


def _supply_id_by_name(client, name: str) -> int:
    for supply in _backup(client)["insumos"]:
        if supply["name"] == name:
            return supply["id"]
    raise AssertionError(f"No se encontró el insumo {name!r}")


def _create_supply(client, **overrides):
    data = {
        "name": "Insumo",
        "category": "Medicina",
        "unit": "ml",
        "min_stock": "",
        "notes": "",
        "formula_type": "none",
        "dose_ml": "",
        "per_kg": "",
        "options": "",
        "rounding": "integer",
        "initial_quantity": "",
        "initial_unit_cost": "",
        "initial_date": today_iso(),
    }
    data.update(overrides)
    return client.post("/insumos/nuevo", data=data)


def _ensure_medicine_supplies(client, *names: str) -> None:
    existing = {
        supply["name"]: supply["category"]
        for supply in _backup(client)["insumos"]
    }
    for name in names:
        if existing.get(name) == "Medicina":
            continue
        created = _create_supply(client, name=name, category="Medicina", unit="ml")
        assert created.status_code == 302, body(created)


def _purchase_form(**overrides) -> MultiDict:
    fields = [
        ("date", offset_iso(-1)),
        ("supplier", "Agropecuaria La Vega"),
        ("invoice_number", "000123"),
        ("total", ""),
        ("notes", ""),
        ("line_supply_id", ""),
        ("line_presentation_id", ""),
        ("line_quantity", ""),
        ("line_unit_cost", ""),
        ("line_new_name", ""),
        ("line_new_category", "Medicina"),
        ("line_new_unit", "ml"),
    ]
    form = MultiDict()
    for key, value in fields:
        form.add(key, value)
    for key, value in overrides.items():
        form[key] = value
    return form


def test_supply_create_list_filters_and_low_stock_alert(client):
    created = _create_supply(
        client,
        name="Sal mineral",
        category="Alimento",
        unit="kg",
        min_stock="10",
        notes="Para el lote Norte",
        initial_quantity="25",
        initial_unit_cost="2.000",
        initial_date=offset_iso(-3),
    )
    assert created.status_code == 302
    supply_id = _supply_id_from(created)
    assert "ok=insumo_creado" in created.headers["Location"]

    detail = client.get(f"/insumos/{supply_id}")
    assert detail.status_code == 200
    html = body(detail)
    assert "Sal mineral" in html
    assert "25,00" in html
    assert "2.000,00" in html
    assert "50.000,00" in html
    assert "Stock inicial" in html

    backup = _backup(client)
    supply = backup["insumos"][0]
    assert supply["name"] == "Sal mineral"
    assert supply["category"] == "Alimento"
    assert supply["unit"] == "kg"
    assert "formula_type" in supply and "product_id" not in supply
    assert backup["insumos_movimientos"][0]["kind"] == "apertura"
    assert backup["insumos_movimientos"][0]["quantity"] == 25.0
    assert backup["insumos_movimientos"][0]["total_cost"] == 50000.0

    listing = body(client.get("/insumos"))
    assert "Sal mineral" in listing
    assert "Stock OK" in listing
    assert "Productos sin insumo vinculado" not in listing

    # Un insumo con stock por debajo del mínimo dispara avisos en listado y panel.
    low = _create_supply(
        client,
        name="Ivermectina",
        category="Medicina",
        unit="ml",
        min_stock="10",
        initial_quantity="3",
        initial_unit_cost="120",
        initial_date=offset_iso(-2),
    )
    assert low.status_code == 302
    listing = body(client.get("/insumos"))
    assert "Ivermectina" in listing
    assert "Stock bajo" in listing
    dashboard = body(client.get("/"))
    assert "Insumos con stock bajo" in dashboard
    assert "Ivermectina" in dashboard

    filtered = body(client.get("/insumos?categoria=Alimento"))
    assert "Sal mineral" in filtered
    assert "Ivermectina" not in filtered
    searched = body(client.get("/insumos?q=iver"))
    assert "Ivermectina" in searched
    assert "Sal mineral" not in searched

    # No se puede eliminar un insumo con movimientos.
    blocked = client.post(f"/insumos/{supply_id}/eliminar")
    assert blocked.status_code == 302
    assert "error=insumo_con_movimientos" in blocked.headers["Location"]
    assert client.get(f"/insumos/{supply_id}").status_code == 200

    # Validación de duplicados y unidad inválida.
    duplicate = _create_supply(client, name="sal mineral", unit="kg")
    assert duplicate.status_code == 422
    assert "Ya existe un insumo" in body(duplicate)


def test_purchase_with_presentation_photo_total_and_recalculation(client):
    created = _create_supply(client, name="Oxitetraciclina", unit="ml", min_stock="20")
    assert created.status_code == 302
    supply_id = _supply_id_from(created)
    assert _backup(client)["insumos_movimientos"] == []

    presentation = client.post(
        f"/insumos/{supply_id}/presentaciones",
        data={"name": "Frasco 100 ml", "factor": "100"},
    )
    assert presentation.status_code == 302
    assert "presentacion_creada" in presentation.headers["Location"]
    pres_id = _backup(client)["insumos_presentaciones"][0]["id"]
    duplicate_pres = client.post(
        f"/insumos/{supply_id}/presentaciones",
        data={"name": "frasco 100 ml", "factor": "50"},
    )
    assert duplicate_pres.status_code == 422
    assert "Ya existe una presentación" in body(duplicate_pres)

    # Total de factura distinto a la suma de líneas: se avisa y no se guarda.
    mismatch = _purchase_form(
        total="10000",
        line_supply_id=str(supply_id),
        line_presentation_id=str(pres_id),
        line_quantity="2",
        line_unit_cost="4000",
        photo=(io.BytesIO(PNG_BYTES), "factura.png"),
    )
    bad = client.post(
        "/insumos/compras/nueva", data=mismatch, content_type="multipart/form-data"
    )
    assert bad.status_code == 422
    assert "no coincide con el total de la factura" in body(bad)
    assert _backup(client)["compras"] == []

    # Fecha futura rechazada.
    future = _purchase_form(
        date=offset_iso(1),
        line_supply_id=str(supply_id),
        line_quantity="1",
        line_unit_cost="100",
    )
    assert client.post("/insumos/compras/nueva", data=future).status_code == 422

    # Compra de ayer con foto, presentación y total correcto.
    good = _purchase_form(
        date=offset_iso(-1),
        total="8000",
        line_supply_id=str(supply_id),
        line_presentation_id=str(pres_id),
        line_quantity="2",
        line_unit_cost="8000",
        photo=(io.BytesIO(PNG_BYTES), "factura.png"),
    )
    saved = client.post(
        "/insumos/compras/nueva", data=good, content_type="multipart/form-data"
    )
    assert saved.status_code == 302
    purchase_id = _purchase_id_from(saved)
    assert "ok=compra_creada" in saved.headers["Location"]

    detail = body(client.get(f"/insumos/compras/{purchase_id}"))
    assert "Agropecuaria La Vega" in detail
    assert "Frasco 100 ml" in detail
    assert "200,00" in detail
    backup = _backup(client)
    purchase = backup["compras"][0]
    assert purchase["id"] == purchase_id
    assert purchase["date"] == offset_iso(-1)
    assert purchase["total"] == 8000.0
    photo_url = purchase["photo_url"]
    assert photo_url.startswith("/medios/compras/")
    assert client.get(photo_url).status_code == 200
    item = backup["compras_lineas"][0]
    assert item["base_quantity"] == 200.0
    assert item["unit_cost"] == 4000.0
    assert item["line_cost"] == 8000.0
    movement = backup["insumos_movimientos"][0]
    assert movement["kind"] == "entrada"
    assert movement["quantity"] == 200.0
    assert movement["unit_cost"] == 40.0
    assert movement["total_cost"] == 8000.0

    supply_detail = body(client.get(f"/insumos/{supply_id}"))
    assert "200,00" in supply_detail
    assert "40,00" in supply_detail
    assert "8.000,00" in supply_detail

    # Editar la compra revierte y recalcula el stock y el costo promedio.
    edited = client.post(
        f"/insumos/compras/{purchase_id}/editar",
        data=_purchase_form(
            date=offset_iso(-1),
            supplier="Agropecuaria La Vega",
            invoice_number="000123",
            total="4100",
            line_supply_id=str(supply_id),
            line_presentation_id=str(pres_id),
            line_quantity="1",
            line_unit_cost="4100",
        ),
    )
    assert edited.status_code == 302
    backup = _backup(client)
    assert backup["compras"][0]["total"] == 4100.0
    assert backup["compras"][0]["photo_url"] == photo_url
    item = backup["compras_lineas"][0]
    assert item["base_quantity"] == 100.0
    movement = backup["insumos_movimientos"][0]
    assert movement["quantity"] == 100.0
    assert movement["unit_cost"] == 41.0
    supply_detail = body(client.get(f"/insumos/{supply_id}"))
    assert "4.100,00" in supply_detail

    # La compra también puede crear un insumo nuevo al vuelo.
    inline = _purchase_form(
        date=offset_iso(-1),
        supplier="Depósito Central",
        total="180000",
        line_supply_id="__new__",
        line_new_name="Sal mineral 80",
        line_new_category="Alimento",
        line_new_unit="kg",
        line_quantity="2",
        line_unit_cost="180000",
    )
    inline_saved = client.post("/insumos/compras/nueva", data=inline)
    assert inline_saved.status_code == 302
    backup = _backup(client)
    new_supply = [s for s in backup["insumos"] if s["name"] == "Sal mineral 80"][0]
    assert new_supply["category"] == "Alimento"
    assert new_supply["unit"] == "kg"
    new_movement = [
        m for m in backup["insumos_movimientos"] if m["supply_id"] == new_supply["id"]
    ][0]
    assert new_movement["quantity"] == 2.0
    assert new_movement["unit_cost"] == 90000.0

    # Eliminar la compra revierte stock, movimientos y foto.
    deleted = client.post(f"/insumos/compras/{purchase_id}/eliminar")
    assert deleted.status_code == 302
    assert "ok=compra_eliminada" in deleted.headers["Location"]
    backup = _backup(client)
    assert [p["id"] for p in backup["compras"]] == [backup["compras"][0]["id"]]
    assert purchase_id not in [p["id"] for p in backup["compras"]]
    assert client.get(photo_url).status_code == 404
    assert not [m for m in backup["insumos_movimientos"] if m["purchase_id"] == purchase_id]
    supply_detail = body(client.get(f"/insumos/{supply_id}"))
    assert "0,00" in supply_detail

    # La presentación se puede eliminar conservando las compras históricas.
    removed_pres = client.post(f"/insumos/presentaciones/{pres_id}/eliminar")
    assert removed_pres.status_code == 302
    assert _backup(client)["insumos_presentaciones"] == []


def test_purchase_cost_is_total_for_the_entered_quantity(client):
    created = _create_supply(client, name="Medicamento 500 ml", unit="ml")
    supply_id = _supply_id_from(created)
    saved = client.post(
        "/insumos/compras/nueva",
        data=_purchase_form(
            total="100",
            line_supply_id=str(supply_id),
            line_quantity="500",
            line_unit_cost="100",
        ),
    )
    assert saved.status_code == 302
    backup = _backup(client)
    item = backup["compras_lineas"][0]
    movement = backup["insumos_movimientos"][0]
    assert item["base_quantity"] == 500.0
    assert item["line_cost"] == 100.0
    assert movement["quantity"] == 500.0
    assert movement["unit_cost"] == 0.2


def test_vaccinations_sync_automatic_supply_movements(client, add_animal):
    created = _create_supply(
        client,
        name="Vacuna Prueba",
        category="Medicina",
        unit="ml",
        initial_quantity="12",
        initial_unit_cost="100",
        initial_date=offset_iso(-5),
    )
    assert created.status_code == 302
    supply_id = _supply_id_from(created)
    other_supply = _create_supply(
        client, name="Ivermectina libre", category="Medicina", unit="kg"
    )
    assert other_supply.status_code == 302
    animal = animal_id_from(add_animal("A-200", name="Estrella"))

    def add_vaccination(dose="5", day=-1, product="Vacuna Prueba"):
        return client.post(
            f"/animales/{animal}/vacunaciones",
            data={"date": offset_iso(day), "product": product, "dose": dose,
                  "vaccine_lot": "", "operator": "Ana", "next_due_date": "", "notes": ""},
        )

    # Las vacunaciones descuentan el stock del insumo elegido.
    assert add_vaccination("5", -4).status_code == 302
    assert add_vaccination("3 ml", -2).status_code == 302
    vaccination_ids = [v["id"] for v in _backup(client)["vacunaciones"]]
    backup = _backup(client)
    movements = backup["insumos_movimientos"]
    assert len(movements) == 3
    apertura = [m for m in movements if m["kind"] == "apertura"][0]
    assert apertura["quantity"] == 12.0
    salidas = [m for m in movements if m["source_type"] == "vacunacion"]
    assert sorted(-m["quantity"] for m in salidas) == [3.0, 5.0]
    assert {m["source_id"] for m in salidas} == set(vaccination_ids)

    edited = client.post(
        f"/vacunaciones/{vaccination_ids[0]}/editar",
        data={"date": offset_iso(-4), "product": "vacuna prueba", "dose": "2",
              "vaccine_lot": "", "operator": "Ana", "next_due_date": "", "notes": ""},
    )
    assert edited.status_code == 302
    backup = _backup(client)
    salidas = [m for m in backup["insumos_movimientos"] if m["source_type"] == "vacunacion"]
    assert len(salidas) == 2
    first = [m for m in salidas if m["source_id"] == vaccination_ids[0]][0]
    assert first["quantity"] == -2.0
    detail = body(client.get(f"/insumos/{supply_id}"))
    assert "7,00" in detail
    assert "100,00" in detail

    moved = client.post(
        f"/vacunaciones/{vaccination_ids[0]}/editar",
        data={"date": offset_iso(-4), "product": "Ivermectina libre", "dose": "2",
              "vaccine_lot": "", "operator": "Ana", "next_due_date": "", "notes": ""},
    )
    assert moved.status_code == 302
    salidas = [m for m in _backup(client)["insumos_movimientos"] if m["source_type"] == "vacunacion"]
    assert [m["source_id"] for m in salidas] == [vaccination_ids[1]]

    extra = add_vaccination("4", -1)
    assert extra.status_code == 302
    backup = _backup(client)
    salidas = [m for m in backup["insumos_movimientos"] if m["source_type"] == "vacunacion"]
    assert len(salidas) == 2
    new_vaccination = [v for v in backup["vacunaciones"] if v["dose"] == "4 ml"][0]
    assert client.post(f"/vacunaciones/{new_vaccination['id']}/eliminar").status_code == 302
    salidas = [m for m in _backup(client)["insumos_movimientos"] if m["source_type"] == "vacunacion"]
    assert [m["source_id"] for m in salidas] == [vaccination_ids[1]]

    numeric = client.post(
        f"/vacunaciones/{vaccination_ids[1]}/editar",
        data={"date": offset_iso(-2), "product": "Vacuna Prueba", "dose": "media dosis",
              "vaccine_lot": "", "operator": "Ana", "next_due_date": "", "notes": ""},
    )
    assert numeric.status_code == 302
    salidas = [m for m in _backup(client)["insumos_movimientos"] if m["source_type"] == "vacunacion"]
    assert salidas == []


def test_vaccination_consumption_matches_medicine_ml_and_l_only(client, add_animal):
    ml_id = _supply_id_from(_create_supply(
        client, name="Vacuna ML", category="Medicina", unit="ml",
        initial_quantity="20", initial_date=offset_iso(-5),
    ))
    liter_id = _supply_id_from(_create_supply(
        client, name="Vacuna L", category="Medicina", unit="L",
        initial_quantity="1", initial_date=offset_iso(-5),
    ))
    food_id = _supply_id_from(_create_supply(
        client, name="Suplemento", category="Alimento", unit="kg",
        initial_quantity="5", initial_date=offset_iso(-5),
    ))
    animal = animal_id_from(add_animal("A-202", name="Lluvia"))
    for index, (name, dose) in enumerate((("Vacuna ML", "2 ml"), ("Vacuna L", "500 ml"))):
        response = client.post(f"/animales/{animal}/vacunaciones", data={
            "date": offset_iso(-3 + index), "product": name, "dose": dose,
            "vaccine_lot": "", "operator": "Ana", "next_due_date": "", "notes": "",
        })
        assert response.status_code == 302
    rejected = client.post(f"/animales/{animal}/vacunaciones", data={
        "date": offset_iso(-1), "product": "Suplemento", "dose": "5 ml",
        "vaccine_lot": "", "operator": "Ana", "next_due_date": "", "notes": "",
    })
    assert rejected.status_code == 422
    assert "categoría Medicina" in body(rejected)
    movements = [m for m in _backup(client)["insumos_movimientos"] if m["source_type"] == "vacunacion"]
    by_supply = {m["supply_id"]: m["quantity"] for m in movements}
    assert by_supply == {ml_id: -2.0, liter_id: -0.5}
    assert food_id not in by_supply


def test_manual_movements_adjustments_negative_and_purchase_guard(client):
    created = _create_supply(
        client,
        name="Sal mineral",
        category="Alimento",
        unit="kg",
        min_stock="5",
        initial_quantity="10",
        initial_unit_cost="1000",
        initial_date=offset_iso(-5),
    )
    assert created.status_code == 302
    supply_id = _supply_id_from(created)

    def stock() -> float:
        return round(
            sum(m["quantity"] for m in _backup(client)["insumos_movimientos"] if m["supply_id"] == supply_id),
            4,
        )

    def salida(quantity, **extra):
        data = {"date": today_iso(), "quantity": str(quantity), "notes": "Consumo"}
        data.update(extra)
        return client.post(f"/insumos/{supply_id}/salidas", data=data)

    assert salida(4).status_code == 302
    assert stock() == 6.0
    detail = body(client.get(f"/insumos/{supply_id}"))
    assert "6,00" in detail

    # Salida que deja stock negativo: se rechaza salvo confirmación expresa.
    rejected = salida(20)
    assert rejected.status_code == 422
    rejected_html = body(rejected)
    assert "supera el stock actual" in rejected_html
    assert "Marca la casilla para confirmar stock negativo" in rejected_html
    assert stock() == 6.0

    confirmed = salida(20, allow_negative="1")
    assert confirmed.status_code == 302
    assert stock() == -14.0
    detail = body(client.get(f"/insumos/{supply_id}"))
    assert "está agotado" in detail

    # Ajuste por conteo físico: fija el stock al valor contado.
    adjusted = client.post(
        f"/insumos/{supply_id}/ajustes",
        data={"date": today_iso(), "counted_stock": "8", "notes": "Conteo mensual"},
    )
    assert adjusted.status_code == 302
    assert stock() == 8.0
    same = client.post(
        f"/insumos/{supply_id}/ajustes",
        data={"date": today_iso(), "counted_stock": "8", "notes": ""},
    )
    assert same.status_code == 422
    assert "coincide con el actual" in body(same)

    # Consumo del periodo en la ficha.
    period = body(
        client.get(f"/insumos/{supply_id}?desde={today_iso()}&hasta={today_iso()}")
    )
    assert "24,00" in period  # 4 + 20 consumidos

    backup = _backup(client)
    movements = [m for m in backup["insumos_movimientos"] if m["supply_id"] == supply_id]
    apertura = [m for m in movements if m["kind"] == "apertura"][0]
    # Los movimientos de apertura están protegidos.
    protected = client.post(f"/insumos/movimientos/{apertura['id']}/eliminar")
    assert protected.status_code == 302
    assert "error=movimiento_protegido" in protected.headers["Location"]

    big_sale = [m for m in movements if m["quantity"] == -20.0][0]
    removed = client.post(f"/insumos/movimientos/{big_sale['id']}/eliminar")
    assert removed.status_code == 302
    assert stock() == 28.0

    # Comprar y luego consumir más de lo comprado impide eliminar o reducir la compra.
    bought = _purchase_form(
        date=offset_iso(-1),
        supplier="Agropecuaria La Vega",
        total="200000",
        line_supply_id=str(supply_id),
        line_quantity="2",
        line_unit_cost="200000",
    )
    saved = client.post("/insumos/compras/nueva", data=bought)
    assert saved.status_code == 302
    purchase_id = _purchase_id_from(saved)
    assert stock() == 30.0
    assert salida(29).status_code == 302
    assert stock() == 1.0

    blocked_delete = client.post(f"/insumos/compras/{purchase_id}/eliminar")
    assert blocked_delete.status_code == 302
    assert "error=compra_stock_negativo" in blocked_delete.headers["Location"]
    assert stock() == 1.0
    detail = body(client.get(blocked_delete.headers["Location"]))
    assert "stock quedaría negativo" in detail

    too_low = _purchase_form(
        date=offset_iso(-1),
        supplier="Agropecuaria La Vega",
        total="50000",
        line_supply_id=str(supply_id),
        line_quantity="0.5",
        line_unit_cost="50000",
    )
    blocked_edit = client.post(
        f"/insumos/compras/{purchase_id}/editar", data=too_low
    )
    assert blocked_edit.status_code == 422
    assert "dejaría stock negativo" in body(blocked_edit)
    assert stock() == 1.0

    # Respaldo y página de datos incluyen las nuevas tablas.
    backup = _backup(client)
    assert backup["compras"][0]["id"] == purchase_id
    assert backup["compras_lineas"]
    datos = body(client.get("/datos"))
    assert "insumos" in datos
    assert "compras" in datos


def test_weight_sanitation_hooks_sync_supply_movements(client, add_animal):
    created = _create_supply(
        client,
        name="Vacuna Peso",
        unit="ml",
        initial_quantity="10",
        initial_date=offset_iso(-5),
    )
    assert created.status_code == 302
    supply_id = _supply_id_from(created)
    animal = animal_id_from(add_animal("A-201", name="Nube"))

    def stock() -> float:
        return round(
            sum(m["quantity"] for m in _backup(client)["insumos_movimientos"] if m["supply_id"] == supply_id),
            4,
        )

    def post_weight(day, dose):
        return client.post(
            f"/animales/{animal}/pesar",
            data={
                "date": offset_iso(day),
                "kg": "180",
                "operator": "Ana",
                "notes": "",
                "san_vaccination": "1",
                "san_vaccine_product": ["Vacuna Peso"],
                "san_vaccine_dose": [dose],
                "san_vaccine_lot": [""],
                "san_vaccine_next_due": [""],
            },
        )

    assert post_weight(-2, "2").status_code == 302
    assert stock() == 8.0
    backup = _backup(client)
    weight_id = backup["pesajes"][0]["id"]

    edited = client.post(
        f"/pesos/{weight_id}/editar",
        data={
            "date": offset_iso(-2),
            "kg": "182",
            "operator": "Ana",
            "notes": "",
            "san_vaccination": "1",
            "san_vaccine_product": ["Vacuna Peso"],
            "san_vaccine_dose": ["3"],
            "san_vaccine_lot": [""],
            "san_vaccine_next_due": [""],
        },
    )
    assert edited.status_code == 302
    assert stock() == 7.0

    deleted = client.post(f"/pesos/{weight_id}/eliminar")
    assert deleted.status_code == 302
    assert stock() == 10.0


def test_compact_record_tables_keep_full_details_in_dialogs(client, add_animal):
    supply_response = _create_supply(
        client,
        name="Insumo modal",
        category="Medicina",
        unit="ml",
        initial_quantity="20",
        initial_unit_cost="100",
        initial_date=offset_iso(-8),
    )
    assert supply_response.status_code == 302
    supply_id = _supply_id_from(supply_response)

    sale = client.post(
        f"/insumos/{supply_id}/salidas",
        data={"date": offset_iso(-2), "quantity": "3", "notes": "Salida para prueba"},
    )
    assert sale.status_code == 302
    purchase = client.post(
        "/insumos/compras/nueva",
        data=_purchase_form(
            date=offset_iso(-1),
            supplier="Agropecuaria La Vega",
            total="50000",
            line_supply_id=str(supply_id),
            line_quantity="5",
            line_unit_cost="50000",
        ),
    )
    assert purchase.status_code == 302
    purchase_id = _purchase_id_from(purchase)

    supply_page = body(client.get(f"/insumos/{supply_id}"))
    backup = _backup(client)
    manual_movement = next(
        row for row in backup["insumos_movimientos"] if row["source_type"] == "manual"
    )
    assert '<table class="record-table record-table--movements"' in supply_page
    assert 'data-record-dialog-open' in supply_page
    assert 'data-record-dialog-content' in supply_page
    assert "Costo por ml" in supply_page
    assert "Valor del movimiento" in supply_page
    assert f'action="/insumos/movimientos/{manual_movement["id"]}/eliminar"' in supply_page
    assert f'href="/insumos/compras/{purchase_id}"' in supply_page
    assert 'id="consumo-desde"' in supply_page
    assert 'id="consumo-hasta"' in supply_page

    animal_id = animal_id_from(add_animal("M-001", name="Lluvia"))
    first_weight = _post_weight(client, animal_id, offset_iso(-6), "280", notes="Primer registro")
    assert first_weight.status_code == 302
    second_weight = _post_weight(
        client,
        animal_id,
        offset_iso(-3),
        "292.5",
        photo=PNG_BYTES,
        notes="Buen estado general",
    )
    assert second_weight.status_code == 302
    vaccination = client.post(
        f"/animales/{animal_id}/vacunaciones",
        data={
            "date": offset_iso(-2),
            "product": "Insumo modal",
            "dose": "3 ml",
            "vaccine_lot": "L-77",
            "operator": "Ana",
            "next_due_date": offset_iso(10),
            "notes": "Refuerzo de prueba",
        },
    )
    assert vaccination.status_code == 302

    animal_page = body(client.get(f"/animales/{animal_id}"))
    assert '<table class="record-table record-table--weights"' in animal_page
    assert '<table class="record-table record-table--vaccines"' in animal_page
    assert "Ganancia diaria" in animal_page
    assert "Buen estado general" in animal_page
    assert "Saneamiento" in animal_page
    assert "L-77" in animal_page
    assert "Refuerzo de prueba" in animal_page
    assert 'data-photo-open' in animal_page
    assert 'data-record-dialog-open' in animal_page
    assert 'data-record-dialog-content' in animal_page
    assert f'action="/pesos/' in animal_page and '/eliminar' in animal_page
    assert f'action="/vacunaciones/' in animal_page and '/eliminar' in animal_page
    assert f'href="/pesos/' in animal_page and '/editar' in animal_page
    assert f'href="/vacunaciones/' in animal_page and '/editar' in animal_page


def test_idempotent_replays_do_not_duplicate_animal_weight_or_vaccination(
    client, add_animal
):
    _ensure_medicine_supplies(client, "Fiebre aftosa")

    animal_key = "offline-animal-replay-001"
    animal_data = {
        "ear_tag": "C-001",
        "name": "Canela",
        "sex": "Hembra",
        "breed": "Brahman",
        "birth_date": "",
        "entry_date": "",
        "lot": "",
        "status": "Activo",
        "notes": "",
        "idempotency_key": animal_key,
    }
    first = client.post("/animales/nuevo", data=animal_data)
    assert first.status_code == 302
    animal_location = first.headers["Location"]
    animal_id = animal_id_from(first)
    assert len(_backup(client)["animales"]) == 1

    repeated = client.post("/animales/nuevo", data=animal_data)
    assert repeated.status_code == 302
    assert repeated.headers["Location"] == animal_location
    backup = _backup(client)
    assert len(backup["animales"]) == 1
    assert backup["animales"][0]["ear_tag"] == "C-001"

    # Una clave ya usada en otra ruta no se reutiliza silenciosamente.
    mismatch = client.post(
        f"/animales/{animal_id}/pesar",
        data={"date": today_iso(), "kg": "320", "operator": "Ana", "notes": ""},
        headers={"X-Idempotency-Key": animal_key},
    )
    assert mismatch.status_code == 409

    # Un envío inválido no ocupa la clave: el mismo key sirve para corregirlo.
    invalid_key = "offline-invalid-replay-001"
    invalid = client.post(
        "/animales/nuevo",
        data={
            "ear_tag": "",
            "sex": "",
            "status": "Activo",
            "birth_date": "",
            "entry_date": "",
            "idempotency_key": invalid_key,
        },
    )
    assert invalid.status_code == 422
    corrected = client.post(
        "/animales/nuevo",
        data={
            "ear_tag": "C-002",
            "name": "Corregido",
            "sex": "Macho",
            "breed": "",
            "birth_date": "",
            "entry_date": "",
            "lot": "",
            "status": "Activo",
            "notes": "",
            "idempotency_key": invalid_key,
        },
    )
    assert corrected.status_code == 302
    assert len(_backup(client)["animales"]) == 2

    weight_key = "offline-weight-replay-001"
    weight_data = {
        "date": today_iso(),
        "kg": "412,5",
        "operator": "Ana",
        "notes": "Báscula del corral",
        "photo": (io.BytesIO(PNG_BYTES), "foto.png"),
        "idempotency_key": weight_key,
    }
    weight_first = client.post(
        f"/animales/{animal_id}/pesar",
        data=weight_data,
        content_type="multipart/form-data",
    )
    assert weight_first.status_code == 302
    weight_location = weight_first.headers["Location"]
    assert "ok=peso_creado" in weight_location
    assert "pesado=" in weight_location
    backup = _backup(client)
    assert len(backup["pesajes"]) == 1
    assert backup["pesajes"][0]["kg"] == 412.5
    assert backup["pesajes"][0]["photo_url"]

    # Reintento con la misma clave (aunque cambie el cuerpo) devuelve el mismo
    # resultado y no crea otro pesaje ni otra foto.
    weight_replay = client.post(
        f"/animales/{animal_id}/pesar",
        data={
            "date": today_iso(),
            "kg": "999",
            "operator": "Otra",
            "notes": "No debe guardarse",
            "idempotency_key": weight_key,
        },
    )
    assert weight_replay.status_code == 302
    assert weight_replay.headers["Location"] == weight_location
    backup = _backup(client)
    assert len(backup["pesajes"]) == 1
    assert backup["pesajes"][0]["kg"] == 412.5
    assert backup["pesajes"][0]["operator"] == "Ana"

    vaccination_key = "offline-vaccination-replay-001"
    vaccination_data = {
        "date": today_iso(),
        "operator": "Ana",
        "notes": "",
        "vaccine_product": "Fiebre aftosa",
        "vaccine_dose": "2",
        "vaccine_lot": "L-1",
        "vaccine_next_due": "",
        "idempotency_key": vaccination_key,
    }
    vac_first = client.post(
        f"/animales/{animal_id}/vacunar", data=vaccination_data
    )
    assert vac_first.status_code == 302
    vac_location = vac_first.headers["Location"]
    assert "ok=vacunacion_creada" in vac_location
    backup = _backup(client)
    assert len(backup["vacunaciones"]) == 1
    movements_after_first = [
        m
        for m in backup["insumos_movimientos"]
        if m["source_type"] == "vacunacion"
    ]

    vac_replay = client.post(
        f"/animales/{animal_id}/vacunar", data=vaccination_data
    )
    assert vac_replay.status_code == 302
    assert vac_replay.headers["Location"] == vac_location
    backup = _backup(client)
    assert len(backup["vacunaciones"]) == 1
    assert len(backup["vacunaciones"][0:1]) == 1
    movements_after_replay = [
        m
        for m in backup["insumos_movimientos"]
        if m["source_type"] == "vacunacion"
    ]
    assert len(movements_after_replay) == len(movements_after_first)


def test_offline_assets_prefetch_manifest_and_hooks(client, add_animal):
    animal_id = animal_id_from(add_animal("A-001", name="Lucero"))

    script = client.get("/js/offline.js")
    assert script.status_code == 200
    script_text = body(script)
    assert "ManantialOffline" in script_text
    assert "indexedDB" in script_text
    assert "drafts" in script_text
    assert "saveDraftNow" in script_text

    sw = client.get("/sw.js")
    assert sw.status_code == 200
    sw_text = body(sw)
    assert "OFFLINE_PREFETCH" in sw_text
    assert "/offline/" in sw_text and "/medios/" in sw_text

    prefetch = client.get("/offline/prefetch.json")
    assert prefetch.status_code == 200
    urls = prefetch.get_json()["urls"]
    assert "/animales" in urls
    assert "/animales?estado=Activo" in urls
    assert f"/animales/{animal_id}/pesar" in urls
    assert f"/animales/{animal_id}/vacunar" in urls

    dashboard = client.get("/")
    assert dashboard.status_code == 200
    dashboard_html = body(dashboard)
    assert "/js/offline.js" in dashboard_html
    assert "data-offline-status" in dashboard_html
    assert "data-offline-sync" in dashboard_html
    assert "worker-src 'self'" in dashboard.headers["Content-Security-Policy"]

    weight_page = body(client.get(f"/animales/{animal_id}/pesar"))
    assert 'data-offline-form' in weight_page
    assert 'data-offline-kind="weight_new"' in weight_page
    assert 'data-offline-success' in weight_page
    app_js = body(client.get("/js/app.js"))
    assert "saveFormDraft" in app_js
    assert "getUserMedia" in app_js
    assert "clearDraftPhoto" in app_js
    assert "draftPhotoDataUrl" in app_js
    assert 'id="camera-dialog"' in weight_page
    assert "data-camera-capture" in weight_page
    assert "data-camera-native" in weight_page

    vaccination_page = body(client.get(f"/animales/{animal_id}/vacunar"))
    assert 'data-offline-form' in vaccination_page
    assert 'data-offline-kind="vaccination_new"' in vaccination_page
    assert 'data-offline-success' in vaccination_page

    animal_form = body(client.get("/animales/nuevo"))
    assert 'data-offline-kind="animal_new"' in animal_form
