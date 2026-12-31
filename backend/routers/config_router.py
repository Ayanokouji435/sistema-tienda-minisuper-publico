"""Configuración de aplicación: tabla ``app_config`` del sistema legado.

Expone una lectura/escritura genérica y validada de los ajustes que el legado
guarda con ``get_app_setting`` / ``set_app_setting`` (por ejemplo
``ticket_printer_name`` para la impresora térmica).
"""

from __future__ import annotations

import logging
import re
from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, ConfigDict, Field

from .. import ajustes, cobros, db, pasarelas, point, respaldos
from ..auth import Administrador
from ..branding import (
    MAX_LOGO_BYTES,
    actualizar_marca,
    leer_marca,
    normalizar_logo,
    textos_marca,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/config", tags=["config"])
identidad_router = APIRouter(prefix="/api/identidad", tags=["identidad"])

# La clave es la PK VARCHAR(100) de dbo.app_config, así que se limita su forma.
CLAVE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,99}$")
VALOR_MAX_LEN = 2000


@router.get("/actualizaciones/estado")
def estado_actualizacion(request: Request, user: Administrador) -> dict[str, str | None]:
    gestor = getattr(request.app.state, "actualizador", None)
    nueva = gestor.disponible if gestor else None
    return {"actual": request.app.version, "disponible": nueva.version if nueva else None}


@router.post("/actualizaciones/instalar")
def instalar_actualizacion(request: Request, user: Administrador, version: str) -> dict[str, bool]:
    gestor = getattr(request.app.state, "actualizador", None)
    try:
        lista = gestor and gestor.solicitar(version, respaldos.antes_de_actualizar)
    except (RuntimeError, OSError) as exc:
        logger.exception("Falló la preparación de la actualización")
        raise HTTPException(500, "No se pudo preparar la actualización. Revisa los respaldos y el espacio disponible.") from exc
    if not lista:
        raise HTTPException(status_code=409, detail="La actualización ya no está disponible.")
    return {"ok": True}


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
    nombre: Annotated[str, Form(max_length=70)],
    _user: Administrador,
    subtitulo: Annotated[str, Form(max_length=70)] = "",
    principal: Annotated[UploadFile | None, File()] = None,
    secundario: Annotated[UploadFile | None, File()] = None,
    quitar_principal: Annotated[bool, Form()] = False,
    quitar_secundario: Annotated[bool, Form()] = False,
    pie_ticket: Annotated[str | None, Form(max_length=120)] = None,
    pie_reporte: Annotated[str | None, Form(max_length=60)] = None,
) -> dict[str, str | bool]:
    try:
        cambios: dict[str, str | bytes | None] = dict(textos_marca(nombre, subtitulo))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for campo, valor in (("pie_ticket", pie_ticket), ("pie_reporte", pie_reporte)):
        if valor is not None:
            cambios[campo] = " ".join(valor.split())
    for tipo, archivo, quitar in (
        ("principal", principal, quitar_principal),
        ("secundario", secundario, quitar_secundario),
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


@router.put("/cobros/ajustes")
def guardar_cobros(request: cobros.Configuracion, _user: Administrador, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return cobros.para_caja(cobros.guardar(request))


@router.post("/cobros/comprobar")
def comprobar_cobros(proveedor: Literal["MERCADO_PAGO", "CLIP"], _user: Administrador) -> dict[str, str]:
    """Prueba de lectura sin generar enlaces, modificar órdenes ni mostrar datos privados."""
    with db.sql_cursor() as cur:
        configuracion = cobros.leer(cur)
        metodos = [m for m in pasarelas.TIPOS if configuracion.proveedor(m) == proveedor]
        if not metodos:
            raise HTTPException(409, "Guarda primero la configuración automática del proveedor.")
        acceso = pasarelas.acceso(cur, proveedor)
        if proveedor == pasarelas.CLIP:
            solicitud = cur.execute(
                "SELECT TOP 1 solicitud FROM dbo.orden_cobro WHERE proveedor='CLIP' ORDER BY creada DESC"
            ).fetchval()
    if proveedor == pasarelas.MP:
        if configuracion.tarjeta == "POINT":
            point.validar_terminal(acceso, configuracion.terminal)
            if configuracion.spei_automatico:
                pasarelas.medios_mercado_pago(acceso, ["TRANSFERENCIA"])
            return {"mensaje": "Terminal Point vinculada y en modo PDV." + (" Transferencia disponible." if configuracion.spei_automatico else "")}
        pasarelas.medios_mercado_pago(acceso, metodos)
        return {"mensaje": "Mercado Pago respondió. Métodos disponibles en la cuenta: " + ", ".join(metodos).lower() + "."}
    if not solicitud:
        return {"mensaje": "Claves de Clip legibles en este equipo. La verificación en línea requiere un QR de Clip previamente generado."}
    resultado = pasarelas._api(proveedor, acceso, "/v2/checkout/" + pasarelas._id(solicitud))
    if not isinstance(resultado, dict) or resultado.get("payment_request_id") != solicitud:
        raise HTTPException(502, "Clip no reconoció la última solicitud de esta tienda.")
    return {"mensaje": "Clip respondió y reconoció la última solicitud de esta tienda."}


@router.get("/{clave}")
def obtener_config(clave: str, _user: Administrador) -> dict[str, Any]:
    """Lee un ajuste de app_config; si no existe devuelve ``valor: null``."""
    clave = _validar_clave(clave)
    return {"clave": clave, "valor": ajustes.get_app_setting(clave, None)}


@router.put("/{clave}")
def guardar_config(clave: str, request: ConfigValorRequest, _user: Administrador) -> dict[str, Any]:
    """Inserta o actualiza (upsert) un ajuste en app_config."""
    clave = _validar_clave(clave)
    valor = (request.valor or "").strip() or None
    try:
        ajustes.set_app_setting(clave, valor)
    except Exception as exc:
        logger.exception("No se pudo guardar la configuración %s", clave)
        raise HTTPException(status_code=500, detail="No se pudo guardar la configuración.") from exc
    return {"ok": True, "clave": clave, "valor": valor}
