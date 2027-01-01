"""Lectura y administracion (CRUD) de catalogos.

Las altas, ediciones y bajas usan SQL parametrizado.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import date, timedelta
from typing import Annotated, Any

import pyodbc
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..catalogos import CATALOGOS
from .. import credenciales, db, lotes, permisos, telefonos, sql_comun, productos
from ..auth import UsuarioActual
from ..errors import es_error_duplicado, mensaje_bd_seguro
from ..schemas import CodigoBarras, IdRequest, IdSQL, MarcaProducto, NombreProducto, StockInicial
from ..seguridad import validar_password_nueva
from ..utils import json_safe, sql_listado, tabla_productos, table_payload

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/catalogos", tags=["catalogos"])


# ---------------------------------------------------------------------------
# Permisos por rol.
# ---------------------------------------------------------------------------
PERMISO_POR_ENTIDAD: dict[str, str] = {
    "categorias": "puede_gestionar_categorias",
    "promociones": "puede_gestionar_promociones",
    "empleados": "puede_gestionar_empleados",
}


def require_catalogo(entidad: str, usuario: UsuarioActual) -> dict[str, Any]:
    """Exige el flag del legado para las entidades que lo requieren.

    Productos exige `puede_ver_productos`; clientes y proveedores sólo los
    consulta el DUENO (pestañas adminOnly). Las escrituras se cubren abajo.
    """
    _config(entidad)
    accion = "puede_ver_productos" if entidad == "productos" else PERMISO_POR_ENTIDAD.get(entidad)
    if not permisos.permitido(usuario, accion or ""):
        raise HTTPException(status_code=403, detail="No tienes acceso a este catálogo.")
    return usuario


def require_catalogo_escritura(
    entidad: str, usuario: Annotated[dict[str, Any], Depends(require_catalogo)]
) -> dict[str, Any]:
    """Escrituras: flag del legado si existe; si no, se conserva DUENO."""
    if entidad not in PERMISO_POR_ENTIDAD and not permisos.permitido(usuario):
        raise HTTPException(status_code=403, detail="Se requiere rol DUENO")
    return usuario


@router.get("/{entidad}")
def listar(
    entidad: str,
    user: Annotated[dict[str, Any], Depends(require_catalogo)],
    inactivos: bool = False,
    completo: bool = False,
) -> dict[str, Any]:
    config = _config(entidad)
    sql = config["inactivos" if inactivos else "activos"]
    cols, rows = db.fetchall(sql_listado(sql, completo))
    if entidad == "productos":
        return tabla_productos(
            cols, rows, ver_costos=permisos.permitido(user),
            ver_stock=permisos.permitido(user, "puede_ver_stock"),
        )
    return table_payload(cols, rows)


@router.post("/{entidad}/reactivar")
def reactivar(
    entidad: str,
    request: IdRequest,
    _user: Annotated[dict[str, Any], Depends(require_catalogo_escritura)],
) -> dict[str, Any]:
    config = _config(entidad)
    _modificar_registro(
        entidad,
        request.id,
        lambda cur: cur.execute(config["reactivar"], (request.id,)),
        usuario=_user,
        reactivar=True,
    )
    return {"ok": True, "entidad": entidad, "id": request.id}


# ---------------------------------------------------------------------------
# Modelos de entrada (definidos aqui para no tocar schemas.py)
# ---------------------------------------------------------------------------
class _CatalogoPayload(BaseModel):
    """Base comun: rechaza campos desconocidos para evitar typos en el body."""

    model_config = ConfigDict(extra="forbid")


class CategoriaPayload(_CatalogoPayload):
    """Campos aceptados para alta/edicion de categoria."""

    nombre: str | None = Field(default=None, max_length=100)


class _ContactoPayload(_CatalogoPayload):
    nombre: str | None = Field(default=None, max_length=150)
    telefono: str | None = Field(default=None, max_length=20)


class ClientePayload(_ContactoPayload):
    """Campos aceptados para alta/edicion de cliente."""


class ProveedorPayload(_ContactoPayload):
    """Campos aceptados para alta/edicion de proveedor."""


class ProductoPayload(_CatalogoPayload):
    """Campos aceptados para alta/edicion de producto (mismos del legado 9722-9737)."""

    nombre: NombreProducto | None = None
    id_categoria: IdSQL | None = None
    precio_compra: float | None = Field(default=None, ge=0, lt=10**10, multiple_of=0.01)
    precio_venta: float | None = Field(default=None, ge=0, lt=10**10, multiple_of=0.01)
    stock: StockInicial | None = None
    unidad_medida: str | None = Field(default=None, max_length=30)
    codigo_barras: CodigoBarras | None = None
    marca: MarcaProducto | None = None
    stock_minimo: float | None = Field(default=None, ge=0)
    stock_maximo: float | None = Field(default=None, ge=0)
    ubicacion: str | None = Field(default=None, max_length=100)
    contenido_neto: str | None = Field(default=None, max_length=50)
    costo_promedio: float | None = Field(default=None, ge=0)
    fecha_caducidad: date | None = None
    id_proveedor_principal: IdSQL | None = None
    activo: bool | int | None = None


class PromocionPayload(_CatalogoPayload):
    """Campos aceptados para alta/edicion de promocion."""

    nombre: str | None = Field(default=None, max_length=150)
    tipo: str | None = Field(default=None, max_length=20)
    valor: float | None = Field(default=None, gt=0)
    hora_inicio: str = Field(default="00:00", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    hora_fin: str = Field(default="23:59", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    fecha_inicio: date | None = None
    fecha_fin: date | None = None
    activa: bool | int | None = None
    # No son columnas de dbo.promocion: gobiernan dbo.promocion_detalle.
    aplica_todos: bool | int | None = None
    id_producto: int | None = None
    cantidad_min: int | None = Field(default=None, ge=1)


class EmpleadoPayload(_CatalogoPayload):
    """Campos aceptados para alta/edicion de empleado (password nunca se devuelve)."""

    nombre: str | None = Field(default=None, max_length=150)
    usuario: str | None = Field(default=None, max_length=80)
    password: str | None = Field(default=None, max_length=200)
    rol: str | None = Field(default=None, max_length=20)
    puede_ver_productos: bool | int | None = None
    puede_ver_stock: bool | int | None = None
    puede_ver_ventas: bool | int | None = None
    puede_crear_ventas: bool | int | None = None
    puede_crear_compras: bool | int | None = None
    puede_editar_inventario: bool | int | None = None
    puede_gestionar_promociones: bool | int | None = None
    puede_gestionar_empleados: bool | int | None = None
    puede_gestionar_categorias: bool | int | None = None
    puede_ajustar_inventario: bool | int | None = None
    puede_exportar_reportes: bool | int | None = None


# ---------------------------------------------------------------------------
# Metadatos por entidad (whitelists: solo columnas conocidas llegan al SQL)
# ---------------------------------------------------------------------------
MODELOS: dict[str, type[_CatalogoPayload]] = {
    "categorias": CategoriaPayload,
    "productos": ProductoPayload,
    "clientes": ClientePayload,
    "proveedores": ProveedorPayload,
    "promociones": PromocionPayload,
    "empleados": EmpleadoPayload,
}

TABLAS: dict[str, str] = {
    "categorias": "dbo.categoria",
    "productos": "dbo.producto",
    "clientes": "dbo.cliente",
    "proveedores": "dbo.proveedor",
    "promociones": "dbo.promocion",
    "empleados": "dbo.empleado",
}

ID_COLS: dict[str, str] = {
    "categorias": "id_categoria",
    "productos": "id_producto",
    "clientes": "id_cliente",
    "proveedores": "id_proveedor",
    "promociones": "id_promocion",
    "empleados": "id_empleado",
}

NOMBRES: dict[str, str] = {
    "categorias": "categoría",
    "productos": "producto",
    "clientes": "cliente",
    "proveedores": "proveedor",
    "promociones": "promoción",
    "empleados": "empleado",
}

# campo del body -> columna real de la BD (nombre de columna nunca viene del usuario)
CAMPOS: dict[str, dict[str, str]] = {
    "categorias": {"nombre": "nombre"},
    "clientes": {"nombre": "nombre", "telefono": "telefono"},
    "proveedores": {"nombre": "nombre", "telefono": "telefono"},
    "productos": {
        "nombre": "nombre",
        "id_categoria": "id_categoria",
        "precio_compra": "precio_compra",
        "precio_venta": "precio_venta",
        "stock": "stock",
        "unidad_medida": "unidad_medida",
        "codigo_barras": "codigo_barras",
        "marca": "marca",
        "stock_minimo": "stock_minimo",
        "stock_maximo": "stock_maximo",
        "ubicacion": "ubicacion",
        "contenido_neto": "contenido_neto",
        "costo_promedio": "costo_promedio",
        "fecha_caducidad": "fecha_caducidad",
        "id_proveedor_principal": "id_proveedor_principal",
        "activo": "activo",
    },
    "promociones": {
        "nombre": "nombre",
        "tipo": "tipo",
        "valor": "valor",
        "hora_inicio": "hora_inicio",
        "hora_fin": "hora_fin",
        "fecha_inicio": "fecha_inicio",
        "fecha_fin": "fecha_fin",
        "activa": "activa",
    },
    "empleados": {
        "nombre": "nombre",
        "usuario": "usuario",
        "password": "[password]",
        "password_hash": "password_hash",
        "rol": "rol",
        "puede_ver_productos": "puede_ver_productos",
        "puede_ver_stock": "puede_ver_stock",
        "puede_ver_ventas": "puede_ver_ventas",
        "puede_crear_ventas": "puede_crear_ventas",
        "puede_crear_compras": "puede_crear_compras",
        "puede_editar_inventario": "puede_editar_inventario",
        "puede_gestionar_promociones": "puede_gestionar_promociones",
        "puede_gestionar_empleados": "puede_gestionar_empleados",
        "puede_gestionar_categorias": "puede_gestionar_categorias",
        "puede_ajustar_inventario": "puede_ajustar_inventario",
        "puede_exportar_reportes": "puede_exportar_reportes",
    },
}

REQUIRED: dict[str, tuple[str, ...]] = {
    "categorias": ("nombre",),
    "productos": ("nombre", "id_categoria", "precio_venta"),
    "clientes": ("nombre",),
    "proveedores": ("nombre",),
    # tipo/valor y rol tienen default en el legado (PORCENTAJE/1.0 y CAJERO).
    "promociones": ("nombre",),
    "empleados": ("nombre", "usuario", "password"),
}

# El legado pone el nombre en read_only al editar estos catalogos
# (9950, 10042, 10145, 10242/10363); el UPDATE no incluye esa columna.
NOMBRE_READONLY = frozenset({"clientes", "proveedores", "promociones", "empleados"})

ACTUALIZADO_EN = frozenset({"productos", "clientes", "proveedores", "promociones", "empleados"})

# La BD legada solo acepta pieza/granel. La web ofrecia kg/g/l: se normalizan
# a granel y se devuelve un aviso en la respuesta.
UNIDADES_VALIDAS = frozenset({"pieza", "granel"})
UNIDADES_A_GRANEL = frozenset(
    {
        "kg",
        "g",
        "l",
        "lt",
        "kilo",
        "kilos",
        "gramo",
        "gramos",
        "kilogramo",
        "kilogramos",
        "litro",
        "litros",
    }
)

# Campos del body de promociones que no son columnas de dbo.promocion.
PROMO_DETALLE_CAMPOS: tuple[str, ...] = ("aplica_todos", "id_producto", "cantidad_min")

BAJA_SQL: dict[str, str] = {
    "categorias": sql_comun.ELIMINAR_CATEGORIA,
    "productos": sql_comun.ELIMINAR_PRODUCTO,
    "clientes": sql_comun.ELIMINAR_CLIENTE,
    "proveedores": sql_comun.ELIMINAR_PROVEEDOR,
    "promociones": "UPDATE dbo.promocion SET eliminado=1, id_estatus=2, activa=0, actualizado_en=SYSDATETIME() WHERE id_promocion=?;",
    "empleados": "UPDATE dbo.empleado SET password_actualizada_en=SYSUTCDATETIME(), eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME() WHERE id_empleado=?;",
}

# Permisos por rol (mismos valores que el panel legado; DUENO = todos).
CAMPOS_PERMISO = permisos.CAMPOS
PERMISOS_ROL = {
    **credenciales.ROLES_PREDEFINIDOS,
    "DUENO": {campo: True for campo in CAMPOS_PERMISO},
}
ROLES_VALIDOS = frozenset(PERMISOS_ROL)
# DUENO existe en el legado pero no puede asignarse desde el panel de catálogos.
ROLES_ASIGNABLES = ROLES_VALIDOS - {"DUENO"}


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------
def _config(entidad: str) -> dict[str, Any]:
    config = CATALOGOS.get(entidad)
    if not config:
        raise HTTPException(status_code=404, detail=f"Catalogo desconocido: {entidad}")
    return config


def _fetchone(sql: str, params: tuple[Any, ...] = ()) -> Any:
    """fetchone con errores de BD traducidos a HTTPException 400."""
    try:
        return db.fetchone(sql, params)
    except Exception as exc:
        logger.exception("Fallo una consulta auxiliar del catálogo")
        raise HTTPException(
            status_code=400,
            detail=mensaje_bd_seguro(exc, "consultar la base de datos"),
        ) from exc


def _traducir_error_db(exc: Exception) -> None:
    """Convierte errores de BD en HTTPException (409 si es unicidad, 400 si no)."""
    if es_error_duplicado(exc):
        raise HTTPException(
            status_code=409, detail="El dato ingresado ya existe y no se puede repetir."
        ) from exc
    raise HTTPException(
        status_code=400,
        detail=mensaje_bd_seguro(exc),
    ) from exc


def _autorizar_empleado(cur, usuario, empleado_id=None, cambios=None) -> None:
    """Validar la cuenta actual y la resultante bajo el bloqueo de la escritura."""
    actor = permisos.cuenta(usuario["id_empleado"], cur=cur)
    if not actor or not permisos.permitido(actor, "puede_gestionar_empleados"):
        raise HTTPException(status_code=403, detail="No puedes gestionar empleados.")
    destino = {}
    if empleado_id is not None:
        destino = permisos.cuenta(empleado_id, cur=cur, incluir_bajas=True)
        if not destino or not permisos.puede_administrar(actor, destino):
            raise HTTPException(status_code=403, detail="No puedes modificar esta cuenta.")
    if cambios is not None and not permisos.puede_administrar(actor, {**destino, **cambios}):
        raise HTTPException(status_code=403, detail="No puedes conceder estos permisos.")


def _validar_payload(entidad: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Valida el body con el modelo de la entidad; devuelve solo campos enviados."""
    try:
        modelo = MODELOS[entidad](**payload)
    except ValidationError as exc:
        detalles: list[str] = []
        for error in exc.errors():
            campo = ".".join(str(p) for p in error.get("loc", ())) or "body"
            if error.get("type") == "extra_forbidden":
                detalles.append(f"Campo no permitido: {campo}")
            else:
                detalles.append(f"{campo}: {error.get('msg', 'valor inválido')}")
        raise HTTPException(status_code=400, detail="; ".join(detalles)) from exc
    return modelo.model_dump(exclude_unset=True)


def _exigir_unico(entidad: str, campo: str, valor: Any, excluir_id: int | None = None) -> None:
    """409 si otro registro activo ya usa el mismo valor en el campo indicado."""
    if valor in (None, ""):
        return
    columna = CAMPOS[entidad][campo]  # whitelist, nunca texto del usuario
    sql = (
        f"SELECT TOP 1 1 FROM {TABLAS[entidad]} "
        f"WHERE {columna}=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0"
    )
    params: list[Any] = [valor]
    if excluir_id is not None:
        sql += f" AND {ID_COLS[entidad]}<>?"
        params.append(excluir_id)
    if _fetchone(sql + ";", tuple(params)) is not None:
        raise HTTPException(
            status_code=409,
            detail=f"El valor '{valor}' ya está registrado en el catálogo de {entidad}.",
        )


def _modificar_registro(
    entidad: str,
    registro_id: int,
    modificar: Callable,
    *,
    usuario: dict[str, Any],
    reactivar: bool = False,
) -> Any:
    """Comprueba y modifica la misma fila bajo bloqueo, sin depender de rowcount/NOCOUNT."""
    activo = "ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0"
    if reactivar and entidad in {"productos", "promociones"}:
        activo += " AND activo=1" if entidad == "productos" else " AND activa=1"

    try:
        with db.sql_cursor(commit=True) as cur:
            cur.execute(
                f"SELECT CASE WHEN {activo} THEN 1 ELSE 0 END "
                f"FROM {TABLAS[entidad]} WITH (UPDLOCK, HOLDLOCK) WHERE {ID_COLS[entidad]}=?;",
                (registro_id,),
            )
            fila = cur.fetchone()
            if fila is None or (not reactivar and not fila[0]):
                cual = "registro" if reactivar else "registro activo"
                raise HTTPException(
                    status_code=404,
                    detail=f"No se encontró un {cual} de {NOMBRES[entidad]} con id {registro_id}.",
                )
            if entidad == "empleados":
                _autorizar_empleado(cur, usuario, registro_id)
            if reactivar and fila[0]:
                return None  # Ya activo: tampoco se altera actualizado_en.
            return modificar(cur)

    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        _traducir_error_db(exc)


def _validar_porcentaje_promocion(tipo: Any, valor: Any) -> None:
    """Un porcentaje mayor a 100 produciria descuentos negativos."""
    if str(tipo or "").strip().upper() != "PORCENTAJE" or valor is None:
        return
    try:
        porcentaje = float(valor)
    except (TypeError, ValueError):
        return
    if not math.isfinite(porcentaje) or porcentaje > 100:
        raise HTTPException(
            status_code=400,
            detail="El porcentaje de la promoción no puede ser mayor que 100.",
        )


def _normalizar(
    entidad: str,
    datos: dict[str, Any],
    crear: bool,
    registro_id: int | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Aplica las reglas del legado (unicidad, teléfonos, roles, hashes).

    Devuelve los datos normalizados y los avisos que deben llegar al cliente
    (por ejemplo, una unidad kg/g/l convertida a 'granel').
    """
    datos = dict(datos)
    avisos: list[str] = []
    for campo in (
        "nombre",
        "usuario",
        "telefono",
        "codigo_barras",
        "marca",
        "ubicacion",
        "contenido_neto",
    ):
        if campo in datos and isinstance(datos[campo], str):
            datos[campo] = datos[campo].strip() or None

    for campo in REQUIRED[entidad]:
        if crear and not datos.get(campo):
            raise HTTPException(
                status_code=400,
                detail=f"El campo '{campo}' es obligatorio para crear {NOMBRES[entidad]}.",
            )
    if not crear:
        # Un PATCH con nombre/usuario en blanco terminaría en un UPDATE con NULL
        # y un 500 de SQL; se rechaza antes de tocar la base.
        for campo in ("nombre", "usuario"):
            if campo in datos and not datos.get(campo):
                raise HTTPException(
                    status_code=400,
                    detail=f"El campo '{campo}' no puede quedar vacío.",
                )

    if entidad != "empleados" and "nombre" in datos:
        _exigir_unico(entidad, "nombre", datos["nombre"], registro_id)

    if entidad in {"clientes", "proveedores"}:
        if "telefono" in datos:
            tipo = "cliente" if entidad == "clientes" else "proveedor"
            try:
                telefonos.validar_contacto(datos["telefono"] or "", tipo, registro_id)
            except telefonos.TelefonoDuplicado as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(
                    status_code=400, detail="El teléfono no es válido; debe tener exactamente 10 dígitos."
                ) from exc

    elif entidad == "productos":
        if "codigo_barras" in datos:
            _exigir_unico(entidad, "codigo_barras", datos["codigo_barras"], registro_id)
        if "id_categoria" in datos:
            existe = _fetchone(
                "SELECT TOP 1 1 FROM dbo.categoria WHERE id_categoria=? AND ISNULL(eliminado,0)=0;",
                (datos["id_categoria"],),
            )
            if existe is None:
                raise HTTPException(status_code=400, detail="La categoría indicada no existe.")
        if datos.get("unidad_medida"):
            unidad = str(datos["unidad_medida"]).strip().lower()
            if unidad in UNIDADES_A_GRANEL:
                datos["unidad_medida"] = "granel"
                avisos.append(
                    "La unidad indicada se normalizó a 'granel' porque la base de datos "
                    "solo acepta 'pieza' o 'granel'."
                )
            elif unidad in UNIDADES_VALIDAS:
                datos["unidad_medida"] = unidad
            else:
                raise HTTPException(
                    status_code=400,
                    detail="La unidad de medida debe ser 'pieza' o 'granel'.",
                )
        for campo in (
            "precio_compra",
            "precio_venta",
            "stock",
            "stock_minimo",
            "stock_maximo",
            "costo_promedio",
        ):
            if campo not in datos or datos[campo] is None:
                continue
            try:
                numero = float(datos[campo])
            except (TypeError, ValueError):
                numero = float("nan")
            if not math.isfinite(numero) or numero < 0:
                raise HTTPException(
                    status_code=400,
                    detail=f"El campo '{campo}' debe ser un número finito no negativo.",
                )
        if crear:
            productos.validar_precio(datos["precio_venta"], datos.get("unidad_medida", "pieza"))
        if "fecha_caducidad" in datos and isinstance(datos["fecha_caducidad"], date):
            datos["fecha_caducidad"] = datos["fecha_caducidad"].isoformat()
        if "activo" in datos and datos["activo"] is not None:
            datos["activo"] = int(bool(datos["activo"]))
        if "id_proveedor_principal" in datos and datos["id_proveedor_principal"] is not None:
            existe = _fetchone(
                "SELECT TOP 1 1 FROM dbo.proveedor WHERE id_proveedor=? AND ISNULL(eliminado,0)=0;",
                (datos["id_proveedor_principal"],),
            )
            if existe is None:
                raise HTTPException(
                    status_code=400, detail="El proveedor principal indicado no existe."
                )

    elif entidad == "promociones":
        if "tipo" in datos and datos["tipo"] not in {"PORCENTAJE", "FIJO", "2X1", "3X2", "PAQUETE"}:
            raise HTTPException(
                status_code=400, detail="Elige porcentaje, monto fijo, 2x1, 3x2 o paquete."
            )
        if datos.get("tipo") in ("2X1", "3X2"):
            datos["valor"] = 1
        if "valor" in datos and datos["valor"] is not None:
            try:
                valor_promocion = float(datos["valor"])
            except (TypeError, ValueError):
                valor_promocion = float("nan")
            if not math.isfinite(valor_promocion) or valor_promocion <= 0:
                raise HTTPException(
                    status_code=400,
                    detail="El valor de la promoción debe ser un número finito mayor que 0.",
                )
        if crear:
            _validar_porcentaje_promocion(datos.get("tipo", "PORCENTAJE"), datos.get("valor", 1.0))
        inicio, fin = datos.get("fecha_inicio"), datos.get("fecha_fin")
        if inicio is not None and fin is not None and fin < inicio:
            raise HTTPException(
                status_code=400, detail="La fecha de fin no puede ser anterior a la de inicio."
            )
        for campo in ("fecha_inicio", "fecha_fin"):
            if campo in datos and isinstance(datos[campo], date):
                datos[campo] = datos[campo].isoformat()
        if "activa" in datos and datos["activa"] is not None:
            datos["activa"] = int(bool(datos["activa"]))
        if "aplica_todos" in datos:
            datos["aplica_todos"] = bool(datos["aplica_todos"])
        if "cantidad_min" in datos and datos["cantidad_min"] is not None:
            cantidad = int(datos["cantidad_min"])
            if cantidad < 1:
                raise HTTPException(
                    status_code=400, detail="La cantidad mínima debe ser al menos 1."
                )
            datos["cantidad_min"] = cantidad
        if "id_producto" in datos and datos["id_producto"] is not None:
            datos["id_producto"] = int(datos["id_producto"])

    elif entidad == "empleados":
        pwd = datos.pop("password", None)
        rol = datos.get("rol")
        # El legado usa CAJERO como rol por defecto (10245-10247).
        if not crear and "rol" in datos and rol is None:
            raise HTTPException(status_code=400, detail="El rol es obligatorio.")
        if crear and rol is None:
            rol = "CAJERO"
            datos["rol"] = rol
        if rol is not None:
            rol = str(rol).strip().upper()
            if rol not in ROLES_VALIDOS:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Rol no válido. Roles permitidos: "
                        + ", ".join(sorted(ROLES_ASIGNABLES))
                        + "."
                    ),
                )
            if rol == "DUENO":
                raise HTTPException(
                    status_code=400,
                    detail="No se puede asignar el rol de Dueño a otros empleados.",
                )
            datos["rol"] = rol
        if "nombre" in datos:
            _exigir_unico(entidad, "nombre", datos["nombre"], registro_id)
        if "usuario" in datos:
            _exigir_unico(entidad, "usuario", datos["usuario"], registro_id)
            if datos["usuario"] and any(ch.isspace() for ch in datos["usuario"]):
                raise HTTPException(
                    status_code=400, detail="El usuario no puede contener espacios."
                )

        if crear:
            if not pwd:
                raise HTTPException(status_code=400, detail="La contraseña es obligatoria.")
            validar_password_nueva(str(pwd), str(datos.get("usuario") or ""))
            base = dict(PERMISOS_ROL[rol])  # copia: no alterar los defaults globales
            for campo in CAMPOS_PERMISO:
                if datos.get(campo) is not None:
                    base[campo] = bool(datos[campo])
                datos[campo] = int(bool(base[campo]))
            datos["password"] = "__BCRYPT__"
            datos["password_hash"] = credenciales.hash_password(pwd)
        else:
            if rol is not None:
                base = PERMISOS_ROL[rol]
                for campo in CAMPOS_PERMISO:
                    datos[campo] = int(
                        bool(datos[campo]) if datos.get(campo) is not None else base[campo]
                    )
            else:
                for campo in CAMPOS_PERMISO:
                    if campo in datos:
                        datos[campo] = int(bool(datos[campo])) if datos[campo] is not None else 0
            if pwd:
                usuario_politica = datos.get("usuario")
                if not usuario_politica and registro_id:
                    fila_usuario = _fetchone(
                        "SELECT usuario FROM dbo.empleado WHERE id_empleado=?;",
                        (registro_id,),
                    )
                    usuario_politica = fila_usuario[0] if fila_usuario else ""
                validar_password_nueva(str(pwd), str(usuario_politica or ""))
                datos["password"] = "__BCRYPT__"
                datos["password_hash"] = credenciales.hash_password(pwd)

    return datos, avisos


def _preparar_alta(entidad: str, datos: dict[str, Any]) -> dict[str, Any]:
    """Completa defaults del legado devolviendo solo columnas permitidas."""
    hoy = date.today()
    defaults: dict[str, dict[str, Any]] = {
        "categorias": {},
        "clientes": {"telefono": None},
        "proveedores": {"telefono": None},
        "productos": {
            "precio_compra": 0.0,
            "stock": 0,
            "unidad_medida": "pieza",
            "codigo_barras": None,
            "marca": None,
            "stock_minimo": 0.0,
            "stock_maximo": None,
            "ubicacion": None,
            "contenido_neto": None,
            "costo_promedio": None,  # se toma de precio_compra mas abajo
            "fecha_caducidad": hoy.isoformat(),
            "id_proveedor_principal": None,
            "activo": 1,
        },
        "promociones": {
            "tipo": "PORCENTAJE",
            "valor": 1.0,
            "fecha_inicio": hoy.isoformat(),
            "fecha_fin": (hoy + timedelta(days=7)).isoformat(),
            "activa": 0,
        },
        "empleados": {"rol": "CAJERO"},
    }
    valores = {**defaults[entidad], **datos}
    if entidad == "productos" and valores.get("costo_promedio") is None:
        valores["costo_promedio"] = float(valores.get("precio_compra") or 0)
    return {campo: valores[campo] for campo in CAMPOS[entidad] if campo in valores}


def _insertar(cur: Any, entidad: str, valores: dict[str, Any]) -> int:
    """Obtiene la identidad del mismo INSERT incluso con altas concurrentes."""
    columnas = ", ".join(CAMPOS[entidad][campo] for campo in valores)
    marcadores = ", ".join("?" for _ in valores)
    cur.execute(
        f"INSERT INTO {TABLAS[entidad]} ({columnas}) VALUES ({marcadores}); "
        "SELECT CAST(SCOPE_IDENTITY() AS int);",
        tuple(valores.values()),
    )
    if not db.advance_to_resultset(cur) or not (nuevo_id := cur.fetchval()):
        raise RuntimeError("No se pudo obtener la identidad del registro creado.")
    return int(nuevo_id)


# ---------------------------------------------------------------------------
# Promociones: detalle regenerado en la misma transacción que la cabecera
# ---------------------------------------------------------------------------
def _detalle_desde_datos(datos: dict[str, Any]) -> dict[str, Any]:
    """Saca del body los campos que no son columnas de dbo.promocion."""
    return {campo: datos.pop(campo) for campo in PROMO_DETALLE_CAMPOS if campo in datos}


def _detalle_actual_promocion(cur: Any, id_promocion: int) -> dict[str, Any]:
    """Lee el detalle vigente para no perderlo en ediciones parciales."""
    cuenta = cur.execute(
        sql_comun.CONTAR_DETALLES_PROMOCION,
        (id_promocion,),
    ).fetchone()
    primera = cur.execute(
        sql_comun.PRIMER_DETALLE_PROMOCION,
        (id_promocion,),
    ).fetchone()
    return {
        "aplica_todos": bool(cuenta and cuenta[0] and int(cuenta[0]) > 1),
        "id_producto": primera[0] if primera else None,
        "cantidad_min": primera[1] if primera and primera[1] is not None else 1,
    }


def _validar_detalle_promocion(detalle: dict[str, Any], tipo=None) -> None:
    if tipo == "PAQUETE" and int(detalle.get("cantidad_min") or 1) < 2:
        raise HTTPException(422, "Un paquete debe incluir al menos dos piezas.")
    if bool(detalle.get("aplica_todos")):
        return
    if detalle.get("id_producto") is None:
        raise HTTPException(
            status_code=400,
            detail="Debes seleccionar un producto o marcar 'Aplicar a todos los productos'.",
        )


def _sentencias_detalle_promocion(
    id_promocion: int, detalle: dict[str, Any]
) -> list[tuple[str, tuple[Any, ...]]]:
    """Borrado + regeneración parametrizada de promocion_detalle (regla del legado)."""
    cantidad_min = int(detalle.get("cantidad_min") or 1)
    sentencias: list[tuple[str, tuple[Any, ...]]] = [
        (sql_comun.BORRAR_DETALLE_PROMOCION, (id_promocion,))
    ]
    if bool(detalle.get("aplica_todos")):
        sentencias.append(
            (
                (
                    "INSERT INTO dbo.promocion_detalle (id_promocion, id_producto, cantidad_min) "
                    "SELECT ?, id_producto, ? FROM dbo.producto "
                    "WHERE activo=1 AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;"
                ),
                (id_promocion, cantidad_min),
            )
        )
    else:
        sentencias.append(
            (
                (
                    "INSERT INTO dbo.promocion_detalle (id_promocion, id_producto, cantidad_min) "
                    "VALUES (?, ?, ?);"
                ),
                (id_promocion, int(detalle["id_producto"]), cantidad_min),
            )
        )
    return sentencias


def _crear_promocion(valores: dict[str, Any], detalle: dict[str, Any]) -> int:
    """Alta de promoción y de su detalle en una sola transacción."""
    _validar_porcentaje_promocion(valores.get("tipo"), valores.get("valor"))
    try:
        with db.sql_cursor(commit=True) as cur:
            nuevo_id = _insertar(cur, "promociones", valores)
            for sql, params in _sentencias_detalle_promocion(nuevo_id, detalle):
                cur.execute(sql, params)
            return nuevo_id

    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        _traducir_error_db(exc)


def _editar_promocion(cur: Any, id_promocion: int, datos: dict[str, Any]) -> None:
    """Con la cabecera bloqueada, conserva el detalle omitido en ediciones parciales."""
    cur.execute("SELECT tipo, valor FROM dbo.promocion WHERE id_promocion=?;", (id_promocion,))
    actual = cur.fetchone()
    if actual:
        _validar_porcentaje_promocion(datos.get("tipo", actual[0]), datos.get("valor", actual[1]))
    detalle = _detalle_actual_promocion(cur, id_promocion)
    detalle.update(_detalle_desde_datos(datos))
    _validar_detalle_promocion(detalle, datos.get("tipo") or (actual and actual[0]))
    asignaciones = [f"{CAMPOS['promociones'][campo]}=?" for campo in datos]
    asignaciones.append("actualizado_en=SYSDATETIME()")
    update_sql = f"UPDATE dbo.promocion SET {', '.join(asignaciones)} WHERE id_promocion=?;"
    cur.execute(update_sql, (*(datos[c] for c in datos), id_promocion))
    for sql, params in _sentencias_detalle_promocion(id_promocion, detalle):
        cur.execute(sql, params)


# ---------------------------------------------------------------------------
# Endpoints de escritura (solo administradores)
# ---------------------------------------------------------------------------
@router.post("/{entidad}")
def crear_registro(
    entidad: str,
    payload: dict[str, Any],
    _user: Annotated[dict[str, Any], Depends(require_catalogo_escritura)],
) -> dict[str, Any]:
    """Crea un registro en el catálogo indicado."""
    _config(entidad)
    datos, avisos = _normalizar(entidad, _validar_payload(entidad, payload), crear=True)
    if entidad == "promociones":
        detalle = {"aplica_todos": False, "id_producto": None, "cantidad_min": 1}
        detalle.update(_detalle_desde_datos(datos))
        _validar_detalle_promocion(detalle, datos.get("tipo"))
        registro_id = _crear_promocion(_preparar_alta(entidad, datos), detalle)
    else:
        valores = _preparar_alta(entidad, datos)
        try:
            with db.sql_cursor(commit=True) as cur:
                if entidad == "empleados":
                    _autorizar_empleado(cur, _user, cambios=valores)
                registro_id = _insertar(cur, entidad, valores)
        except (pyodbc.Error, RuntimeError) as exc:
            _traducir_error_db(exc)
    respuesta: dict[str, Any] = {
        "ok": True,
        "entidad": entidad,
        "id": registro_id,
        "mensaje": f"Alta de {NOMBRES[entidad]} realizada correctamente.",
    }
    if avisos:
        respuesta["aviso"] = " ".join(avisos)
    return json_safe(respuesta)


def _verificar_sin_existencias_externas(cur: Any, producto: int) -> None:
    lotes.proteger_reserva(cur, producto, 0)
    # _modificar_registro ya tiene el bloqueo del producto que usan los traspasos.
    if cur.execute(
        "SELECT 1 FROM dbo.existencia_sucursal WHERE id_producto=? AND cantidad>0", producto,
    ).fetchone():
        raise HTTPException(409, "Devuelve las existencias de otras sucursales a Matriz antes de cambiar la unidad o dar de baja el producto.")


@router.patch("/{entidad}/{id}")
def editar_registro(
    entidad: str,
    id: int,
    payload: dict[str, Any],
    _user: Annotated[dict[str, Any], Depends(require_catalogo_escritura)],
) -> dict[str, Any]:
    """Edita los campos enviados de un registro activo del catálogo."""
    _config(entidad)
    if not payload:
        raise HTTPException(status_code=400, detail="No se enviaron campos para actualizar.")

    def _editar(cur: Any) -> list[str]:
        datos = _validar_payload(entidad, payload)
        if entidad in NOMBRE_READONLY:
            datos.pop("nombre", None)
            if not datos and entidad != "promociones":
                raise HTTPException(
                    status_code=400,
                    detail="No hay campos editables en la petición (el nombre no se puede modificar).",
                )
        datos, avisos = _normalizar(entidad, datos, crear=False, registro_id=id)
        if entidad == "productos":
            actual = cur.execute(
                "SELECT stock,unidad_medida,precio_venta FROM dbo.producto WITH (UPDLOCK,HOLDLOCK) WHERE id_producto=?", id,
            ).fetchone()
            cambia_unidad = actual and datos.get("unidad_medida", actual.unidad_medida) != actual.unidad_medida
            if actual and (cambia_unidad or "precio_venta" in datos):
                productos.validar_precio(datos.get("precio_venta", actual.precio_venta),
                                         datos.get("unidad_medida", actual.unidad_medida))
            if actual and (not datos.get("activo", True) or cambia_unidad):
                _verificar_sin_existencias_externas(cur, id)
            if cambia_unidad and cur.execute(
                "SELECT 1 WHERE EXISTS (SELECT 1 FROM dbo.movimiento_inventario WHERE id_producto=?) "
                "OR EXISTS (SELECT 1 FROM dbo.detalle_venta WHERE id_producto=?) "
                "OR EXISTS (SELECT 1 FROM dbo.detalle_compra WHERE id_producto=?) "
                "OR EXISTS (SELECT 1 FROM dbo.partida_pedido WHERE id_producto=?)", id, id, id, id,
            ).fetchone():
                raise HTTPException(409, "El producto ya tiene movimientos. Crea otro producto para usar una unidad diferente.")
            if actual and datos.pop("stock", actual.stock) != actual.stock:
                raise HTTPException(409, "Las existencias cambiaron. Actualiza el catálogo y usa Ajuste de inventario para modificar el stock.")
            if cambia_unidad and cur.execute(
                "SELECT 1 FROM dbo.lote_producto WHERE id_producto=? AND saldo>0", id,
            ).fetchone():
                raise HTTPException(409, "El producto tiene lotes. No puedes cambiar su unidad.")
        if entidad == "promociones":
            _editar_promocion(cur, id, datos)
        else:
            if not datos:
                raise HTTPException(
                    status_code=400, detail="No hay campos válidos para actualizar."
                )
            asignaciones = [f"{CAMPOS[entidad][campo]}=?" for campo in datos]
            if entidad == "productos":
                asignaciones.append("actualizado_por=?")
            if entidad in ACTUALIZADO_EN:
                asignaciones.append("actualizado_en=SYSDATETIME()")
            if entidad == "empleados":
                _autorizar_empleado(cur, _user, id, datos)
                if any(c in datos for c in CAMPOS_PERMISO):
                    actual = permisos.cuenta(id, cur=cur)
                    if actual and any(bool(datos.get(c, actual[c])) != actual[c] for c in CAMPOS_PERMISO):
                        cur.execute("DELETE FROM dbo.perfil_empleado WHERE id_empleado=?", id)
                # También caducan las sesiones previas a un cambio de acceso.
                asignaciones.append("password_actualizada_en=SYSUTCDATETIME()")
            cur.execute(
                f"UPDATE {TABLAS[entidad]} SET {', '.join(asignaciones)} WHERE {ID_COLS[entidad]}=?;",
                (*datos.values(), *([_user["id_empleado"]] if entidad == "productos" else []), id),
            )
        return avisos

    avisos = _modificar_registro(entidad, id, _editar, usuario=_user)
    respuesta: dict[str, Any] = {
        "ok": True,
        "entidad": entidad,
        "id": id,
        "mensaje": f"Edición de {NOMBRES[entidad]} realizada correctamente.",
    }
    if avisos:
        respuesta["aviso"] = " ".join(avisos)
    return json_safe(respuesta)


@router.delete("/{entidad}/{id}")
def dar_de_baja(
    entidad: str, id: int, _user: Annotated[dict[str, Any], Depends(require_catalogo_escritura)]
) -> dict[str, Any]:
    """Baja lógica: eliminado=1, id_estatus=2 y activo/activa=0 cuando aplica."""
    _config(entidad)
    def _baja(cur: Any):
        if entidad == "productos":
            _verificar_sin_existencias_externas(cur, id)
        return cur.execute(BAJA_SQL[entidad], (id,))

    _modificar_registro(entidad, id, _baja, usuario=_user)
    return json_safe(
        {
            "ok": True,
            "entidad": entidad,
            "id": id,
            "mensaje": f"Baja de {NOMBRES[entidad]} realizada correctamente.",
        }
    )
