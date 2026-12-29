from __future__ import annotations

import logging
import sys

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication, QMessageBox

from backend.ajustes import looks_like_pending_granel_migration
from backend.config import APP_MAINTENANCE_INTERVAL_MIN
from backend.db import close_all_pool_connections, wait_for_db
from backend.respaldos import (
    asegurar_tabla_historial_respaldos_bd,
    ejecutar_respaldo_automatico_cli,
)
from desktop.qt.acceso import LoginWindow
from desktop.qt.estilos import STYLE

logger = logging.getLogger(__name__)


def install_runtime_health_checks(app):
    """Activa limpieza periodica para jornadas largas sin reiniciar la app."""
    try:
        app.aboutToQuit.connect(close_all_pool_connections)
    except Exception:
        logger.exception("No se pudo conectar limpieza al cierre de la app")

    timer = QTimer(app)
    timer.setInterval(APP_MAINTENANCE_INTERVAL_MIN * 60 * 1000)
    timer.timeout.connect(
        lambda: (
            logger.info("Mantenimiento: cerrando conexiones SQL inactivas"),
            close_all_pool_connections(),
        )
    )
    timer.start()
    app._runtime_health_timer = timer
    return timer


def main():
    if any(arg.lower() in {"--backup-auto", "--respaldo-automatico"} for arg in sys.argv[1:]):
        sys.exit(ejecutar_respaldo_automatico_cli())

    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    install_runtime_health_checks(app)

    # Esperar a que SQL Server (Docker) esté listo antes de continuar
    try:
        wait_for_db()
    except RuntimeError as _db_err:
        QMessageBox.critical(
            None,
            "Sin conexión a la base de datos ❌",
            str(_db_err),
        )
        sys.exit(1)

    try:
        asegurar_tabla_historial_respaldos_bd()
    except Exception as _schema_err:
        logger.exception("No se pudo preparar el esquema de la base de datos")
        QMessageBox.critical(
            None,
            "Error de esquema",
            f"No se pudo preparar la base de datos para iniciar el sistema.\n\n{_schema_err}",
        )
        sys.exit(1)
    try:
        if looks_like_pending_granel_migration():
            QMessageBox.warning(
                None,
                "Migración pendiente de granel",
                "Se detectaron productos a granel con datos que todavía parecen estar en kilos.\n\n"
                "Antes de vender o comprar granel, ejecuta el script de migración a gramos y luego vuelve a abrir el sistema.",
            )
    except Exception:
        logger.exception("No se pudo verificar el estado de migración de granel")
    window = LoginWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
