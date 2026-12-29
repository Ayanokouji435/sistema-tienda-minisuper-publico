"""Interfaz de escritorio clásica. Mantener el runtime del sistema para ODBC."""

import sys

if sys.platform == "win32":
    import ctypes

    # Qt 5.15 incluye una versión anterior que impide cargar ODBC Driver 18.
    try:
        _runtime = ctypes.WinDLL("msvcp140.dll", winmode=0x800)
    except OSError:
        _runtime = None
