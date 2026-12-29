"""Metricas del panel principal."""

from __future__ import annotations

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from .. import db, permisos, reportes
from ..auth import UsuarioActual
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
