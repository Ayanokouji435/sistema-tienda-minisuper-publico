from __future__ import annotations

import logging

import bcrypt

from backend.db import fetchone
from backend.roles import ROLES_PREDEFINIDOS

__all__ = ["ROLES_PREDEFINIDOS", "hash_password", "validar_login_bd", "verify_password"]

logger = logging.getLogger(__name__)


def hash_password(password: str) -> str:
    """Genera el hash bcrypt de una contraseña."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str | None) -> bool:
    """Verifica una contraseña contra su hash almacenado."""
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        logger.exception("No se pudo validar hash bcrypt")
        return False


_DUMMY_PASSWORD_HASH = "$2b$12$M/bTDoUmRqb4dzJbmGu4wuBtOLc.9HfXMF39SMKZUxhodWnaF/I3q"


def validar_login_bd(usuario: str, password: str):
    """Valida credenciales del empleado contra bcrypt y devuelve permisos o None."""
    row = fetchone(
        """
        SELECT
            id_empleado, nombre, rol,
            puede_ver_productos,
            puede_ver_stock,
            puede_ver_ventas,
            puede_crear_ventas,
            puede_crear_compras,
            puede_editar_inventario,
            puede_gestionar_promociones,
            puede_gestionar_empleados,
            ISNULL(puede_gestionar_categorias,0),
            ISNULL(puede_ajustar_inventario,0),
            ISNULL(puede_exportar_reportes,0),
            password_hash
        FROM dbo.empleado
        WHERE usuario=? AND id_estatus=1 AND ISNULL(eliminado,0)=0;
    """,
        (usuario,),
    )
    if not row:
        # Comparar contra un hash ficticio cuesta lo mismo que un usuario real:
        # sin esto, el tiempo de respuesta revela si el usuario existe.
        verify_password(password, _DUMMY_PASSWORD_HASH)
        logger.warning("Login fallido: usuario no encontrado")
        return None

    password_hash = row[14]
    login_ok = verify_password(password, password_hash)

    if not login_ok:
        logger.warning("Login fallido: contraseña inválida")
        return None

    logger.info("Login exitoso")
    return {
        "id_empleado": int(row[0]),
        "nombre": str(row[1]),
        "rol": str(row[2]).strip().upper(),
        "usuario": usuario,
        "puede_ver_productos": bool(row[3]),
        "puede_ver_stock": bool(row[4]),
        "puede_ver_ventas": bool(row[5]),
        "puede_crear_ventas": bool(row[6]),
        "puede_crear_compras": bool(row[7]),
        "puede_editar_inventario": bool(row[8]),
        "puede_gestionar_promociones": bool(row[9]),
        "puede_gestionar_empleados": bool(row[10]),
        "puede_gestionar_categorias": bool(row[11]),
        "puede_ajustar_inventario": bool(row[12]),
        "puede_exportar_reportes": bool(row[13]),
    }
