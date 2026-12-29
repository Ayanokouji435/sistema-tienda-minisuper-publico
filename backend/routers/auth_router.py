"""Login, registro publico y sesion."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response, status

from .. import credenciales, db
from ..auth import (
    JWT_EXPIRE_MINUTES,
    SESSION_COOKIE,
    Administrador,
    UsuarioActual,
    _cookie_secure,
    create_access_token,
)
from ..schemas import (
    LoginRequest,
    PasswordResetRequest,
    RegisterRequest,
    RegisterResponse,
    TokenResponse,
)
from ..seguridad import (
    TIPO_LOGIN,
    TIPO_RESET,
    auditar,
    bloqueo_restante,
    limpiar_fallos,
    registrar_consulta,
    registrar_fallo,
    registro_publico_activo,
    validar_password_nueva,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _registrar_fallo_login(clave: tuple[str, str], ahora: float) -> None:
    """Compatibilidad con las pruebas y llamadas internas existentes."""
    registrar_fallo(clave[0], clave[1], TIPO_LOGIN)


def _login_bloqueado(clave: tuple[str, str], ahora: float) -> int:
    return bloqueo_restante(clave[0], clave[1], TIPO_LOGIN)


def _limpiar_fallos_login(clave: tuple[str, str]) -> None:
    limpiar_fallos(clave[0], clave[1], TIPO_LOGIN)


def _auditar(usuario: str, accion: str, exito: bool, ip: str, detalle: str) -> None:
    """Alias historico; la implementacion vive en backend.seguridad."""
    auditar(usuario, accion, exito, ip, detalle)


@router.post("/login", response_model=TokenResponse)
def login(request: LoginRequest, http_request: Request, response: Response) -> TokenResponse:
    ip = http_request.client.host if http_request.client else "unknown"
    clave = (request.usuario.strip().casefold(), ip)
    restantes = _login_bloqueado(clave, 0.0)
    if restantes:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiados intentos. Intenta de nuevo más tarde.",
            headers={"Retry-After": str(restantes)},
        )

    inicio = datetime.now(UTC)
    try:
        auth: dict[str, Any] | None = credenciales.validar_login_bd(
            request.usuario, request.password
        )
    except db.DatabaseUnavailable:
        raise
    except Exception as exc:
        logger.exception("No se pudo validar el login contra la base de datos")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo verificar el acceso. Intenta de nuevo más tarde.",
        ) from exc
    if not auth:
        _registrar_fallo_login(clave, 0.0)
        _auditar(request.usuario, "login_fallido", False, ip, "Credenciales inválidas")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos",
        )
    _limpiar_fallos_login(clave)
    _auditar(request.usuario, "login", True, ip, f"Rol={auth.get('rol', '')}")
    token = create_access_token(auth, inicio=inicio)
    # La UI de escritorio envia X-Requested-With; los clientes de API que no
    # lo envian siguen recibiendo el token en el cuerpo y no reciben cookie.
    if (http_request.headers.get("x-requested-with") or "").strip().lower() == "xmlhttprequest":
        response.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            max_age=JWT_EXPIRE_MINUTES * 60,
            httponly=True,
            secure=_cookie_secure(http_request),
            samesite="strict",
            path="/",
        )
    return TokenResponse(access_token=token, user=auth)


@router.post("/register", response_model=RegisterResponse)
def register(request: RegisterRequest) -> RegisterResponse:
    """Crea una cuenta de consulta solo si el registro publico esta habilitado.

    El rol y los permisos de consulta son fijos en ambas interfaces.
    """
    usuario = request.usuario.strip()
    registrar_consulta(request.nombre, usuario, request.password, request.confirmar_password)
    return RegisterResponse(
        mensaje=(
            f"Cuenta creada correctamente.\n\nUsuario: {usuario}\n\n"
            "Ya puedes iniciar sesión para consultar el inventario y el stock disponible."
        )
    )


@router.get("/register-status")
def register_status() -> dict[str, bool]:
    return {"habilitado": registro_publico_activo()}


@router.post("/password-reset")
def password_reset(
    request: PasswordResetRequest, http_request: Request, user: Administrador
) -> dict[str, str]:
    ip = http_request.client.host if http_request.client else "unknown"
    usuario_objetivo = request.usuario.strip()
    if request.password_nueva != request.confirmar:
        raise HTTPException(status_code=400, detail="La confirmación de contraseña no coincide.")
    validar_password_nueva(request.password_nueva, usuario_objetivo, request.password_actual)

    restantes = bloqueo_restante(user["usuario"], ip, TIPO_RESET)
    if restantes:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiados intentos de verificación. Espera antes de reintentar.",
            headers={"Retry-After": str(restantes)},
        )

    fila_dueno = db.fetchone(
        "SELECT password_hash FROM dbo.empleado WHERE id_empleado=? AND UPPER(LTRIM(RTRIM(rol)))='DUENO' AND id_estatus=1 AND ISNULL(eliminado,0)=0;",
        (user["id_empleado"],),
    )
    if not fila_dueno or not credenciales.verify_password(request.password_actual, fila_dueno[0]):
        registrar_fallo(user["usuario"], ip, TIPO_RESET)
        _auditar(
            usuario_objetivo, "password_reset", False, ip, "Contrasena actual del DUENO incorrecta"
        )
        raise HTTPException(status_code=401, detail="No se pudo verificar la contraseña actual.")

    limpiar_fallos(user["usuario"], ip, TIPO_RESET)
    objetivo = db.fetchone(
        "SELECT id_empleado FROM dbo.empleado WHERE usuario=? AND id_estatus=1 AND ISNULL(eliminado,0)=0;",
        (usuario_objetivo,),
    )
    if not objetivo:
        _auditar(
            usuario_objetivo, "password_reset", False, ip, "Usuario objetivo inexistente o inactivo"
        )
        raise HTTPException(status_code=404, detail="No se encontró el usuario activo indicado.")

    db.execute(
        "UPDATE dbo.empleado SET password_hash=?, [password]='', password_actualizada_en=SYSUTCDATETIME() WHERE id_empleado=?;",
        (credenciales.hash_password(request.password_nueva), int(objetivo[0])),
    )
    _auditar(
        usuario_objetivo,
        "password_reset",
        True,
        ip,
        f"Restablecida por DUENO id={user['id_empleado']}",
    )
    return {"mensaje": "Contraseña actualizada correctamente."}


@router.get("/me")
def me(user: UsuarioActual) -> dict[str, Any]:
    return user


@router.post("/logout")
def logout(http_request: Request, response: Response) -> dict[str, bool]:
    """Elimina la cookie de sesion; el token Bearer, si existe, lo controla el cliente."""
    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/",
        secure=_cookie_secure(http_request),
        httponly=True,
        samesite="strict",
    )
    return {"ok": True}
