"""Salud del arranque: esquema y aviso de migracion de granel.

Los estados los registra ``backend.bootstrap.lifespan`` al iniciar la API, de
modo que las respuestas son rapidas y no repiten consultas en cada peticion.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ..bootstrap import estado_arranque, estado_esquema, estado_granel

router = APIRouter(prefix="/api/salud", tags=["salud"])


@router.get("")
def salud() -> dict[str, Any]:
    """Health check consolidado del arranque del legado."""
    return estado_arranque()


@router.get("/db")
def db() -> dict[str, Any]:
    """Comprobación en vivo de SQL Server (equivalente a /api/health/db)."""
    conectada = bool(estado_arranque()["db_conectada"])
    return {
        "status": "ok" if conectada else "error",
        "mensaje": "Base de datos conectada" if conectada else "Base de datos no disponible",
    }


@router.get("/migracion-granel")
def migracion_granel() -> dict[str, Any]:
    """Devuelve el banner de migracion de granel del arranque del legado."""
    return estado_granel()


@router.get("/esquema")
def esquema() -> dict[str, bool]:
    """Indica si el esquema minimo (tablas, vista y SP) estaba listo."""
    return {"listo": estado_esquema()}
