from __future__ import annotations

import logging
import sys
from datetime import UTC, datetime

from fastapi import HTTPException
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from backend.credenciales import validar_login_bd
from backend.seguridad import (
    auditar,
    bloqueo_restante,
    limpiar_fallos,
    registrar_consulta,
    registrar_fallo,
    registro_publico_activo,
)
from desktop.qt.admin import AdminPanel
from desktop.qt.componentes import (
    APP_TITLE,
    _get_logo_pixmap,
    build_logo_label,
    center_window_on_screen,
    fit_window_to_screen,
)
from desktop.qt.dialogos import show_error, show_warn
from desktop.qt.empleado import EmpleadoPanel
from desktop.qt.estilos import PAGE_TITLE_STYLE, STYLE

logger = logging.getLogger(__name__)


class RegisterWindow(QWidget):
    """Ventana de registro de nuevos empleados o usuarios del sistema."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Registro · {APP_TITLE}")
        self.setMinimumSize(480, 560)
        self.resize(500, 600)
        self.setStyleSheet(STYLE)

        layout = QVBoxLayout()
        layout.setContentsMargins(32, 20, 32, 24)
        layout.setSpacing(10)

        logo = build_logo_label(height=140, width=280)
        layout.addWidget(logo)

        title = QLabel("📝 Crear cuenta de consulta")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(PAGE_TITLE_STYLE)
        layout.addWidget(title)

        info = QLabel("Esta cuenta solo permite ver el inventario y stock disponible.")
        info.setAlignment(Qt.AlignCenter)
        info.setWordWrap(True)
        info.setStyleSheet("font-size:12px; color:#606060; padding:4px 0 12px 0;")
        layout.addWidget(info)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(14)

        self.txt_nombre = QLineEdit()
        self.txt_nombre.setPlaceholderText("Tu nombre completo")
        self.txt_nombre.setMinimumHeight(36)
        form.addRow("Nombre completo:", self.txt_nombre)

        self.new_user = QLineEdit()
        self.new_user.setPlaceholderText("Nombre de usuario (sin espacios)")
        self.new_user.setMinimumHeight(36)
        form.addRow("Usuario:", self.new_user)

        self.new_password = QLineEdit()
        self.new_password.setPlaceholderText("Contraseña")
        self.new_password.setEchoMode(QLineEdit.Password)
        self.new_password.setMinimumHeight(36)
        form.addRow("Contraseña:", self.new_password)

        self.confirm_password = QLineEdit()
        self.confirm_password.setPlaceholderText("Repite la contraseña")
        self.confirm_password.setEchoMode(QLineEdit.Password)
        self.confirm_password.setMinimumHeight(36)
        form.addRow("Confirmar contraseña:", self.confirm_password)

        layout.addLayout(form)
        layout.addSpacing(16)

        btn_register = QPushButton("✅ Crear cuenta")
        btn_register.setObjectName("mainButton")
        btn_register.setMinimumHeight(42)
        btn_register.clicked.connect(self.process_registration)
        layout.addWidget(btn_register)

        btn_back = QPushButton("⬅ Volver al inicio de sesión")
        btn_back.setMinimumHeight(38)
        btn_back.clicked.connect(self.close)
        layout.addWidget(btn_back)

        self.setLayout(layout)
        QTimer.singleShot(0, lambda: center_window_on_screen(self))

    def process_registration(self):
        """Valida datos del formulario y crea un nuevo usuario o empleado."""
        nombre = self.txt_nombre.text().strip()
        usuario = self.new_user.text().strip()
        pwd = self.new_password.text()
        pwd2 = self.confirm_password.text()

        try:
            registrar_consulta(nombre, usuario, pwd, pwd2)
            QMessageBox.information(
                self,
                "Cuenta creada ✅",
                f"Cuenta creada correctamente.\n\n"
                f"Usuario: {usuario}\n\n"
                f"Ya puedes iniciar sesión para consultar el inventario.",
            )
            self.close()

        except HTTPException as exc:
            show_warn(self, "Registro", exc.detail)
        except Exception as e:
            logger.exception("Error al registrar usuario desde pantalla pública")
            show_error(self, "Error al crear cuenta ❌", str(e))


class LoginWindow(QWidget):
    """Ventana de inicio de sesión y autenticación."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.setFixedSize(460, 540)
        self.setStyleSheet(STYLE)
        _pix_icon = _get_logo_pixmap()
        if _pix_icon and not _pix_icon.isNull():
            self.setWindowIcon(QIcon(_pix_icon))

        self.intentos = 0
        layout = QVBoxLayout()
        layout.setContentsMargins(22, 18, 22, 22)
        layout.setSpacing(10)

        logo = build_logo_label(height=220, width=220)

        self.user = QLineEdit()
        self.user.setPlaceholderText("👤 Usuario")

        self.password = QLineEdit()
        self.password.setPlaceholderText("🔒 Contraseña")
        self.password.setEchoMode(QLineEdit.Password)

        btn = QPushButton("🔑 Iniciar Sesión")
        btn.setObjectName("mainButton")
        btn.clicked.connect(self.login)
        btn.setDefault(True)
        btn.setAutoDefault(True)

        self.user.returnPressed.connect(self.login)
        self.password.returnPressed.connect(self.login)

        btn_reg = QPushButton("📝 ¿No tienes cuenta? Regístrate")
        btn_reg.clicked.connect(self.open_register)
        btn_reg.setVisible(registro_publico_activo())

        layout.addWidget(logo, 0, Qt.AlignHCenter)
        layout.addSpacing(6)
        layout.addWidget(self.user)
        layout.addWidget(self.password)
        layout.addWidget(btn)
        layout.addWidget(btn_reg)
        layout.addStretch(1)
        self.setLayout(layout)
        QTimer.singleShot(0, lambda: center_window_on_screen(self))

    def open_register(self):
        if not registro_publico_activo():
            return
        self.reg_window = RegisterWindow()
        self.reg_window.show()
        self.reg_window.raise_()
        self.reg_window.activateWindow()

    def login(self):
        """Valida credenciales y abre el panel correspondiente según el rol del empleado."""
        usuario = self.user.text().strip()
        contraseña = self.password.text()

        try:
            ip = "127.0.0.1"
            if bloqueo_restante(usuario, ip):
                show_warn(self, "Acceso bloqueado", "Espera antes de volver a intentarlo.")
                return
            inicio = datetime.now(UTC).replace(tzinfo=None)
            auth = validar_login_bd(usuario, contraseña)
            if auth:
                limpiar_fallos(usuario, ip)
            else:
                registrar_fallo(usuario, ip)
            auditar(usuario, "login" if auth else "login_fallido", bool(auth), ip, "Escritorio")
        except Exception:
            logger.exception("No se pudo validar el acceso")
            show_error(self, "Error BD ❌", "No se pudo verificar el acceso.")
            return

        if auth:
            auth["_inicio"] = inicio
            if auth["rol"] == "DUENO":
                self.window = AdminPanel(auth)
            else:
                self.window = EmpleadoPanel(auth)
            self.window.show()
            self.window.raise_()
            self.window.activateWindow()
            QTimer.singleShot(
                0,
                lambda w=self.window: fit_window_to_screen(
                    w, width_ratio=0.94, height_ratio=0.92, min_width=1120, min_height=720
                ),
            )
            self.close()
            return

        self.intentos += 1
        show_warn(
            self,
            "Credenciales incorrectas ❌",
            f"Usuario o contraseña incorrectos.\nIntento {self.intentos} de 3",
        )
        if self.intentos >= 3:
            show_error(
                self,
                "Acceso bloqueado 🚫",
                "Has superado los 3 intentos permitidos.\nEl sistema se cerrará.",
            )
            sys.exit()
