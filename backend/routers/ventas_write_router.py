"""Escritura de ventas y compras con validación de stock, precios y permisos."""

from __future__ import annotations

import logging
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any

import pyodbc
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import db, formatos, operaciones, tickets
from ..auth import require_any_permission, require_permission
from ..bootstrap import estado_granel
from ..errors import mensaje_bd_seguro
from ..permisos import PRECIO_LIBRE
from ..productos import insertar_producto
from ..utils import json_safe, ocultar_columnas, table_payload

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ventas_write"])

PRODUCTOS_CARRITO_SQL = """
    SELECT p.id_producto AS id, p.nombre, p.precio_venta, p.stock,
           p.precio_compra, p.costo_promedio,
           p.unidad_medida, p.codigo_barras, p.marca,
           CASE WHEN LOWER(LTRIM(RTRIM(p.unidad_medida)))='granel' THEN 1 ELSE 0 END AS es_granel
    FROM dbo.producto p
    WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
    ORDER BY p.nombre;
"""

# Promociones vigentes del producto.
# La vista ya filtra vigencia/activa; la segunda consulta es el fallback cuando la
# vista no existe en una instalación antigua.
VISTA_PROMOS_ACTIVAS_SQL = """
    SELECT id_promocion, promo_nombre, tipo, valor, cantidad_min
    FROM dbo.v_promos_activas_producto
    WHERE id_producto=? AND ? >= ISNULL(cantidad_min,1)
    ORDER BY cantidad_min DESC, id_promocion DESC;
"""

PROMOS_ACTIVAS_FALLBACK_SQL = """
    SELECT p.id_promocion, p.nombre AS promo_nombre, p.tipo, p.valor, pd.cantidad_min
    FROM dbo.promocion p
    INNER JOIN dbo.promocion_detalle pd ON pd.id_promocion = p.id_promocion
    WHERE pd.id_producto=?
      AND p.activa=1
      AND ISNULL(p.id_estatus,1)=1
      AND ISNULL(p.eliminado,0)=0
      AND CONVERT(date, GETDATE()) BETWEEN p.fecha_inicio AND p.fecha_fin
      AND ? >= ISNULL(pd.cantidad_min,1)
    ORDER BY pd.cantidad_min DESC, p.id_promocion DESC;
"""

_PROMO_VACIA: dict[str, Any] = {
    "id_promocion": None,
    "promo_nombre": "",
    "tipo": None,
    "valor": 0.0,
    "cantidad_min": 1,
    "descuento_aplicado": 0.0,
}

CLIENTES_OPCIONES_SQL = """
    SELECT id_cliente AS id, nombre
    FROM dbo.cliente
    WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
    ORDER BY nombre;
"""

PROVEEDORES_OPCIONES_SQL = """
    SELECT id_proveedor AS id, nombre
    FROM dbo.proveedor
    WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
    ORDER BY nombre;
"""


def _cantidad_entera(value: Any) -> int:
    """Convierte una cantidad a entero positivo; rechaza bool, decimales y no finitos."""
    if value is None or isinstance(value, bool):
        raise ValueError("La cantidad debe ser un entero positivo.")
    try:
        numero = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("La cantidad debe ser un entero positivo.")
    if not numero.is_finite() or numero != numero.to_integral_value() or numero <= 0:
        raise ValueError("La cantidad debe ser un entero positivo.")
    return int(numero)


def _importe_finito(value: Any) -> float:
    """Acepta sólo importes numéricos finitos; rechaza bool, NaN e infinito."""
    if value is None or isinstance(value, bool):
        raise ValueError("El importe no es válido.")
    try:
        numero = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("El importe no es válido.")
    if not numero.is_finite():
        raise ValueError("El importe no es válido.")
    return float(numero)


class DetalleVentaItem(BaseModel):
    """Partida de una venta."""

    id_producto: int
    cantidad: int
    precio: float
    id_promocion: int | None = None
    descuento_aplicado: float = 0.0

    @field_validator("cantidad", mode="before")
    @classmethod
    def _validar_cantidad(cls, value: Any) -> int:
        return _cantidad_entera(value)

    @field_validator("precio", mode="before")
    @classmethod
    def _validar_precio(cls, value: Any) -> float:
        return _importe_finito(value)


class VentaCreateRequest(BaseModel):
    """Cuerpo para registrar una venta."""

    id_cliente: int | None = None
    metodo_pago: str
    pago_recibido: float | None = None
    detalle: list[DetalleVentaItem]

    @field_validator("pago_recibido", mode="before")
    @classmethod
    def _validar_pago(cls, value: Any) -> float | None:
        return None if value is None else _importe_finito(value)


TIPOS_UNIDAD_COMPRA = frozenset(
    {
        "pieza",
        "caja",
        "bulto",
        "costal",
        "paquete",
        "docena",
        "cartón",
        "kilogramo",
        "litro",
        "otro",
    }
)
MAX_LONGITUD_FACTURA = 500


class DetalleCompraItem(BaseModel):
    """Partida de una compra."""

    id_producto: int
    cantidad: int
    costo: float
    tipo_unidad_compra: str = "pieza"

    @field_validator("cantidad", mode="before")
    @classmethod
    def _validar_cantidad(cls, value: Any) -> int:
        return _cantidad_entera(value)

    @field_validator("costo", mode="before")
    @classmethod
    def _validar_costo(cls, value: Any) -> float:
        return _importe_finito(value)

    @field_validator("tipo_unidad_compra")
    @classmethod
    def _validar_tipo_unidad(cls, value: str) -> str:
        tipo = str(value or "pieza").strip().lower() or "pieza"
        if tipo not in TIPOS_UNIDAD_COMPRA:
            raise ValueError("El tipo de unidad de compra no es válido.")
        return tipo


class CompraCreateRequest(BaseModel):
    """Cuerpo para registrar una compra."""

    id_proveedor: int
    numero_factura: str | None = Field(default=None, max_length=MAX_LONGITUD_FACTURA)
    detalle: list[DetalleCompraItem]


def _error_sql(exc: Exception, operacion: str) -> HTTPException:
    """Convierte un error de base de datos en una respuesta sin detalles internos."""
    logger.exception("Fallo de base de datos al %s", operacion)
    mensaje = mensaje_bd_seguro(exc, operacion)
    conflicto = not mensaje.startswith("No se pudo")
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT
        if conflicto
        else status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=mensaje,
    )


def _decimal_finito(valor: Any, campo: str) -> Decimal:
    """Convierte a Decimal rechazando nulos, booleanos, NaN e infinitos."""
    if valor is None or isinstance(valor, bool):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"{campo} no es válido."
        )
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, ValueError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"{campo} no es válido."
        )
    if not numero.is_finite():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"{campo} no es válido."
        )
    return numero


def _exigir_granel_migrado(unidad_medida: str | None) -> None:
    """No cotiza granel mientras la migración de kilos a gramos esté pendiente."""
    if formatos.is_granel_unit(unidad_medida) and estado_granel().get("pendiente"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Hay una migración de granel pendiente. Convierte las cantidades a gramos "
                "antes de vender o comprar productos a granel."
            ),
        )


def _precio_db(precio_ui: Any, unidad_medida: str | None) -> Decimal:
    """Convierte $/kg o $/pieza de la UI al precio unitario de la BD (6 decimales)."""
    _exigir_granel_migrado(unidad_medida)
    valor = _decimal_finito(precio_ui, "El precio")
    if valor <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="El precio debe ser mayor a 0."
        )
    en_db = valor / Decimal(1000) if formatos.is_granel_unit(unidad_medida) else valor
    en_db = en_db.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    if en_db <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El precio es demasiado pequeño para representarlo en la base de datos.",
        )
    return en_db


def _catalogo_ui(precio_db: Any, unidad_medida: str | None) -> Decimal:
    """Convierte el precio de catálogo a las unidades que captura la UI.

    En granel el esquema histórico guarda $/gramo (p. ej. 0.08), pero algunas
    instalaciones y los datos de prueba usan directamente $/kg (80). Un valor
    menor a 1 se interpreta como $/gramo; uno mayor o igual a 1, como $/kg.
    """
    _exigir_granel_migrado(unidad_medida)
    valor = _decimal_finito(precio_db, "El precio de catálogo")
    if formatos.is_granel_unit(unidad_medida) and valor < Decimal(1):
        return valor * Decimal(1000)
    return valor


def _producto_para_operacion(
    cur: Any, id_producto: int, error_status: int
) -> tuple[Decimal, str, int]:
    cur.execute(
        "SELECT precio_venta, unidad_medida, stock FROM dbo.producto p WITH (UPDLOCK, HOLDLOCK) "
        "WHERE p.id_producto=? AND p.activo=1 AND ISNULL(p.id_estatus,1)=1 "
        "AND ISNULL(p.eliminado,0)=0;",
        (id_producto,),
    )
    row = cur.fetchone()
    if not row:
        raise HTTPException(
            status_code=error_status,
            detail=f"Producto no encontrado o inactivo: {id_producto}",
        )
    return _decimal_finito(row[0], "El precio de catálogo"), str(row[1] or "pieza"), int(row[2])


def _mejor_promocion(
    cur: Any,
    id_producto: int,
    cantidad: int,
    precio_ui: Decimal,
    unidad_medida: str | None,
) -> dict[str, Any] | None:
    """Devuelve la promoción activa con mayor descuento, usando la conexión de la operación."""
    if id_producto <= 0 or cantidad <= 0:
        return None
    try:
        cur.execute(VISTA_PROMOS_ACTIVAS_SQL, (id_producto, cantidad))
        rows = cur.fetchall()
        cols = [str(col[0]).strip().lower() for col in (cur.description or [])]
    except pyodbc.ProgrammingError:
        try:
            cur.execute(PROMOS_ACTIVAS_FALLBACK_SQL, (id_producto, cantidad))
            rows = cur.fetchall()
            cols = [str(col[0]).strip().lower() for col in (cur.description or [])]
        except Exception as exc:
            logger.exception("No se pudieron consultar promociones activas")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="No se pudieron consultar las promociones activas; no se guardó la operación.",
            ) from exc

    if not rows:
        return None

    subtotal = operaciones.base_linea(cantidad, unidad_medida, precio_ui)
    mejor: dict[str, Any] | None = None
    mejor_desc = Decimal(0)
    for row in rows:
        rec = {cols[i]: row[i] for i in range(len(cols))}
        tipo = str(rec.get("tipo") or "").strip().upper()
        valor = _decimal_finito(rec.get("valor"), "El valor de la promoción")
        if subtotal <= 0 or valor <= 0:
            descuento = Decimal(0)
        elif tipo == "PORCENTAJE":
            # Una promoción mal capturada (>100 %) no debe regalar la venta.
            descuento = min(
                (subtotal * valor / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                subtotal,
            )
        elif tipo == "FIJO":
            descuento = min(valor, subtotal).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            continue
        if descuento > mejor_desc:
            mejor_desc = descuento
            mejor = {
                "id_promocion": formatos.safe_int(rec.get("id_promocion")) or None,
                "promo_nombre": str(rec.get("promo_nombre") or "").strip(),
                "tipo": tipo,
                "valor": valor,
                "cantidad_min": formatos.safe_int(rec.get("cantidad_min"), 1),
                "descuento_aplicado": descuento,
            }
    return mejor if mejor_desc > 0 else None


def _dato_promocion(promo: dict[str, Any] | None) -> dict[str, Any]:
    """Forma estable de respuesta (null-object) para el carrito y el endpoint."""
    if promo is None:
        return dict(_PROMO_VACIA)
    return {
        "id_promocion": promo.get("id_promocion"),
        "promo_nombre": promo.get("promo_nombre") or "",
        "tipo": promo.get("tipo"),
        "valor": formatos.safe_float(promo.get("valor")),
        "cantidad_min": formatos.safe_int(promo.get("cantidad_min"), 1),
        "descuento_aplicado": formatos.safe_float(promo.get("descuento_aplicado")),
    }


@router.get("/api/ventas/productos-para-carrito")
def productos_para_carrito(
    _user: Annotated[
        dict[str, Any],
        Depends(
            require_any_permission("puede_ver_ventas", "puede_crear_ventas", "puede_crear_compras")
        ),
    ],
) -> dict[str, Any]:
    """Productos activos para el carrito de ventas o la captura de compras."""
    try:
        cols, rows = db.fetchall(PRODUCTOS_CARRITO_SQL)
    except Exception as exc:
        raise _error_sql(exc, "listar los productos") from exc
    tabla = table_payload(cols, rows)
    if str(_user.get("rol", "")).upper() != "DUENO":
        # El costo sólo se usa para sugerir el precio de compra; los cajeros no
        # deben recibirlo aunque el endpoint alimente también el carrito de ventas.
        tabla = ocultar_columnas(tabla, {"precio_compra", "costo_promedio"})
    return tabla


@router.get("/api/ventas/promociones-activas")
def promociones_activas(
    id_producto: int,
    cantidad: int,
    _user: Annotated[
        dict[str, Any], Depends(require_any_permission("puede_ver_ventas", "puede_crear_ventas"))
    ],
    precio: float | None = None,
    unidad: str | None = None,
) -> dict[str, Any]:
    """Mejor promo vigente para un producto y una cantidad (captura del usuario).

    ``precio`` se expresa en unidades de UI ($/kg en granel, $/pieza en el
    resto). Si no se envía, se toma del catálogo para que el servidor siga
    siendo la fuente autoritativa.
    """
    if cantidad <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="La cantidad debe ser mayor a 0."
        )

    with db.sql_cursor() as cur:
        precio_db, unidad_db, _ = _producto_para_operacion(
            cur, id_producto, status.HTTP_404_NOT_FOUND
        )
        unidad_final = str(unidad).strip() if unidad else unidad_db
        if precio is None:
            precio_final = _catalogo_ui(precio_db, unidad_final)
        else:
            precio_final = _decimal_finito(precio, "El precio")
            if precio_final <= 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="El precio debe ser mayor a 0."
                )

        promo = _mejor_promocion(cur, id_producto, cantidad, precio_final, unidad_final)
        respuesta = _dato_promocion(promo)
        respuesta["hay_promocion"] = promo is not None
        return respuesta


@router.get("/api/clientes/opciones")
def clientes_opciones(
    _user: Annotated[
        dict[str, Any], Depends(require_any_permission("puede_ver_ventas", "puede_crear_ventas"))
    ],
) -> dict[str, Any]:
    """Clientes activos para el selector de ventas."""
    try:
        cols, rows = db.fetchall(CLIENTES_OPCIONES_SQL)
    except Exception as exc:
        raise _error_sql(exc, "listar los clientes") from exc
    return table_payload(cols, rows)


@router.get("/api/compras/proveedores-opciones")
def proveedores_opciones(
    _user: Annotated[dict[str, Any], Depends(require_permission("puede_crear_compras"))],
) -> dict[str, Any]:
    """Proveedores activos para el selector de compras."""
    try:
        cols, rows = db.fetchall(PROVEEDORES_OPCIONES_SQL)
    except Exception as exc:
        raise _error_sql(exc, "listar los proveedores") from exc
    return table_payload(cols, rows)


METODOS_PAGO = frozenset({"EFECTIVO", "TARJETA", "TRANSFERENCIA"})


@router.post("/api/ventas")
def crear_venta(
    request: VentaCreateRequest,
    user: Annotated[dict[str, Any], Depends(require_permission("puede_crear_ventas"))],
) -> dict[str, Any]:
    """Valida el carrito y el pago; guarda venta y pago en una sola transacción."""
    if not request.detalle:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Agrega productos a la venta."
        )

    metodo = str(request.metodo_pago or "").strip().upper()
    if metodo not in METODOS_PAGO:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Método de pago no válido: {request.metodo_pago!r}.",
        )

    pago_ingresado: Decimal | None = None
    if request.pago_recibido is not None:
        pago_ingresado = _decimal_finito(request.pago_recibido, "El pago recibido")
        if pago_ingresado < 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El pago recibido no puede ser negativo.",
            )
    if metodo == "EFECTIVO" and pago_ingresado is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="El pago en efectivo es obligatorio."
        )

    rol = str(user.get("rol") or "").strip().upper()
    puede_editar_precio = rol in PRECIO_LIBRE

    # Agrupa por producto: stock y promoción se evalúan sobre el total, no por partida.
    agrupado: dict[int, dict[str, Any]] = {}
    for item in request.detalle:
        if item.id_producto <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="id_producto no válido."
            )
        precio_ui = _decimal_finito(item.precio, "El precio")
        if precio_ui <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="El precio debe ser mayor a 0."
            )
        actual = agrupado.get(item.id_producto)
        if actual is None:
            agrupado[item.id_producto] = {"cantidad": item.cantidad, "precio_ui": precio_ui}
        else:
            if abs(actual["precio_ui"] - precio_ui) > Decimal("0.000001"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El producto {item.id_producto} viene con precios distintos en la misma venta.",
                )
            actual["cantidad"] += item.cantidad

    try:
        with db.sql_cursor(commit=True) as cur:
            total = Decimal(0)
            detalle_sql: list[dict[str, Any]] = []

            for id_producto in sorted(agrupado):
                datos = agrupado[id_producto]
                precio_catalogo_db, unidad_medida, stock_db = _producto_para_operacion(
                    cur, id_producto, status.HTTP_400_BAD_REQUEST
                )
                precio_catalogo_ui = _catalogo_ui(precio_catalogo_db, unidad_medida)
                precio_ui = datos["precio_ui"]
                if (
                    abs(precio_ui - precio_catalogo_ui) > Decimal("0.000001")
                    and not puede_editar_precio
                ):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=(
                            f"El precio del producto {id_producto} difiere del catálogo y tu rol "
                            "no puede modificarlo."
                        ),
                    )

                cantidad = int(datos["cantidad"])
                if cantidad > stock_db:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=(
                            f"Cantidad insuficiente en inventario para el producto {id_producto}. "
                            f"Stock: {stock_db}, intentas vender: {cantidad}"
                        ),
                    )

                promo = _mejor_promocion(cur, id_producto, cantidad, precio_ui, unidad_medida)
                descuento = promo["descuento_aplicado"] if promo else Decimal(0)
                total += operaciones.total_linea(cantidad, unidad_medida, precio_ui, descuento)
                detalle_sql.append(
                    {
                        "id_producto": id_producto,
                        "cantidad": cantidad,
                        "precio": float(_precio_db(precio_ui, unidad_medida)),
                        "id_promocion": promo.get("id_promocion") if promo else None,
                        "descuento_aplicado": float(descuento),
                    }
                )

            total = total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            es_efectivo = metodo == "EFECTIVO"
            if es_efectivo and pago_ingresado is not None and pago_ingresado < total:
                faltan = total - pago_ingresado
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "El pago recibido ($"
                        + format(pago_ingresado, ".2f")
                        + ") es menor al total ($"
                        + format(total, ".2f")
                        + "). Faltan: $"
                        + format(faltan, ".2f")
                    ),
                )
            pago_final = pago_ingresado if es_efectivo else total
            if pago_final is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="El pago recibido no es válido."
                )
            cambio = (pago_final - total) if es_efectivo else Decimal(0)
            if cambio < 0:
                cambio = Decimal(0)
            pago_final = pago_final.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            cambio = cambio.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            id_cliente = request.id_cliente
            if id_cliente is not None and id_cliente <= 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="id_cliente no válido."
                )
            if id_cliente is None:
                cur.execute(
                    "SELECT TOP 1 id_cliente FROM dbo.cliente "
                    "WHERE nombre IN ('Público general','Publico general') "
                    "AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 "
                    "ORDER BY id_cliente;"
                )
                row_cliente = cur.fetchone()
                id_cliente = int(row_cliente[0]) if row_cliente else None
            else:
                cur.execute(
                    "SELECT TOP 1 id_cliente FROM dbo.cliente "
                    "WHERE id_cliente=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
                    (id_cliente,),
                )
                row_cliente = cur.fetchone()
                id_cliente = int(row_cliente[0]) if row_cliente else None
            if id_cliente is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cliente no encontrado o inactivo.",
                )

            id_venta = operaciones.guardar_venta(
                cur,
                empleado=user["id_empleado"],
                cliente=id_cliente,
                metodo=metodo,
                detalle=detalle_sql,
                pago=pago_final,
                cambio=cambio,
            )
            return {
                "ok": True,
                "id_venta": id_venta,
                "total": float(total),
                "pago_recibido": float(pago_final),
                "cambio": float(cambio),
            }
    except HTTPException:
        raise
    except Exception as exc:
        raise _error_sql(exc, "guardar la venta") from exc


@router.get("/api/ventas/{id_venta}/ticket")
def ticket_venta(
    id_venta: int, user: Annotated[dict[str, Any], Depends(require_permission("puede_ver_ventas"))]
) -> dict[str, str]:
    """Genera el HTML del ticket de una venta con el logo servido por la app."""
    try:
        html = tickets.build_sale_ticket_html(id_venta, user["nombre"])
    except tickets.VentaNoEncontrada as exc:
        raise HTTPException(status_code=404, detail="Venta no encontrada.") from exc
    return {"html": html}


@router.post("/api/compras")
def crear_compra(
    request: CompraCreateRequest,
    user: Annotated[dict[str, Any], Depends(require_permission("puede_crear_compras"))],
) -> dict[str, Any]:
    """Valida el carrito y guarda la compra con sus partidas en una transacción."""
    if not request.detalle:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Agrega productos a la compra."
        )

    try:
        with db.sql_cursor(commit=True) as cur:
            cur.execute(
                "SELECT TOP 1 id_proveedor FROM dbo.proveedor "
                "WHERE id_proveedor=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
                (request.id_proveedor,),
            )
            row_proveedor = cur.fetchone()
            if row_proveedor is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Proveedor no encontrado: {request.id_proveedor}",
                )

            total = Decimal(0)
            detalle: list[dict[str, Any]] = []
            for item in sorted(request.detalle, key=lambda partida: partida.id_producto):
                if item.id_producto <= 0:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST, detail="id_producto no válido."
                    )
                costo_ui = _decimal_finito(item.costo, "El costo")
                if costo_ui <= 0:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"El costo debe ser mayor a 0 para el producto {item.id_producto}",
                    )
                _, unidad_medida, _ = _producto_para_operacion(
                    cur, item.id_producto, status.HTTP_400_BAD_REQUEST
                )
                costo_db = _precio_db(costo_ui, unidad_medida)
                cantidad = int(item.cantidad)
                total += operaciones.total_linea(cantidad, unidad_medida, costo_ui, Decimal(0))
                tipo_unidad = str(item.tipo_unidad_compra or "pieza").strip() or "pieza"
                detalle.append(
                    {
                        "id_producto": item.id_producto,
                        "cantidad": cantidad,
                        "costo": float(costo_db),
                        "tipo_unidad_compra": tipo_unidad,
                    }
                )

            total = total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            numero_factura = str(request.numero_factura or "").strip() or None
            id_compra, total_sql = operaciones.guardar_compra(
                cur,
                proveedor=request.id_proveedor,
                empleado=user["id_empleado"],
                detalle=detalle,
                factura=numero_factura,
            )
            if total_sql != total:
                raise RuntimeError("El total de la compra no coincide con sus partidas.")
            return {
                "ok": True,
                "id_compra": id_compra,
                "total": float(total),
            }
    except HTTPException:
        raise
    except Exception as exc:
        raise _error_sql(exc, "guardar la compra") from exc


# ---------------------------------------------------------------------------
# Alta rápida desde el escáner de ventas.
# ---------------------------------------------------------------------------
CATEGORIA_GENERAL_SQL = """
    SELECT TOP 1 id_categoria, nombre FROM dbo.categoria
    WHERE nombre='General' ORDER BY id_categoria;
"""
AUTO_CATEGORIA_GENERAL_SQL = (
    "IF NOT EXISTS (SELECT 1 FROM dbo.categoria WHERE nombre='General') "
    "INSERT INTO dbo.categoria(nombre) VALUES('General');"
)

UNIDADES_RAPIDAS = frozenset({"pieza", "granel"})


class ProductoRapidoRequest(BaseModel):
    """Cuerpo de POST /api/ventas/productos-rapidos (alta desde código de barras)."""

    model_config = ConfigDict(extra="forbid")

    nombre: str = Field(min_length=1, max_length=200)
    codigo_barras: str = Field(min_length=1, max_length=50)
    marca: str | None = Field(default=None, max_length=100)
    id_categoria: int | None = None
    unidad_medida: str = "pieza"
    precio_compra: float = Field(default=0.0, ge=0)
    precio_venta: float = Field(gt=0)
    stock: int = Field(default=1, ge=0)


def _categoria_para_producto_rapido(id_categoria: int | None) -> int:
    """Usa la categoría indicada o, como el legado, crea/usa 'General'."""
    if id_categoria is not None and id_categoria > 0:
        try:
            fila = db.fetchone(
                "SELECT TOP 1 id_categoria FROM dbo.categoria "
                "WHERE id_categoria=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
                (id_categoria,),
            )
        except Exception as exc:
            raise _error_sql(exc, "validar la categoría") from exc
        if fila:
            return formatos.safe_int(fila[0])
    try:
        db.execute(AUTO_CATEGORIA_GENERAL_SQL)
        fila = db.fetchone(CATEGORIA_GENERAL_SQL)
    except Exception as exc:
        raise _error_sql(exc, "obtener la categoría General") from exc
    if not fila:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No se pudo crear o localizar la categoría 'General'.",
        )
    return formatos.safe_int(fila[0])


@router.post("/api/ventas/productos-rapidos")
def crear_producto_rapido(
    request: ProductoRapidoRequest,
    user: Annotated[dict[str, Any], Depends(require_permission("puede_crear_ventas"))],
) -> dict[str, Any]:
    """Da de alta un producto escaneado y lo devuelve listo para el carrito.

    Crear un producto con precio libre es equivalente a editar el precio de
    catálogo; por eso se limita a los mismos roles que pueden modificarlo.
    """
    rol = str(user.get("rol") or "").strip().upper()
    if rol not in PRECIO_LIBRE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sólo el DUENO o un SUPERVISOR puede dar de alta productos con precio libre.",
        )
    nombre = request.nombre.strip()
    codigo = request.codigo_barras.strip()
    if not nombre:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Escribe el nombre del producto.",
        )
    if not codigo:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Falta el código de barras del producto.",
        )
    unidad = str(request.unidad_medida or "").strip().lower() or "pieza"
    if unidad not in UNIDADES_RAPIDAS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La unidad de medida debe ser 'pieza' o 'granel'.",
        )
    precio_venta = formatos.safe_float(request.precio_venta)
    if precio_venta <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El precio de venta debe ser mayor a 0.",
        )

    try:
        existente = db.fetchone(
            "SELECT TOP 1 nombre FROM dbo.producto "
            "WHERE codigo_barras=? AND ISNULL(eliminado,0)=0;",
            (codigo,),
        )
    except Exception as exc:
        raise _error_sql(exc, "validar el código de barras") from exc
    if existente:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"El código '{codigo}' ya pertenece a '{existente[0]}'.",
        )

    id_categoria = _categoria_para_producto_rapido(request.id_categoria)
    valores: dict[str, Any] = {
        "nombre": nombre,
        "codigo_barras": codigo,
        "marca": (request.marca or "").strip() or None,
        "id_categoria": id_categoria,
        "unidad_medida": unidad,
        "precio_compra": formatos.safe_float(request.precio_compra),
        "precio_venta": precio_venta,
        "stock": formatos.safe_int(request.stock),
    }
    try:
        nuevo_id = insertar_producto(valores)
    except HTTPException:
        raise
    except Exception as exc:
        raise _error_sql(exc, "guardar el producto") from exc
    if nuevo_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No se pudo obtener el id del producto creado.",
        )

    return json_safe(
        {
            "ok": True,
            "id": nuevo_id,
            "id_producto": nuevo_id,
            "nombre": nombre,
            "precio_venta": precio_venta,
            "stock": valores["stock"],
            "unidad_medida": unidad,
            "codigo_barras": codigo,
            "marca": valores["marca"] or "",
            "es_granel": 1 if unidad == "granel" else 0,
        }
    )
