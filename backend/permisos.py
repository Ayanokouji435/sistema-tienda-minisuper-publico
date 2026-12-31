"""Autorización compartida por la API y el escritorio."""

from __future__ import annotations

from typing import Any

from . import db
from .roles import CAMPOS

AJUSTAR = ("puede_ajustar_inventario", "puede_editar_inventario")
PRECIO_LIBRE = {"DUENO", "SUPERVISOR"}


def permitido(usuario: dict[str, Any], *acciones: str) -> bool:
    """Sin acciones explícitas solo pasa el dueño. Usar los permisos cargados de SQL."""
    if usuario.get("rol") == "DUENO":
        return True
    permisos = usuario.get("permisos", usuario)
    return isinstance(permisos, dict) and any(
        accion in CAMPOS and permisos.get(accion) is True for accion in acciones
    )


def cuenta(id_empleado: int, *, cur=None, incluir_bajas: bool = False, sesion: str | None = None) -> dict[str, Any] | None:
    """Dentro de una escritura se conserva el bloqueo hasta confirmar los cambios."""
    bloqueo = "WITH (UPDLOCK, HOLDLOCK)" if cur is not None else ""
    estado = (", CASE WHEN EXISTS(SELECT 1 FROM dbo.sesion_bloqueada WHERE huella=?) THEN 1 ELSE 0 END"
              if sesion else "")
    sql = f"""
        SELECT id_empleado, nombre, usuario, rol, password_actualizada_en,
               id_estatus, eliminado, {", ".join(CAMPOS)}{estado}
        FROM dbo.empleado {bloqueo} WHERE id_empleado=?;
    """
    params = (sesion, id_empleado) if sesion else (id_empleado,)
    fila = db.fetchone(sql, params) if cur is None else cur.execute(sql, *params).fetchone()
    if not fila or (not incluir_bajas and (fila[5] != 1 or fila[6])):
        return None
    return {
        **({"bloqueada": bool(fila[-1])} if sesion else {}),
        "id_empleado": int(fila[0]),
        "nombre": str(fila[1] or ""),
        "usuario": str(fila[2]),
        "rol": str(fila[3]).strip().upper(),
        "password_actualizada_en": fila[4],
        **{campo: bool(valor) for campo, valor in zip(CAMPOS, fila[7:7 + len(CAMPOS)], strict=True)},
    }


def puede_administrar(actor: dict[str, Any], destino: dict[str, Any]) -> bool:
    """La delegación alcanza solo a subordinados y nunca incluye delegar la gestión."""
    if destino.get("rol") == "DUENO" or actor["id_empleado"] == destino.get("id_empleado"):
        return False
    if actor["rol"] == "DUENO":
        return True
    if not permitido(actor, "puede_gestionar_empleados") or destino.get(
        "puede_gestionar_empleados"
    ):
        return False
    if destino.get("rol") == "SUPERVISOR" and actor["rol"] != "SUPERVISOR":
        return False
    return all(not destino.get(campo) or permitido(actor, campo) for campo in CAMPOS)
