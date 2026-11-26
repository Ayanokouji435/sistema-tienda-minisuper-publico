"""Puente temporal hacia la logica SQL del sistema legado (PyQt5).

Carga ``poe_final_2.2.py`` sin abrir ninguna ventana (QT_QPA_PLATFORM=offscreen)
y expone ese modulo para que los routers reutilicen las consultas, stored
procedures y reglas de negocio ya existentes.

Este puente es una etapa intermedia: la logica se extraera a modulos propios
del backend en cuanto la interfaz web este funcionando.
"""
# ``poe_final_2.2.py`` es código propio del titular; se carga tal cual, sin modificarlo.
from __future__ import annotations

import importlib.util
import logging
import os
import re
import sys
import tempfile
from pathlib import Path
from types import ModuleType

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# En el ejecutable (PyInstaller onefile/onedir) los datos se extraen a _MEIPASS.
_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
_LEGACY_FILE = _ROOT / "poe_final_2.2.py"


class _RedactarUsuario(logging.Filter):
    """Redacta nombres de usuario: ``usuario 'nombre'`` -> ``usuario <redactado>``."""

    _PATRON = re.compile(r"usuario\s+'[^']*'", re.IGNORECASE)

    def filter(self, record: logging.LogRecord) -> bool:
        mensaje = record.getMessage()
        redactado = self._PATRON.sub("usuario <redactado>", mensaje)
        if redactado != mensaje:
            record.msg = redactado
            record.args = ()
        return True


def _instalar_filtro_redaccion() -> None:
    """Redacta en todos los handlers del root, incluido el del lanzador."""
    filtro = _RedactarUsuario()
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, _RedactarUsuario) for f in handler.filters):
            handler.addFilter(filtro)


def _configurar_logging_legado() -> None:
    """Evita que el ``basicConfig(filename=...)`` del legado escriba en el CWD.

    El modulo legado hace (poe_final_2.2.py:58-62)::

        logging.basicConfig(filename="sistema_tienda.log", ...)

    Al ejecutar el .exe el directorio de trabajo puede ser de solo lectura, y
    esa ruta relativa fallaria. Registrando antes un FileHandler en un
    directorio escribible, ``basicConfig`` no hace nada (el root ya tiene
    handlers) y el log sigue funcionando. No se altera ninguna otra parte del
    puente; en particular se conserva ``pyodbc.pooling = False`` del legado
    (poe_final_2.2.py:65-68) por ser estable con sus hilos.
    """
    _instalar_filtro_redaccion()
    root = logging.getLogger()
    if any(isinstance(handler, logging.FileHandler) for handler in root.handlers):
        # El lanzador de escritorio ya configuro su propio log en %TEMP%.
        return

    candidatos = [Path(tempfile.gettempdir()), _ROOT]
    for carpeta in candidatos:
        if not carpeta.is_dir():
            continue
        try:
            handler = logging.FileHandler(
                carpeta / "sistema_tienda.log", encoding="utf-8"
            )
        except OSError:
            continue
        handler.setLevel(logging.INFO)
        handler.addFilter(_RedactarUsuario())
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        )
        root.addHandler(handler)
        if root.level == logging.NOTSET or root.level > logging.INFO:
            root.setLevel(logging.INFO)
        return

    # Ultimo recurso: si no hay ningun handler, un NullHandler tambien hace que
    # basicConfig no intente crear el archivo en un CWD de solo lectura.
    if not root.handlers:
        root.addHandler(logging.NullHandler())


def _load_legacy() -> ModuleType:
    if not _LEGACY_FILE.exists():
        raise RuntimeError(f"No se encontro el modulo legado: {_LEGACY_FILE}")
    spec = importlib.util.spec_from_file_location("tienda_legacy", _LEGACY_FILE)
    if spec is None or spec.loader is None:
        raise RuntimeError("No se pudo preparar la carga del modulo legado")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    _configurar_logging_legado()
    spec.loader.exec_module(module)
    return module


legacy = _load_legacy()
