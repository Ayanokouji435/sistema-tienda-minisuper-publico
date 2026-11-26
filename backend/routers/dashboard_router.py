"""Metricas del panel principal."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse

from ..auth import get_current_user
from ..legacy import legacy
from ..utils import json_safe

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


def _metricas_stock() -> dict[str, int]:
    """Conteos de inventario sin consultar ventas, utilidad ni caja."""
    bajo = legacy.db_fetchone(
        "SELECT COUNT(*) FROM dbo.producto "
        "WHERE ISNULL(eliminado,0)=0 AND stock > 0 AND stock <= "
        "CASE WHEN ISNULL(stock_minimo,0) > 0 THEN stock_minimo ELSE 5 END;"
    )
    agotado = legacy.db_fetchone(
        "SELECT COUNT(*) FROM dbo.producto WHERE ISNULL(eliminado,0)=0 AND stock=0;"
    )
    return {
        "stock_bajo": legacy.safe_int((bajo or [0])[0]),
        "agotados": legacy.safe_int((agotado or [0])[0]),
    }


@router.get("")
def dashboard(user: dict[str, Any] = Depends(get_current_user)) -> Response:
    """Metricas del dia, limitadas por rol.

    Solo el DUENO recibe ventas, comparativas, utilidad, metodos de pago y
    movimientos recientes. El resto de roles recibe unicamente conteos de
    inventario, que ya puede consultar en su propia pantalla.
    """
    es_dueno = str(user.get("rol", "")).strip().upper() == "DUENO"
    if es_dueno:
        datos = legacy.fetch_dashboard_metrics()
        datos["acceso_financiero"] = True
    else:
        datos = _metricas_stock()
        datos["acceso_financiero"] = False
    return JSONResponse(
        content=json_safe(datos),
        headers={"Cache-Control": "no-store"},
    )
