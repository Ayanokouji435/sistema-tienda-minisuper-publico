"""Consultas compartidas por las pantallas de inventario y las descargas."""

from . import db
from .utils import sql_listado


# Columnas EXACTAS de las vistas del legado: ni la tabla ni la exportación
# deben añadir columnas auxiliares.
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

MOVIMIENTOS_COLS = [
    "id_movimiento",
    "fecha",
    "producto",
    "unidad_medida",
    "tipo",
    "cantidad",
    "referencia_tipo",
    "referencia_id",
    "empleado",
    "nota",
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


def _parametros_busqueda(q: str):
    texto = (q or "").strip()
    like = f"%{texto}%"
    return texto, like, like, like


def productos(q="", filtro="ALL", *, inactivos=False, completo=False):
    extra = ""
    if filtro == "LOW":
        extra = " AND p.stock BETWEEN 1 AND 5"
    elif filtro == "OUT":
        extra = " AND p.stock = 0"

    base = PRODUCTOS_INACTIVOS_SQL if inactivos else PRODUCTOS_SQL
    return db.fetchall(sql_listado(base, completo) + extra + " ORDER BY p.nombre;", _parametros_busqueda(q))


def consulta_productos(q="", *, completo=False, ver_stock=True):
    sql = CONSULTA_PRODUCTOS_SQL
    if not ver_stock:
        sql = sql.replace(", stock, activo", ", activo")
    return db.fetchall(sql_listado(sql, completo), _parametros_busqueda(q))


def movimientos(inicio="", fin="", producto="", tipo_val="", referencia_val="", completo=False):
    texto = (producto or "").strip()
    like = f"%{texto}%"
    params = (
        inicio,
        inicio,
        fin,
        fin,
        texto,
        like,
        tipo_val,
        tipo_val,
        referencia_val,
        referencia_val,
    )
    # Igual que MovementView: primero la vista, luego la tabla si no existe.
    consultas = [
        (sql_listado(sql, completo), params)
        for sql in (MOVIMIENTOS_SQL, MOVIMIENTOS_FALLBACK_SQL)
    ]
    # Si fallan ambas consultas, evitar la descarga de un informe aparentemente vacío.
    if completo:
        return db.try_db_fetchall(consultas)
    return db.fetch_first_working(consultas, MOVIMIENTOS_COLS)
