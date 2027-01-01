"""Reglas de negocio y utilidades de formato para el cuaderno de ganado.

Sin dependencias de Flask ni de la base de datos: todo aquí se puede probar
de forma aislada.
"""

from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime, timezone

SEXOS = ("Macho", "Hembra")
ESTADOS = ("Activo", "Vendido", "Fallecido")
FILTROS_ESTADO = ("Activo", "Vendido", "Fallecido", "Todos")
MAX_KG = 3000.0
ALERT_WINDOW_DAYS = 30
OPERADOR_POR_DEFECTO = "Sin identificar"
DOSE_FORMULA_TYPES = ("none", "linear", "options")
DOSE_ROUNDING = ("integer", "half", "decimal")
DOSE_ROUNDING_LABELS = {
    "integer": "a ml enteros",
    "half": "a medio ml",
    "decimal": "a un decimal",
}
PRODUCT_GENERIC_NAME = "Vacunación"

MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
MESES_CORTOS = (
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sep",
    "oct",
    "nov",
    "dic",
)

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_FLEX_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_DMY_DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


# ---------------------------------------------------------------------------
# Fechas y números
# ---------------------------------------------------------------------------


def now_iso() -> str:
    """Marca de tiempo UTC para auditoría interna."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_date(value: object) -> date | None:
    """Convierte una fecha ISO estricta (AAAA-MM-DD) o devuelve None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _ISO_DATE_RE.match(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def parse_input_date(value: object) -> date | None:
    """Fecha escrita por una persona: dd/mm/aaaa, d/m/aaaa o ISO."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    match = _DMY_DATE_RE.match(text)
    if match:
        day, month, year = (int(part) for part in match.groups())
    else:
        match = _ISO_FLEX_RE.match(text)
        if not match:
            return None
        year, month, day = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def date_to_input(value: object) -> str:
    """Convierte una fecha guardada a dd/mm/aaaa para un campo de texto."""
    if not isinstance(value, str) or not value.strip():
        return ""
    parsed = parse_input_date(value)
    if parsed is None:
        return value.strip()
    return f"{parsed.day:02d}/{parsed.month:02d}/{parsed.year}"


def date_to_iso_input(value: object) -> str:
    """Valor ISO para el selector nativo de calendario, o cadena vacía."""
    if not isinstance(value, str) or not value.strip():
        return ""
    parsed = parse_input_date(value)
    return parsed.isoformat() if parsed else ""


def _as_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    return parse_date(value)


def format_date(value: object) -> str:
    """12/12/2026 para tablas y fichas."""
    parsed = _as_date(value)
    if parsed is None:
        return "—"
    return f"{parsed.day:02d}/{parsed.month:02d}/{parsed.year}"


def format_date_short(value: object) -> str:
    """12 dic para etiquetas de gráfica."""
    parsed = _as_date(value)
    if parsed is None:
        return ""
    return f"{parsed.day:02d} {MESES_CORTOS[parsed.month - 1]}"


def format_date_long(value: object) -> str:
    """12 de diciembre de 2026."""
    parsed = _as_date(value)
    if parsed is None:
        return "—"
    return f"{parsed.day} de {MESES[parsed.month - 1]} de {parsed.year}"


def format_date_medium(value: object) -> str:
    """12 dic 2026, útil en tooltips."""
    parsed = _as_date(value)
    if parsed is None:
        return "—"
    return f"{parsed.day:02d} {MESES_CORTOS[parsed.month - 1]} {parsed.year}"


def format_number(value: object, decimals: int = 1) -> str:
    """Número con coma decimal y punto de miles; guion si no hay dato."""
    if value is None or value == "":
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    text = f"{number:,.{decimals}f}"
    return text.replace(",", "\u0000").replace(".", ",").replace("\u0000", ".")


def format_signed(value: object, decimals: int = 1) -> str:
    """Número con signo explícito para ganancias y diferencias."""
    if value is None or value == "":
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    base = format_number(abs(number), decimals)
    if number > 0:
        return f"+{base}"
    if number < 0:
        return f"−{base}"
    return format_number(0, decimals)


# ---------------------------------------------------------------------------
# Edad
# ---------------------------------------------------------------------------


def age_info(birth_date: object, today: date | None = None) -> dict | None:
    """Devuelve edad en días, meses y años, además de textos legibles."""
    born = _as_date(birth_date)
    if born is None:
        return None
    current = today or date.today()
    if born > current:
        return None
    days = (current - born).days
    months = (current.year - born.year) * 12 + (current.month - born.month)
    if current.day < born.day:
        months -= 1
    months = max(months, 0)
    years, remaining_months = divmod(months, 12)

    if months == 0:
        day_text = "1 día" if days == 1 else f"{days} días"
        return {
            "days": days,
            "months": 0,
            "years": 0,
            "short": day_text,
            "long": day_text,
        }

    year_text = "1 año" if years == 1 else f"{years} años"
    month_text = "1 mes" if remaining_months == 1 else f"{remaining_months} meses"
    if years and remaining_months:
        short = f"{years} a {remaining_months} m"
        long = f"{year_text} y {month_text}"
    elif years:
        short = f"{years} a"
        long = year_text
    else:
        short = month_text
        long = month_text
    return {
        "days": days,
        "months": months,
        "years": years,
        "short": short,
        "long": long,
    }


def age_short(birth_date: object, today: date | None = None) -> str:
    info = age_info(birth_date, today)
    return info["short"] if info else "—"


def age_long(birth_date: object, today: date | None = None) -> str:
    info = age_info(birth_date, today)
    return info["long"] if info else "—"


# ---------------------------------------------------------------------------
# Pesajes
# ---------------------------------------------------------------------------


def calculate_weight_metrics(weights: list[dict], today: date | None = None) -> dict:
    """Ordena los pesajes y calcula diferencias y ganancia diaria.

    Un pesaje por día está garantizado por la base de datos. La ganancia
    diaria de cada fila se mide respecto al pesaje inmediatamente anterior.
    """
    rows = []
    for item in weights:
        row = dict(item)
        parsed = parse_date(row.get("date"))
        row["_date"] = parsed
        rows.append(row)
    rows.sort(key=lambda r: (r["_date"] or date.min, r.get("id") or 0))

    enriched: list[dict] = []
    previous = None
    for row in rows:
        row = dict(row)
        current_date = row.pop("_date")
        if previous is None or current_date is None or previous.get("_date") is None:
            row["diff"] = None
            row["days_since_prev"] = None
            row["adg"] = None
        else:
            days = (current_date - previous["_date"]).days
            diff = float(row["kg"]) - float(previous["kg"])
            row["diff"] = diff
            row["days_since_prev"] = days
            row["adg"] = (diff / days) if days > 0 else None
        row["_date"] = current_date
        enriched.append(row)
        previous = row

    first = enriched[0] if enriched else None
    last = enriched[-1] if enriched else None
    total_gain = None
    span_days = None
    avg_daily_gain = None
    if first is not None and last is not None and len(enriched) > 1:
        total_gain = float(last["kg"]) - float(first["kg"])
        if first["_date"] and last["_date"]:
            span_days = (last["_date"] - first["_date"]).days
            if span_days > 0:
                avg_daily_gain = total_gain / span_days

    rows_asc = []
    for row in enriched:
        clean = dict(row)
        clean.pop("_date", None)
        rows_asc.append(clean)

    return {
        "rows_asc": rows_asc,
        "rows_desc": list(reversed(rows_asc)),
        "count": len(rows_asc),
        "first": rows_asc[0] if rows_asc else None,
        "last": rows_asc[-1] if rows_asc else None,
        "total_gain": total_gain,
        "span_days": span_days,
        "avg_daily_gain": avg_daily_gain,
        "today": today,
    }


def calculate_herd_weight_summary(weights: list[dict]) -> dict:
    """Resumen general del hato a partir del primer y último pesaje.

    Cada animal cuenta una sola vez: su peso inicial es el primer pesaje por
    fecha y su peso actual es el último. Solo deben pasarse pesajes de
    animales activos; los animales sin pesaje no suman ni dividen promedios.
    """
    per_animal: dict[object, list[tuple]] = {}
    for item in weights:
        animal_id = item.get("animal_id")
        parsed = parse_date(item.get("date"))
        try:
            kg = float(item.get("kg"))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(kg) or kg <= 0:
            continue
        per_animal.setdefault(animal_id, []).append(
            (parsed or date.min, item.get("id") or 0, kg)
        )

    initial_total = 0.0
    current_total = 0.0
    count = 0
    for entries in per_animal.values():
        entries.sort(key=lambda entry: (entry[0], entry[1]))
        initial_total += entries[0][2]
        current_total += entries[-1][2]
        count += 1

    if count == 0:
        return {
            "count": 0,
            "initial_kg": None,
            "current_kg": None,
            "gain_kg": None,
            "gain_percent": None,
            "average_current_kg": None,
            "average_gain_kg": None,
        }

    gain = current_total - initial_total
    return {
        "count": count,
        "initial_kg": initial_total,
        "current_kg": current_total,
        "gain_kg": gain,
        "gain_percent": (gain / initial_total * 100) if initial_total > 0 else None,
        "average_current_kg": current_total / count,
        "average_gain_kg": gain / count,
    }


def calculate_weight_gain(
    first_kg: object,
    first_date: object,
    last_kg: object,
    last_date: object,
) -> dict | None:
    """Ganancia total, días y promedio diario entre el primer y último pesaje.

    Los días se cuentan hasta la fecha del último pesaje (no hasta hoy).
    Devuelve None si el animal no tiene pesajes.
    """
    if first_kg is None or last_kg is None:
        return None
    try:
        initial = float(first_kg)
        current = float(last_kg)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(initial) or not math.isfinite(current):
        return None
    start = parse_date(first_date)
    end = parse_date(last_date)
    days = (end - start).days if start and end else None
    gain = current - initial
    daily = gain / days if days is not None and days > 0 else None
    return {"gain_kg": gain, "days": days, "daily_gain_kg": daily}


# ---------------------------------------------------------------------------
# Vacunaciones y recordatorios
# ---------------------------------------------------------------------------


def calculate_reminders(
    vaccinations: list[dict],
    today: date | None = None,
    window_days: int = ALERT_WINDOW_DAYS,
) -> tuple[list[dict], list[dict]]:
    """Marca recordatorios solo en la vacuna más reciente de cada producto.

    Así, al aplicar una dosis nueva del mismo producto, el recordatorio
    antiguo deja de sonar. Devuelve (filas enriquecidas, alertas ordenadas).
    """
    current = today or date.today()
    rows = []
    for item in vaccinations:
        row = dict(item)
        row["_date"] = parse_date(row.get("date")) or date.min
        row["reminder_state"] = None
        row["reminder_days"] = None
        row["reminder_label"] = None
        rows.append(row)
    rows.sort(key=lambda r: (r["_date"], r.get("id") or 0), reverse=True)

    seen: set[tuple] = set()
    alerts: list[dict] = []
    for row in rows:
        product_key = " ".join(str(row.get("product") or "").split()).casefold()
        key = (row.get("animal_id"), product_key)
        if key in seen:
            continue
        seen.add(key)
        due = parse_date(row.get("next_due_date"))
        if due is None:
            continue
        days = (due - current).days
        if days < 0:
            state = "overdue"
            label = "Vencida hace 1 día" if days == -1 else f"Vencida hace {abs(days)} días"
        elif days == 0:
            state = "today"
            label = "Vence hoy"
        elif days == 1:
            state = "soon"
            label = "Vence en 1 día"
        elif days <= window_days:
            state = "soon"
            label = f"Vence en {days} días"
        else:
            state = "later"
            label = f"Vence el {format_date(due)}"
        row["reminder_state"] = state
        row["reminder_days"] = days
        row["reminder_label"] = label
        row["reminder_due_iso"] = due.isoformat()
        if state in ("overdue", "today", "soon"):
            alerts.append(row)

    alerts.sort(key=lambda r: (r["reminder_days"], r.get("ear_tag") or "", r.get("product") or ""))
    for row in rows:
        row.pop("_date", None)
    return rows, alerts


def reminder_counts(alerts: list[dict]) -> dict:
    overdue = sum(1 for a in alerts if a["reminder_state"] == "overdue")
    today = sum(1 for a in alerts if a["reminder_state"] == "today")
    soon = sum(1 for a in alerts if a["reminder_state"] == "soon")
    return {"overdue": overdue, "today": today, "soon": soon, "total": overdue + today + soon}


# ---------------------------------------------------------------------------
# Limpieza y validación de formularios
# ---------------------------------------------------------------------------


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def clean_line(value: object, max_len: int = 120) -> str:
    """Campo de una línea: espacios colapsados y longitud limitada."""
    text = re.sub(r"\s+", " ", _text(value)).strip()
    return text[:max_len]


def clean_block(value: object, max_len: int = 1000) -> str:
    """Campo de varias líneas: conserva saltos y limita longitud."""
    text = _text(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    return text[:max_len]


_SEARCH_SPLIT_RE = re.compile(r"[\s\-_/]+")


def normalize_search_text(value: object) -> str:
    """Texto de búsqueda: minúsculas, sin tildes y con espacios simples."""
    text = unicodedata.normalize("NFKD", _text(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text.lower()).strip()


_NATURAL_SPLIT_RE = re.compile(r"(\d+)")


def animal_ear_tag_sort_key(value: object) -> tuple:
    """Orden natural por arete: 1, 2, 10… y A-2 antes que A-10."""
    text = normalize_search_text(value)
    parts = tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in _NATURAL_SPLIT_RE.split(text)
        if part
    )
    return parts, text


def _is_subsequence(needle: str, haystack: str) -> bool:
    position = 0
    for char in haystack:
        if position < len(needle) and char == needle[position]:
            position += 1
    return position == len(needle)


def _field_search_score(field: str, token: str) -> int:
    if not field or not token:
        return 0
    if field == token:
        return 100
    ratio = len(token) / max(len(field), 1)
    if field.startswith(token):
        return 82 + int(15 * ratio)
    words = [word for word in _SEARCH_SPLIT_RE.split(field) if word]
    if any(word.startswith(token) for word in words):
        return 68 + int(10 * ratio)
    if token in field:
        return 52
    if len(token) >= 2 and _is_subsequence(token, field):
        return 24 + int(8 * ratio)
    return 0


def animal_search_score(animal: dict, query: object) -> int:
    """Puntaje de coincidencia: mayor cuanto más se parece al texto escrito."""
    normalized_query = normalize_search_text(query)
    if not normalized_query:
        return 0
    fields = [
        normalize_search_text(animal.get("ear_tag")),
        normalize_search_text(animal.get("name")),
        normalize_search_text(animal.get("breed")),
        normalize_search_text(animal.get("lot")),
    ]
    fields = [field for field in fields if field]
    total = 0
    for token in normalized_query.split():
        best = 0
        for field in fields:
            score = _field_search_score(field, token)
            if score > best:
                best = score
        if not best:
            return 0
        total += best
    return total


_DOSE_NUMERIC_RE = re.compile(r"^\d+(?:[.,]\d+)?$")


def normalize_dose(value: object) -> str:
    """Dosis en ml: si se escribe solo el número, se añade la unidad."""
    text = clean_line(value, 80)
    if text and _DOSE_NUMERIC_RE.fullmatch(text):
        return clean_line(f"{text} ml", 80)
    return text


def normalize_product_key(value: object) -> str:
    """Clave flexible de producto: sin tildes, mayúsculas ni puntuación."""
    text = unicodedata.normalize("NFKD", _text(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def parse_product_options(value: object) -> tuple[list[float], bool]:
    """Dosis fijas en ml. Devuelve (valores únicos, hubo_texto_inválido)."""
    if isinstance(value, (list, tuple)):
        parts = [str(item) for item in value]
    else:
        parts = re.split(r"[\n,;]+", _text(value))
    options: list[float] = []
    invalid = False
    for part in parts:
        text = clean_line(part, 30).replace(",", ".")
        if not text:
            continue
        try:
            number = float(text)
        except ValueError:
            invalid = True
            continue
        if not math.isfinite(number) or number <= 0 or number > 10000:
            invalid = True
            continue
        number = round(number, 1)
        if all(abs(number - existing) > 1e-9 for existing in options):
            options.append(number)
    return options, invalid


def format_ml_number(value: object) -> str:
    """Número de ml sin ceros de sobra y con coma decimal."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(number):
        return ""
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return format_number(number, 1)


def format_dose_option(value: object) -> str:
    number = format_ml_number(value)
    return f"{number} ml" if number else ""


def parse_product_formula_options(product: dict) -> list[float]:
    options, _ = parse_product_options(product.get("options"))
    return options


def resolve_product_name(raw: object, products: list[dict]) -> str:
    """Devuelve el nombre guardado del producto si el texto coincide con uno."""
    cleaned = clean_line(raw, 120)
    key = normalize_product_key(cleaned)
    if not key or key == "vacunacion":
        return cleaned
    for product in products:
        name = clean_line(product.get("name"), 120)
        if name and normalize_product_key(name) == key:
            return name
    return cleaned


def product_formula_payload(product: dict) -> dict:
    """Datos de fórmula para que el navegador calcule sugerencias de dosis."""
    formula_type = product.get("formula_type") or "none"
    key = normalize_product_key(product.get("name"))
    return {
        "name": clean_line(product.get("name"), 120),
        "keys": [key] if key else [],
        "type": formula_type,
        "dose_ml": product.get("dose_ml"),
        "per_kg": product.get("per_kg"),
        "options": parse_product_formula_options(product),
        "rounding": product.get("rounding") or "integer",
    }


def suggest_dose_ml(product: dict, kg: object) -> list[float]:
    """Sugerencias de dosis en ml para un producto y un peso (redondeo entero)."""
    formula_type = product.get("formula_type") or "none"
    if formula_type == "options":
        return parse_product_formula_options(product)
    if formula_type != "linear":
        return []
    try:
        weight = float(kg)
        dose_ml = float(product.get("dose_ml"))
        per_kg = float(product.get("per_kg"))
    except (TypeError, ValueError):
        return []
    if not all(math.isfinite(x) for x in (weight, dose_ml, per_kg)):
        return []
    if weight <= 0 or dose_ml <= 0 or per_kg <= 0:
        return []
    raw = weight * dose_ml / per_kg
    rounding = product.get("rounding") or "integer"
    if rounding == "half":
        value = math.floor(raw * 2 + 0.5) / 2
    elif rounding == "decimal":
        value = math.floor(raw * 10 + 0.5) / 10
    else:
        value = float(math.floor(raw + 0.5))
    if raw > 0 and value < 1:
        value = 1.0
    return [value]


def describe_product_formula(product: dict) -> str:
    formula_type = product.get("formula_type") or "none"
    if formula_type == "linear":
        dose = format_ml_number(product.get("dose_ml"))
        per_kg = format_ml_number(product.get("per_kg"))
        if dose and per_kg:
            return f"{dose} ml por cada {per_kg} kg"
        return "Fórmula proporcional incompleta"
    if formula_type == "options":
        options = parse_product_formula_options(product)
        if options:
            return "Dosis fija: " + " / ".join(format_dose_option(opt) for opt in options)
        return "Dosis fija sin opciones"
    return "Sin fórmula (solo texto libre)"


def _operator(value: object) -> str:
    return clean_line(value, 100) or OPERADOR_POR_DEFECTO


def validate_animal_form(form: dict) -> tuple[dict, dict]:
    data = {
        "ear_tag": clean_line(form.get("ear_tag"), 50).upper(),
        "name": clean_line(form.get("name"), 100),
        "sex": clean_line(form.get("sex"), 20),
        "breed": clean_line(form.get("breed"), 100),
        "birth_date": clean_line(form.get("birth_date"), 20),
        "entry_date": clean_line(form.get("entry_date"), 20),
        "lot": clean_line(form.get("lot"), 100),
        "status": clean_line(form.get("status"), 20) or "Activo",
        "notes": clean_block(form.get("notes"), 1000),
    }
    errors: dict[str, str] = {}
    today = date.today()

    if not data["ear_tag"]:
        errors["ear_tag"] = "El arete es obligatorio."
    if data["sex"] not in SEXOS:
        errors["sex"] = "Selecciona el sexo del animal."
    if data["status"] not in ESTADOS:
        errors["status"] = "Selecciona un estado válido."

    born = None
    if data["birth_date"]:
        born = parse_input_date(data["birth_date"])
        if born is None:
            errors["birth_date"] = "Usa una fecha válida (dd/mm/aaaa)."
        elif born > today:
            errors["birth_date"] = "La fecha de nacimiento no puede ser futura."

    entered = None
    if data["entry_date"]:
        entered = parse_input_date(data["entry_date"])
        if entered is None:
            errors["entry_date"] = "Usa una fecha válida (dd/mm/aaaa)."
        elif entered > today:
            errors["entry_date"] = "La fecha de ingreso no puede ser futura."

    if (
        born is not None
        and entered is not None
        and "entry_date" not in errors
        and entered < born
    ):
        errors["entry_date"] = "La fecha de ingreso no puede ser anterior al nacimiento."

    if not errors:
        data["birth_date"] = born.isoformat() if born else ""
        data["entry_date"] = entered.isoformat() if entered else ""

    return data, errors


def parse_kg(value: object) -> float | None:
    text = clean_line(value, 20).replace(",", ".")
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    if not math.isfinite(number) or number <= 0 or number > MAX_KG:
        return None
    return round(number, 2)


def validate_weight_form(form: dict) -> tuple[dict, dict]:
    data = {
        "date": clean_line(form.get("date"), 10),
        "kg": clean_line(form.get("kg"), 20),
        "operator": clean_line(form.get("operator"), 100),
        "notes": clean_block(form.get("notes"), 500),
    }
    errors: dict[str, str] = {}

    if not data["date"]:
        errors["date"] = "La fecha es obligatoria."
    else:
        parsed = parse_date(data["date"])
        if parsed is None:
            errors["date"] = "Usa una fecha válida."
        elif parsed > date.today():
            errors["date"] = "La fecha del pesaje no puede ser futura."

    kilos = parse_kg(data["kg"])
    if not data["kg"]:
        errors["kg"] = "El peso es obligatorio."
    elif kilos is None:
        errors["kg"] = f"Ingresa un peso válido en kg (mayor que 0 y hasta {int(MAX_KG)} kg)."

    if not errors:
        data["kg"] = kilos
        data["operator"] = _operator(data["operator"])
    return data, errors


def _is_checked(value: object) -> bool:
    text = _text(value).strip().lower()
    return text in {"1", "on", "true", "si", "sí", "yes"}


def _form_values(form: object, key: str) -> list[str]:
    """Lee un campo que puede repetirse (varias vacunas en un pesaje)."""
    if hasattr(form, "getlist"):
        raw = list(form.getlist(key))
    elif isinstance(form, dict):
        value = form.get(key)
        if isinstance(value, (list, tuple)):
            raw = list(value)
        else:
            raw = [value]
    else:
        getter = getattr(form, "get", None)
        value = getter(key) if callable(getter) else None
        if isinstance(value, (list, tuple)):
            raw = list(value)
        else:
            raw = [value]
    return ["" if item is None else str(item) for item in raw]


def _empty_vaccine_row() -> dict:
    return {
        "product": "",
        "dose": "",
        "lot": "",
        "next_due_date": "",
        "next_due_error": False,
    }


def validate_sanitation_form(
    form: dict, weight_date: date | None = None
) -> tuple[dict, dict]:
    """Plan de saneamiento opcional asociado a un pesaje.

    Admite varias vacunas en el mismo pesaje mediante campos repetidos
    (san_vaccine_product, san_vaccine_dose, san_vaccine_lot y
    san_vaccine_next_due).
    """
    vaccinated = _is_checked(form.get("san_vaccination"))
    data = {
        "vaccinated": vaccinated,
        "vaccines": [],
        "grub_removal": _is_checked(form.get("san_nuches")),
        "grub_product": clean_line(form.get("san_nuches_product"), 120),
        "fly_bath": _is_checked(form.get("san_fly_bath")),
        "fly_product": clean_line(form.get("san_fly_product"), 120),
    }
    errors: dict[str, str] = {}

    if not vaccinated:
        data["vaccines"] = [_empty_vaccine_row()]
        return data, errors

    products = [
        clean_line(value, 120)
        for value in _form_values(form, "san_vaccine_product")
    ]
    doses = [normalize_dose(value) for value in _form_values(form, "san_vaccine_dose")]
    lots = [clean_line(value, 80) for value in _form_values(form, "san_vaccine_lot")]
    next_dues = [
        clean_line(value, 20)
        for value in _form_values(form, "san_vaccine_next_due")
    ]
    row_count = max(len(products), len(doses), len(lots), len(next_dues), 1)
    rows: list[dict] = []
    first_error = ""

    for index in range(row_count):
        product = products[index] if index < len(products) else ""
        dose = doses[index] if index < len(doses) else ""
        lot = lots[index] if index < len(lots) else ""
        due_raw = next_dues[index] if index < len(next_dues) else ""
        row = {
            "product": product,
            "dose": dose,
            "lot": lot,
            "next_due_date": "",
            "next_due_error": False,
        }
        if due_raw:
            due = parse_input_date(due_raw)
            if due is None:
                row["next_due_date"] = due_raw
                row["next_due_error"] = True
                if not first_error:
                    first_error = "Usa una fecha válida (dd/mm/aaaa)."
            elif weight_date is not None and due < weight_date:
                row["next_due_date"] = due.isoformat()
                row["next_due_error"] = True
                if not first_error:
                    first_error = "La próxima dosis no puede ser anterior al pesaje."
            else:
                row["next_due_date"] = due.isoformat()
        rows.append(row)

    if not rows:
        rows.append(_empty_vaccine_row())
    data["vaccines"] = rows
    if first_error:
        errors["san_vaccine_next_due"] = first_error

    return data, errors


def validate_vaccination_form(form: dict) -> tuple[dict, dict]:
    data = {
        "date": clean_line(form.get("date"), 10),
        "product": clean_line(form.get("product"), 120),
        "dose": normalize_dose(form.get("dose")),
        "vaccine_lot": clean_line(form.get("vaccine_lot"), 80),
        "operator": clean_line(form.get("operator"), 100),
        "next_due_date": clean_line(form.get("next_due_date"), 10),
        "notes": clean_block(form.get("notes"), 1000),
    }
    errors: dict[str, str] = {}

    applied = None
    if not data["date"]:
        errors["date"] = "La fecha es obligatoria."
    else:
        applied = parse_date(data["date"])
        if applied is None:
            errors["date"] = "Usa una fecha válida."
        elif applied > date.today():
            errors["date"] = "La fecha de vacunación no puede ser futura."

    if not data["product"]:
        errors["product"] = "El producto o vacuna es obligatorio."

    if data["next_due_date"]:
        due = parse_date(data["next_due_date"])
        if due is None:
            errors["next_due_date"] = "Usa una fecha válida."
        elif applied is not None and due < applied:
            errors["next_due_date"] = "La próxima dosis no puede ser anterior a la vacunación."

    if not errors:
        data["operator"] = _operator(data["operator"])
        if not data["next_due_date"]:
            data["next_due_date"] = None
    return data, errors


def validate_vaccination_batch_form(form: dict) -> tuple[dict, dict]:
    """Registro rápido con varias vacunas bajo una misma fecha y operador.

    Los campos por vacuna se envían repetidos: vaccine_product, vaccine_dose,
    vaccine_lot y vaccine_next_due.
    """
    data = {
        "date": clean_line(form.get("date"), 10),
        "operator": clean_line(form.get("operator"), 100),
        "notes": clean_block(form.get("notes"), 1000),
        "rows": [],
    }
    errors: dict[str, str] = {}

    applied = None
    if not data["date"]:
        errors["date"] = "La fecha es obligatoria."
    else:
        applied = parse_date(data["date"])
        if applied is None:
            errors["date"] = "Usa una fecha válida."
        elif applied > date.today():
            errors["date"] = "La fecha de vacunación no puede ser futura."
        else:
            data["date"] = applied.isoformat()

    products = [clean_line(value, 120) for value in _form_values(form, "vaccine_product")]
    doses = [normalize_dose(value) for value in _form_values(form, "vaccine_dose")]
    lots = [clean_line(value, 80) for value in _form_values(form, "vaccine_lot")]
    next_dues = [
        clean_line(value, 20) for value in _form_values(form, "vaccine_next_due")
    ]
    row_count = max(len(products), len(doses), len(lots), len(next_dues), 1)
    rows: list[dict] = []
    has_content = False

    for index in range(row_count):
        product = products[index] if index < len(products) else ""
        dose = doses[index] if index < len(doses) else ""
        lot = lots[index] if index < len(lots) else ""
        due_raw = next_dues[index] if index < len(next_dues) else ""
        row = {
            "product": product,
            "dose": dose,
            "lot": lot,
            "next_due_date": due_raw,
            "next_due_error": False,
            "errors": {},
        }
        if not any((product, dose, lot, due_raw)):
            rows.append(row)
            continue
        has_content = True
        if not product:
            row["errors"]["product"] = "El producto o vacuna es obligatorio."
            errors[f"row_{index}_product"] = row["errors"]["product"]
        if due_raw:
            due = parse_input_date(due_raw)
            if due is None:
                row["errors"]["next_due"] = "Usa una fecha válida."
            elif applied is not None and due < applied:
                row["errors"]["next_due"] = (
                    "La próxima dosis no puede ser anterior a la vacunación."
                )
            else:
                row["next_due_date"] = due.isoformat()
            if row["errors"].get("next_due"):
                row["next_due_error"] = True
                errors[f"row_{index}_next_due"] = row["errors"]["next_due"]
        rows.append(row)

    if not has_content:
        rows = [
            {
                "product": "",
                "dose": "",
                "lot": "",
                "next_due_date": "",
                "next_due_error": False,
                "errors": {},
            }
        ]
        errors["rows"] = "Agrega al menos una vacuna."
    data["rows"] = rows

    if not errors:
        data["operator"] = _operator(data["operator"])
    return data, errors



# ---------------------------------------------------------------------------
# Insumos: categorías, unidades, presentaciones, movimientos y costos
# ---------------------------------------------------------------------------

SUPPLY_CATEGORIES = ("Medicina", "Alimento", "Materiales", "Herramientas", "Otro", "Fertilizante")
SUPPLY_UNITS = ("kg", "g", "L", "ml", "unidad", "dosis")
SUPPLY_MOVEMENT_KINDS = ("apertura", "entrada", "salida", "ajuste")

_DOSE_ML_RE = re.compile(
    r"^\s*(\d+(?:[.,]\d+)?)\s*(ml|cc|mililitros?|mililitro)?\s*$", re.IGNORECASE
)


def parse_dose_ml(value: object) -> float | None:
    """Interpreta una dosis textual en ml («5 ml», «2,5»); None si no es numérica."""
    text = clean_line(value, 80)
    if not text:
        return None
    match = _DOSE_ML_RE.fullmatch(text)
    if not match:
        return None
    try:
        number = float(match.group(1).replace(",", "."))
    except ValueError:
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return round(number, 3)


def dose_in_supply_unit(value: object, unit: str) -> float | None:
    """Convierte una dosis en ml a la unidad base del insumo (ml o L)."""
    ml = parse_dose_ml(value)
    if ml is None:
        return None
    if unit == "ml":
        return ml
    if unit == "L":
        return round(ml / 1000.0, 6)
    return None


def parse_supply_number(
    value: object, *, allow_zero: bool = False, max_value: float = 1000000.0
) -> float | None:
    raw = clean_line(value, 30)
    if not raw:
        return None
    if "," in raw and "." in raw:
        text = raw.replace(".", "").replace(",", ".")
    elif "," in raw:
        text = raw.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
        text = raw.replace(".", "")
    else:
        text = raw
    try:
        number = float(text)
    except ValueError:
        return None
    if not math.isfinite(number) or number > max_value:
        return None
    if number < 0 or (number == 0 and not allow_zero):
        return None
    return round(number, 4)


def format_number_input(value: object, decimals: int = 4) -> str:
    """Número para un input type=number (punto decimal, sin ceros sobrantes)."""
    if value is None or value == "":
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(number):
        return ""
    text = f"{number:.{decimals}f}".rstrip("0").rstrip(".")
    return text or "0"


def format_quantity(value: object, decimals: int = 2) -> str:
    """Cantidad con coma decimal y sin ceros sobrantes."""
    if value is None or value == "":
        return "—"
    text = format_number(value, decimals)
    if text == "—":
        return text
    if "," in text:
        text = text.rstrip("0").rstrip(",")
    return text


def calculate_supply_stock(movements: list[dict]) -> dict:
    """Stock actual y costo promedio ponderado a partir de los movimientos.

    Los movimientos guardan cantidad con signo en la unidad base: entradas y
    aperturas positivas, salidas negativas y ajustes positivos o negativos.
    """
    stock = 0.0
    cost_quantity = 0.0
    cost_total = 0.0
    for movement in movements:
        try:
            quantity = float(movement.get("quantity") or 0)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(quantity):
            continue
        stock += quantity
        if movement.get("kind") in ("entrada", "apertura") and quantity > 0:
            total_cost = movement.get("total_cost")
            if total_cost is None or total_cost == "":
                unit_cost = movement.get("unit_cost")
                if unit_cost is not None and unit_cost != "":
                    try:
                        total_cost = abs(quantity) * float(unit_cost)
                    except (TypeError, ValueError):
                        total_cost = None
            if total_cost is not None and total_cost != "":
                try:
                    total = float(total_cost)
                except (TypeError, ValueError):
                    total = None
                if total is not None and math.isfinite(total):
                    cost_quantity += abs(quantity)
                    cost_total += abs(total)
    average = (cost_total / cost_quantity) if cost_quantity > 0 else None
    stock_rounded = round(stock, 4)
    return {
        "stock": stock_rounded,
        "avg_cost": average,
        "stock_value": (stock_rounded * average) if average is not None else None,
    }


def calculate_supply_consumption(
    movements: list[dict], start: str | None = None, end: str | None = None
) -> float:
    """Cantidad total consumida (salidas) en el rango de fechas inclusive."""
    total = 0.0
    for movement in movements:
        if movement.get("kind") != "salida":
            continue
        day = (movement.get("date") or "")[:10]
        if start and day < start:
            continue
        if end and day > end:
            continue
        try:
            quantity = float(movement.get("quantity") or 0)
        except (TypeError, ValueError):
            continue
        if math.isfinite(quantity):
            total += abs(quantity)
    return round(total, 4)


def supply_status(stock: object, min_stock: object) -> str:
    """Estado visual: agotado, bajo o ok."""
    try:
        current = float(stock)
        minimum = float(min_stock or 0)
    except (TypeError, ValueError):
        return "ok"
    if current <= 0:
        return "out"
    if minimum > 0 and current < minimum:
        return "low"
    return "ok"


def validate_supply_form(form: dict) -> tuple[dict, dict]:
    """Valida alta/edición de un insumo."""
    category = clean_line(form.get("category"), 20) or "Medicina"
    if category not in SUPPLY_CATEGORIES:
        category = "Medicina"
    unit = clean_line(form.get("unit"), 10) or "ml"
    if unit not in SUPPLY_UNITS:
        unit = "ml"
    min_raw = clean_line(form.get("min_stock"), 30)
    min_stock = 0.0
    errors: dict[str, str] = {}
    data = {
        "name": clean_line(form.get("name"), 120),
        "category": category,
        "unit": unit,
        "min_stock": 0.0,
        "formula_type": "none",
        "dose_ml": None,
        "per_kg": None,
        "options": "",
        "rounding": "integer",
        "notes": clean_block(form.get("notes"), 500),
        "initial_quantity": None,
        "initial_unit_cost": None,
        "initial_date": "",
    }
    if not data["name"]:
        errors["name"] = "El nombre del insumo es obligatorio."
    if category == "Medicina" and unit in ("ml", "L"):
        formula_data, formula_errors = validate_formula_fields(form)
        for field in ("formula_type", "dose_ml", "per_kg", "options", "rounding"):
            data[field] = formula_data[field]
        errors.update(formula_errors)
    if min_raw:
        parsed = parse_supply_number(min_raw, allow_zero=True)
        if parsed is None:
            errors["min_stock"] = "El stock mínimo debe ser un número mayor o igual que 0."
        else:
            min_stock = parsed
    data["min_stock"] = min_stock

    initial_raw = clean_line(form.get("initial_quantity"), 30)
    if initial_raw:
        parsed = parse_supply_number(initial_raw, allow_zero=True)
        if parsed is None:
            errors["initial_quantity"] = "El stock inicial debe ser un número mayor o igual que 0."
        else:
            data["initial_quantity"] = parsed
    cost_raw = clean_line(form.get("initial_unit_cost"), 30)
    if cost_raw:
        parsed = parse_supply_number(cost_raw, allow_zero=True)
        if parsed is None:
            errors["initial_unit_cost"] = "El costo unitario debe ser un número mayor o igual que 0."
        else:
            data["initial_unit_cost"] = parsed
    date_raw = clean_line(form.get("initial_date"), 20)
    if date_raw:
        parsed_date = parse_input_date(date_raw)
        if parsed_date is None:
            errors["initial_date"] = "Usa una fecha válida (dd/mm/aaaa)."
        elif parsed_date > date.today():
            errors["initial_date"] = "La fecha del stock inicial no puede ser futura."
        else:
            data["initial_date"] = parsed_date.isoformat()
    if data["initial_quantity"] and not data["initial_date"] and "initial_date" not in errors:
        errors["initial_date"] = "Indica la fecha del stock inicial."
    return data, errors


def validate_formula_fields(form: dict) -> tuple[dict, dict]:
    """Valida la fórmula de dosis de un insumo elegible para medicación."""
    formula_type = clean_line(form.get("formula_type"), 20) or "none"
    rounding = clean_line(form.get("rounding"), 20) or "integer"
    if formula_type not in DOSE_FORMULA_TYPES:
        formula_type = "none"
    if rounding not in DOSE_ROUNDING:
        rounding = "integer"
    data = {
        "formula_type": formula_type,
        "dose_ml": None,
        "per_kg": None,
        "options": "",
        "rounding": rounding,
    }
    errors: dict[str, str] = {}
    if formula_type == "linear":
        for field, label in (("dose_ml", "La dosis en ml"), ("per_kg", "Los kg")):
            raw = clean_line(form.get(field), 20).replace(",", ".")
            try:
                value = float(raw) if raw else None
            except ValueError:
                value = None
            if not raw:
                errors[field] = f"{label} es obligatorio para fórmula proporcional."
            elif value is None or not math.isfinite(value) or value <= 0:
                errors[field] = f"{label} debe ser mayor que 0."
            else:
                data[field] = round(value, 4)
    elif formula_type == "options":
        options, invalid = parse_product_options(form.get("options"))
        if invalid:
            errors["options"] = "Escribe solo números positivos separados por coma (ej.: 15, 20)."
        elif not options:
            errors["options"] = "Agrega al menos una dosis fija en ml (ej.: 15, 20)."
        else:
            data["options"] = ", ".join(format_ml_number(option) for option in options)
    return data, errors


def validate_presentation_form(form: dict) -> tuple[dict, dict]:
    data = {
        "name": clean_line(form.get("name"), 80),
        "factor": None,
    }
    errors: dict[str, str] = {}
    if not data["name"]:
        errors["name"] = "El nombre de la presentación es obligatorio."
    factor = parse_supply_number(form.get("factor"))
    if factor is None:
        errors["factor"] = "Indica cuántas unidades base trae (ej.: 50 para un bulto de 50 kg)."
    else:
        data["factor"] = factor
    return data, errors


def validate_manual_movement_form(form: dict, need_quantity: bool = True) -> tuple[dict, dict]:
    """Valida una salida manual, un ajuste o la cabecera de una compra."""
    data = {
        "date": clean_line(form.get("date"), 20),
        "quantity": None,
        "notes": clean_block(form.get("notes"), 500),
    }
    errors: dict[str, str] = {}
    if not data["date"]:
        errors["date"] = "La fecha es obligatoria."
    else:
        parsed = parse_input_date(data["date"])
        if parsed is None:
            errors["date"] = "Usa una fecha válida (dd/mm/aaaa)."
        elif parsed > date.today():
            errors["date"] = "La fecha no puede ser futura."
        else:
            data["date"] = parsed.isoformat()
    if need_quantity:
        quantity = parse_supply_number(form.get("quantity"))
        if quantity is None:
            errors["quantity"] = "Indica una cantidad mayor que 0."
        else:
            data["quantity"] = quantity
    return data, errors
