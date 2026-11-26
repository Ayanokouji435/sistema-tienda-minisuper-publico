"""Autenticacion JWT respaldada por el estado y permisos actuales de la BD."""
from __future__ import annotations

import logging
import os
import secrets
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import jwt
from fastapi import Cookie, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer

logger = logging.getLogger(__name__)

SESSION_COOKIE = "tienda_sesion"


def _cookie_secure(request: Request | None = None) -> bool:
    """Secure por HTTPS; "auto" evita marcar Secure en el HTTP local.

    En produccion detras de HTTPS, uvicorn debe confiar en el proxy para que
    request.url.scheme sea "https". Un valor explicito 0/1 sigue mandando.
    """
    valor = (os.getenv("COOKIE_SECURE") or "auto").strip().lower()
    if valor in {"", "auto"}:
        return bool(request is not None and request.url.scheme == "https")
    return valor in {"1", "true", "yes", "on"}


def _restringir_acl(archivo: Path) -> None:
    """Limita el secreto al usuario actual (ACL en Windows, 0600 en POSIX).

    La herramienta icacls viene con Windows y no requiere dependencias. Si
    falla (por ejemplo, una politica corporativa), se registra el aviso y se
    continua: el secreto sigue siendo mejor que uno hardcodeado, pero queda
    visible para administradores locales, que de todos modos pueden leer el
    proceso.
    """
    try:
        if os.name != "nt":
            archivo.chmod(0o600)
            return
        usuario = (os.getenv("USERNAME") or "").strip()
        if not usuario:
            return
        dominio = (os.getenv("USERDOMAIN") or "").strip()
        cuenta = f"{dominio}\\{usuario}" if dominio else usuario
        subprocess.run(
            ["icacls", str(archivo), "/inheritance:r", "/grant:r", f"{cuenta}:F"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        logger.warning("No se pudo restringir la ACL del secreto JWT", exc_info=True)


def _jwt_secret() -> str:
    """Secreto JWT: entorno, archivo en %APPDATA% o, como ultimo recurso, efimero."""
    configurado = (os.getenv("JWT_SECRET") or "").strip()
    if configurado:
        return configurado
    try:
        base = Path(os.getenv("APPDATA") or Path.home() / "AppData" / "Roaming")
        carpeta = base / "MiniSuper"
        carpeta.mkdir(parents=True, exist_ok=True)
        archivo = carpeta / "jwt_secret"
        if archivo.is_file():
            guardado = archivo.read_text(encoding="utf-8").strip()
            if guardado:
                _restringir_acl(archivo)
                return guardado
        generado = secrets.token_urlsafe(48)
        archivo.write_text(generado, encoding="utf-8")
        _restringir_acl(archivo)
        return generado
    except OSError:
        logger.exception("No se pudo persistir el secreto JWT; se usara uno efimero")
        return secrets.token_urlsafe(48)


JWT_SECRET = _jwt_secret()
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "480"))
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def create_access_token(user: dict[str, Any]) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user["id_empleado"]),
        "usuario": user["usuario"],
        "rol": user["rol"],
        "nombre": user["nombre"],
        # Solo compatibilidad con consumidores antiguos: get_current_user siempre
        # vuelve a cargar rol y permisos desde la base de datos.
        "permisos": {k: bool(v) for k, v in user.items() if k.startswith("puede_")},
        "iat": now.timestamp(),
        "exp": now + timedelta(minutes=JWT_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    cookie_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> dict[str, Any]:
    """Valida Bearer o la cookie HttpOnly de la sesion de escritorio.

    La cookie es el mecanismo normal del navegador; el Bearer se conserva para
    clientes de API y pruebas. Si llegan ambos, prevalece el Bearer.
    """
    token = token or cookie_token
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        id_empleado = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token invalido o expirado",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    # Import local para evitar acoplar el modulo JWT al arranque del puente legado.
    from .legacy import legacy

    fila = legacy.db_fetchone(
        """SELECT id_empleado, nombre, usuario, rol,
                  ISNULL(puede_ver_productos,0), ISNULL(puede_ver_stock,0),
                  ISNULL(puede_ver_ventas,0), ISNULL(puede_crear_ventas,0),
                  ISNULL(puede_crear_compras,0), ISNULL(puede_editar_inventario,0),
                  ISNULL(puede_gestionar_promociones,0), ISNULL(puede_gestionar_empleados,0),
                  ISNULL(puede_gestionar_categorias,0), ISNULL(puede_ajustar_inventario,0),
                  ISNULL(puede_exportar_reportes,0), ISNULL(id_estatus,1),
                  ISNULL(eliminado,0), password_actualizada_en
           FROM dbo.empleado WHERE id_empleado=?;""",
        (id_empleado,),
    )
    if not fila or int(fila[15] or 0) != 1 or bool(fila[16]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario inexistente o inactivo",
            headers={"WWW-Authenticate": "Bearer"},
        )

    actualizada = fila[17]
    if actualizada is not None:
        emitido = payload.get("iat")
        try:
            instante_emision = datetime.fromtimestamp(float(emitido), timezone.utc)
            instante_cambio = actualizada
            if instante_cambio.tzinfo is None:
                instante_cambio = instante_cambio.replace(tzinfo=timezone.utc)
            if instante_emision < instante_cambio:
                raise ValueError("Token anterior al cambio de contrasena")
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token invalido o anterior al cambio de contrasena",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

    permisos = {
        "puede_ver_productos": bool(fila[4]),
        "puede_ver_stock": bool(fila[5]),
        "puede_ver_ventas": bool(fila[6]),
        "puede_crear_ventas": bool(fila[7]),
        "puede_crear_compras": bool(fila[8]),
        "puede_editar_inventario": bool(fila[9]),
        "puede_gestionar_promociones": bool(fila[10]),
        "puede_gestionar_empleados": bool(fila[11]),
        "puede_gestionar_categorias": bool(fila[12]),
        "puede_ajustar_inventario": bool(fila[13]),
        "puede_exportar_reportes": bool(fila[14]),
    }
    return {
        "id_empleado": int(fila[0]),
        "nombre": str(fila[1] or ""),
        "usuario": str(fila[2]),
        "rol": str(fila[3]).strip().upper(),
        **permisos,
        "permisos": permisos,
    }


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if str(user.get("rol", "")).upper() != "DUENO":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Se requiere rol DUENO")
    return user


def require_permission(permiso: str) -> Callable[..., dict[str, Any]]:
    def dependency(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        if str(user.get("rol", "")).upper() == "DUENO":
            return user
        permisos = user.get("permisos", {})
        if not isinstance(permisos, dict):
            permisos = {}
        if not permisos.get(permiso) and not user.get(permiso):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Permiso requerido: {permiso}")
        return user
    return dependency


def require_any_permission(*permisos_requeridos: str) -> Callable[..., dict[str, Any]]:
    """Exige al menos uno de los permisos; el DUENO siempre pasa."""
    def dependency(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        if str(user.get("rol", "")).upper() == "DUENO":
            return user
        permisos = user.get("permisos", {})
        if not isinstance(permisos, dict):
            permisos = {}
        if any(permisos.get(p) or user.get(p) for p in permisos_requeridos):
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permiso requerido: " + " o ".join(permisos_requeridos),
        )
    return dependency
