"""Identidad de la tienda, guardada por instalación."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Lock

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_LOGO_BYTES = 2 * 1024 * 1024
NOMBRE_PREDETERMINADO = os.getenv("MINISUPER_NOMBRE") or "Sistema Tienda MiniSuper"
SUBTITULO_PREDETERMINADO = ""
_escritura = Lock()
_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Marca:
    nombre: str = NOMBRE_PREDETERMINADO
    subtitulo: str = SUBTITULO_PREDETERMINADO
    principal: bytes | None = None
    secundario: bytes | None = None
    pie_ticket: str = "VUELVA PRONTO"
    pie_reporte: str = ""

    @property
    def titulo(self) -> str:
        return " · ".join(filter(None, (self.nombre, self.subtitulo)))

    def logo(self, tipo: str) -> bytes | None:
        return self.principal if tipo == "principal" else self.secundario or self.principal

    def textos(self) -> dict[str, str]:
        return {"nombre": self.nombre, "subtitulo": self.subtitulo,
                "pie_ticket": self.pie_ticket, "pie_reporte": self.pie_reporte}

    def datos_publicos(self) -> dict[str, str | bool]:
        datos = self.textos()
        for tipo in ("principal", "secundario"):
            imagen = self.logo(tipo)
            if imagen:
                revision = hashlib.sha256(imagen).hexdigest()[:16]
                datos[f"logo_{tipo}"] = f"/api/identidad/logo/{tipo}?v={revision}"
            else:
                datos[f"logo_{tipo}"] = ""
        return {
            **datos,
            "principal_personalizado": self.principal is not None,
            "secundario_personalizado": self.secundario is not None,
        }


def _archivo() -> Path:
    if ruta := os.getenv("TIENDA_BRANDING_FILE"):
        return Path(ruta)
    if getattr(sys, "frozen", False):
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "MiniSuper" / "Datos" / "identidad.json"
    base = Path(os.getenv("APPDATA") or Path.home() / "AppData" / "Roaming")
    return base / "MiniSuper" / "identidad.json"


def leer_marca() -> Marca:
    try:
        datos = json.loads(_archivo().read_text(encoding="utf-8"))
        return Marca(
            nombre=datos["nombre"],
            subtitulo=datos["subtitulo"],
            pie_ticket=datos.get("pie_ticket", Marca.pie_ticket),
            pie_reporte=datos.get("pie_reporte", ""),
            principal=base64.b64decode(datos["principal"], validate=True)
            if datos.get("principal")
            else None,
            secundario=base64.b64decode(datos["secundario"], validate=True)
            if datos.get("secundario")
            else None,
        )
    except FileNotFoundError:
        return Marca()
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        _logger.warning("No se pudo leer la identidad de la tienda", exc_info=True)
        return Marca()


def textos_marca(nombre: str, subtitulo: str) -> dict[str, str]:
    nombre = " ".join(nombre.split())
    subtitulo = " ".join(subtitulo.split())
    if not nombre:
        raise ValueError("Escribe el nombre de la tienda.")
    if max(len(nombre), len(subtitulo)) > 70:
        raise ValueError("Usa hasta 70 caracteres en cada campo.")
    return {"nombre": nombre, "subtitulo": subtitulo}


def actualizar_marca(**cambios: str | bytes | None) -> Marca:
    archivo = _archivo()
    with _escritura:
        marca = replace(leer_marca(), **cambios)
        datos = marca.textos()
        for tipo in ("principal", "secundario"):
            imagen = getattr(marca, tipo)
            if imagen:
                datos[tipo] = base64.b64encode(imagen).decode("ascii")
        archivo.parent.mkdir(parents=True, exist_ok=True)
        temporal = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=archivo.parent,
                delete=False,
            ) as salida:
                temporal = Path(salida.name)
                json.dump(datos, salida, ensure_ascii=False)
            temporal.replace(archivo)
        finally:
            if temporal is not None:
                temporal.unlink(missing_ok=True)
        return marca


def normalizar_logo(archivo: bytes) -> bytes:
    if len(archivo) > MAX_LOGO_BYTES:
        raise ValueError("El logo debe pesar como máximo 2 MB.")
    try:
        with Image.open(io.BytesIO(archivo), formats=["PNG", "WEBP"]) as entrada:
            if entrada.width > 4096 or entrada.height > 4096:
                raise ValueError("El logo debe medir como máximo 4096 × 4096 píxeles.")
            if getattr(entrada, "is_animated", False):
                raise ValueError("Selecciona una imagen sin animación.")
            imagen = ImageOps.exif_transpose(entrada).convert("RGBA")
            imagen.thumbnail((512, 512), Image.Resampling.LANCZOS)
            minimo, maximo = imagen.getchannel("A").getextrema()
            if minimo != 0 or maximo == 0:
                raise ValueError("El logo necesita un fondo transparente y contenido visible.")
            imagen.info.clear()
            salida = io.BytesIO()
            imagen.save(salida, format="PNG")
            return salida.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Selecciona una imagen PNG o WebP con fondo transparente.") from exc
