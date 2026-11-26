"""Subida de facturas PDF de compras.

El legado guardaba la RUTA ABSOLUTA del PDF en el campo «N° Factura»
(poe_final_2.2.py:4979-5000: QFileDialog -> ``os.path.abspath(pdf_path)``).
El navegador no expone rutas locales: el archivo se sube al servidor y se
devuelve su ruta absoluta real para guardarla en el campo del SP de compras.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import threading
import unicodedata
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from ..auth import require_permission

logger = logging.getLogger(__name__)

# En el ejecutable (PyInstaller) los datos se escriben bajo _MEIPASS, igual que
# en backend/legacy.py; en desarrollo la raíz es el padre de backend/.
RAIZ_PROYECTO = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
_VARIABLE_ENTORNO = "FACTURAS_COMPRAS_DIR"
_VALOR_ENTORNO_AL_IMPORTAR = os.getenv(_VARIABLE_ENTORNO, "").strip()


def _resolver_directorio(valor: str | None) -> Path:
    valor = (valor or "").strip()
    return Path(valor).expanduser() if valor else RAIZ_PROYECTO / "facturas_compras"


# Directorio expuesto: se puede importar o parchear desde los tests.
FACTURAS_COMPRAS_DIR = _resolver_directorio(_VALOR_ENTORNO_AL_IMPORTAR)

router = APIRouter(prefix="/api/compras", tags=["facturas"])
_LOCK_FACTURAS = threading.Lock()

PERMISO_COMPRAS = "puede_crear_compras"
MAX_BYTES_PDF = 10 * 1024 * 1024
# dbo.compra.numero_factura se amplió a NVARCHAR(500) en 0004; la ruta
# absoluta del PDF debe caber en ese campo.
MAX_LONGITUD_RUTA_FACTURA = 500


def _ruta_factura_valida(destino: Path) -> bool:
    return len(str(destino)) <= MAX_LONGITUD_RUTA_FACTURA


try:
    MAX_BYTES_DIRECTORIO = max(MAX_BYTES_PDF, int(os.getenv("FACTURAS_COMPRAS_MAX_BYTES", str(2 * 1024**3))))
except ValueError:
    MAX_BYTES_DIRECTORIO = 2 * 1024**3


def _peso_directorio(directorio: Path) -> int:
    total = 0
    try:
        for entrada in os.scandir(directorio):
            if entrada.is_file() and entrada.name.lower().endswith(".pdf"):
                total += entrada.stat().st_size
    except OSError:
        logger.warning("No se pudo medir el directorio de facturas", exc_info=True)
    return total


def _directorio_activo() -> Path:
    """Respeta cambios en caliente de la variable de entorno y el parcheo de la constante."""
    valor_actual = os.getenv(_VARIABLE_ENTORNO, "").strip()
    if valor_actual != _VALOR_ENTORNO_AL_IMPORTAR:
        return _resolver_directorio(valor_actual)
    return FACTURAS_COMPRAS_DIR


def _nombre_seguro(nombre: str | None) -> str:
    """Sólo el basename, con caracteres seguros (ni separadores ni ../)."""
    # PureWindowsPath recorta tanto '\\' como '/', cubriendo rutas de ambos SO.
    base = PureWindowsPath((nombre or "").replace("\x00", "")).name
    # Quita acentos para que el nombre sea estable en cualquier filesystem.
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    if not base:
        raise HTTPException(status_code=400, detail="El nombre del archivo PDF no es válido.")
    if len(base) > 120:
        extension = Path(base).suffix[:10]
        base = base[: 120 - len(extension)] + extension
    return base


def _guardar_pdf(pdf: UploadFile, directorio: Path, nombre: str) -> Path:
    """Mide la cuota y escribe el PDF; el llamador mantiene el lock."""
    peso_actual = _peso_directorio(directorio)
    if peso_actual >= MAX_BYTES_DIRECTORIO:
        pdf.file.close()
        raise HTTPException(
            status_code=413,
            detail="La carpeta de facturas alcanzó su límite de almacenamiento. "
            "Depura facturas antiguas antes de subir otra.",
        )

    destino = directorio / nombre
    if destino.exists():
        marca = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        base, extension = Path(nombre).stem, Path(nombre).suffix
        destino = directorio / f"{base}_{marca}{extension}"
        consecutivo = 1
        while destino.exists():
            destino = directorio / f"{base}_{marca}_{consecutivo}{extension}"
            consecutivo += 1

    try:
        ruta_absoluta = destino.resolve()
    except OSError as exc:
        pdf.file.close()
        logger.exception("Ruta de destino inválida para la factura")
        raise HTTPException(status_code=500, detail="Ruta de destino inválida.") from exc
    if not _ruta_factura_valida(ruta_absoluta):
        pdf.file.close()
        raise HTTPException(
            status_code=400,
            detail="La ruta del PDF es demasiado larga para guardarla en la compra.",
        )
    if ruta_absoluta.parent != directorio.resolve():
        pdf.file.close()
        raise HTTPException(status_code=400, detail="Ruta de destino fuera del directorio de facturas.")

    creado = False
    total = 0
    try:
        with ruta_absoluta.open("xb") as salida:
            creado = True
            while True:
                bloque = pdf.file.read(1024 * 1024)
                if not bloque:
                    break
                total += len(bloque)
                if total > MAX_BYTES_PDF:
                    raise HTTPException(
                        status_code=413,
                        detail="El PDF de la factura supera el límite de 10 MB.",
                    )
                if peso_actual + total > MAX_BYTES_DIRECTORIO:
                    raise HTTPException(
                        status_code=413,
                        detail="La carpeta de facturas alcanzó su límite de almacenamiento.",
                    )
                salida.write(bloque)
    except HTTPException:
        if creado:
            try:
                ruta_absoluta.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    except OSError as exc:
        if creado:
            try:
                ruta_absoluta.unlink(missing_ok=True)
            except OSError:
                pass
        logger.exception("No se pudo guardar el PDF de la factura")
        raise HTTPException(
            status_code=500, detail="No se pudo guardar el PDF de la factura."
        ) from exc
    finally:
        pdf.file.close()
    return ruta_absoluta

@router.get("/factura-pdf/directorio")
def directorio_facturas(
    _user: dict[str, Any] = Depends(require_permission(PERMISO_COMPRAS)),
) -> dict[str, Any]:
    """Directorio donde se guardan los PDF de facturas de compras."""
    return {"directorio": str(_directorio_activo())}


@router.post("/factura-pdf")
def subir_factura_pdf(
    archivo: UploadFile | None = File(None, description="PDF de la factura de compra"),
    file: UploadFile | None = File(None, description="Alias de 'archivo'"),
    _user: dict[str, Any] = Depends(require_permission(PERMISO_COMPRAS)),
) -> dict[str, Any]:
    """Guarda el PDF y devuelve la ruta absoluta que el legado ponía en el campo."""
    pdf = archivo or file
    if pdf is None:
        raise HTTPException(status_code=400, detail="Selecciona un archivo PDF para la factura.")

    nombre = _nombre_seguro(pdf.filename)
    if Path(nombre).suffix.lower() != ".pdf":
        pdf.file.close()
        raise HTTPException(status_code=400, detail="El archivo de la factura debe ser un PDF.")

    try:
        cabecera = pdf.file.read(1024)
        pdf.file.seek(0)
    except OSError as exc:
        pdf.file.close()
        raise HTTPException(status_code=400, detail="No se pudo leer el archivo de la factura.") from exc
    if not cabecera.lstrip().startswith(b"%PDF-"):
        pdf.file.close()
        raise HTTPException(status_code=400, detail="El archivo no tiene cabecera de PDF.")

    directorio = _directorio_activo()
    try:
        directorio.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        pdf.file.close()
        logger.exception("No se pudo crear el directorio de facturas")
        raise HTTPException(
            status_code=500, detail="No se pudo preparar el directorio de facturas."
        ) from exc

    # La cuota y la escritura se serializan: dos subidas simultáneas no pueden
    # medir el mismo espacio libre y superar juntas el límite del directorio.
    with _LOCK_FACTURAS:
        ruta_absoluta = _guardar_pdf(pdf, directorio, nombre)
    return {"ok": True, "ruta": str(ruta_absoluta), "nombre": ruta_absoluta.name}
