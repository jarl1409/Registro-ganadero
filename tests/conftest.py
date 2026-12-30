from __future__ import annotations

import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from domain import format_date  # noqa: E402


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_ENV", raising=False)
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN", raising=False)
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("UPLOADS_PATH", str(tmp_path / "uploads"))

    from web import create_app

    application = create_app({
        "TESTING": True,
        "EDIT_PASSWORD": "test-shared-edit-password",
        "SECRET_KEY": "test-session-signing-secret",
    })
    return application


@pytest.fixture
def client(app):
    test_client = app.test_client()
    response = test_client.post(
        "/acceso-edicion",
        data={"password": "test-shared-edit-password", "next": "/"},
    )
    assert response.status_code == 302
    return test_client


@pytest.fixture
def add_animal(client):
    def _add(ear_tag: str = "A-001", **overrides):
        data = {
            "ear_tag": ear_tag,
            "name": "Lucero",
            "sex": "Hembra",
            "breed": "Brahman",
            "birth_date": "2024-12-28",
            "lot": "Norte",
            "status": "Activo",
            "notes": "",
        }
        data.update(overrides)
        response = client.post("/animales/nuevo", data=data)
        return response

    return _add


def animal_id_from(response) -> int:
    location = response.headers["Location"]
    match = re.search(r"/animales/(\d+)", location)
    assert match, f"Sin id de animal en {location!r}"
    return int(match.group(1))


def today_iso() -> str:
    return date.today().isoformat()


def offset_iso(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def human_date(value: str) -> str:
    return format_date(value)
