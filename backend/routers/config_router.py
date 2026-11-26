"""Configuración de aplicación: tabla ``app_config`` del sistema legado.

Expone una lectura/escritura genérica y validada de los ajustes que el legado
guarda con ``get_app_setting`` / ``set_app_setting`` (por ejemplo
``ticket_printer_name`` para la impresora térmica).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field

from ..auth import require_admin
from ..branding import MAX_LOGO_BYTES, actualizar_marca, leer_marca, normalizar_logo
from ..legacy import legacy

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/config", tags=["config"])
identidad_router = APIRouter(prefix="/api/identidad", tags=["identidad"])

# La clave es la PK VARCHAR(100) de dbo.app_config, así que se limita su forma.
CLAVE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,99}$")
VALOR_MAX_LEN = 2000


@identidad_router.get("")
def obtener_identidad(response: Response) -> dict[str, str | bool]:
    response.headers["Cache-Control"] = "no-store"
    return leer_marca().datos_publicos()


@identidad_router.get("/logo/{tipo}")
def obtener_logo(tipo: Literal["principal", "secundario"]) -> Response:
    imagen = leer_marca().logo(tipo)
    if imagen is None:
        raise HTTPException(status_code=404, detail="No hay un logo personalizado.")
    return Response(imagen, media_type="image/png", headers={"Cache-Control": "no-store"})


@identidad_router.put("")
def guardar_identidad(
    nombre: str = Form(max_length=70),
    subtitulo: str = Form(default="", max_length=70),
    principal: UploadFile | None = File(default=None),
    secundario: UploadFile | None = File(default=None),
    quitar_principal: bool = Form(default=False),
    quitar_secundario: bool = Form(default=False),
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, str | bool]:
    nombre = " ".join(nombre.split())
    if not nombre:
        raise HTTPException(status_code=422, detail="Escribe el nombre de la tienda.")
    cambios = {"nombre": nombre, "subtitulo": " ".join(subtitulo.split())}
    for tipo, archivo, quitar in (
        ("principal", principal, quitar_principal), ("secundario", secundario, quitar_secundario),
    ):
        if archivo is not None:
            try:
                cambios[tipo] = normalizar_logo(archivo.file.read(MAX_LOGO_BYTES + 1))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        elif quitar:
            cambios[tipo] = None
    return actualizar_marca(**cambios).datos_publicos()


class ConfigValorRequest(BaseModel):
    """Body de PUT /api/config/{clave} (campos extra rechazados)."""

    model_config = ConfigDict(extra="forbid")

    valor: str | None = Field(default=None, max_length=VALOR_MAX_LEN)


def _validar_clave(clave: str) -> str:
    texto = (clave or "").strip()
    if not CLAVE_PATTERN.fullmatch(texto):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Clave de configuración no válida (se permiten letras, números y '_', máx. 100).",
        )
    return texto


@router.get("/{clave}")
def obtener_config(
    clave: str,
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Lee un ajuste de app_config; si no existe devuelve ``valor: null``."""
    clave = _validar_clave(clave)
    return {"clave": clave, "valor": legacy.get_app_setting(clave, None)}


@router.put("/{clave}")
def guardar_config(
    clave: str,
    request: ConfigValorRequest,
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Inserta o actualiza (upsert) un ajuste en app_config."""
    clave = _validar_clave(clave)
    valor = (request.valor or "").strip() or None
    try:
        legacy.set_app_setting(clave, valor)
    except Exception as exc:  # noqa: BLE001 - errores de pyodbc muy variados
        logger.exception("No se pudo guardar la configuración %s", clave)
        raise HTTPException(
            status_code=500, detail="No se pudo guardar la configuración."
        ) from exc
    return {"ok": True, "clave": clave, "valor": valor}
