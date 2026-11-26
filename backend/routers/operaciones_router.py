"""Inventario, ventas, compras y corte de caja (lecturas + ajustes + corte)."""
from __future__ import annotations

import io
import logging
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidatorFunctionWrapHandler, field_validator

from ..auth import get_current_user, require_admin, require_permission
from ..errors import mensaje_bd_seguro
from ..legacy import legacy
from ..schemas import CorteCreateRequest
from ..utils import json_safe, ocultar_columnas, table_payload, texto_excel_seguro

logger = logging.getLogger(__name__)

router = APIRouter(tags=["operaciones"])

# Reglas del legado (poe_final_2.2.py, InventoryAdjustmentView / InventoryView / MovementView).
TIPOS_AJUSTE = frozenset({"ENTRADA", "SALIDA", "MERMA", "AJUSTE_POS", "AJUSTE_NEG"})
TIPOS_POSITIVOS = frozenset({"ENTRADA", "AJUSTE_POS"})
TIPOS_CON_NOTA = frozenset({"SALIDA", "MERMA", "AJUSTE_NEG"})
FILTROS_STOCK = frozenset({"ALL", "LOW", "OUT"})
COLUMNAS_COSTO = {"precio_compra", "costo_promedio"}


def _tabla_productos(cols: Any, rows: Any, user: dict[str, Any]) -> dict[str, Any]:
    tabla = table_payload(cols, rows)
    if str(user.get("rol", "")).upper() != "DUENO":
        tabla = ocultar_columnas(tabla, COLUMNAS_COSTO)
    return tabla
TIPOS_MOVIMIENTO = frozenset({"E", "S", "A"})
REFERENCIAS_MOVIMIENTO = frozenset({"VENTA", "COMPRA", "AJUSTE"})

# Columnas EXACTAS de las vistas del legado: ni la tabla ni la exportación
# deben añadir columnas auxiliares (InventoryView, poe_final_2.2.py:4621-4631).
PRODUCTOS_SQL = """
SELECT TOP 1000 p.id_producto, p.nombre, p.unidad_medida, p.codigo_barras, p.marca,
       c.nombre AS categoria, p.precio_venta, p.stock, p.activo
FROM dbo.producto p
LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
  AND (? = '' OR p.nombre LIKE ? OR p.marca LIKE ? OR p.codigo_barras LIKE ?)
"""

PRODUCTOS_INACTIVOS_SQL = PRODUCTOS_SQL.replace(
    "ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0",
    "(ISNULL(p.id_estatus,1)=2 OR ISNULL(p.eliminado,0)=1)",
)

# EmployeeConsultView (6787-6880): en el legado se rotula "consulta de
# empleados" pero la consulta es de PRODUCTOS (export "consulta_productos").
CONSULTA_PRODUCTOS_SQL = """
SELECT TOP 1000 id_producto, nombre, unidad_medida, codigo_barras, marca,
       precio_venta, stock, activo
FROM dbo.producto
WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
  AND (? = '' OR nombre LIKE ? OR marca LIKE ? OR codigo_barras LIKE ?)
ORDER BY nombre;
"""

# Stock en vivo para el modal de ajustes (InventoryAdjustmentView._load_products
# y _sync_product_info): expone es_granel para mostrar la cantidad en gramos.
PRODUCTOS_AJUSTE_SQL = """
SELECT p.id_producto, p.nombre, p.unidad_medida, p.stock,
       CASE WHEN LOWER(LTRIM(RTRIM(p.unidad_medida)))='granel' THEN 1 ELSE 0 END AS es_granel
FROM dbo.producto p
WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
ORDER BY p.nombre;
"""

MOVIMIENTOS_COLS = [
    "id_movimiento", "fecha", "producto", "unidad_medida", "tipo", "cantidad",
    "referencia_tipo", "referencia_id", "empleado", "nota",
]
MOVIMIENTOS_SQL = """
SELECT TOP 3000
       ROW_NUMBER() OVER (ORDER BY v.fecha DESC, v.id_movimiento DESC) AS id_movimiento,
       v.fecha, v.producto, v.unidad_medida, v.tipo, v.cantidad,
       v.referencia_tipo, v.referencia_id, v.empleado, v.nota
FROM dbo.v_movimientos_inventario v
WHERE (? = '' OR v.fecha >= CAST(? AS date))
  AND (? = '' OR v.fecha < DATEADD(day, 1, CAST(? AS date)))
  AND (? = '' OR v.producto LIKE ?)
  AND (? = '' OR v.tipo = ?)
  AND (? = '' OR v.referencia_tipo = ?)
ORDER BY v.fecha DESC, v.referencia_id DESC;
"""
MOVIMIENTOS_FALLBACK_SQL = """
SELECT TOP 3000
       ROW_NUMBER() OVER (ORDER BY mi.fecha DESC, mi.id_movimiento DESC) AS id_movimiento,
       mi.fecha, p.nombre AS producto, p.unidad_medida, mi.tipo, mi.cantidad,
       mi.referencia_tipo, mi.referencia_id, e.nombre AS empleado, mi.nota
FROM dbo.movimiento_inventario mi
LEFT JOIN dbo.producto p ON p.id_producto = mi.id_producto
LEFT JOIN dbo.empleado e ON e.id_empleado = mi.id_empleado
WHERE (? = '' OR mi.fecha >= CAST(? AS date))
  AND (? = '' OR mi.fecha < DATEADD(day, 1, CAST(? AS date)))
  AND (? = '' OR p.nombre LIKE ?)
  AND (? = '' OR mi.tipo = ?)
  AND (? = '' OR mi.referencia_tipo = ?)
ORDER BY mi.fecha DESC, mi.referencia_id DESC;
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


def _mensaje_sql(exc: Exception) -> str:
    """Mensaje seguro para el cliente; el detalle crudo solo va al log."""
    return mensaje_bd_seguro(exc)


# El legado mostraba el botón de ajustes si cualquiera de estos dos flags estaba
# activo (poe_final_2.2.py:10518). require_permission sólo acepta uno, así que
# se reutiliza su lógica sin tocar auth.py: DUENO pasa siempre.
_requiere_ajustar = require_permission("puede_ajustar_inventario")
_requiere_editar = require_permission("puede_editar_inventario")


def require_permiso_ajuste(
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Exige puede_ajustar_inventario O puede_editar_inventario (o rol DUENO)."""
    for permiso in (_requiere_ajustar, _requiere_editar):
        try:
            return permiso(user)
        except HTTPException:
            continue
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permiso requerido: puede_ajustar_inventario o puede_editar_inventario",
    )


def _fecha(valor: str, nombre: str) -> str:
    """Valida fechas ISO (vacío = sin filtro) para no depender del CAST de SQL Server."""
    texto = (valor or "").strip()
    if not texto:
        return ""
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{nombre} debe tener el formato YYYY-MM-DD.",
        ) from exc


def _rango(desde: str, hasta: str) -> tuple[str, str]:
    inicio, fin = _fecha(desde, "desde"), _fecha(hasta, "hasta")
    if inicio and fin and inicio > fin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La fecha 'desde' no puede ser posterior a 'hasta'.",
        )
    return inicio, fin


@router.get("/api/inventario/productos")
def productos_inventario(
    inactivos: bool = False,
    q: str = "",
    stock: str = "ALL",
    _user: dict[str, Any] = Depends(require_permission("puede_ver_stock")),
) -> dict[str, Any]:
    """Existencias con búsqueda (nombre/marca/código) y filtro de stock del legado."""
    filtro = str(stock).strip().upper()
    if filtro not in FILTROS_STOCK:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="stock debe ser ALL, LOW (1-5) u OUT (0).",
        )
    extra = ""
    if filtro == "LOW":
        extra = " AND p.stock BETWEEN 1 AND 5"
    elif filtro == "OUT":
        extra = " AND p.stock = 0"

    texto = (q or "").strip()
    like = f"%{texto}%"
    base = PRODUCTOS_INACTIVOS_SQL if inactivos else PRODUCTOS_SQL
    cols, rows = legacy.db_fetchall(base + extra + " ORDER BY p.nombre;", (texto, like, like, like))
    return _tabla_productos(cols, rows, _user)


@router.get("/api/inventario/movimientos")
def movimientos(
    desde: str = "",
    hasta: str = "",
    producto: str = "",
    tipo: str = "",
    referencia: str = "",
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Movimientos E/S/A con filtros de fecha, producto, tipo y referencia."""
    inicio, fin = _rango(desde, hasta)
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
    texto = (producto or "").strip()
    like = f"%{texto}%"
    params = (inicio, inicio, fin, fin, texto, like, tipo_val, tipo_val, referencia_val, referencia_val)
    # Igual que MovementView: primero la vista, luego la tabla si no existe.
    cols, rows = legacy.fetch_first_working(
        [(MOVIMIENTOS_SQL, params), (MOVIMIENTOS_FALLBACK_SQL, params)],
        MOVIMIENTOS_COLS,
    )
    return table_payload(cols, rows)


@router.get("/api/inventario/consulta-productos")
def consulta_productos(
    q: str = "",
    _user: dict[str, Any] = Depends(require_permission("puede_ver_productos")),
) -> dict[str, Any]:
    """Consulta de productos del panel de empleado (EmployeeConsultView 6836-6854)."""
    texto = (q or "").strip()
    like = f"%{texto}%"
    cols, rows = legacy.db_fetchall(CONSULTA_PRODUCTOS_SQL, (texto, like, like, like))
    return _tabla_productos(cols, rows, _user)


@router.get("/api/inventario/productos-para-ajuste")
def productos_para_ajuste(
    _user: dict[str, Any] = Depends(require_permiso_ajuste),
) -> dict[str, Any]:
    """Productos activos con stock en vivo y bandera de granel para el modal de ajustes."""
    cols, rows = legacy.db_fetchall(PRODUCTOS_AJUSTE_SQL)
    return table_payload(cols, rows)


@router.get("/api/inventario/ajustes")
def ajustes(
    desde: str = "",
    hasta: str = "",
    _user: dict[str, Any] = Depends(require_permiso_ajuste),
) -> dict[str, Any]:
    """Historial de ajustes manuales, opcionalmente acotado por rango de fechas."""
    inicio, fin = _rango(desde, hasta)
    cols, rows = legacy.db_fetchall(AJUSTES_SQL, (inicio, inicio, fin, fin))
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
    request: AjustePayload,
    user: dict[str, Any] = Depends(require_permiso_ajuste),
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
    variacion = cantidad if tipo in TIPOS_POSITIVOS else -cantidad
    id_empleado = user["id_empleado"]
    try:
        with legacy.get_db_cursor(commit=True) as (_, cur):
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
                        f"No se pueden restar {legacy.format_qty_value(cantidad, unidad)} de {nombre}: "
                        f"el stock actual es {legacy.format_stock_value(stock_actual, unidad)}."
                    ),
                )

            # La identidad pertenece al INSERT del ajuste, no al ámbito de un trigger.
            cur.execute(
                "UPDATE dbo.producto SET stock=stock+?, actualizado_en=SYSDATETIME() "
                "WHERE id_producto=?; "
                "INSERT INTO dbo.inventario_ajuste"
                "(fecha, id_producto, id_empleado, tipo, cantidad, nota, creado_por) "
                "VALUES(SYSDATETIME(), ?, ?, ?, ?, ?, ?); "
                "SELECT CAST(SCOPE_IDENTITY() AS int) AS id_ajuste;",
                (variacion, request.id_producto, request.id_producto, id_empleado, tipo, variacion, nota, id_empleado),
            )
            id_ajuste = _id_ajuste_del_lote(cur)
            cur.execute(
                "INSERT INTO dbo.movimiento_inventario"
                "(fecha, id_producto, tipo, cantidad, referencia_tipo, referencia_id, "
                " id_empleado, nota) "
                "VALUES(SYSDATETIME(), ?, 'A', ?, 'AJUSTE', ?, ?, ?);",
                (request.id_producto, cantidad, id_ajuste, id_empleado, nota),
            )
            while cur.nextset():
                pass  # Un trigger del movimiento también puede comunicar un error al avanzar.
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("No se pudo aplicar el ajuste de inventario")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_mensaje_sql(exc),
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
    vista: str = "productos",
    q: str = "",
    stock: str = "ALL",
    desde: str = "",
    hasta: str = "",
    producto: str = "",
    tipo: str = "",
    referencia: str = "",
    _user: dict[str, Any] = Depends(require_permission("puede_ver_stock")),
) -> StreamingResponse:
    """Exporta a XLSX la vista indicada con los mismos filtros que la tabla."""
    clave = str(vista).strip().lower()
    if clave not in VISTAS_EXPORT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="vista debe ser productos, movimientos, ajustes o consulta.",
        )
    hoja, prefijo = VISTAS_EXPORT[clave]

    # Se reutilizan los endpoints de consulta para no duplicar SQL ni filtros.
    if clave == "productos":
        tabla = productos_inventario(q=q, stock=stock, _user=_user)
    elif clave == "consulta":
        tabla = consulta_productos(q=q, _user=_user)
    elif clave == "movimientos":
        tabla = movimientos(
            desde=desde, hasta=hasta, producto=producto, tipo=tipo,
            referencia=referencia, _user=_user,
        )
    else:
        tabla = ajustes(desde=desde, hasta=hasta, _user=_user)

    columnas = [str(col) for col in tabla["columns"]]
    headers = legacy.pretty_cols(columnas)
    wb = Workbook()
    ws = wb.active
    ws.title = hoja
    ws.append([texto_excel_seguro(valor) for valor in headers])
    for fila in tabla["rows"]:
        ws.append([texto_excel_seguro(valor) for valor in fila])

    encabezado = PatternFill(fill_type="solid", fgColor="1A73E8")
    for celda in ws[1]:
        celda.fill = encabezado
        celda.font = Font(bold=True, color="FFFFFF")
        celda.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"

    for indice, nombre in enumerate(headers, start=1):
        ancho = len(nombre) + 2
        for fila in tabla["rows"][:200]:
            if indice - 1 < len(fila):
                ancho = max(ancho, min(len(str(fila[indice - 1] or "")) + 2, 40))
        ws.column_dimensions[get_column_letter(indice)].width = min(max(ancho, 10), 40)

    for indice, columna in enumerate(columnas):
        if columna.strip().lower() in {"precio_venta", "precio_compra", "total", "costo", "importe"}:
            for fila in ws.iter_rows(min_row=2, min_col=indice + 1, max_col=indice + 1):
                fila[0].number_format = '"$"#,##0.00'

    buffer = io.BytesIO()
    wb.save(buffer)
    nombre = f"{prefijo}_{date.today():%d-%m-%Y}.xlsx"
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@router.get("/api/ventas/historial")
def historial_ventas(
    desde: str = "2020-01-01",
    hasta: str = "2030-12-31",
    _user: dict[str, Any] = Depends(require_permission("puede_ver_ventas")),
) -> dict[str, Any]:
    cols, rows = legacy.fetch_sales_history(desde, hasta)
    return table_payload(cols, rows)


@router.get("/api/ventas/{id_venta}/detalle")
def detalle_venta(
    id_venta: int,
    _user: dict[str, Any] = Depends(require_permission("puede_ver_ventas")),
) -> dict[str, Any]:
    cols, rows = legacy.fetch_sale_detail(id_venta)
    return table_payload(cols, rows)


@router.get("/api/compras/historial")
def historial_compras(
    desde: str = "2020-01-01",
    hasta: str = "2030-12-31",
    _user: dict[str, Any] = Depends(require_permission("puede_crear_compras")),
) -> dict[str, Any]:
    cols, rows = legacy.fetch_purchase_history(desde, hasta)
    return table_payload(cols, rows)


@router.get("/api/compras/{id_compra}/detalle")
def detalle_compra(
    id_compra: int,
    _user: dict[str, Any] = Depends(require_permission("puede_crear_compras")),
) -> dict[str, Any]:
    cols, rows = legacy.fetch_purchase_detail(id_compra)
    return table_payload(cols, rows)


@router.get("/api/corte/resumen")
def resumen_corte(
    desde: str = "",
    hasta: str = "",
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Resumen del turno de HOY (hora CDMX), como CashClosureView._today_summary.

    Los parámetros siguen permitiendo consultar otro rango explícitamente.
    """
    hoy = legacy.get_cdmx_now_naive().date().isoformat()
    inicio, fin = _rango(desde or hoy, hasta or hoy)
    resumen = legacy.fetch_cash_summary(inicio, fin)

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

    where = (
        " WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));"
    )
    try:
        fila_ventas = legacy.db_fetchone("SELECT COUNT(*) FROM dbo.venta" + where, (inicio, fin))
        fila_extremos = legacy.db_fetchone(
            "SELECT MIN(fecha), MAX(fecha) FROM dbo.venta" + where, (inicio, fin)
        )
    except Exception as exc:  # noqa: BLE001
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
            "ventas": legacy.safe_int(fila_ventas[0] if fila_ventas else 0),
            "primera_venta": fila_extremos[0] if fila_extremos else None,
            "ultima_venta": fila_extremos[1] if fila_extremos else None,
        }
    )


@router.get("/api/corte/historial")
def historial_corte(
    desde: str = "",
    hasta: str = "",
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Historial de cortes. Sin fechas mantiene el rango amplio anterior."""
    inicio, fin = _rango(desde, hasta)
    where = ""
    params: tuple[str, str] = ()
    if inicio or fin:
        where = (
            " WHERE c.fecha >= CAST(? AS date)"
            " AND c.fecha < DATEADD(day, 1, CAST(? AS date))"
        )
        # Un extremo suelto se acota con centinelas válidas para SQL Server.
        params = (inicio or "1900-01-01", fin or "9999-12-31")
    cols, rows = legacy.db_fetchall(f"""
        SELECT TOP 500 c.id_corte, c.fecha, e.nombre AS empleado, c.total_sistema,
               c.total_fisico, c.diferencia, c.nota
        FROM dbo.corte_caja c
        LEFT JOIN dbo.empleado e ON e.id_empleado = c.id_empleado
        {where}
        ORDER BY c.fecha DESC, c.id_corte DESC;
    """, params)
    return table_payload(cols, rows)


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
def crear_corte(
    request: CorteCreateRequest,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    hoy = legacy.get_cdmx_now_naive().date().isoformat()
    resumen = legacy.fetch_cash_summary(hoy, hoy)
    total_sistema = total_efectivo_del_resumen(resumen)
    total_fisico = round(float(request.total_fisico), 2)
    total_sistema = round(total_sistema, 2)
    diferencia = round(total_fisico - total_sistema, 2)
    legacy.db_execute(
        "INSERT INTO dbo.corte_caja(fecha, id_empleado, total_sistema, total_fisico, diferencia, nota) "
        "VALUES(SYSDATETIME(), ?, ?, ?, ?, ?);",
        (user["id_empleado"], total_sistema, total_fisico, diferencia, (request.nota or "").strip() or None),
    )
    return {
        "ok": True,
        "total_sistema": total_sistema,
        "total_fisico": total_fisico,
        "diferencia": diferencia,
    }
