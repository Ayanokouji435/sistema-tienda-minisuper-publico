"""Escritura de ventas y compras con validación de stock, precios y permisos."""

from __future__ import annotations

import logging
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, SecretStr, field_validator

from .. import carritos, cobros, db, fechas, formatos, lotes, operaciones, ordenes, tickets, turnos, sql_comun
from ..auth import Administrador, require_any_permission, require_permission
from ..autorizaciones import Descuento, autorizar, confirmar_dueno
from .. import fidelidad
from ..bootstrap import estado_granel
from ..errors import mensaje_bd_seguro
from ..permisos import PRECIO_LIBRE
from ..productos import categoria_general, insertar_producto
from ..promociones import mejor_promocion
from ..utils import numero_finito, json_safe, ocultar_columnas, table_payload

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ventas_write"])

PRODUCTOS_CARRITO_SQL = f"""
    SELECT p.id_producto AS id, p.nombre, p.precio_venta,
           CASE WHEN p.stock > salidas.cantidad THEN p.stock - salidas.cantidad ELSE 0 END AS stock,
           p.precio_compra, p.costo_promedio,
           p.unidad_medida, p.codigo_barras, p.marca,
           CASE WHEN LOWER(LTRIM(RTRIM(p.unidad_medida)))='granel' THEN 1 ELSE 0 END AS es_granel
    FROM dbo.producto p
    LEFT JOIN ({lotes.RESERVAS_SQL}) r ON r.id_producto=p.id_producto
    CROSS APPLY (SELECT ISNULL(r.reservado,0) + ISNULL((SELECT SUM(l.saldo) FROM dbo.lote_producto l
                 WHERE l.id_producto=p.id_producto AND l.caducidad<?),0) AS cantidad) salidas
    WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0 AND p.activo=1
    ORDER BY p.nombre;
"""

_PROMO_VACIA: dict[str, Any] = {
    "id_promocion": None,
    "promo_nombre": "",
    "tipo": None,
    "valor": 0.0,
    "cantidad_min": 1,
    "descuento_aplicado": 0.0,
}

def _cantidad_entera(value: Any) -> int:
    mensaje = "La cantidad debe ser un entero positivo."
    numero = numero_finito(value, mensaje)
    if numero != numero.to_integral_value() or numero <= 0:
        raise ValueError(mensaje)
    return int(numero)


def _importe_finito(value: Any) -> float:
    return float(numero_finito(value, "El importe no es válido."))


CantidadEntera = Annotated[int, BeforeValidator(_cantidad_entera)]
ImporteFinito = Annotated[float, BeforeValidator(_importe_finito)]


class DetalleVentaItem(BaseModel):
    """Partida de una venta."""

    id_producto: int
    cantidad: CantidadEntera
    precio: ImporteFinito
    id_promocion: int | None = None
    descuento_aplicado: float = 0.0

class VentaCreateRequest(BaseModel):
    """Cuerpo para registrar una venta."""

    id_cliente: int | None = None
    metodo_pago: str
    pago_recibido: float | None = None
    total_esperado: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    efectivo_mixto: Decimal = Field(default=Decimal(0), ge=0, max_digits=12, decimal_places=2)
    efectivo_separado: bool = Field(default=False, strict=True)
    carrito: carritos.Referencia | None = None
    autorizacion: Descuento | None = None
    puntos: int = Field(default=0, ge=0, le=999999999999, strict=True)
    referencia_pago: str = Field(default="", max_length=64)
    pago_verificado: bool = Field(default=False, strict=True)
    version_cobros: str = Field(default="", max_length=32)
    intento_point: UUID | None = None
    intento_caja: UUID | None = None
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
    cantidad: CantidadEntera
    costo: ImporteFinito
    tipo_unidad_compra: str = "pieza"
    piezas_por_unidad: int = Field(default=1, ge=1, le=99999, strict=True)
    lote: str = Field(default="", max_length=60)
    caducidad: date | None = None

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
    a_credito: bool = Field(default=False, strict=True)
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
    try:
        return numero_finito(valor, f"{campo} no es válido.")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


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


def _mejor_promocion(cur, id_producto, cantidad, precio_ui, unidad_medida):
    try:
        return mejor_promocion(cur, id_producto, cantidad, precio_ui, unidad_medida)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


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
        cols, rows = db.fetchall(PRODUCTOS_CARRITO_SQL, (fechas.get_cdmx_now_naive().date(),))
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
        unidad_final = unidad_db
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
        cols, rows = db.fetchall(sql_comun.CLIENTES)
    except Exception as exc:
        raise _error_sql(exc, "listar los clientes") from exc
    return table_payload(cols, rows)


@router.get("/api/compras/proveedores-opciones")
def proveedores_opciones(
    _user: Annotated[dict[str, Any], Depends(require_permission("puede_crear_compras"))],
) -> dict[str, Any]:
    """Proveedores activos para el selector de compras."""
    try:
        cols, rows = db.fetchall(sql_comun.PROVEEDORES)
    except Exception as exc:
        raise _error_sql(exc, "listar los proveedores") from exc
    return table_payload(cols, rows)


METODOS_PAGO = frozenset({"EFECTIVO", "TARJETA", "TRANSFERENCIA", "CREDITO"})


@router.get("/api/ventas/monedero/{cliente}")
def monedero(cliente: int, user: Annotated[dict, Depends(require_permission("puede_crear_ventas"))]):
    fila = db.fetchone("SELECT porcentaje,saldo FROM dbo.v_monedero WHERE id_cliente=?", (cliente,))
    return {"saldo": fila[1], "porcentaje": float(fila[0])} if fila else {"saldo": 0, "porcentaje": 0}


@router.get("/api/ventas/cobros")
def opciones_cobro(
    response: Response,
    _user: Annotated[dict[str, Any], Depends(require_permission("puede_crear_ventas"))],
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    with db.sql_cursor() as cur:
        datos = cobros.leer(cur)
        previo = turnos.ultimo(cur, _user["id_empleado"])
    return {**cobros.para_caja(datos), "turno_cerrado": bool(previo and previo.cierre)}


Cajero = Annotated[dict[str, Any], Depends(require_permission("puede_crear_ventas"))]


@router.get("/api/ventas/suspendidas")
def suspendidas(user: Cajero):
    return carritos.listar(user["id_empleado"])


@router.post("/api/ventas/suspendidas")
def suspender(datos: carritos.Borrador, user: Cajero):
    return carritos.guardar(datos, user["id_empleado"])


@router.post("/api/ventas/suspendidas/descartar")
def descartar(datos: carritos.Referencia, user: Cajero):
    with db.sql_cursor(commit=True) as cur:
        carritos.finalizar(cur, user["id_empleado"], datos, "DESCARTADO")
    return {"ok": True}


@router.get("/api/ventas/reembolsos/pendientes")
def reembolsos_pendientes(user: Administrador, response: Response):
    response.headers["Cache-Control"] = "no-store"
    columnas, filas = db.fetchall(
        "SELECT id_venta,proveedor,efectivo,electronico,id_turno FROM dbo.reembolso_proveedor "
        "WHERE estado='PENDIENTE' ORDER BY creado"
    )
    return json_safe(db.filas_como_dict(columnas, filas))


@router.get("/api/ventas/cobros/pendientes")
def pendientes(user: Cajero, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return ordenes.pendientes(user)


@router.get("/api/ventas/cobros/recientes")
def cobros_recientes(user: Cajero, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return ordenes.recientes(user)


@router.post("/api/ventas/cobros/automaticos")
def iniciar_cobro(request: VentaCreateRequest, user: Cajero):
    venta = _procesar_venta(request, user, cotizar=True)
    return ordenes.iniciar(user["id_empleado"], venta)


@router.get("/api/ventas/intentos/{intento}")
def consultar_intento(intento: UUID, user: Cajero, response: Response):
    """Recupera el resultado de un envío sin repetir la venta ni llamar al proveedor."""
    response.headers["Cache-Control"] = "no-store"
    fila = db.fetchone(
        "SELECT i.orden,i.carrito,o.estado,COALESCE(i.id_venta,o.id_venta) id_venta,"
        "v.total,v.cambio,v.metodo_pago FROM dbo.intento_caja i "
        "LEFT JOIN dbo.orden_cobro o ON o.orden=i.orden "
        "LEFT JOIN dbo.venta v ON v.id_venta=COALESCE(i.id_venta,o.id_venta) "
        "WHERE i.intento=? AND i.empleado=?", (str(intento), user["id_empleado"]),
    )
    if not fila:
        return None
    orden, carrito, estado, venta, total, cambio, metodo = fila
    return {"estado": estado or "REGISTRADA", "orden": orden, "suspendida": bool(carrito),
            "id_venta": venta, "total": float(total) if total is not None else None,
            "cambio": float(cambio) if metodo == "EFECTIVO" and cambio is not None else None}


class AclaracionPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(exclude=True)
    folio: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{2,63}$")
    sin_cargo: bool = Field(strict=True)


@router.post("/api/ventas/cobros/{orden}/aclarar-point")
def aclarar_point(orden: str, solicitud: AclaracionPoint, user: Administrador):
    if not solicitud.sin_cargo or len(orden) != 32 or not orden.isalnum():
        raise HTTPException(422, "Confirma con Mercado Pago que la orden no se creó y no hubo cargo.")
    confirmar_dueno(user, solicitud.password, "aclaracion_point")
    with db.sql_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE dbo.orden_cobro SET estado='VENCIDA' WHERE orden=? AND estado='PENDIENTE' "
            "AND terminal_point IS NOT NULL AND solicitud=? AND creada<=DATEADD(minute,-30,SYSUTCDATETIME())",
            orden, "LOCAL-" + orden,
        )
        if cur.rowcount != 1:
            raise HTTPException(409, "Solo se puede aclarar un intento sin ID de Point tras 30 minutos. Actualiza Ventas.")
        carritos.resolver_orden(cur, orden)
        cur.execute(
            "INSERT dbo.auth_auditoria(usuario,accion,exito,ip,detalle,fecha) "
            "VALUES (?,'aclaracion_point',1,'local',?,SYSUTCDATETIME())",
            user["usuario"], f"Orden {orden} sin cargo. Aclaración {solicitud.folio}",
        )
    return {"estado": "VENCIDA"}


@router.post("/api/ventas/cobros/{orden}/verificar")
def verificar_cobro(orden: str, user: Cajero, mostrar_qr: bool = False, id_point: str | None = None):
    if len(orden) != 32 or not orden.isalnum():
        raise HTTPException(404, "Cobro no encontrado.")
    return ordenes.verificar(orden, user, mostrar_qr, recuperar=id_point)


@router.post("/api/ventas")
def crear_venta(
    request: VentaCreateRequest,
    user: Annotated[dict[str, Any], Depends(require_permission("puede_crear_ventas"))],
) -> dict[str, Any]:
    """Valida el carrito y el pago; guarda venta y pago en una sola transacción."""
    return _procesar_venta(request, user)


def _procesar_venta(request, user, *, cotizar=False):
    if request.intento_caja and request.intento_point and request.intento_caja != request.intento_point:
        raise HTTPException(422, "Los identificadores del intento no coinciden.")
    intento = request.intento_caja or request.intento_point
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

    efectivo = request.efectivo_mixto
    credito = metodo == "CREDITO"
    if credito and (not request.id_cliente or request.total_esperado is None or cotizar or efectivo
                    or request.pago_recibido is not None or request.pago_verificado or request.referencia_pago):
        raise HTTPException(422, "El fiado requiere un cliente con crédito y el total completo sin pago inicial.")
    if efectivo and (
        metodo == "EFECTIVO" or not request.efectivo_separado or request.pago_recibido is not None
    ):
        raise HTTPException(422, "Cuenta y separa el efectivo exacto antes de cobrar el resto.")
    if cotizar and (metodo == "EFECTIVO" or request.total_esperado is None):
        raise HTTPException(422, "Se requiere el importe de un cobro electrónico.")
    if not cotizar and metodo in ("TARJETA", "TRANSFERENCIA") and (
        not request.pago_verificado
        or request.total_esperado is None
        or not request.referencia_pago.strip()
    ):
        raise HTTPException(422, "Verifica el importe recibido e ingresa el folio del cobro.")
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
    if request.puntos and not puede_editar_precio:
        raise HTTPException(403, "Solo el dueño o un supervisor puede canjear puntos.")
    if request.puntos and (metodo != "EFECTIVO" or not request.id_cliente or request.total_esperado is None):
        raise HTTPException(422, "Para canjear puntos selecciona al cliente y el pago en efectivo.")
    supervisor = None
    if request.autorizacion and not puede_editar_precio:
        supervisor = autorizar(request.autorizacion, user["id_empleado"])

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
            turnos.turno_venta(cur, user["id_empleado"])
            carritos.comprobar_intento(cur, intento)

            for id_producto in sorted(agrupado):
                datos = agrupado[id_producto]
                precio_catalogo_db, unidad_medida, stock_db = _producto_para_operacion(
                    cur, id_producto, status.HTTP_400_BAD_REQUEST
                )
                precio_catalogo_ui = _catalogo_ui(precio_catalogo_db, unidad_medida)
                precio_ui = datos["precio_ui"]
                modificado = precio_ui != precio_catalogo_ui
                if modificado and not puede_editar_precio and (not supervisor or precio_ui > precio_catalogo_ui):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=(
                            f"El precio del producto {id_producto} difiere del catálogo y tu rol "
                            "no puede modificarlo."
                        ),
                    )

                cantidad = int(datos["cantidad"])
                stock_db = lotes.disponible(cur, id_producto, stock_db)
                if cantidad > stock_db:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=(
                            f"Cantidad disponible insuficiente para el producto {id_producto}. Revisa los lotes y cobros pendientes. "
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
                        **({"unidad_medida": unidad_medida} if cotizar else {}),
                        "id_promocion": promo.get("id_promocion") if promo else None,
                        "descuento_aplicado": float(descuento),
                        **({"autorizacion": {
                            "empleado": supervisor or user["id_empleado"],
                            "catalogo": str(precio_catalogo_ui), "aplicado": str(precio_ui),
                            "motivo": request.autorizacion.motivo if supervisor else "Precio directo del responsable",
                        }} if modificado else {}),
                    }
                )

            total = total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            es_efectivo = metodo == "EFECTIVO"
            if request.puntos:
                if request.puntos >= total * 100:
                    raise HTTPException(422, "El canje debe ser menor que el total.")
                fidelidad.aplicar(detalle_sql, request.puntos)
                total -= Decimal(request.puntos)/100
            if request.total_esperado is not None and request.total_esperado != total:
                raise HTTPException(409, "El total cambió. Revisa los precios y promociones antes de continuar.")
            if not es_efectivo and total <= 0:
                raise HTTPException(422, "El importe del cobro debe ser mayor que cero.")
            if efectivo and efectivo >= total:
                raise HTTPException(422, "La parte en efectivo debe ser menor que el total de la venta.")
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

            if credito:
                limite = cur.execute(
                    "SELECT l.limite FROM dbo.linea_credito l WITH (UPDLOCK,HOLDLOCK) "
                    "JOIN dbo.cliente c ON c.id_cliente=l.id_cliente WHERE l.id_cliente=? "
                    "AND c.nombre NOT IN ('Público general','Publico general')", id_cliente,
                ).fetchval()
                saldo = cur.execute(
                    "SELECT ISNULL(SUM(saldo),0) FROM dbo.v_saldo_cliente WHERE id_cliente=?", id_cliente,
                ).fetchval()
                if not limite or saldo + total > limite:
                    raise HTTPException(409, "El cliente no tiene suficiente crédito autorizado. Revisa Finanzas.")
            if cotizar:
                return {"cliente": id_cliente, "metodo": metodo, "total": total - efectivo,
                        "efectivo_mixto": efectivo, "carrito": request.carrito,
                        "intento": intento, "cliente_carrito": request.id_cliente,
                        "detalle": detalle_sql, "version": request.version_cobros}

            carritos.finalizar(cur, user["id_empleado"], request.carrito, "COBRADO")
            id_venta = operaciones.guardar_venta(
                cur,
                empleado=user["id_empleado"],
                cliente=id_cliente,
                metodo=metodo,
                detalle=detalle_sql,
                pago=pago_final,
                cambio=cambio,
                efectivo_mixto=efectivo,
            )
            if not es_efectivo and not credito:
                cobros.registrar(cur, id_venta, metodo, request.version_cobros, request.referencia_pago)
            carritos.registrar_intento(cur, user["id_empleado"], intento, request.carrito, venta=id_venta)
            return {
                "ok": True,
                "id_venta": id_venta,
                "total": float(total),
                "pago_recibido": 0 if credito else float(pago_final),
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
        resumen: list[str] = []
        html = tickets.build_sale_ticket_html(id_venta, user["nombre"], resumen=resumen)
    except tickets.VentaNoEncontrada as exc:
        raise HTTPException(status_code=404, detail="Venta no encontrada.") from exc
    return {"html": html, "resumen": "\n".join(resumen)}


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
            recibidas = {}
            for item in sorted(request.detalle, key=lambda partida: partida.id_producto):
                if bool(item.lote.strip()) != bool(item.caducidad):
                    raise HTTPException(422, "Indica el lote y la caducidad juntos o deja ambos en blanco.")
                if item.caducidad and item.caducidad < fechas.get_cdmx_now_naive().date():
                    raise HTTPException(422, "No se puede recibir un lote caducado en una compra.")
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
                _, unidad_medida, stock = _producto_para_operacion(
                    cur, item.id_producto, status.HTTP_400_BAD_REQUEST
                )
                factor = item.piezas_por_unidad
                tipo_unidad = item.tipo_unidad_compra
                if factor != 1:
                    if formatos.is_granel_unit(unidad_medida) or tipo_unidad not in {
                        "caja", "paquete", "bulto", "costal", "cartón", "docena",
                    } or (tipo_unidad == "docena" and factor != 12):
                        raise HTTPException(422, "Revisa las piezas por unidad. El granel se recibe en gramos.")
                    tipo_unidad += f" x{factor}"
                cantidad = item.cantidad * factor
                recibidas[item.id_producto] = recibidas.get(item.id_producto, 0) + cantidad
                if stock + recibidas[item.id_producto] > 2147483647:
                    raise HTTPException(422, "La cantidad supera el límite de existencias.")
                costo_db = _precio_db(costo_ui / factor, unidad_medida)
                importe = operaciones.total_linea(item.cantidad, unidad_medida, costo_ui)
                if costo_db >= 1000000 or importe >= 10000000000 or importe <= 0:
                    raise HTTPException(422, "El costo o el importe de la partida está fuera de rango.")
                if operaciones.total_linea(cantidad, "pieza", costo_db) != importe:
                    raise HTTPException(422, "El redondeo cambia el importe. Divide la compra en partidas más pequeñas.")
                total += importe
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
            cur.execute(
                "INSERT dbo.condicion_compra(id_compra,a_credito) VALUES (?,?)", id_compra, request.a_credito,
            )
            for item in request.detalle:
                if item.caducidad:
                    lotes.asignar(cur, item.id_producto, item.lote.strip(), item.caducidad,
                                  item.cantidad * item.piezas_por_unidad, user["id_empleado"], compra=id_compra)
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
        fila = categoria_general()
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
            sql_comun.NOMBRE_POR_CODIGO,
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
