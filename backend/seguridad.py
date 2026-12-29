"""Controles de seguridad compartidos: auditoria, throttles y contrasenas."""

from __future__ import annotations

import hashlib
import logging
import math
import os
import threading
import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status

from . import credenciales, db, fechas

logger = logging.getLogger(__name__)

VENTANA_SEGUNDOS = 15 * 60
MAX_FALLOS = 5
TIPO_LOGIN = "login"
TIPO_RESET = "reset"
TIPO_RESTAURACION = "restauracion"

_mem_lock = threading.Lock()
_mem_fallos: dict[tuple[str, str, str], deque[float]] = {}
_MAX_CLAVES_MEMORIA = 5000


def _clave(usuario: str, ip: str, tipo: str) -> str:
    """Evita guardar usuarios/IP en claro en la tabla de throttles."""
    texto = tipo + "\0" + str(usuario or "").strip().casefold() + "\0" + str(ip or "")
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _mem_restante(clave: tuple[str, str, str], ahora: float) -> int:
    with _mem_lock:
        fallos = _mem_fallos.get(clave)
        if not fallos:
            return 0
        while fallos and ahora - fallos[0] >= VENTANA_SEGUNDOS:
            fallos.popleft()
        if not fallos:
            _mem_fallos.pop(clave, None)
            return 0
        if len(fallos) < MAX_FALLOS:
            return 0
        return max(1, math.ceil(VENTANA_SEGUNDOS - (ahora - fallos[0])))


def _mem_registrar(clave: tuple[str, str, str], ahora: float) -> None:
    with _mem_lock:
        if len(_mem_fallos) >= _MAX_CLAVES_MEMORIA and clave not in _mem_fallos:
            _mem_fallos.pop(next(iter(_mem_fallos)), None)
        fallos = _mem_fallos.setdefault(clave, deque())
        while fallos and ahora - fallos[0] >= VENTANA_SEGUNDOS:
            fallos.popleft()
        fallos.append(ahora)


def _mem_limpiar(clave: tuple[str, str, str]) -> None:
    with _mem_lock:
        _mem_fallos.pop(clave, None)


def _consulta_bd(clave: str, tipo: str) -> Any:
    return db.fetchone(
        """SELECT COUNT(*), MIN(fecha) FROM dbo.auth_throttle
           WHERE clave=? AND tipo=?
             AND fecha >= DATEADD(SECOND, -?, SYSUTCDATETIME());""",
        (clave, tipo, VENTANA_SEGUNDOS),
    )


def bloqueo_restante(usuario: str, ip: str, tipo: str = TIPO_LOGIN) -> int:
    """Segundos de bloqueo restantes; usa BD y cae a memoria si no existe."""
    clave_texto = _clave(usuario, ip, tipo)
    clave_mem = (str(usuario or "").strip().casefold(), str(ip or ""), tipo)
    try:
        fila = _consulta_bd(clave_texto, tipo)
    except Exception:
        logger.debug("Throttle en memoria: tabla auth_throttle no disponible", exc_info=True)
        return _mem_restante(clave_mem, time.monotonic())
    total = int(fila[0] or 0) if fila else 0
    if total < MAX_FALLOS:
        return 0
    primera = fila[1] if fila else None
    if isinstance(primera, datetime):
        if primera.tzinfo is not None:
            primera = primera.astimezone(UTC).replace(tzinfo=None)
        transcurrido = (datetime.now(UTC).replace(tzinfo=None) - primera).total_seconds()
        return max(1, math.ceil(VENTANA_SEGUNDOS - transcurrido))
    return VENTANA_SEGUNDOS


def registrar_fallo(usuario: str, ip: str, tipo: str = TIPO_LOGIN) -> None:
    """Persiste un fallo; si la tabla no existe, conserva el fallback local."""
    clave_texto = _clave(usuario, ip, tipo)
    clave_mem = (str(usuario or "").strip().casefold(), str(ip or ""), tipo)
    try:
        db.execute(
            """INSERT INTO dbo.auth_throttle (clave, tipo, fecha)
               VALUES (?, ?, SYSUTCDATETIME());""",
            (clave_texto, tipo),
        )
        # Limpieza oportunista y acotada: evita crecimiento sin ejecutar un
        # DELETE grande en cada intento.
        if int(time.monotonic()) % 97 == 0:
            try:
                db.execute(
                    "DELETE TOP (500) FROM dbo.auth_throttle "
                    "WHERE fecha < DATEADD(DAY, -1, SYSUTCDATETIME());"
                )
            except Exception:
                logger.debug("No se pudo purgar auth_throttle", exc_info=True)
    except Exception:
        logger.debug("Throttle en memoria: no se pudo insertar el fallo", exc_info=True)
        _mem_registrar(clave_mem, time.monotonic())


def limpiar_fallos(usuario: str, ip: str, tipo: str = TIPO_LOGIN) -> None:
    """Un login correcto reinicia el contador persistente y el de memoria."""
    clave_texto = _clave(usuario, ip, tipo)
    clave_mem = (str(usuario or "").strip().casefold(), str(ip or ""), tipo)
    try:
        db.execute("DELETE FROM dbo.auth_throttle WHERE clave=? AND tipo=?;", (clave_texto, tipo))
    except Exception:
        logger.debug("No se pudo limpiar el throttle persistente", exc_info=True)
    _mem_limpiar(clave_mem)


def purgar_throttle() -> None:
    try:
        db.execute(
            "DELETE FROM dbo.auth_throttle WHERE fecha < DATEADD(DAY, -1, SYSUTCDATETIME());"
        )
    except Exception:
        logger.debug("auth_throttle aun no existe; se omite su purga", exc_info=True)


def auditar(usuario: str, accion: str, exito: bool, ip: str, detalle: str) -> None:
    """Registra un evento de seguridad sin contrasenas ni hashes."""
    try:
        db.execute(
            """INSERT INTO dbo.auth_auditoria (usuario, accion, exito, ip, detalle, fecha)
               VALUES (?, ?, ?, ?, ?, SYSUTCDATETIME());""",
            (
                str(usuario or "")[:80],
                str(accion or "")[:40],
                bool(exito),
                str(ip or "")[:64],
                str(detalle or "")[:1000],
            ),
        )
    except Exception:
        logger.exception("No se pudo escribir la auditoria de seguridad")


def purgar_auditoria() -> None:
    """Retencion configurable de la bitacora (365 dias por defecto)."""
    try:
        dias = max(30, int(os.getenv("AUTH_AUDIT_RETENTION_DAYS", "365")))
    except ValueError:
        dias = 365
    try:
        db.execute(
            "DELETE FROM dbo.auth_auditoria WHERE fecha < DATEADD(DAY, -?, SYSUTCDATETIME());",
            (dias,),
        )
    except Exception:
        logger.debug("auth_auditoria aun no existe; se omite su purga", exc_info=True)


def validar_password_nueva(
    password: str, usuario: str | None = None, anterior: str | None = None
) -> None:
    """Politica minima para altas y cambios; el login historico no se bloquea."""
    if not isinstance(password, str) or len(password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La contrasena debe tener al menos 8 caracteres.",
        )
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La contraseña no puede superar los 72 bytes en UTF-8.",
        )
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La contrasena debe combinar letras y numeros.",
        )
    if usuario and password.strip().casefold() == str(usuario).strip().casefold():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La contrasena no puede ser igual al usuario.",
        )
    if anterior and password == anterior:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La contrasena nueva debe ser distinta de la actual.",
        )
    comunes = {"12345678", "password", "contrasena", "admin123", "qwerty123"}
    if password.casefold() in comunes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La contrasena es demasiado comun; elige una distinta.",
        )


# Permisos del registro publico (legado RegisterWindow): solo consultar productos y stock.
INSERT_REGISTRO = """
    INSERT INTO dbo.empleado(
        nombre, usuario, [password], password_hash, rol,
        creado_en, actualizado_en,
        puede_ver_productos, puede_ver_stock, puede_ver_ventas,
        puede_crear_ventas, puede_crear_compras,
        puede_editar_inventario, puede_gestionar_promociones,
        puede_gestionar_empleados, puede_gestionar_categorias,
        puede_ajustar_inventario, puede_exportar_reportes
    ) VALUES (?, ?, '', ?, 'CAJERO',
        ?, ?,
        1, 1, 0,
        0, 0,
        0, 0,
        0, 0,
        0, 0
    );
"""


def registro_publico_activo() -> bool:
    return (os.getenv("ALLOW_PUBLIC_REGISTER") or "").strip().lower() in {"1", "true", "yes", "on"}


def registrar_consulta(nombre: str, usuario: str, password: str, confirmar: str) -> None:
    """Ambas interfaces crean exclusivamente cuentas de consulta."""
    if not registro_publico_activo():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El registro público está deshabilitado.",
        )

    nombre = nombre.strip()
    usuario = usuario.strip()
    if len(nombre) > 120 or len(usuario) > 80:
        raise HTTPException(status_code=400, detail="El nombre o usuario es demasiado largo.")
    if not nombre:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El nombre completo es obligatorio.",
        )
    if not usuario:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El usuario es obligatorio.",
        )
    if any(c.isspace() for c in usuario):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El usuario ingresado no es válido (no debe contener espacios).",
        )
    validar_password_nueva(password, usuario)
    if password != confirmar:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La confirmación de contraseña no es válida.",
        )

    existe = db.fetchone(
        "SELECT 1 FROM dbo.empleado WHERE usuario=? AND ISNULL(eliminado,0)=0;",
        (usuario,),
    )
    if existe:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El usuario ingresado ya está en uso.",
        )

    # Fecha CDMX del legado (get_cdmx_now_naive) para las columnas de auditoria.
    fecha = fechas.get_cdmx_now_naive()
    try:
        db.execute(
            INSERT_REGISTRO,
            (nombre, usuario, credenciales.hash_password(password), fecha, fecha),
        )
    except HTTPException:
        raise
    except Exception as exc:
        texto = str(exc).lower()
        if any(marca in texto for marca in ("duplicate", "unique", "2601", "2627")):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="El usuario ingresado ya está en uso.",
            ) from exc
        logger.exception("Error al registrar cuenta de consulta para '%s'", usuario)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se pudo crear la cuenta. Intenta de nuevo más tarde.",
        ) from exc

    logger.info("Cuenta de consulta creada para usuario '%s'", usuario)
