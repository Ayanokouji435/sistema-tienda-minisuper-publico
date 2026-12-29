from __future__ import annotations

import logging
from typing import Any

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from backend.db import fetchall
from backend.permisos import AJUSTAR
from desktop.qt.componentes import (
    APP_TITLE,
    AdaptiveStackedWidget,
    FormView,
    StatusBarLite,
    TableView,
    _get_logo_pixmap,
    fit_window_to_screen,
)
from desktop.qt.compras import PurchaseCreateView
from desktop.qt.dialogos import autorizar, confirm_action, show_error
from desktop.qt.estilos import DARK_TEXT, STYLE
from desktop.qt.inventario import (
    EmployeeConsultView,
    InventoryAdjustmentView,
    InventoryView,
)
from desktop.qt.ventas import SalesView

logger = logging.getLogger(__name__)


class EmpleadoPanel(QMainWindow):
    """Panel principal para empleados con acceso limitado según rol operativo."""

    def __init__(self, auth: dict[str, Any]):
        super().__init__()
        self.auth = auth
        self.id_empleado = auth["id_empleado"]
        self.nombre_empleado = auth["nombre"]

        self.setWindowTitle(f"👨‍💼 {APP_TITLE}")
        self.resize(1180, 720)
        self.setStyleSheet(STYLE)
        _pix_icon = _get_logo_pixmap()
        if _pix_icon and not _pix_icon.isNull():
            self.setWindowIcon(QIcon(_pix_icon))

        main_widget = QWidget()
        layout = QHBoxLayout()

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(220)
        sidebar_layout = QVBoxLayout()
        sidebar_layout.setContentsMargins(12, 14, 12, 14)
        sidebar_layout.setSpacing(10)

        self.btn_consulta = QPushButton("🔎 Consulta de productos")
        self.btn_consulta.clicked.connect(self.show_consulta)
        self.btn_inventario = QPushButton("📦 Inventario")
        self.btn_inventario.clicked.connect(self.show_inventario)
        self.btn_ventas = QPushButton("💰 Ventas")
        self.btn_ventas.clicked.connect(self.show_ventas)
        self.btn_compras = QPushButton("🛒 Compras")
        self.btn_compras.clicked.connect(self.show_compras)
        self.btn_ajustes = QPushButton("🛠 Ajuste inventario")
        self.btn_ajustes.clicked.connect(self.show_ajustes)
        self.btn_promociones = QPushButton("🎁 Promociones")
        self.btn_promociones.clicked.connect(self.show_promociones)
        self.btn_categorias = QPushButton("🗂 Categorías")
        self.btn_categorias.clicked.connect(self.show_categorias)

        for btn in [
            self.btn_consulta,
            self.btn_inventario,
            self.btn_ventas,
            self.btn_compras,
            self.btn_ajustes,
            self.btn_promociones,
            self.btn_categorias,
        ]:
            sidebar_layout.addWidget(btn)

        self.btn_consulta.setVisible(bool(self.auth.get("puede_ver_productos")))
        self.btn_inventario.setVisible(bool(self.auth.get("puede_ver_stock")))
        self.btn_ventas.setVisible(
            bool(self.auth.get("puede_crear_ventas") or self.auth.get("puede_ver_ventas"))
        )
        self.btn_compras.setVisible(bool(self.auth.get("puede_crear_compras")))
        self.btn_ajustes.setVisible(
            bool(
                self.auth.get("puede_editar_inventario")
                or self.auth.get("puede_ajustar_inventario")
            )
        )
        self.btn_promociones.setVisible(bool(self.auth.get("puede_gestionar_promociones")))
        self.btn_categorias.setVisible(bool(self.auth.get("puede_gestionar_categorias")))

        sidebar_layout.addStretch()
        logout_btn = QPushButton("🚪 Cerrar Sesión")
        logout_btn.setObjectName("logoutButton")
        logout_btn.clicked.connect(self.logout)
        sidebar_layout.addWidget(logout_btn)
        sidebar.setLayout(sidebar_layout)

        right = QVBoxLayout()
        self.stack = AdaptiveStackedWidget()
        self.status = StatusBarLite()
        dash = QWidget()
        dl = QVBoxLayout()
        dl.addStretch()
        lbl = QLabel(f"Bienvenido a {APP_TITLE}")
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setStyleSheet("font-size:26px; font-weight:bold;")
        dl.addWidget(lbl)
        sub = QLabel(f"Empleado: {self.nombre_empleado}")
        sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet(f"font-size:14px; color:{DARK_TEXT};")
        dl.addWidget(sub)
        dl.addStretch()
        dash.setLayout(dl)

        self.consulta = EmployeeConsultView(
            status=self.status, defer_load=True, ver_stock=bool(auth.get("puede_ver_stock"))
        )
        self.inventario = InventoryView(status=self.status, defer_load=True)
        self.ventas = SalesView(
            status=self.status,
            id_empleado=self.id_empleado,
            cashier_name=self.nombre_empleado,
            defer_load=True,
        )
        self.ventas.ver_historial = bool(auth.get("puede_ver_ventas"))
        self.ventas.tbl_hist.setVisible(self.ventas.ver_historial)
        self.ventas.btn_export.setVisible(
            self.ventas.ver_historial and bool(auth.get("puede_exportar_reportes"))
        )
        self.ventas.btn_save.setEnabled(bool(auth.get("puede_crear_ventas")))
        self.compras = PurchaseCreateView(
            status=self.status, id_empleado=self.id_empleado, defer_load=True
        )
        self.compras.btn_export_hist.setVisible(bool(auth.get("puede_exportar_reportes")))
        self.ajustes = InventoryAdjustmentView(
            self.id_empleado, status=self.status, defer_load=True
        )
        self.table_view = TableView()
        self.form_view = FormView()

        for w in [
            dash,
            self.consulta,
            self.inventario,
            self.ventas,
            self.compras,
            self.ajustes,
            self.table_view,
            self.form_view,
        ]:
            w.setMinimumSize(0, 0)
            w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.stack.addWidget(w)

        right.addWidget(self.stack)
        right.addWidget(self.status)
        right_widget = QWidget()
        right_widget.setLayout(right)

        layout.addWidget(sidebar)
        layout.addWidget(right_widget)
        main_widget.setLayout(layout)
        self.setCentralWidget(main_widget)
        self.stack.setCurrentIndex(0)
        QTimer.singleShot(
            0,
            lambda: fit_window_to_screen(
                self, width_ratio=0.93, height_ratio=0.90, min_width=1080, min_height=700
            ),
        )

    def show_consulta(self):
        if not autorizar(self, self.id_empleado, "puede_ver_productos"):
            return
        self.stack.setCurrentIndex(1)
        self.consulta.refresh()

    def show_inventario(self):
        if not autorizar(self, self.id_empleado, "puede_ver_stock"):
            return
        self.stack.setCurrentIndex(2)
        self.inventario.refresh()

    def show_ventas(self):
        if not autorizar(self, self.id_empleado, "puede_ver_ventas", "puede_crear_ventas"):
            return
        self.stack.setCurrentIndex(3)
        self.ventas.refresh_all()

    def show_compras(self):
        if not autorizar(self, self.id_empleado, "puede_crear_compras"):
            return
        self.stack.setCurrentIndex(4)
        self.compras.refresh()

    def show_ajustes(self):
        if not autorizar(self, self.id_empleado, *AJUSTAR):
            return
        self.stack.setCurrentIndex(5)
        self.ajustes.refresh()

    def show_promociones(self):
        if not autorizar(self, self.id_empleado, "puede_gestionar_promociones"):
            return
        try:
            cols, rows = fetchall("""
                SELECT id_promocion, nombre, tipo, valor, fecha_inicio, fecha_fin, activa
                FROM dbo.promocion
                WHERE ISNULL(eliminado,0)=0
                ORDER BY nombre;
            """)
            self.table_view.set_data("🎁 Promociones", cols, rows)
            self.stack.setCurrentWidget(self.table_view)
            if self.status:
                self.status.info("Promociones cargadas.")
        except Exception as e:
            logger.exception("No se pudo cargar el catálogo")
            show_error(self, "Error ❌", str(e))

    def show_categorias(self):
        if not autorizar(self, self.id_empleado, "puede_gestionar_categorias"):
            return
        try:
            cols, rows = fetchall("""
                SELECT id_categoria, nombre
                FROM dbo.categoria
                WHERE ISNULL(eliminado,0)=0
                ORDER BY nombre;
            """)
            self.table_view.set_data("🗂 Categorías", cols, rows)
            self.stack.setCurrentWidget(self.table_view)
            if self.status:
                self.status.info("Categorías cargadas.")
        except Exception as e:
            logger.exception("No se pudo cargar el catálogo")
            show_error(self, "Error ❌", str(e))

    def logout(self):
        if not confirm_action(self, "cerrar sesión"):
            return
        logger.info("Cierre de sesión empleado ID=%s", self.id_empleado)
        self.close()
        from .acceso import LoginWindow

        self.login_win = LoginWindow()
        self.login_win.show()
