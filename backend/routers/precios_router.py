"""Análisis y cambios de lista de precios para el dueño."""

from datetime import timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import db, productos
from ..auth import Administrador
from ..fechas import desde_utc, get_cdmx_now_naive
from ..utils import centavos, json_safe

router = APIRouter(prefix="/api/precios", tags=["precios"])


class Cambio(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    categoria: int | None = Field(default=None, gt=0, le=2147483647)
    marca: str | None = Field(default=None, min_length=1, max_length=200)
    metodo: Literal["porcentaje", "margen"]
    porcentaje: Decimal = Field(gt=-100, le=1000, decimal_places=2)
    confirmar: dict[int, tuple[Decimal, Decimal]] | None = Field(default=None, max_length=5000)


class Tarifa(BaseModel):
    model_config = ConfigDict(extra="forbid")
    producto: int = Field(gt=0, le=2147483647)
    minimo: int | None = Field(default=None, ge=2, le=999999)
    mayoreo: Decimal | None = Field(default=None, gt=0, decimal_places=2, max_digits=12)
    caja: int | None = Field(default=None, ge=2, le=999999)
    paquete: int | None = Field(default=None, ge=2, le=999999)


@router.post("/tarifa")
def guardar_tarifa(datos: Tarifa, user: Administrador):
    if bool(datos.mayoreo) != bool(datos.minimo):
        raise HTTPException(422, "Indica el precio de mayoreo y la cantidad mínima juntos.")
    with db.sql_cursor(commit=True) as cur:
        precio = cur.execute(
            "SELECT precio_venta FROM dbo.producto WITH (UPDLOCK,HOLDLOCK) WHERE id_producto=? "
            "AND unidad_medida='pieza' AND activo=1 AND ISNULL(eliminado,0)=0", datos.producto,
        ).fetchval()
        if precio is None or (datos.mayoreo and datos.mayoreo >= precio):
            raise HTTPException(422, "Selecciona un producto por pieza y un precio de mayoreo menor al normal.")
        cur.execute("DELETE dbo.tarifa_venta WHERE id_producto=?", datos.producto)
        if datos.minimo or datos.paquete or datos.caja:
            cur.execute(
                "INSERT dbo.tarifa_venta(id_producto,paquete,caja,minimo,mayoreo,actualizado_por) VALUES (?,?,?,?,?,?)",
                datos.producto, datos.paquete, datos.caja, datos.minimo, datos.mayoreo, user["id_empleado"],
            )
    return {"ok": True}


@router.get("")
def consultar(user: Administrador):
    with db.sql_cursor() as cur:
        tarifas = db.registros(cur, """
            SELECT p.id_producto,p.nombre,p.codigo_barras,p.precio_venta,t.paquete,t.caja,t.minimo,t.mayoreo
            FROM dbo.producto p LEFT JOIN dbo.tarifa_venta t ON t.id_producto=p.id_producto
            WHERE p.unidad_medida='pieza' AND p.activo=1 AND ISNULL(p.eliminado,0)=0 ORDER BY p.nombre
        """)
        categorias = db.registros(cur, "SELECT id_categoria id,nombre FROM dbo.categoria WHERE ISNULL(eliminado,0)=0 ORDER BY nombre")
        marcas = [f[0] for f in cur.execute(
            "SELECT DISTINCT marca FROM dbo.producto WHERE ISNULL(eliminado,0)=0 AND LEN(marca)>0 ORDER BY marca"
        ).fetchall()]
        historial = db.registros(cur, """
            SELECT TOP 500 h.fecha_utc fecha,p.nombre producto,e.nombre empleado,
                   h.venta_anterior,h.venta_actual,h.compra_anterior,h.compra_actual
            FROM dbo.historial_precio h JOIN dbo.producto p ON p.id_producto=h.id_producto
            LEFT JOIN dbo.empleado e ON h.id_empleado=e.id_empleado ORDER BY h.id_cambio DESC
        """)
        for fila in historial:
            fila["fecha"] = desde_utc(fila["fecha"])
        proveedores = db.registros(cur, """
            WITH costos AS (
                SELECT d.id_producto,c.id_proveedor,c.fecha,
                       d.costo*CASE WHEN p.unidad_medida='granel' THEN 1000 ELSE 1 END costo,
                       ROW_NUMBER() OVER (PARTITION BY d.id_producto,c.id_proveedor
                         ORDER BY c.fecha DESC,d.id_detalle DESC) posicion
                FROM dbo.detalle_compra d JOIN dbo.compra c ON c.id_compra=d.id_compra
                JOIN dbo.producto p ON d.id_producto=p.id_producto WHERE c.id_proveedor IS NOT NULL
            )
            SELECT p.nombre producto,pr.nombre proveedor,c.fecha,
                   CASE WHEN p.unidad_medida='granel' THEN 'kg' ELSE 'pieza' END unidad,
                   c.costo,c.costo-MIN(c.costo) OVER (PARTITION BY c.id_producto) sobre_minimo
            FROM costos c JOIN dbo.producto p ON p.id_producto=c.id_producto
            JOIN dbo.proveedor pr ON pr.id_proveedor=c.id_proveedor WHERE c.posicion=1
            ORDER BY p.nombre,p.id_producto,c.costo,pr.nombre
        """)
        hoy = get_cdmx_now_naive().date()
        estancados = db.registros(cur, """
            DECLARE @hoy date=?;
            WITH ultimas AS (
                SELECT id_producto,MAX(fecha) ultima FROM dbo.v_partidas_netas
                WHERE cantidad>0 GROUP BY id_producto
            )
            SELECT p.nombre producto,p.marca,p.stock,p.unidad_medida,CAST(u.ultima AS date) ultima_venta,
                   d.dias dias_sin_venta, ROUND(p.stock*k.costo/k.divisor,2) valor_inventario
            FROM dbo.producto p JOIN dbo.v_costo_producto k ON k.id_producto=p.id_producto
            LEFT JOIN ultimas u ON p.id_producto=u.id_producto
            CROSS APPLY (SELECT DATEDIFF(day,COALESCE(u.ultima,p.creado_en),@hoy) dias) d
            WHERE p.activo=1 AND p.id_estatus=1 AND p.eliminado=0 AND p.stock>0 AND d.dias>=30
            ORDER BY d.dias DESC,valor_inventario DESC,p.id_producto
        """, hoy)
        lentos = db.registros(cur, """
            WITH consumo AS (
                SELECT id_producto,SUM(CAST(cantidad AS BIGINT)) unidades
                FROM dbo.v_partidas_netas WHERE fecha>=? AND fecha<? GROUP BY id_producto
            )
            SELECT p.nombre producto,p.marca,p.unidad_medida,p.stock,ISNULL(c.unidades,0) ventas_30_dias,
                   ROUND(p.stock*k.costo/k.divisor,2) valor_inventario
            FROM dbo.producto p JOIN dbo.v_costo_producto k ON k.id_producto=p.id_producto
            LEFT JOIN consumo c ON p.id_producto=c.id_producto
            WHERE p.activo=1 AND p.id_estatus=1 AND ISNULL(p.eliminado,0)=0 AND p.stock>0
              AND ISNULL(c.unidades,0)*10<=p.stock ORDER BY valor_inventario DESC,p.nombre
        """, hoy - timedelta(days=29), hoy + timedelta(days=1))
    return json_safe(dict(tarifas=tarifas, categorias=categorias, marcas=marcas, historial=historial,
                          proveedores=proveedores, lentos=lentos, estancados=estancados))


@router.post("/lote")
def cambiar(datos: Cambio, user: Administrador):
    if not (datos.categoria or datos.marca):
        raise HTTPException(422, "Elige una categoría o una marca.")
    margen = datos.metodo == "margen"
    factor = datos.porcentaje / 100
    if margen and not 0 <= factor < 1:
        raise HTTPException(422, "El margen debe estar entre 0 y 99.99 %.")
    aplicar = datos.confirmar is not None
    bloqueo = "WITH (UPDLOCK,HOLDLOCK)" if aplicar else ""
    with db.sql_cursor(commit=aplicar) as cur:
        filas = db.registros(cur, f"""
            SELECT TOP 5001 p.id_producto,p.nombre,p.marca,p.unidad_medida,p.precio_venta anterior,k.costo
            FROM dbo.producto p {bloqueo} JOIN dbo.v_costo_producto k ON k.id_producto=p.id_producto
            WHERE p.activo=1 AND p.id_estatus=1 AND ISNULL(p.eliminado,0)=0
              AND (?=0 OR p.id_categoria=?) AND (?=0 OR p.marca=?)
            ORDER BY p.id_producto
        """, int(bool(datos.categoria)), datos.categoria or 0, int(bool(datos.marca)), datos.marca or "")
        if len(filas) > 5000:
            raise HTTPException(422, "Elige un grupo de hasta 5000 productos.")
        cambios = {}
        for f in filas:
            anterior = f["anterior"]
            if margen and f["costo"] <= 0:
                raise HTTPException(422, f"Registra primero el costo de {f['nombre']}.")
            nuevo = f["costo"] / (1 - factor) if margen else anterior * (1 + factor)
            nuevo = centavos(nuevo)
            productos.validar_precio(nuevo, f["unidad_medida"])
            f["nuevo"] = nuevo
            if anterior != nuevo:
                cambios[f["id_producto"]] = (anterior, nuevo)
        if not aplicar:
            return json_safe({"filas": filas, "cambios": cambios})
        if cambios != datos.confirmar or not cambios:
            raise HTTPException(409, "La lista cambió o no hay cambios. Vuelve a calcular la vista previa.")
        cur.executemany(
            "UPDATE dbo.producto SET precio_venta=?,actualizado_por=?,actualizado_en=SYSDATETIME() WHERE id_producto=?",
            [(nuevo, user["id_empleado"], producto) for producto, (_, nuevo) in cambios.items()],
        )
        return {"actualizados": len(cambios)}
