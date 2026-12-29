from __future__ import annotations

import logging
import os
from typing import Any

from PyQt5.QtCore import QSize, Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.config import DB_NAME
from backend.credenciales import validar_login_bd
from backend.respaldos import (
    abrir_carpeta_respaldos_bd,
    crear_respaldo_manual_bd,
    instalar_tarea_respaldo_automatico,
    listar_respaldos_bd,
    obtener_historial_respaldos_bd,
    resolver_carpeta_respaldos_bd,
    restaurar_respaldo_bd,
)
from desktop.qt.componentes import (
    StatusBarLite,
    build_submenu_header,
    enhance_table_visuals,
)
from desktop.qt.dialogos import autorizar, confirm_action, show_error, show_warn
from desktop.qt.estilos import (
    DARK_BORDER,
    DARK_FIELD,
    PAGE_TITLE_STYLE,
    SECTION_TITLE_STYLE,
)
from desktop.qt.tareas import DataWorker, start_managed_worker

logger = logging.getLogger(__name__)


class BackupManagementView(QWidget):
    """Vista de administracion de respaldos disponible solo para el panel del dueno."""

    def __init__(self, auth: dict[str, Any], status: StatusBarLite | None = None, parent=None):
        super().__init__(parent)
        self.auth = auth
        self.status = status
        self._maintenance_worker = None
        self._maintenance_busy = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        title = QLabel("Respaldos de base de datos")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        layout.addWidget(build_submenu_header(title, logo_height=120, logo_width=220))

        self.lbl_folder = QLabel()
        self.lbl_folder.setWordWrap(True)
        self.lbl_folder.setStyleSheet(
            f"background:{DARK_FIELD}; border:1px solid {DARK_BORDER}; "
            "border-radius:8px; padding:10px; font-size:14px;"
        )
        layout.addWidget(self.lbl_folder)

        buttons = QHBoxLayout()
        self.btn_backup = QPushButton("Crear respaldo")
        self.btn_restore = QPushButton("Restaurar respaldo")
        self.btn_open = QPushButton("Abrir carpeta")
        self.btn_auto = QPushButton("Activar automatico")
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_backup.setObjectName("mainButton")
        button_icon_size = QSize(18, 18)
        for btn, standard_icon in [
            (self.btn_backup, QStyle.SP_DialogSaveButton),
            (self.btn_restore, QStyle.SP_DialogOpenButton),
            (self.btn_open, QStyle.SP_DirOpenIcon),
            (self.btn_auto, QStyle.SP_BrowserReload),
            (self.btn_refresh, QStyle.SP_BrowserReload),
        ]:
            btn.setIcon(self.style().standardIcon(standard_icon))
            btn.setIconSize(button_icon_size)
        for btn in [
            self.btn_backup,
            self.btn_restore,
            self.btn_open,
            self.btn_auto,
            self.btn_refresh,
        ]:
            btn.setMinimumHeight(38)
            buttons.addWidget(btn)
        buttons.addStretch()
        layout.addLayout(buttons)

        self.lbl_files = QLabel("Respaldos locales")
        self.lbl_files.setStyleSheet(SECTION_TITLE_STYLE)
        layout.addWidget(self.lbl_files)

        self.table_files = QTableWidget()
        self.table_files.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_files.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_files.setEditTriggers(QAbstractItemView.NoEditTriggers)
        enhance_table_visuals(self.table_files, row_height=32)
        layout.addWidget(self.table_files, 2)

        self.lbl_history = QLabel("Historial de la base de datos")
        self.lbl_history.setStyleSheet(SECTION_TITLE_STYLE)
        layout.addWidget(self.lbl_history)

        self.table_history = QTableWidget()
        self.table_history.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_history.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_history.setEditTriggers(QAbstractItemView.NoEditTriggers)
        enhance_table_visuals(self.table_history, row_height=30)
        layout.addWidget(self.table_history, 1)

        self.btn_backup.clicked.connect(self.create_backup)
        self.btn_restore.clicked.connect(self.restore_backup)
        self.btn_open.clicked.connect(self.open_folder)
        self.btn_auto.clicked.connect(self.install_automatic_backup)
        self.btn_refresh.clicked.connect(self.refresh)

        self.refresh()

    def _set_busy(self, busy: bool):
        for btn in [
            self.btn_backup,
            self.btn_restore,
            self.btn_open,
            self.btn_auto,
            self.btn_refresh,
        ]:
            btn.setEnabled(not busy)
        if busy:
            QApplication.setOverrideCursor(Qt.WaitCursor)
        else:
            QApplication.restoreOverrideCursor()
        QApplication.processEvents()

    def _info(self, message: str):
        if self.status:
            self.status.info(message)

    def _confirm_admin_password(self, action: str) -> bool:
        usuario = str(self.auth.get("usuario") or "").strip()
        if not usuario:
            show_warn(
                self,
                "Validacion requerida",
                "No se encontro el usuario administrador de la sesion actual.",
            )
            return False
        password, ok = QInputDialog.getText(
            self,
            "Confirmar administrador",
            f"Escribe la contrasena de {usuario} para {action}:",
            QLineEdit.Password,
        )
        if not ok:
            return False
        try:
            auth = validar_login_bd(usuario, password)
        except Exception as exc:
            logger.exception("No se pudo completar la operación de respaldo")
            show_error(self, "No se pudo validar", str(exc))
            return False
        if (
            not auth
            or auth.get("rol") != "DUENO"
            or int(auth.get("id_empleado", 0)) != int(self.auth.get("id_empleado", 0))
        ):
            show_warn(
                self, "Credenciales incorrectas", "La contrasena del administrador no es correcta."
            )
            return False
        return True

    def _selected_backup_path(self) -> str | None:
        selection = (
            self.table_files.selectionModel().selectedRows()
            if self.table_files.selectionModel()
            else []
        )
        if not selection:
            return None
        item = self.table_files.item(selection[0].row(), 0)
        return item.data(Qt.UserRole) if item is not None else None

    def _run_maintenance_task(self, message: str, worker_fn, on_success, error_title: str):
        current = getattr(self, "_maintenance_worker", None)
        if isinstance(current, DataWorker) and current.isRunning():
            show_warn(self, "Operacion en curso", "Espera a que termine la operacion actual.")
            return

        self._maintenance_busy = True
        self._set_busy(True)
        self._info(message)
        worker = DataWorker(worker_fn)

        def _finish():
            if self._maintenance_busy:
                self._maintenance_busy = False
                self._set_busy(False)

        def _handle_success(result):
            _finish()
            try:
                self.refresh()
            except Exception:
                logger.exception(
                    "No se pudo actualizar la vista de respaldos despues de la operacion"
                )
            on_success(result)

        def _handle_error(error):
            _finish()
            show_error(self, error_title, error)

        worker.finished.connect(_finish)
        start_managed_worker(
            self,
            "_maintenance_worker",
            worker,
            _handle_success,
            _handle_error,
        )

    def _fill_files_table(self, backups: list[dict[str, Any]]):
        headers = ["Archivo", "Fecha", "Tamano", "Ruta"]
        self.table_files.setColumnCount(len(headers))
        self.table_files.setHorizontalHeaderLabels(headers)
        self.table_files.setRowCount(len(backups))
        for row_idx, backup in enumerate(backups):
            values = [
                backup.get("nombre", ""),
                backup.get("fecha_modificacion_texto", ""),
                backup.get("tamano_texto", ""),
                backup.get("ruta", ""),
            ]
            for col_idx, value in enumerate(values):
                item = QTableWidgetItem(str(value or ""))
                if col_idx == 0:
                    item.setData(Qt.UserRole, backup.get("ruta", ""))
                self.table_files.setItem(row_idx, col_idx, item)
        self.table_files.resizeColumnsToContents()
        self.table_files.horizontalHeader().setStretchLastSection(True)

    def _fill_history_table(self, history: list[dict[str, Any]]):
        headers = ["Fecha", "Operacion", "Estado", "Archivo", "Tamano", "Mensaje"]
        self.table_history.setColumnCount(len(headers))
        self.table_history.setHorizontalHeaderLabels(headers)
        self.table_history.setRowCount(len(history))
        for row_idx, item_data in enumerate(history):
            values = [
                item_data.get("fecha_texto", ""),
                item_data.get("operacion", ""),
                item_data.get("estado", ""),
                os.path.basename(str(item_data.get("archivo") or "")),
                item_data.get("tamano_texto", ""),
                item_data.get("mensaje", ""),
            ]
            for col_idx, value in enumerate(values):
                self.table_history.setItem(row_idx, col_idx, QTableWidgetItem(str(value or "")))
        self.table_history.resizeColumnsToContents()
        self.table_history.horizontalHeader().setStretchLastSection(True)

    def refresh(self):
        try:
            folder = resolver_carpeta_respaldos_bd(crear=True)
            self.lbl_folder.setText(f"Carpeta local: {folder}\nBase de datos: {DB_NAME}")
            self._fill_files_table(listar_respaldos_bd(folder))
            try:
                self._fill_history_table(obtener_historial_respaldos_bd())
            except Exception:
                logger.exception("No se pudo cargar historial de respaldos")
                self._fill_history_table([])
            self._info("Respaldos actualizados.")
        except Exception as exc:
            logger.exception("No se pudo completar la operación de respaldo")
            show_error(self, "Error al cargar respaldos", str(exc))

    def create_backup(self):
        if not autorizar(self, self.auth["id_empleado"]):
            return
        self._run_maintenance_task(
            "Creando respaldo de base de datos...",
            crear_respaldo_manual_bd,
            lambda result: QMessageBox.information(
                self,
                "Respaldo creado",
                f"Archivo guardado en:\n{result['ruta']}",
            ),
            "No se pudo crear el respaldo",
        )

    def restore_backup(self):
        if not autorizar(self, self.auth["id_empleado"]):
            return
        folder = resolver_carpeta_respaldos_bd(crear=True)
        selected = self._selected_backup_path() or folder
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar respaldo",
            selected,
            "Respaldos SQL Server (*.bak)",
        )
        if not path:
            return
        detail = (
            f"Base actual: {DB_NAME}\n"
            f"Archivo: {path}\n\n"
            "Se reemplazaran los datos actuales por los del respaldo seleccionado."
        )
        if not confirm_action(self, "restaurar este respaldo", detail):
            return
        if not self._confirm_admin_password("restaurar la base de datos"):
            return
        self._run_maintenance_task(
            "Restaurando base de datos...",
            lambda: restaurar_respaldo_bd(path),
            self._fin_restauracion,
            "No se pudo restaurar",
        )

    def _fin_restauracion(self, resultado):
        QMessageBox.information(
            self,
            "Base restaurada",
            f"Se restauró {resultado['nombre']}. Abre la aplicación para volver a iniciar sesión.",
        )
        QApplication.quit()

    def open_folder(self):
        if not autorizar(self, self.auth["id_empleado"]):
            return
        try:
            folder = abrir_carpeta_respaldos_bd()
            self._info(f"Carpeta abierta: {folder}")
            self.refresh()
        except Exception as exc:
            logger.exception("No se pudo completar la operación de respaldo")
            show_error(self, "No se pudo abrir la carpeta", str(exc))

    def install_automatic_backup(self):
        if not autorizar(self, self.auth["id_empleado"]):
            return
        if not confirm_action(
            self, "activar el respaldo automatico semanal", "Horario: lunes a las 12:00 a. m."
        ):
            return
        self._set_busy(True)
        try:
            result = instalar_tarea_respaldo_automatico()
            QMessageBox.information(
                self,
                "Respaldo automatico activado",
                f"Tarea: {result['nombre']}\nHorario: {result['horario']}",
            )
            self._info("Respaldo automatico semanal activado.")
        except Exception as exc:
            logger.exception("No se pudo completar la operación de respaldo")
            show_error(self, "No se pudo activar el respaldo automatico", str(exc))
        finally:
            self._set_busy(False)
