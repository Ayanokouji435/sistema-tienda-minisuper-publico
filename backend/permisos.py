"""Autorización compartida por la API y el escritorio."""

from __future__ import annotations

from typing import Any

from . import db

CAMPOS = (
    "puede_ver_productos",
    "puede_ver_stock",
    "puede_ver_ventas",
    "puede_crear_ventas",
    "puede_crear_compras",
    "puede_editar_inventario",
    "puede_gestionar_promociones",
    "puede_gestionar_empleados",
    "puede_gestionar_categorias",
    "puede_ajustar_inventario",
    "puede_exportar_reportes",
)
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


def cuenta(id_empleado: int, *, cur=None, incluir_bajas: bool = False) -> dict[str, Any] | None:
    """Dentro de una escritura se conserva el bloqueo hasta confirmar los cambios."""
    bloqueo = "WITH (UPDLOCK, HOLDLOCK)" if cur is not None else ""
    sql = f"""
        SELECT id_empleado, nombre, usuario, rol, password_actualizada_en,
               id_estatus, eliminado, {", ".join(CAMPOS)}
        FROM dbo.empleado {bloqueo} WHERE id_empleado=?;
    """
    if cur is None:
        fila = db.fetchone(sql, (id_empleado,))
    else:
        fila = cur.execute(sql, id_empleado).fetchone()
    if not fila or (not incluir_bajas and (fila[5] != 1 or fila[6])):
        return None
    return {
        "id_empleado": int(fila[0]),
        "nombre": str(fila[1] or ""),
        "usuario": str(fila[2]),
        "rol": str(fila[3]).strip().upper(),
        "password_actualizada_en": fila[4],
        **{campo: bool(valor) for campo, valor in zip(CAMPOS, fila[7:], strict=True)},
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
