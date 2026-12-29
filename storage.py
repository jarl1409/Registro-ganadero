"""Almacenamiento de fotos de pesajes.

En producción las fotos viven en Vercel Blob (almacenamiento de objetos, no en
la base de datos): allí solo se guarda la URL. En desarrollo local se guardan
en `instance/uploads/` y se sirven con la ruta `/medios/...`.

Se usa la API HTTP de Vercel Blob directamente (sin dependencias extra) para
que el mismo código funcione en Termux, en pruebas y en Vercel.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path

PHOTO_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
MAX_PHOTO_BYTES = 3 * 1024 * 1024  # 3 MB: margen bajo el límite de la función en Vercel

BLOB_API = "https://blob.vercel-storage.com"
BLOB_API_VERSION = "13"
BLOB_HOST_SUFFIX = ".blob.vercel-storage.com"
LOCAL_URL_PREFIX = "/medios/"


class PhotoError(ValueError):
    """La foto recibida no es válida (tamaño, formato o vacía)."""


class StorageError(RuntimeError):
    """No se pudo guardar la foto en el almacenamiento."""


@dataclass(frozen=True)
class Photo:
    data: bytes
    ext: str
    content_type: str


def _is_vercel() -> bool:
    return bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))


def _blob_token() -> str:
    return (os.environ.get("BLOB_READ_WRITE_TOKEN") or "").strip()


def remote_enabled() -> bool:
    """True si hay un almacén de Vercel Blob configurado."""
    return bool(_blob_token())


def uploads_dir() -> Path:
    configured = (os.environ.get("UPLOADS_PATH") or "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).resolve().parent / "instance" / "uploads"


def backend_name() -> str:
    if remote_enabled():
        return "Vercel Blob"
    if _is_vercel():
        return "Sin configurar"
    return "Archivos locales"


def sniff_image_type(data: bytes) -> str | None:
    """Detecta el formato real por su firma; no confía en la extensión."""
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def read_photo(file_storage) -> Photo | None:
    """Lee y valida la foto subida. Devuelve None si no se envió archivo."""
    if file_storage is None or not (file_storage.filename or "").strip():
        return None
    data = file_storage.stream.read(MAX_PHOTO_BYTES + 1)
    if not data:
        raise PhotoError("La foto llegó vacía. Intenta seleccionarla de nuevo.")
    if len(data) > MAX_PHOTO_BYTES:
        raise PhotoError(
            "La foto es demasiado grande (máximo 3 MB). Usa una imagen más pequeña."
        )
    content_type = sniff_image_type(data)
    if content_type is None:
        raise PhotoError(
            "Formato de foto no admitido. Usa JPG, PNG o WebP."
        )
    return Photo(data=data, ext=PHOTO_TYPES[content_type], content_type=content_type)


def _save_photo_in(folder: str, owner_id: int, photo: Photo) -> str:
    pathname = f"{folder}/{int(owner_id)}/{uuid.uuid4().hex}.{photo.ext}"
    if remote_enabled():
        return _blob_put(pathname, photo)
    if _is_vercel():
        raise StorageError(
            "El almacenamiento de fotos no está configurado en el servidor."
        )
    target = uploads_dir() / pathname
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(photo.data)
    return LOCAL_URL_PREFIX + pathname


def save_photo(photo: Photo, animal_id: int) -> str:
    """Guarda la foto de un pesaje y devuelve su URL pública o local."""
    return _save_photo_in("pesajes", animal_id, photo)


def save_purchase_photo(photo: Photo, purchase_id: int) -> str:
    """Guarda la foto de la factura de una compra."""
    return _save_photo_in("compras", purchase_id, photo)


def delete_photo(url: str | None) -> None:
    """Borra la foto asociada a una URL. Nunca lanza errores (mejor esfuerzo)."""
    if not url:
        return
    try:
        if url.startswith(LOCAL_URL_PREFIX):
            relative = urllib.parse.unquote(url[len(LOCAL_URL_PREFIX):])
            root = uploads_dir().resolve()
            target = (root / relative).resolve()
            if root in target.parents and target.is_file():
                target.unlink()
            return

        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host.endswith(BLOB_HOST_SUFFIX):
            return
        token = _blob_token()
        if not token:
            return
        request = urllib.request.Request(
            f"{BLOB_API}/delete",
            data=json.dumps({"urls": [url]}).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "x-api-version": BLOB_API_VERSION,
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            response.read()
    except Exception:
        return


def _blob_put(pathname: str, photo: Photo) -> str:
    token = _blob_token()
    query = urllib.parse.urlencode({"pathname": pathname})
    request = urllib.request.Request(
        f"{BLOB_API}/?{query}",
        data=photo.data,
        method="PUT",
        headers={
            "Authorization": f"Bearer {token}",
            "x-api-version": BLOB_API_VERSION,
            "x-content-type": photo.content_type,
            "x-add-random-suffix": "0",
            "x-allow-overwrite": "1",
            "x-cache-control-max-age": "31536000",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise StorageError(
            "No se pudo guardar la foto en el almacenamiento. Intenta de nuevo."
        ) from exc

    url = payload.get("url") if isinstance(payload, dict) else None
    if not isinstance(url, str) or not url.startswith("https://"):
        raise StorageError(
            "El almacenamiento de fotos devolvió una respuesta inesperada."
        )
    return url
