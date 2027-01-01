"""Aplicacion FastAPI del sistema de tienda.

Arranque:
    .venv\\Scripts\\uvicorn.exe backend.app:app --reload --port 8000
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import autorizaciones, db, red, seguridad
from .auth import SESSION_COOKIE
from .bootstrap import lifespan
from .routers import (
    abasto_router,
    acceso_router,
    analisis_router,
    apartados_router,
    auth_router,
    catalogos_router,
    cfdi_router,
    clientes_router,
    config_router,
    control_router,
    servicios_router,
    timbrado_router,
    dashboard_router,
    devoluciones_router,
    exportes_router,
    facturas_router,
    finanzas_router,
    impresion_router,
    importacion_router,
    historial_router,
    operaciones_router,
    pedidos_router,
    precios_router,
    reportes_router,
    respaldos_router,
    salud_router,
    sucursales_router,
    turnos_router,
    ventas_write_router,
)

_DOCS_ACTIVOS = (os.getenv("ENABLE_API_DOCS") or "").strip().lower() in {"1", "true", "yes", "on"}

app = FastAPI(
    title="Sistema Tienda API",
    description="API de la migracion de interfaz a React",
    version="1.0.6",
    lifespan=lifespan,
    # Swagger y OpenAPI no se publican en la instalacion de escritorio.
    docs_url="/docs" if _DOCS_ACTIVOS else None,
    redoc_url="/redoc" if _DOCS_ACTIVOS else None,
    openapi_url="/openapi.json" if _DOCS_ACTIVOS else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1):\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_CSP = (
    "default-src 'self'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data:; "
    "connect-src 'self' http://localhost:* http://127.0.0.1:* ws://localhost:* ws://127.0.0.1:*"
)
_METODOS_INSEGUROS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@app.middleware("http")
async def seguridad_http(request: Request, call_next):
    """CSRF para la cookie y cabeceras defensivas en la UI.

    Las peticiones con cookie de sesion deben llevar X-Requested-With, una
    cabecera que un formulario cross-site no puede fijar sin preflight. Los
    clientes con Bearer (API/pruebas) no se ven afectados.
    """
    tiene_cookie = bool(request.cookies.get(SESSION_COOKIE))
    usa_bearer = bool((request.headers.get("authorization") or "").strip())
    if (
        request.method.upper() in _METODOS_INSEGUROS
        and tiene_cookie
        and not usa_bearer
        and (request.headers.get("x-requested-with") or "").strip().lower() != "xmlhttprequest"
    ):
        return JSONResponse(
            status_code=403,
            content={"detail": "Solicitud no permitida: falta la cabecera CSRF."},
        )
    response = await call_next(request)
    actor = getattr(request.state, "actor", None)
    ruta = request.scope.get("route")
    if actor and ruta and request.method in _METODOS_INSEGUROS:
        # Sólo la plantilla de ruta y claves numéricas. Nunca el cuerpo ni la consulta.
        ids = " ".join(f"{k}={v}" for k, v in request.path_params.items() if type(v) is int)
        await asyncio.to_thread(
            seguridad.auditar, actor, ruta.name, 200 <= response.status_code < 300,
            request.client.host if request.client else "",
            f"{request.method} {ruta.path} {ids} · HTTP {response.status_code}",
        )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.url.scheme == "https":
        # Solo se emite sobre HTTPS; el escritorio local usa HTTP y no debe
        # quedar fijado a HSTS en el navegador.
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    if (response.headers.get("content-type") or "").lower().startswith("text/html"):
        response.headers.setdefault("Content-Security-Policy", _CSP)
    return response


for router in (
    abasto_router.router,
    acceso_router.router,
    analisis_router.router,
    apartados_router.router,
    autorizaciones.router,
    auth_router.router,
    catalogos_router.router,
    cfdi_router.router,
    clientes_router.router,
    config_router.router,
    control_router.router,
    servicios_router.router,
    timbrado_router.router,
    config_router.identidad_router,
    dashboard_router.router,
    devoluciones_router.router,
    exportes_router.router,
    facturas_router.router,
    finanzas_router.router,
    impresion_router.router,
    importacion_router.router,
    historial_router.router,
    operaciones_router.router,
    pedidos_router.router,
    precios_router.router,
    reportes_router.router,
    respaldos_router.router,
    salud_router.router,
    red.router,
    sucursales_router.router,
    turnos_router.router,
    ventas_write_router.router,
):
    app.include_router(router)


@app.get("/api/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}


app.get("/api/health/db", tags=["health"])(salud_router.db)


@app.exception_handler(db.DatabaseUnavailable)
async def base_no_disponible(_request: Request, _exc: db.DatabaseUnavailable) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={
            "detail": "Conexión interrumpida. Verifica el historial antes de repetir una operación."
        },
        headers={"Retry-After": "2"},
    )


def _frontend_dist() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "frontend" / "dist"


_DIST = _frontend_dist()
if (_DIST / "assets").is_dir():
    # La app de escritorio sirve el build de React desde el mismo servidor.
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/{ruta:path}", include_in_schema=False)
    def frontend(ruta: str) -> FileResponse:
        if ruta.startswith("api/") or ruta == "api":
            raise HTTPException(status_code=404, detail="Endpoint no encontrado")
        candidato = (_DIST / ruta).resolve()
        if candidato.is_file() and _DIST in candidato.parents:
            return FileResponse(candidato)
        return FileResponse(_DIST / "index.html")
