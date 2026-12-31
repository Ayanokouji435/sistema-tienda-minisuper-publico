"""Autenticacion JWT respaldada por el estado y permisos actuales de la BD."""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import jwt
from fastapi import Cookie, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer

from . import permisos

logger = logging.getLogger(__name__)

SESSION_COOKIE = "tienda_sesion"
if os.getenv("MINISUPER_CAJA_ADICIONAL"):
    SESSION_COOKIE += "_" + secrets.token_hex(8)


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


def create_access_token(user: dict[str, Any], *, inicio: datetime | None = None) -> str:
    now = inicio or datetime.now(UTC)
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
    token: Annotated[str | None, Depends(oauth2_scheme)],
    cookie_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    request: Request = None,
) -> dict[str, Any]:
    """Valida Bearer o la cookie HttpOnly de la sesion de escritorio.

    La cookie es el mecanismo normal del navegador; el Bearer se conserva para
    clientes de API y pruebas. Si llegan ambos, prevalece el Bearer.
    """
    return validar_sesion(token or cookie_token, request)


def validar_sesion(token: str | None, request: Request | None, *, bloqueada=False):
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(
            token,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "iat", "exp"]},
        )
        id_empleado = int(payload["sub"])
        if id_empleado <= 0 or id_empleado > 2147483647:
            raise ValueError("Identificador de empleado inválido")
    except (jwt.PyJWTError, KeyError, TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token invalido o expirado",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    huella = hashlib.sha256(token.encode()).hexdigest()
    usuario = permisos.cuenta(id_empleado, sesion=huella)
    if not usuario:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario inexistente o inactivo",
            headers={"WWW-Authenticate": "Bearer"},
        )

    actualizada = usuario.pop("password_actualizada_en")
    if actualizada is not None:
        emitido = payload.get("iat")
        try:
            instante_emision = datetime.fromtimestamp(float(emitido), UTC)
            instante_cambio = actualizada
            if instante_cambio.tzinfo is None:
                instante_cambio = instante_cambio.replace(tzinfo=UTC)
            if instante_emision < instante_cambio:
                raise ValueError("Token anterior al cambio de contrasena")
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token invalido o anterior al cambio de contrasena",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

    if bool(usuario.pop("bloqueada", False)) != bloqueada:
        raise HTTPException(423 if not bloqueada else 409, "La sesión cambió. Revisa el acceso.")
    if request is not None:
        request.state.huella = huella
        request.state.actor = usuario["usuario"]
    usuario["permisos"] = {campo: usuario[campo] for campo in permisos.CAMPOS}
    return usuario


def sesion_bloqueada(
    request: Request,
    token: Annotated[str | None, Depends(oauth2_scheme)],
    cookie_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
):
    return validar_sesion(token or cookie_token, request, bloqueada=True)


SesionBloqueada = Annotated[dict[str, Any], Depends(sesion_bloqueada)]
UsuarioActual = Annotated[dict[str, Any], Depends(get_current_user)]


def require_admin(user: UsuarioActual) -> dict[str, Any]:
    if not permisos.permitido(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Se requiere rol DUENO")
    return user


Administrador = Annotated[dict[str, Any], Depends(require_admin)]


def require_permission(permiso: str) -> Callable[..., dict[str, Any]]:
    return require_any_permission(permiso)


def require_any_permission(*permisos_requeridos: str) -> Callable[..., dict[str, Any]]:
    """Exige al menos uno de los permisos; el DUENO siempre pasa."""

    def dependency(user: UsuarioActual) -> dict[str, Any]:
        if permisos.permitido(user, *permisos_requeridos):
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permiso requerido: " + " o ".join(permisos_requeridos),
        )

    return dependency


Cajero = Annotated[dict[str, Any], Depends(require_permission("puede_crear_ventas"))]
Comprador = Annotated[dict[str, Any], Depends(require_permission("puede_crear_compras"))]
