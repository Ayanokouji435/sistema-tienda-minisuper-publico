"""Lectura y administracion (CRUD) de catalogos.

Las altas, ediciones y bajas replican las reglas del modulo legado
``poe_final_2.2.py`` (admin, catalogos) usando SQL parametrizado.
"""
from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..auth import get_current_user
from ..errors import es_error_duplicado, mensaje_bd_seguro
from ..legacy import legacy
from ..schemas import IdRequest
from ..seguridad import validar_password_nueva
from ..utils import json_safe, ocultar_columnas, table_payload

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/catalogos", tags=["catalogos"])


# ---------------------------------------------------------------------------
# Permisos del panel legado (ROLES_PREDEFINIDOS, poe_final 10176-10209).
# Duenos siempre pasan. Se define aqui para no modificar backend/auth.py.
# ---------------------------------------------------------------------------
PERMISO_POR_ENTIDAD: dict[str, str] = {
    "categorias": "puede_gestionar_categorias",
    "promociones": "puede_gestionar_promociones",
    "empleados": "puede_gestionar_empleados",
}


def require_catalogo(
    entidad: str,
    usuario: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Exige el flag del legado para las entidades que lo requieren.

    Productos exige `puede_ver_productos`; clientes y proveedores sólo los
    consulta el DUENO (pestañas adminOnly). Las escrituras se cubren abajo.
    """
    rol = str(usuario.get("rol", "")).upper()
    if rol == "DUENO":
        return usuario

    # Estas dos entidades sólo se consultan desde la pestaña adminOnly del
    # frontend; no deben quedar abiertas a cualquier empleado autenticado.
    if entidad in {"clientes", "proveedores"}:
        raise HTTPException(status_code=403, detail="Se requiere rol DUENO")

    if entidad == "productos":
        permiso = "puede_ver_productos"
    else:
        permiso = PERMISO_POR_ENTIDAD.get(entidad)

    if permiso:
        permisos = usuario.get("permisos", {})
        if not isinstance(permisos, dict):
            permisos = {}
        if not permisos.get(permiso) and not usuario.get(permiso):
            raise HTTPException(
                status_code=403, detail=f"Permiso requerido: {permiso}"
            )
    return usuario


def require_catalogo_escritura(
    entidad: str,
    usuario: dict[str, Any] = Depends(require_catalogo),
) -> dict[str, Any]:
    """Escrituras: flag del legado si existe; si no, se conserva DUENO."""
    if entidad not in PERMISO_POR_ENTIDAD and str(usuario.get("rol", "")).upper() != "DUENO":
        raise HTTPException(status_code=403, detail="Se requiere rol DUENO")
    return usuario


CATALOGOS: dict[str, dict[str, str]] = {
    # TableView/RecordPickerDialog del legado ocultan las columnas que empiezan
    # por "_". Se conserva "id" para que el front identifique la fila y se
    # anade ademas el alias historico "_id_*_real" usado por el legado.
    "categorias": {
        "activos": """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio,
                   id_categoria AS id, id_categoria AS _id_categoria_real, nombre
            FROM dbo.categoria
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY nombre;
        """,
        "inactivos": """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio,
                   id_categoria AS id, id_categoria AS _id_categoria_real, nombre
            FROM dbo.categoria
            WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
            ORDER BY nombre;
        """,
        "reactivar": "UPDATE dbo.categoria SET eliminado=0, id_estatus=1 WHERE id_categoria=?;",
    },
    "productos": {
        # Visibles en el legado: id_producto, nombre, unidad_medida,
        # codigo_barras, marca, categoria, precio_compra, precio_venta, stock y
        # activo. El resto viaja oculto para precargar la edicion sin perder
        # los valores de contenido_neto, costo_promedio, fecha_caducidad, etc.
        "activos": """
            SELECT TOP 1000 p.id_producto AS id, p.nombre, p.unidad_medida,
                   p.codigo_barras, p.marca, c.nombre AS categoria,
                   p.id_categoria, p.precio_compra, p.precio_venta, p.stock, p.activo,
                   ISNULL(p.stock_minimo,0) AS stock_minimo, p.stock_maximo,
                   p.ubicacion, p.contenido_neto, p.costo_promedio,
                   p.fecha_caducidad, p.id_proveedor_principal
            FROM dbo.producto p
            LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
            WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
            ORDER BY p.id_producto;
        """,
        "inactivos": """
            SELECT TOP 1000 p.id_producto AS id, p.nombre, p.unidad_medida,
                   p.codigo_barras, p.marca, c.nombre AS categoria,
                   p.id_categoria, p.precio_compra, p.precio_venta, p.stock, p.activo,
                   ISNULL(p.stock_minimo,0) AS stock_minimo, p.stock_maximo,
                   p.ubicacion, p.contenido_neto, p.costo_promedio,
                   p.fecha_caducidad, p.id_proveedor_principal
            FROM dbo.producto p
            LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
            WHERE ISNULL(p.id_estatus,1)=2 OR ISNULL(p.eliminado,0)=1
            ORDER BY p.id_producto;
        """,
        "reactivar": "UPDATE dbo.producto SET eliminado=0, id_estatus=1, activo=1, actualizado_en=SYSDATETIME() WHERE id_producto=?;",
    },
    "clientes": {
        "activos": """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY c.nombre) AS folio,
                   c.id_cliente AS id, c.id_cliente AS _id_cliente_real,
                   c.nombre, c.telefono, c.creado_en, c.actualizado_en,
                   e.nombre AS estatus
            FROM dbo.cliente c
            LEFT JOIN dbo.estatus e ON e.id_estatus = c.id_estatus
            WHERE ISNULL(c.id_estatus,1)=1 AND ISNULL(c.eliminado,0)=0
            ORDER BY c.nombre;
        """,
        "inactivos": """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY c.nombre) AS folio,
                   c.id_cliente AS id, c.id_cliente AS _id_cliente_real,
                   c.nombre, c.telefono, c.creado_en, c.actualizado_en,
                   e.nombre AS estatus
            FROM dbo.cliente c
            LEFT JOIN dbo.estatus e ON e.id_estatus = c.id_estatus
            WHERE ISNULL(c.id_estatus,1)=2 OR ISNULL(c.eliminado,0)=1
            ORDER BY c.nombre;
        """,
        "reactivar": "UPDATE dbo.cliente SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_cliente=?;",
    },
    "proveedores": {
        "activos": """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
                   p.id_proveedor AS id, p.id_proveedor AS _id_proveedor_real,
                   p.nombre, p.telefono, p.creado_en, p.actualizado_en,
                   e.nombre AS estatus
            FROM dbo.proveedor p
            LEFT JOIN dbo.estatus e ON e.id_estatus = p.id_estatus
            WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
            ORDER BY p.nombre;
        """,
        "inactivos": """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
                   p.id_proveedor AS id, p.id_proveedor AS _id_proveedor_real,
                   p.nombre, p.telefono, p.creado_en, p.actualizado_en,
                   e.nombre AS estatus
            FROM dbo.proveedor p
            LEFT JOIN dbo.estatus e ON e.id_estatus = p.id_estatus
            WHERE ISNULL(p.id_estatus,1)=2 OR ISNULL(p.eliminado,0)=1
            ORDER BY p.nombre;
        """,
        "reactivar": "UPDATE dbo.proveedor SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_proveedor=?;",
    },
    "promociones": {
        # "Ver Promociones" del legado filtra solo eliminado=0 (no id_estatus),
        # y "Ver Promociones Desactivadas" incluye ademas activa=0 (9470-9475).
        # aplica_todos/id_producto/cantidad_min se devuelven ocultos para
        # precargar el formulario sin ensuciar las columnas visibles.
        "activos": """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
                   p.id_promocion AS id, p.id_promocion AS _id_promocion_real,
                   p.nombre, p.tipo, p.valor, p.fecha_inicio, p.fecha_fin, p.activa,
                   p.creado_en, p.actualizado_en,
                   CASE WHEN COUNT(pd.id_producto) > 1 THEN 1 ELSE 0 END AS aplica_todos,
                   MIN(pd.id_producto) AS id_producto,
                   MIN(pd.cantidad_min) AS cantidad_min
            FROM dbo.promocion p
            LEFT JOIN dbo.promocion_detalle pd ON pd.id_promocion = p.id_promocion
            WHERE ISNULL(p.eliminado,0)=0
            GROUP BY p.id_promocion, p.nombre, p.tipo, p.valor,
                     p.fecha_inicio, p.fecha_fin, p.activa,
                     p.creado_en, p.actualizado_en
            ORDER BY p.nombre;
        """,
        "inactivos": """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
                   p.id_promocion AS id, p.id_promocion AS _id_promocion_real,
                   p.nombre, p.tipo, p.valor, p.fecha_inicio, p.fecha_fin, p.activa,
                   p.creado_en, p.actualizado_en,
                   CASE WHEN COUNT(pd.id_producto) > 1 THEN 1 ELSE 0 END AS aplica_todos,
                   MIN(pd.id_producto) AS id_producto,
                   MIN(pd.cantidad_min) AS cantidad_min
            FROM dbo.promocion p
            LEFT JOIN dbo.promocion_detalle pd ON pd.id_promocion = p.id_promocion
            WHERE ISNULL(p.eliminado,0)=1 OR ISNULL(p.id_estatus,1)=2
                  OR ISNULL(p.activa,1)=0
            GROUP BY p.id_promocion, p.nombre, p.tipo, p.valor,
                     p.fecha_inicio, p.fecha_fin, p.activa,
                     p.creado_en, p.actualizado_en
            ORDER BY p.nombre;
        """,
        "reactivar": "UPDATE dbo.promocion SET eliminado=0, id_estatus=1, activa=1, actualizado_en=SYSDATETIME() WHERE id_promocion=?;",
    },
    "empleados": {
        # Mismas columnas que "Ver Empleados" (9375-9394): folio, 11 permisos,
        # creado_en, actualizado_en y estatus; id real oculto con "_".
        "activos": """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY emp.nombre) AS folio,
                   emp.id_empleado AS id, emp.id_empleado AS _id_empleado_real,
                   emp.nombre, emp.usuario, emp.rol,
                   ISNULL(emp.puede_ver_productos,0) AS puede_ver_productos,
                   ISNULL(emp.puede_ver_stock,0) AS puede_ver_stock,
                   ISNULL(emp.puede_ver_ventas,0) AS puede_ver_ventas,
                   ISNULL(emp.puede_crear_ventas,0) AS puede_crear_ventas,
                   ISNULL(emp.puede_crear_compras,0) AS puede_crear_compras,
                   ISNULL(emp.puede_editar_inventario,0) AS puede_editar_inventario,
                   ISNULL(emp.puede_gestionar_promociones,0) AS puede_gestionar_promociones,
                   ISNULL(emp.puede_gestionar_empleados,0) AS puede_gestionar_empleados,
                   ISNULL(emp.puede_gestionar_categorias,0) AS puede_gestionar_categorias,
                   ISNULL(emp.puede_ajustar_inventario,0) AS puede_ajustar_inventario,
                   ISNULL(emp.puede_exportar_reportes,0) AS puede_exportar_reportes,
                   emp.creado_en, emp.actualizado_en, e.nombre AS estatus
            FROM dbo.empleado emp
            LEFT JOIN dbo.estatus e ON e.id_estatus = emp.id_estatus
            WHERE ISNULL(emp.id_estatus,1)=1 AND ISNULL(emp.eliminado,0)=0
            ORDER BY emp.nombre;
        """,
        "inactivos": """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY emp.nombre) AS folio,
                   emp.id_empleado AS id, emp.id_empleado AS _id_empleado_real,
                   emp.nombre, emp.usuario, emp.rol,
                   ISNULL(emp.puede_ver_productos,0) AS puede_ver_productos,
                   ISNULL(emp.puede_ver_stock,0) AS puede_ver_stock,
                   ISNULL(emp.puede_ver_ventas,0) AS puede_ver_ventas,
                   ISNULL(emp.puede_crear_ventas,0) AS puede_crear_ventas,
                   ISNULL(emp.puede_crear_compras,0) AS puede_crear_compras,
                   ISNULL(emp.puede_editar_inventario,0) AS puede_editar_inventario,
                   ISNULL(emp.puede_gestionar_promociones,0) AS puede_gestionar_promociones,
                   ISNULL(emp.puede_gestionar_empleados,0) AS puede_gestionar_empleados,
                   ISNULL(emp.puede_gestionar_categorias,0) AS puede_gestionar_categorias,
                   ISNULL(emp.puede_ajustar_inventario,0) AS puede_ajustar_inventario,
                   ISNULL(emp.puede_exportar_reportes,0) AS puede_exportar_reportes,
                   emp.creado_en, emp.actualizado_en, e.nombre AS estatus
            FROM dbo.empleado emp
            LEFT JOIN dbo.estatus e ON e.id_estatus = emp.id_estatus
            WHERE ISNULL(emp.id_estatus,1)=2 OR ISNULL(emp.eliminado,0)=1
            ORDER BY emp.nombre;
        """,
        "reactivar": "UPDATE dbo.empleado SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_empleado=?;",
    },
}


@router.get("/{entidad}")
def listar(
    entidad: str,
    inactivos: bool = False,
    user: dict[str, Any] = Depends(require_catalogo),
) -> dict[str, Any]:
    config = CATALOGOS.get(entidad)
    if not config:
        raise HTTPException(status_code=404, detail=f"Catalogo desconocido: {entidad}")
    cols, rows = legacy.db_fetchall(config["inactivos" if inactivos else "activos"])
    tabla = table_payload(cols, rows)
    if entidad == "productos" and str(user.get("rol", "")).upper() != "DUENO":
        # El costo es informacion financiera: solo el DUENO recibe las columnas.
        tabla = ocultar_columnas(tabla, {"precio_compra", "costo_promedio"})
    return tabla


@router.post("/{entidad}/reactivar")
def reactivar(
    entidad: str,
    request: IdRequest,
    _user: dict[str, Any] = Depends(require_catalogo_escritura),
) -> dict[str, Any]:
    config = CATALOGOS.get(entidad)
    if not config:
        raise HTTPException(status_code=404, detail=f"Catalogo desconocido: {entidad}")
    _exigir_no_modificar_dueno(entidad, request.id, _user)
    _modificar_registro(
        entidad, request.id, lambda cur: cur.execute(config["reactivar"], (request.id,)),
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


class ClientePayload(_CatalogoPayload):
    """Campos aceptados para alta/edicion de cliente."""

    nombre: str | None = Field(default=None, max_length=150)
    telefono: str | None = Field(default=None, max_length=20)


class ProveedorPayload(_CatalogoPayload):
    """Campos aceptados para alta/edicion de proveedor."""

    nombre: str | None = Field(default=None, max_length=150)
    telefono: str | None = Field(default=None, max_length=20)


class ProductoPayload(_CatalogoPayload):
    """Campos aceptados para alta/edicion de producto (mismos del legado 9722-9737)."""

    nombre: str | None = Field(default=None, max_length=200)
    id_categoria: int | None = None
    precio_compra: float | None = Field(default=None, ge=0)
    precio_venta: float | None = Field(default=None, ge=0)
    stock: int | None = Field(default=None, ge=0)
    unidad_medida: str | None = Field(default=None, max_length=30)
    codigo_barras: str | None = Field(default=None, max_length=50)
    marca: str | None = Field(default=None, max_length=100)
    stock_minimo: float | None = Field(default=None, ge=0)
    stock_maximo: float | None = Field(default=None, ge=0)
    ubicacion: str | None = Field(default=None, max_length=150)
    contenido_neto: str | None = Field(default=None, max_length=100)
    costo_promedio: float | None = Field(default=None, ge=0)
    fecha_caducidad: date | None = None
    id_proveedor_principal: int | None = None
    activo: bool | int | None = None


class PromocionPayload(_CatalogoPayload):
    """Campos aceptados para alta/edicion de promocion."""

    nombre: str | None = Field(default=None, max_length=150)
    tipo: str | None = Field(default=None, max_length=20)
    valor: float | None = Field(default=None, gt=0)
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
NOMBRE_READONLY = frozenset(
    {"clientes", "proveedores", "promociones", "empleados"}
)

ACTUALIZADO_EN = frozenset(
    {"productos", "clientes", "proveedores", "promociones", "empleados"}
)

# La BD legada solo acepta pieza/granel. La web ofrecia kg/g/l: se normalizan
# a granel y se devuelve un aviso en la respuesta.
UNIDADES_VALIDAS = frozenset({"pieza", "granel"})
UNIDADES_A_GRANEL = frozenset(
    {
        "kg", "g", "l", "lt",
        "kilo", "kilos", "gramo", "gramos",
        "kilogramo", "kilogramos", "litro", "litros",
    }
)

# Campos del body de promociones que no son columnas de dbo.promocion.
PROMO_DETALLE_CAMPOS: tuple[str, ...] = (
    "aplica_todos", "id_producto", "cantidad_min"
)

BAJA_SQL: dict[str, str] = {
    "categorias": "UPDATE dbo.categoria SET eliminado=1, id_estatus=2 WHERE id_categoria=?;",
    "productos": "UPDATE dbo.producto SET eliminado=1, id_estatus=2, activo=0, actualizado_en=SYSDATETIME() WHERE id_producto=?;",
    "clientes": "UPDATE dbo.cliente SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME() WHERE id_cliente=?;",
    "proveedores": "UPDATE dbo.proveedor SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME() WHERE id_proveedor=?;",
    "promociones": "UPDATE dbo.promocion SET eliminado=1, id_estatus=2, activa=0, actualizado_en=SYSDATETIME() WHERE id_promocion=?;",
    "empleados": "UPDATE dbo.empleado SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME() WHERE id_empleado=?;",
}

# Permisos por rol (mismos valores que el panel legado; DUENO = todos).
CAMPOS_PERMISO: tuple[str, ...] = tuple(
    c for c in CAMPOS["empleados"] if c.startswith("puede_")
)
PERMISOS_ROL: dict[str, dict[str, bool]] = {
    "CAJERO": {
        "puede_ver_productos": True, "puede_ver_stock": True,
        "puede_ver_ventas": True, "puede_crear_ventas": True,
        "puede_crear_compras": False, "puede_editar_inventario": False,
        "puede_gestionar_promociones": False, "puede_gestionar_empleados": False,
        "puede_gestionar_categorias": False, "puede_ajustar_inventario": False,
        "puede_exportar_reportes": False,
    },
    "BODEGUERO": {
        "puede_ver_productos": True, "puede_ver_stock": True,
        "puede_ver_ventas": False, "puede_crear_ventas": False,
        "puede_crear_compras": True, "puede_editar_inventario": True,
        "puede_gestionar_promociones": False, "puede_gestionar_empleados": False,
        "puede_gestionar_categorias": False, "puede_ajustar_inventario": True,
        "puede_exportar_reportes": False,
    },
    "SUPERVISOR": {
        "puede_ver_productos": True, "puede_ver_stock": True,
        "puede_ver_ventas": True, "puede_crear_ventas": True,
        "puede_crear_compras": True, "puede_editar_inventario": True,
        "puede_gestionar_promociones": True, "puede_gestionar_empleados": False,
        "puede_gestionar_categorias": True, "puede_ajustar_inventario": True,
        "puede_exportar_reportes": True,
    },
    "PROMOTOR": {
        "puede_ver_productos": True, "puede_ver_stock": False,
        "puede_ver_ventas": False, "puede_crear_ventas": False,
        "puede_crear_compras": False, "puede_editar_inventario": False,
        "puede_gestionar_promociones": True, "puede_gestionar_empleados": False,
        "puede_gestionar_categorias": True, "puede_ajustar_inventario": False,
        "puede_exportar_reportes": False,
    },
    "DUENO": {campo: True for campo in CAMPOS_PERMISO},
}
ROLES_VALIDOS = frozenset(PERMISOS_ROL)
# DUENO existe en el legado pero no puede asignarse desde el panel de catálogos.
ROLES_ASIGNABLES = ROLES_VALIDOS - {"DUENO"}


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------
def _config(entidad: str) -> None:
    """Valida que la entidad exista en el catalogo conocido."""
    if entidad not in CATALOGOS:
        raise HTTPException(status_code=404, detail=f"Catalogo desconocido: {entidad}")


def _fetchone(sql: str, params: tuple[Any, ...] = ()) -> Any:
    """db_fetchone con errores de BD traducidos a HTTPException 400."""
    try:
        return legacy.db_fetchone(sql, params)
    except Exception as exc:  # noqa: BLE001 - errores de pyodbc muy variados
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


def _execute(sql: str, params: tuple[Any, ...] = ()) -> int:
    """db_execute parametrizado; violaciones de unicidad se reportan como 409."""
    try:
        return legacy.db_execute(sql, params)
    except Exception as exc:  # noqa: BLE001
        _traducir_error_db(exc)




def _exigir_no_modificar_dueno(entidad: str, registro_id: int, usuario: dict[str, Any]) -> None:
    """Un empleado con permiso de gestión no puede tocar la cuenta del DUENO."""
    if entidad != "empleados":
        return
    if str(usuario.get("rol", "")).upper() == "DUENO":
        return
    fila = _fetchone("SELECT rol FROM dbo.empleado WHERE id_empleado=?;", (registro_id,))
    if fila and str(fila[0]).strip().upper() == "DUENO":
        raise HTTPException(
            status_code=403,
            detail="Sólo el DUENO puede modificar la cuenta del DUENO.",
        )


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


def _exigir_unico(
    entidad: str, campo: str, valor: Any, excluir_id: int | None = None
) -> None:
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
    entidad: str, registro_id: int, modificar: Callable, *, reactivar: bool = False,
) -> Any:
    """Comprueba y modifica la misma fila bajo bloqueo, sin depender de rowcount/NOCOUNT."""
    activo = "ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0"
    if reactivar and entidad in {"productos", "promociones"}:
        activo += " AND activo=1" if entidad == "productos" else " AND activa=1"

    def _run():
        with legacy.get_db_cursor(commit=True) as (_, cur):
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
            if reactivar and fila[0]:
                return None  # Ya activo: tampoco se altera actualizado_en.
            return modificar(cur)

    try:
        return legacy.run_db_operation("modificar_catalogo", _run)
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
    for campo in ("nombre", "usuario", "telefono", "codigo_barras", "marca", "ubicacion", "contenido_neto", "password"):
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

    if entidad == "categorias":
        if "nombre" in datos:
            _exigir_unico(entidad, "nombre", datos["nombre"], registro_id)

    elif entidad in {"clientes", "proveedores"}:
        if "nombre" in datos:
            _exigir_unico(entidad, "nombre", datos["nombre"], registro_id)
        if "telefono" in datos:
            tel = datos["telefono"] or ""
            if not legacy.telefono_valido(tel):
                raise HTTPException(
                    status_code=400,
                    detail="El teléfono no es válido; debe tener exactamente 10 dígitos.",
                )
            exclusion = (
                {"excluir_cliente": registro_id}
                if entidad == "clientes"
                else {"excluir_proveedor": registro_id}
            )
            if legacy.telefono_duplicado_global(tel, **exclusion):
                raise HTTPException(
                    status_code=409, detail="El teléfono ya está registrado en el sistema."
                )

    elif entidad == "productos":
        if "nombre" in datos:
            _exigir_unico(entidad, "nombre", datos["nombre"], registro_id)
        if "codigo_barras" in datos:
            _exigir_unico(entidad, "codigo_barras", datos["codigo_barras"], registro_id)
        if "id_categoria" in datos:
            existe = _fetchone(
                "SELECT TOP 1 1 FROM dbo.categoria "
                "WHERE id_categoria=? AND ISNULL(eliminado,0)=0;",
                (datos["id_categoria"],),
            )
            if existe is None:
                raise HTTPException(status_code=400, detail="La categoría indicada no existe.")
        if "unidad_medida" in datos and datos["unidad_medida"]:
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
            "precio_compra", "precio_venta", "stock", "stock_minimo",
            "stock_maximo", "costo_promedio",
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
        if "fecha_caducidad" in datos and isinstance(datos["fecha_caducidad"], date):
            datos["fecha_caducidad"] = datos["fecha_caducidad"].isoformat()
        if "activo" in datos and datos["activo"] is not None:
            datos["activo"] = int(bool(datos["activo"]))
        if "id_proveedor_principal" in datos and datos["id_proveedor_principal"] is not None:
            existe = _fetchone(
                "SELECT TOP 1 1 FROM dbo.proveedor "
                "WHERE id_proveedor=? AND ISNULL(eliminado,0)=0;",
                (datos["id_proveedor_principal"],),
            )
            if existe is None:
                raise HTTPException(
                    status_code=400, detail="El proveedor principal indicado no existe."
                )

    elif entidad == "promociones":
        if "nombre" in datos:
            _exigir_unico(entidad, "nombre", datos["nombre"], registro_id)
        if "tipo" in datos and datos["tipo"] not in {"PORCENTAJE", "FIJO"}:
            raise HTTPException(
                status_code=400, detail="El tipo de promoción debe ser PORCENTAJE o FIJO."
            )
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
            _validar_porcentaje_promocion(
                datos.get("tipo", "PORCENTAJE"), datos.get("valor", 1.0)
            )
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
            datos["password_hash"] = legacy.hash_password(pwd)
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
                datos["password_hash"] = legacy.hash_password(pwd)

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


def _ultimo_id(entidad: str) -> int:
    """Recupera el id asignado tras el INSERT (SCOPE_IDENTITY no cruza conexiones)."""
    fila = _fetchone(
        f"SELECT ISNULL(MAX({ID_COLS[entidad]}),0) FROM {TABLAS[entidad]};", ()
    )
    if not fila or not fila[0]:
        raise HTTPException(
            status_code=500, detail="No se pudo obtener el id del registro creado."
        )
    return int(fila[0])


# ---------------------------------------------------------------------------
# Promociones: detalle regenerado en la misma transacción que la cabecera
# ---------------------------------------------------------------------------
def _detalle_desde_datos(datos: dict[str, Any]) -> dict[str, Any]:
    """Saca del body los campos que no son columnas de dbo.promocion."""
    return {campo: datos.pop(campo) for campo in PROMO_DETALLE_CAMPOS if campo in datos}


def _detalle_actual_promocion(cur: Any, id_promocion: int) -> dict[str, Any]:
    """Lee el detalle vigente para no perderlo en ediciones parciales."""
    cuenta = cur.execute(
        "SELECT COUNT(*) FROM dbo.promocion_detalle WHERE id_promocion=?;",
        (id_promocion,),
    ).fetchone()
    primera = cur.execute(
        "SELECT TOP 1 id_producto, cantidad_min FROM dbo.promocion_detalle "
        "WHERE id_promocion=? ORDER BY id_producto;",
        (id_promocion,),
    ).fetchone()
    return {
        "aplica_todos": bool(cuenta and cuenta[0] and int(cuenta[0]) > 1),
        "id_producto": primera[0] if primera else None,
        "cantidad_min": primera[1] if primera and primera[1] is not None else 1,
    }


def _validar_detalle_promocion(detalle: dict[str, Any]) -> None:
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
        ("DELETE FROM dbo.promocion_detalle WHERE id_promocion=?;", (id_promocion,))
    ]
    if bool(detalle.get("aplica_todos")):
        sentencias.append((
            "INSERT INTO dbo.promocion_detalle (id_promocion, id_producto, cantidad_min) "
            "SELECT ?, id_producto, ? FROM dbo.producto "
            "WHERE activo=1 AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
            (id_promocion, cantidad_min),
        ))
    else:
        sentencias.append((
            "INSERT INTO dbo.promocion_detalle (id_promocion, id_producto, cantidad_min) "
            "VALUES (?, ?, ?);",
            (id_promocion, int(detalle["id_producto"]), cantidad_min),
        ))
    return sentencias


def _crear_promocion(valores: dict[str, Any], detalle: dict[str, Any]) -> int:
    """Alta de promoción y de su detalle en una sola transacción."""
    _validar_porcentaje_promocion(valores.get("tipo"), valores.get("valor"))
    columnas = ", ".join(CAMPOS["promociones"][campo] for campo in valores)
    marcadores = ", ".join("?" for _ in valores)
    insert_sql = f"INSERT INTO dbo.promocion ({columnas}) VALUES ({marcadores});"

    def _run() -> int:
        with legacy.get_db_cursor(commit=True) as (_, cur):
            cur.execute(insert_sql, tuple(valores[c] for c in valores))
            cur.execute("SELECT ISNULL(MAX(id_promocion),0) FROM dbo.promocion;")
            fila = cur.fetchone()
            if not fila or not fila[0]:
                raise HTTPException(
                    status_code=500, detail="No se pudo obtener el id de la promoción creada."
                )
            nuevo_id = int(fila[0])
            for sql, params in _sentencias_detalle_promocion(nuevo_id, detalle):
                cur.execute(sql, params)
            return nuevo_id

    try:
        return legacy.run_db_operation("crear_promocion", _run)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        _traducir_error_db(exc)


def _editar_promocion(
    cur: Any, id_promocion: int, datos: dict[str, Any]
) -> None:
    """Con la cabecera bloqueada, conserva el detalle omitido en ediciones parciales."""
    cur.execute("SELECT tipo, valor FROM dbo.promocion WHERE id_promocion=?;", (id_promocion,))
    actual = cur.fetchone()
    if actual:
        _validar_porcentaje_promocion(
            datos.get("tipo", actual[0]), datos.get("valor", actual[1])
        )
    detalle = _detalle_actual_promocion(cur, id_promocion)
    detalle.update(_detalle_desde_datos(datos))
    _validar_detalle_promocion(detalle)
    asignaciones = [f"{CAMPOS['promociones'][campo]}=?" for campo in datos]
    asignaciones.append("actualizado_en=SYSDATETIME()")
    update_sql = (
        f"UPDATE dbo.promocion SET {', '.join(asignaciones)} WHERE id_promocion=?;"
    )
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
    _user: dict[str, Any] = Depends(require_catalogo_escritura),
) -> dict[str, Any]:
    """Crea un registro en el catálogo indicado."""
    _config(entidad)
    datos, avisos = _normalizar(entidad, _validar_payload(entidad, payload), crear=True)
    if entidad == "promociones":
        detalle = {"aplica_todos": False, "id_producto": None, "cantidad_min": 1}
        detalle.update(_detalle_desde_datos(datos))
        _validar_detalle_promocion(detalle)
        registro_id = _crear_promocion(_preparar_alta(entidad, datos), detalle)
    else:
        valores = _preparar_alta(entidad, datos)
        columnas = ", ".join(CAMPOS[entidad][campo] for campo in valores)
        marcadores = ", ".join("?" for _ in valores)
        sql = f"INSERT INTO {TABLAS[entidad]} ({columnas}) VALUES ({marcadores});"
        _execute(sql, tuple(valores[campo] for campo in valores))
        registro_id = _ultimo_id(entidad)
    respuesta: dict[str, Any] = {
        "ok": True,
        "entidad": entidad,
        "id": registro_id,
        "mensaje": f"Alta de {NOMBRES[entidad]} realizada correctamente.",
    }
    if avisos:
        respuesta["aviso"] = " ".join(avisos)
    return json_safe(respuesta)


@router.patch("/{entidad}/{id}")
def editar_registro(
    entidad: str,
    id: int,
    payload: dict[str, Any],
    _user: dict[str, Any] = Depends(require_catalogo_escritura),
) -> dict[str, Any]:
    """Edita los campos enviados de un registro activo del catálogo."""
    _config(entidad)
    if not payload:
        raise HTTPException(status_code=400, detail="No se enviaron campos para actualizar.")
    _exigir_no_modificar_dueno(entidad, id, _user)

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
        if entidad == "promociones":
            _editar_promocion(cur, id, datos)
        else:
            if not datos:
                raise HTTPException(status_code=400, detail="No hay campos válidos para actualizar.")
            asignaciones = [f"{CAMPOS[entidad][campo]}=?" for campo in datos]
            if entidad in ACTUALIZADO_EN:
                asignaciones.append("actualizado_en=SYSDATETIME()")
            # Cambiar la contraseña desde Catálogos también invalida los tokens
            # emitidos antes del cambio, igual que /api/auth/password-reset.
            if entidad == "empleados" and "password_hash" in datos:
                asignaciones.append("password_actualizada_en=SYSUTCDATETIME()")
            cur.execute(
                f"UPDATE {TABLAS[entidad]} SET {', '.join(asignaciones)} WHERE {ID_COLS[entidad]}=?;",
                (*(datos[campo] for campo in datos), id),
            )
        return avisos

    avisos = _modificar_registro(entidad, id, _editar)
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
    entidad: str,
    id: int,
    _user: dict[str, Any] = Depends(require_catalogo_escritura),
) -> dict[str, Any]:
    """Baja lógica: eliminado=1, id_estatus=2 y activo/activa=0 cuando aplica."""
    _config(entidad)
    _exigir_no_modificar_dueno(entidad, id, _user)
    _modificar_registro(entidad, id, lambda cur: cur.execute(BAJA_SQL[entidad], (id,)))
    return json_safe(
        {
            "ok": True,
            "entidad": entidad,
            "id": id,
            "mensaje": f"Baja de {NOMBRES[entidad]} realizada correctamente.",
        }
    )
