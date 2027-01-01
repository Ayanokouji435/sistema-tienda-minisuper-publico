"""Metricas del panel principal."""

from __future__ import annotations

from datetime import timedelta
import re
import unicodedata

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from fastapi.responses import JSONResponse

from .. import db, permisos, reportes
from ..auth import Administrador, UsuarioActual
from ..fechas import get_cdmx_now_naive
from ..utils import json_safe

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


def avisos_dueno() -> dict[str, int]:
    hoy = get_cdmx_now_naive().date()
    fila = db.fetchone("""
        DECLARE @hoy DATE = ?;
        SELECT COUNT(CASE WHEN caducidad < @hoy THEN 1 END),
               COUNT(CASE WHEN caducidad >= @hoy THEN 1 END),
               (SELECT COUNT(*) FROM dbo.orden_cobro WHERE estado='PENDIENTE'),
               (SELECT COUNT(*) FROM dbo.turno_caja WHERE cierre IS NULL AND apertura < @hoy),
               (SELECT COUNT(*) FROM dbo.existencia_sucursal e JOIN dbo.lote_producto x
                ON x.id_lote=e.lote WHERE e.cantidad>0 AND x.caducidad<=DATEADD(day,30,@hoy))
        FROM dbo.lote_producto WHERE saldo>0 AND caducidad<=DATEADD(day,30,@hoy)
    """, (hoy,))
    return dict(zip(("vencidos", "proximos", "cobros", "turnos", "sucursales"), fila))


@router.get("")
def dashboard(user: UsuarioActual) -> Response:
    """Metricas del dia, limitadas por rol.

    Solo el DUENO recibe ventas, comparativas, utilidad, metodos de pago y
    movimientos recientes. El resto de roles recibe unicamente conteos de
    inventario, que ya puede consultar en su propia pantalla.
    """
    es_dueno = str(user.get("rol", "")).strip().upper() == "DUENO"
    if es_dueno:
        datos = reportes.fetch_dashboard_metrics()
        datos["avisos"] = avisos_dueno()
        datos["acceso_financiero"] = True
    else:
        datos = reportes.metricas_stock() if permisos.permitido(user, "puede_ver_stock") else {}
        datos["acceso_financiero"] = False
    return JSONResponse(
        content=json_safe(datos),
        headers={"Cache-Control": "no-store"},
    )


class Consulta(BaseModel):
    pregunta: str = Field(min_length=1, max_length=180)


@router.post("/consultar")
def consultar(datos: Consulta, user: Administrador):
    """Interpreta consultas locales sin ejecutar texto del usuario."""
    from . import abasto_router, finanzas_router, analisis_router

    texto = unicodedata.normalize("NFD", datos.pregunta.lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    hoy = get_cdmx_now_naive().date()
    inicio = fin = hoy
    if "ayer" in texto:
        inicio = fin = hoy - timedelta(days=1)
    elif "mes" in texto:
        inicio = hoy.replace(day=1)
    elif "semana" in texto:
        inicio = hoy - timedelta(days=hoy.weekday())
    elif plazo := re.search(r"\b(7|30) dias", texto):
        inicio = hoy - timedelta(days=int(plazo[1])-1)

    def resultado(titulo, ruta, filas):
        return json_safe(dict(titulo=titulo, ruta=ruta, filas=filas[:12], total=len(filas)))

    if re.search("pronostic|proyec|preve|venderemos", texto):
        with db.sql_cursor() as cur:
            clave = "proyeccion_30" if "30" in texto else "proyeccion"
            proyeccion = analisis_router._actual(cur)[clave]
        return resultado("Pronóstico desde hoy", "/reportes", [
            {"días": len(proyeccion), "ventas estimadas": sum(d["previsto"] for d in proyeccion)}])
    if re.search("caduc|venc", texto):
        lotes = abasto_router.consultar(user)["lotes"]
        return resultado("Lotes vencidos o por vencer en 7 días", "/abasto", [
            {k: l[k] for k in ("producto", "lote", "caducidad", "cantidad", "unidad_medida")}
            for l in lotes if l["dias"] <= 7])
    if re.search("repon|comprar|compras sugeridas|abaste|agota|surtir", texto):
        tabla = abasto_router.reposicion(user)
        return resultado("Compras sugeridas para 7 días", "/abasto", [
            dict(zip(tabla["columns"], f)) for f in tabla["rows"]])
    periodo = f"{inicio:%d/%m/%Y}" if inicio == fin else f"{inicio:%d/%m/%Y} a {fin:%d/%m/%Y}"
    if re.search("mas vend|producto|juntos|hora", texto):
        informe = analisis_router.analizar(inicio.isoformat(), fin.isoformat(), user)
        if "juntos" in texto:
            return resultado("Compras conjuntas · " + periodo, "/reportes", informe["pares"])
        if "hora" in texto:
            return resultado("Mayor actividad · " + periodo, "/reportes", informe["horas"])
        productos = [m for m in informe["margenes"] if m["grupo"] == "productos"]
        productos.sort(key=lambda m: m["ventas"], reverse=True)
        return resultado("Ventas por importe · " + periodo, "/reportes", productos)
    if re.search("resumen|venta|vend|gan|utilidad|flujo|merma|comision|recarga|gasto|ingreso", texto):
        resumen = finanzas_router.consultar(user, inicio, fin)["resumen"]
        campos = {"ventas": "Ventas netas", "utilidad": "Utilidad estimada", "flujo": "Flujo operativo",
                  "comisiones_recargas": "Comisiones por recargas", "mermas": "Mermas", "gastos": "Gastos"}
        return resultado("Resultados · " + periodo, "/finanzas",
                         [dict(concepto=v, pesos=resumen[k]) for k, v in campos.items()])
    return resultado("Prueba con ventas de ayer, gastos del mes o caducidades.", "/control", [])
