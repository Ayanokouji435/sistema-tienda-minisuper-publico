"""Login, registro publico y sesion."""
from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from ..auth import (
    JWT_EXPIRE_MINUTES,
    SESSION_COOKIE,
    _cookie_secure,
    create_access_token,
    get_current_user,
    require_admin,
)
from ..legacy import legacy
from ..schemas import LoginRequest, PasswordResetRequest, RegisterRequest, RegisterResponse, TokenResponse
from ..seguridad import (
    TIPO_LOGIN,
    TIPO_RESET,
    auditar,
    bloqueo_restante,
    limpiar_fallos,
    registrar_fallo,
    validar_password_nueva,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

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

def _registrar_fallo_login(clave: tuple[str, str], ahora: float) -> None:
    """Compatibilidad con las pruebas y llamadas internas existentes."""
    registrar_fallo(clave[0], clave[1], TIPO_LOGIN)


def _login_bloqueado(clave: tuple[str, str], ahora: float) -> int:
    return bloqueo_restante(clave[0], clave[1], TIPO_LOGIN)


def _limpiar_fallos_login(clave: tuple[str, str]) -> None:
    limpiar_fallos(clave[0], clave[1], TIPO_LOGIN)


def registro_publico_activo() -> bool:
    return (os.getenv("ALLOW_PUBLIC_REGISTER") or "").strip().lower() in {"1", "true", "yes", "on"}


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

    try:
        auth: dict[str, Any] | None = legacy.validar_login_bd(request.usuario, request.password)
    except Exception as exc:  # noqa: BLE001 - pyodbc puede fallar por red/servidor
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
    token = create_access_token(auth)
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

    Reproduce las reglas del RegisterWindow del legado y nunca permite crear
    un DUENO: el rol y los permisos quedan fijos en el INSERT.
    """
    if not registro_publico_activo():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El registro público está deshabilitado.",
        )

    extras = request.model_extra or {}
    if str(extras.get("rol", "")).strip().upper() == "DUENO":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se puede crear una cuenta con rol DUENO.",
        )

    nombre = request.nombre.strip()
    usuario = request.usuario.strip()
    password = request.password
    confirmar = request.confirmar_password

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
    if " " in usuario:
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

    existe = legacy.db_fetchone(
        "SELECT 1 FROM dbo.empleado WHERE usuario=? AND ISNULL(eliminado,0)=0;",
        (usuario,),
    )
    if existe:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El usuario ingresado ya está en uso.",
        )

    # Fecha CDMX del legado (get_cdmx_now_naive) para las columnas de auditoria.
    fecha = legacy.get_cdmx_now_naive()
    try:
        legacy.db_execute(
            INSERT_REGISTRO,
            (nombre, usuario, legacy.hash_password(password), fecha, fecha),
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
    request: PasswordResetRequest,
    http_request: Request,
    user: dict[str, Any] = Depends(require_admin),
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

    fila_dueno = legacy.db_fetchone(
        "SELECT password_hash FROM dbo.empleado WHERE id_empleado=? AND UPPER(LTRIM(RTRIM(rol)))='DUENO' AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
        (user["id_empleado"],),
    )
    if not fila_dueno or not legacy.verify_password(request.password_actual, fila_dueno[0]):
        registrar_fallo(user["usuario"], ip, TIPO_RESET)
        _auditar(usuario_objetivo, "password_reset", False, ip, "Contrasena actual del DUENO incorrecta")
        raise HTTPException(status_code=401, detail="No se pudo verificar la contraseña actual.")

    limpiar_fallos(user["usuario"], ip, TIPO_RESET)
    objetivo = legacy.db_fetchone(
        "SELECT id_empleado FROM dbo.empleado WHERE usuario=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
        (usuario_objetivo,),
    )
    if not objetivo:
        _auditar(usuario_objetivo, "password_reset", False, ip, "Usuario objetivo inexistente o inactivo")
        raise HTTPException(status_code=404, detail="No se encontró el usuario activo indicado.")

    legacy.db_execute(
        "UPDATE dbo.empleado SET password_hash=?, [password]='', password_actualizada_en=SYSUTCDATETIME() WHERE id_empleado=?;",
        (legacy.hash_password(request.password_nueva), int(objetivo[0])),
    )
    _auditar(usuario_objetivo, "password_reset", True, ip, f"Restablecida por DUENO id={user['id_empleado']}")
    return {"mensaje": "Contraseña actualizada correctamente."}


@router.get("/me")
def me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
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
