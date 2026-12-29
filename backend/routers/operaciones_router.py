"""Inventario, ventas, compras y corte de caja (lecturas + ajustes + corte)."""

from __future__ import annotations

import logging
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidatorFunctionWrapHandler,
    field_validator,
)

from .. import db, fechas, formatos, historial, inventario, lotes, permisos, reportes, sql_comun
from ..auth import (
    Administrador,
    require_admin,
    require_any_permission,
    require_permission,
)
from ..errors import mensaje_bd_seguro
from ..excel import libro_inventario
from ..schemas import CorteCreateRequest
from .filtros import rango_fechas
from ..utils import json_safe, ocultar_columnas, sql_listado, table_payload

logger = logging.getLogger(__name__)

router = APIRouter(tags=["operaciones"])

# Reglas del legado.
TIPOS_AJUSTE = frozenset({"ENTRADA", "SALIDA", "MERMA", "AJUSTE_POS", "AJUSTE_NEG"})
TIPOS_POSITIVOS = frozenset({"ENTRADA", "AJUSTE_POS"})
TIPOS_CON_NOTA = frozenset({"SALIDA", "MERMA", "AJUSTE_NEG"})
FILTROS_STOCK = frozenset({"ALL", "LOW", "OUT"})
COLUMNAS_COSTO = {"precio_compra", "costo_promedio"}


def _tabla_productos(cols: Any, rows: Any, user: dict[str, Any]) -> dict[str, Any]:
    tabla = table_payload(cols, rows)
    if str(user.get("rol", "")).upper() != "DUENO":
        tabla = ocultar_columnas(tabla, COLUMNAS_COSTO)
    if not permisos.permitido(user, "puede_ver_stock"):
        tabla = ocultar_columnas(tabla, {"stock", "stock_minimo", "stock_maximo"})
    return tabla


TIPOS_MOVIMIENTO = frozenset({"E", "S", "A"})
REFERENCIAS_MOVIMIENTO = frozenset({"VENTA", "COMPRA", "AJUSTE"})

# Stock en vivo para el modal de ajustes (InventoryAdjustmentView._load_products
# y _sync_product_info): expone es_granel para mostrar la cantidad en gramos.
PRODUCTOS_AJUSTE_SQL = """
SELECT p.id_producto, p.nombre, p.unidad_medida, p.stock,
       CASE WHEN LOWER(LTRIM(RTRIM(p.unidad_medida)))='granel' THEN 1 ELSE 0 END AS es_granel
FROM dbo.producto p
WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
ORDER BY p.nombre;
"""

AJUSTES_SQL = """
SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY a.fecha DESC, a.id_ajuste DESC) AS folio,
       a.id_ajuste, a.fecha, p.nombre AS producto, p.unidad_medida,
       a.tipo, a.cantidad, a.nota, ISNULL(e.nombre,'Sistema') AS empleado
FROM dbo.inventario_ajuste a
LEFT JOIN dbo.producto p ON p.id_producto = a.id_producto
LEFT JOIN dbo.empleado e ON e.id_empleado = a.id_empleado
WHERE (? = '' OR a.fecha >= CAST(? AS date))
  AND (? = '' OR a.fecha < DATEADD(day, 1, CAST(? AS date)))
ORDER BY a.fecha DESC, a.id_ajuste DESC;
"""


class AjustePayload(BaseModel):
    """Body de POST /api/inventario/ajustes (campos extra rechazados)."""

    model_config = ConfigDict(extra="forbid")

    id_producto: int = Field(gt=0)
    tipo: str = Field(min_length=1, max_length=20)
    cantidad: int = Field(gt=0)
    nota: str | None = Field(default=None, max_length=255)
    id_lote: int | None = Field(default=None, gt=0)

    @field_validator("cantidad", mode="wrap")
    @classmethod
    def cantidad_entera(cls, valor: Any, validar: ValidatorFunctionWrapHandler) -> int:
        if not isinstance(valor, bool):
            try:
                return validar(valor)
            except ValidationError:
                pass
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La cantidad debe ser un entero positivo (piezas o gramos).",
        )


require_permiso_ajuste = require_any_permission(*permisos.AJUSTAR)


@router.get("/api/inventario/productos")
def productos_inventario(
    _user: Annotated[dict[str, Any], Depends(require_permission("puede_ver_stock"))],
    inactivos: bool = False,
    q: str = "",
    stock: str = "ALL",
    completo: bool = False,
) -> dict[str, Any]:
    """Existencias con búsqueda (nombre/marca/código) y filtro de stock del legado."""
    filtro = str(stock).strip().upper()
    if filtro not in FILTROS_STOCK:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="stock debe ser ALL, LOW (1-5) u OUT (0).",
        )
    cols, rows = inventario.productos(q, filtro, inactivos=inactivos, completo=completo)
    return _tabla_productos(cols, rows, _user)


@router.get("/api/inventario/movimientos")
def movimientos(
    _user: Administrador,
    desde: str = "",
    hasta: str = "",
    producto: str = "",
    tipo: str = "",
    referencia: str = "",
    completo: bool = False,
) -> dict[str, Any]:
    """Movimientos E/S/A con filtros de fecha, producto, tipo y referencia."""
    inicio, fin = rango_fechas(desde, hasta)
    tipo_val = str(tipo).strip().upper()
    if tipo_val and tipo_val not in TIPOS_MOVIMIENTO:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="tipo debe ser E (entrada), S (salida) o A (ajuste).",
        )
    referencia_val = str(referencia).strip().upper()
    if referencia_val and referencia_val not in REFERENCIAS_MOVIMIENTO:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="referencia debe ser VENTA, COMPRA o AJUSTE.",
        )
    cols, rows = inventario.movimientos(inicio, fin, producto, tipo_val, referencia_val, completo)
    return table_payload(cols, rows)


@router.get("/api/inventario/consulta-productos")
def consulta_productos(
    _user: Annotated[dict[str, Any], Depends(require_permission("puede_ver_productos"))],
    q: str = "",
    completo: bool = False,
) -> dict[str, Any]:
    """Consulta de productos del panel de empleado (EmployeeConsultView 6836-6854)."""
    cols, rows = inventario.consulta_productos(q, completo=completo)
    return _tabla_productos(cols, rows, _user)


@router.get("/api/inventario/productos-para-ajuste")
def productos_para_ajuste(
    _user: Annotated[dict[str, Any], Depends(require_permiso_ajuste)],
) -> dict[str, Any]:
    """Productos activos con stock en vivo y bandera de granel para el modal de ajustes."""
    cols, rows = db.fetchall(PRODUCTOS_AJUSTE_SQL)
    return table_payload(cols, rows)


@router.get("/api/inventario/ajustes")
def ajustes(
    _user: Annotated[dict[str, Any], Depends(require_permiso_ajuste)],
    desde: str = "",
    hasta: str = "",
    completo: bool = False,
) -> dict[str, Any]:
    """Historial de ajustes manuales, opcionalmente acotado por rango de fechas."""
    inicio, fin = rango_fechas(desde, hasta)
    cols, rows = db.fetchall(sql_listado(AJUSTES_SQL, completo), (inicio, inicio, fin, fin))
    return table_payload(cols, rows)


def _id_ajuste_del_lote(cur) -> int:
    """Omite recuentos y resultados de triggers; propaga errores diferidos de ODBC."""
    fila = None
    while True:
        if cur.description and cur.description[0][0] == "id_ajuste":
            fila = cur.fetchone()
        if not cur.nextset():
            break
    if fila is None or fila[0] is None:
        raise RuntimeError("No se obtuvo el identificador del ajuste.")
    return int(fila[0])


@router.post("/api/inventario/ajustes")
def crear_ajuste(
    request: AjustePayload, user: Annotated[dict[str, Any], Depends(require_permiso_ajuste)]
) -> dict[str, Any]:
    """Actualiza el stock y registra el ajuste y su movimiento en la misma transacción."""
    tipo = request.tipo.strip().upper()
    if tipo not in TIPOS_AJUSTE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tipo de ajuste no válido: " + ", ".join(sorted(TIPOS_AJUSTE)),
        )
    nota = (request.nota or "").strip() or None
    if tipo in TIPOS_CON_NOTA and not nota:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"La nota o motivo es obligatorio para {tipo}.",
        )

    cantidad = request.cantidad
    fecha = fechas.get_cdmx_now_naive()
    variacion = cantidad if tipo in TIPOS_POSITIVOS else -cantidad
    if request.id_lote and variacion > 0:
        raise HTTPException(422, "Para entradas, asigna el lote después del ajuste.")
    id_empleado = user["id_empleado"]
    try:
        with db.sql_cursor(commit=True) as cur:
            # UPDLOCK conserva el bloqueo hasta el commit, también durante la validación.
            cur.execute(
                "SELECT stock, nombre, unidad_medida FROM dbo.producto WITH (UPDLOCK) "
                "WHERE id_producto=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
                (request.id_producto,),
            )
            producto = cur.fetchone()
            if producto is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="El producto no existe o está inactivo.",
                )
            stock_actual, nombre, unidad = producto
            stock_final = stock_actual + variacion
            if stock_final < 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"No se pueden restar {formatos.format_qty_value(cantidad, unidad)} de {nombre}: "
                        f"el stock actual es {formatos.format_qty_value(stock_actual, unidad)}."
                    ),
                )

            if variacion < 0:
                # Sin lote explícito la salida descuenta los vencidos primero.
                # Con lote solo se liberan los vencidos de ese lote.
                if request.id_lote:
                    vencidos = cur.execute(
                        "SELECT ISNULL(SUM(saldo),0) FROM dbo.lote_producto WHERE id_producto=? AND caducidad<? "
                        "AND id_lote<>?", request.id_producto, fecha.date(), request.id_lote,
                    ).fetchval()
                    restante = stock_final - vencidos
                else:
                    restante = stock_final
                lotes.proteger_reserva(cur, request.id_producto, max(0, restante))

            # La identidad pertenece al INSERT del ajuste, no al ámbito de un trigger.
            cur.execute(
                "UPDATE dbo.producto SET stock=stock+?, actualizado_en=SYSDATETIME() "
                "WHERE id_producto=?; "
                "INSERT INTO dbo.inventario_ajuste"
                "(fecha, id_producto, id_empleado, tipo, cantidad, nota, creado_por) "
                "VALUES(?, ?, ?, ?, ?, ?, ?); "
                "SELECT CAST(SCOPE_IDENTITY() AS int) AS id_ajuste;",
                (
                    variacion,
                    request.id_producto,
                    fecha,
                    request.id_producto,
                    id_empleado,
                    tipo,
                    variacion,
                    nota,
                    id_empleado,
                ),
            )
            id_ajuste = _id_ajuste_del_lote(cur)
            if variacion < 0:
                lotes.salida(cur, request.id_producto, cantidad, id_empleado,
                             ajuste=id_ajuste, lote=request.id_lote)
            if tipo == "MERMA":
                cur.execute(
                    "UPDATE a SET costo_perdida=ROUND(ABS(a.cantidad)*"
                    "COALESCE(NULLIF(p.costo_promedio,0),p.precio_compra,0)/"
                    "CASE WHEN p.unidad_medida='granel' THEN 1000.0 ELSE 1 END,2) "
                    "FROM dbo.inventario_ajuste a JOIN dbo.producto p ON p.id_producto=a.id_producto "
                    "WHERE a.id_ajuste=?", id_ajuste,
                )
            cur.execute(
                "INSERT INTO dbo.movimiento_inventario"
                "(fecha, id_producto, tipo, cantidad, referencia_tipo, referencia_id, "
                " id_empleado, nota) "
                "VALUES(?, ?, 'A', ?, 'AJUSTE', ?, ?, ?);",
                (fecha, request.id_producto, cantidad, id_ajuste, id_empleado, nota),
            )
            while cur.nextset():
                pass  # Un trigger del movimiento también puede comunicar un error al avanzar.
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("No se pudo aplicar el ajuste de inventario")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=mensaje_bd_seguro(exc),
        ) from exc

    return json_safe({"ok": True, "id_ajuste": id_ajuste, "stock_final": stock_final})


# Cada vista exportaba su tabla a Excel en el legado (InventoryView.export_excel,
# MovementView.export_excel, InventoryAdjustmentView.export_excel y
# EmployeeConsultView.export_excel). Mismo nombre de hoja y de archivo.
VISTAS_EXPORT: dict[str, tuple[str, str]] = {
    "productos": ("Inventario", "inventario"),
    "movimientos": ("Movimientos", "movimientos"),
    "ajustes": ("Ajustes", "ajustes_inventario"),
    "consulta": ("Consulta productos", "consulta_productos"),
}


@router.get("/api/inventario/exportar-xlsx")
def exportar_inventario_xlsx(
    _user: Annotated[dict[str, Any], Depends(require_permission("puede_ver_stock"))],
    vista: str = "productos",
    q: str = "",
    stock: str = "ALL",
    desde: str = "",
    hasta: str = "",
    producto: str = "",
    tipo: str = "",
    referencia: str = "",
) -> StreamingResponse:
    """Exporta a XLSX la vista indicada con los mismos filtros que la tabla."""
    clave = str(vista).strip().lower()
    if clave not in VISTAS_EXPORT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="vista debe ser productos, movimientos, ajustes o consulta.",
        )
    hoja, prefijo = VISTAS_EXPORT[clave]

    # La llamada directa a una vista no ejecuta las dependencias de FastAPI.
    if clave == "movimientos":
        require_admin(_user)
    elif clave == "ajustes":
        require_permiso_ajuste(_user)
    elif clave == "consulta":
        require_permission("puede_ver_productos")(_user)

    if clave == "productos":
        tabla = productos_inventario(q=q, stock=stock, _user=_user, completo=True)
    elif clave == "consulta":
        tabla = consulta_productos(q=q, _user=_user, completo=True)
    elif clave == "movimientos":
        tabla = movimientos(
            desde=desde,
            hasta=hasta,
            producto=producto,
            tipo=tipo,
            referencia=referencia,
            _user=_user,
            completo=True,
        )
    else:
        tabla = ajustes(desde=desde, hasta=hasta, _user=_user, completo=True)

    contenido = libro_inventario(hoja, tabla, desde, hasta)
    nombre = f"{prefijo}_{date.today():%d-%m-%Y}.xlsx"
    return StreamingResponse(
        iter([contenido]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@router.get("/api/corte/resumen")
def resumen_corte(_user: Administrador, desde: str = "", hasta: str = "") -> dict[str, Any]:
    """Resumen del turno de HOY (hora CDMX), como CashClosureView._today_summary.

    Los parámetros siguen permitiendo consultar otro rango explícitamente.
    """
    hoy = fechas.get_cdmx_now_naive().date().isoformat()
    inicio, fin = rango_fechas(desde or hoy, hasta or hoy)
    resumen = reportes.fetch_cash_summary(inicio, fin)

    columnas = [str(col).strip().lower() for col in resumen.get("cols", [])]
    indice_metodo = columnas.index("metodo_pago") if "metodo_pago" in columnas else 0
    indice_total = columnas.index("total") if "total" in columnas else len(columnas) - 1
    breakdown: dict[str, float] = {}
    for fila in resumen.get("rows", []):
        if indice_metodo >= len(fila) or indice_total >= len(fila):
            continue
        metodo = str(fila[indice_metodo] or "").strip().upper()
        if metodo:
            breakdown[metodo] = float(fila[indice_total] or 0)

    where = " WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));"
    try:
        fila_ventas = db.fetchone("SELECT COUNT(*) FROM dbo.venta" + where, (inicio, fin))
        fila_extremos = db.fetchone(
            "SELECT MIN(fecha), MAX(fecha) FROM dbo.venta" + where, (inicio, fin)
        )
    except Exception as exc:
        logger.exception("No se pudo consultar el resumen de ventas")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=mensaje_bd_seguro(exc, "consultar el resumen de ventas"),
        ) from exc

    return json_safe(
        {
            "cols": resumen.get("cols", []),
            "rows": resumen.get("rows", []),
            "total": resumen.get("total", 0),
            "breakdown": breakdown,
            "ventas": formatos.safe_int(fila_ventas[0] if fila_ventas else 0),
            "primera_venta": fila_extremos[0] if fila_extremos else None,
            "ultima_venta": fila_extremos[1] if fila_extremos else None,
        }
    )


@router.get("/api/corte/historial")
def historial_corte(_user: Administrador, desde: str = "", hasta: str = "") -> dict[str, Any]:
    """Historial de cortes. Sin fechas mantiene el rango amplio anterior."""
    inicio, fin = rango_fechas(desde, hasta)
    return table_payload(*historial.fetch_cash_history(inicio, fin))


def total_efectivo_del_resumen(resumen: dict[str, Any]) -> float:
    """Extrae el total en efectivo de fetch_cash_summary.

    fetch_cash_summary devuelve cols=['metodo_pago','total'] y las filas con
    el método en la primera columna (por ejemplo ('EFECTIVO', 1729.00)), no
    una columna por método. Buscar 'efectivo' en cols devolvía siempre 0.
    """
    columnas = [str(col).strip().lower() for col in resumen.get("cols", [])]
    indice_metodo = columnas.index("metodo_pago") if "metodo_pago" in columnas else 0
    indice_total = columnas.index("total") if "total" in columnas else len(columnas) - 1
    for fila in resumen.get("rows", []):
        if indice_metodo < len(fila) and str(fila[indice_metodo]).strip().upper() == "EFECTIVO":
            return float(fila[indice_total] or 0)
    return 0.0


@router.post("/api/corte")
def crear_corte(request: CorteCreateRequest, user: Administrador) -> dict[str, Any]:
    fecha = fechas.get_cdmx_now_naive()
    hoy = fecha.date().isoformat()
    resumen = reportes.fetch_cash_summary(hoy, hoy)
    total_sistema = total_efectivo_del_resumen(resumen)
    total_fisico = round(float(request.total_fisico), 2)
    total_sistema = round(total_sistema, 2)
    diferencia = round(total_fisico - total_sistema, 2)
    db.execute(
        sql_comun.INSERTAR_CORTE,
        (
            fecha,
            user["id_empleado"],
            total_sistema,
            total_fisico,
            diferencia,
            (request.nota or "").strip() or None,
        ),
    )
    return {
        "ok": True,
        "total_sistema": total_sistema,
        "total_fisico": total_fisico,
        "diferencia": diferencia,
    }
