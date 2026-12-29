from __future__ import annotations

from functools import partial, partialmethod
import logging
from typing import Any

from PyQt5.QtCore import QDate, QSize, QTimer
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from backend import sql_comun
from backend.catalogos import CATALOGOS_QT
from backend.historial import historial_cliente
from backend.db import (
    execute,
    fetchall,
)
from desktop.qt.catalogos import contactos, empleados, productos, promociones
from desktop.qt.componentes import (
    APP_TITLE,
    AdaptiveStackedWidget,
    FormView,
    RecordPickerDialog,
    StatusBarLite,
    TableView,
    _get_logo_pixmap,
    fit_window_to_screen,
    registro_seleccionado,
    selected_row_id,
)
from desktop.qt.compras import PurchaseCreateView
from desktop.qt.dashboard import DashboardView
from desktop.qt.dialogos import (
    autorizar,
    cerrar_sesion,
    confirm_action,
    friendly_db_error_message,
    show_error,
    show_warn,
)
from desktop.qt.estilos import STYLE
from desktop.qt.impresion import open_sale_ticket_dialog
from desktop.qt.inventario import InventoryAdjustmentView, InventoryView, MovementView
from desktop.qt.reportes import CashClosureView, ReportsView
from desktop.qt.respaldos import BackupManagementView
from desktop.qt.ventas import SalesView

logger = logging.getLogger(__name__)


# Nombre de menú, catálogo, columna de identificación, icono, singular y formulario.
_CATALOGOS = {
    "Categorías": ("categorias", "_id_categoria_real", "🗂", "categoría", productos.categoria),
    "Productos": ("productos", "id_producto", "🧺", "producto", productos.producto),
    "Clientes": ("clientes", "_id_cliente_real", "👥", "cliente", contactos.cliente),
    "Proveedores": ("proveedores", "_id_proveedor_real", "🚚", "proveedor", contactos.proveedor),
    "Promociones": ("promociones", "_id_promocion_real", "🏷", "promoción", promociones.promocion),
    "Empleados": ("empleados", "_id_empleado_real", "👤", "empleado", empleados.empleado),
}
_MODOS = {"Agregar": "create", "Crear": "create", "Modificar": "edit", "Eliminar": "delete", "Borrar": "delete"}
_SELECCION_REACTIVAR = {
    "productos": """
        SELECT TOP 1000 id_producto, nombre, unidad_medida, codigo_barras, marca, stock
        FROM dbo.producto
        WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
        ORDER BY nombre;
    """,
    "clientes": """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_cliente AS _id_cliente_real, nombre, telefono
        FROM dbo.cliente
        WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
        ORDER BY nombre;
    """,
    "proveedores": """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_proveedor AS _id_proveedor_real, nombre, telefono
        FROM dbo.proveedor
        WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
        ORDER BY nombre;
    """,
    "empleados": """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_empleado AS _id_empleado_real, nombre, usuario, rol
        FROM dbo.empleado
        WHERE rol <> 'DUENO' AND (id_estatus=2 OR eliminado=1)
        ORDER BY nombre;
    """,
    "promociones": """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_promocion AS _id_promocion_real, nombre, tipo, valor, fecha_inicio, fecha_fin, activa
        FROM dbo.promocion
        WHERE ISNULL(eliminado,0)=1 OR ISNULL(id_estatus,1)=2 OR ISNULL(activa,1)=0
        ORDER BY nombre;
    """,
}


class AdminPanel(QMainWindow):
    """Panel principal para administradores con acceso completo a módulos y catálogos."""

    def __init__(self, auth: dict[str, Any]):
        super().__init__()
        self.auth = auth
        self.id_empleado = auth["id_empleado"]
        self.nombre_empleado = auth["nombre"]

        self.setWindowTitle(f"👑 {APP_TITLE}")
        self.resize(1400, 820)
        self.setStyleSheet(STYLE)
        _pix_icon = _get_logo_pixmap()
        if _pix_icon and not _pix_icon.isNull():
            self.setWindowIcon(QIcon(_pix_icon))

        main_widget = QWidget()
        main_layout = QHBoxLayout()

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(240)
        sidebar_layout = QVBoxLayout()
        sidebar_layout.setContentsMargins(12, 14, 12, 14)
        sidebar_layout.setSpacing(10)

        self.btn_dashboard = QPushButton("📊 Panel principal")
        self.btn_reportes = QPushButton("📈 Reportes")
        self.btn_corte = QPushButton("🏪 Corte de Caja")
        self.btn_ajustes = QPushButton("🛠 Ajuste Inventario")
        self.btn_ventas = QPushButton("💰 Ventas")
        self.btn_compras = QPushButton("🛒 Compras")
        self.btn_inventario = QPushButton("📦 Inventario")
        self.btn_movs = QPushButton("🔁 Mov. Inventario")
        self.btn_respaldos = QPushButton("Respaldos BD")
        self.btn_respaldos.setIcon(self.style().standardIcon(QStyle.SP_DriveHDIcon))
        self.btn_respaldos.setIconSize(QSize(18, 18))

        for b in [
            self.btn_dashboard,
            self.btn_reportes,
            self.btn_corte,
            self.btn_ajustes,
            self.btn_ventas,
            self.btn_compras,
            self.btn_inventario,
            self.btn_movs,
            self.btn_respaldos,
        ]:
            b.clicked.connect(self.change_page)
            sidebar_layout.addWidget(b)

        for plural in ("Productos", "Categorías", "Clientes", "Proveedores", "Promociones", "Empleados"):
            clave, _, icono, nombre, _ = _CATALOGOS[plural]
            boton = QPushButton(f"{icono} {plural}")
            menu = QMenu(self)
            crear = "Agregar" if clave in ("productos", "categorias") else "Crear"
            estado = "desactivadas" if clave in ("categorias", "promociones") else "desactivados"
            for etiqueta, accion in (
                (f"📋 Ver {plural.lower()}", f"Ver {plural}"),
                (f"➕ {crear} {nombre}", f"{crear} {nombre.capitalize()}"),
                (f"✏ Editar {nombre}", f"Modificar {nombre.capitalize()}"),
                (f"🗑 Eliminar {nombre}", f"Eliminar {nombre.capitalize()}"),
            ):
                menu.addAction(etiqueta, partial(self.menu_action, accion))
            if clave == "clientes":
                menu.addAction("🧾 Historial de compras por cliente", partial(self.menu_action, "Historial Cliente"))
            menu.addSeparator()
            menu.addAction(f"📂 {plural} {estado}", partial(self.menu_action, f"Ver {plural} {estado.capitalize()}"))
            menu.addAction(f"♻ Reactivar {nombre}", partial(self.menu_action, f"Reactivar {nombre.capitalize()}"))
            boton.setMenu(menu)
            sidebar_layout.addWidget(boton)

        sidebar_layout.addStretch()

        logout_btn = QPushButton("🚪 Cerrar Sesión")
        logout_btn.setObjectName("logoutButton")
        logout_btn.clicked.connect(self.logout)
        sidebar_layout.addWidget(logout_btn)
        sidebar.setLayout(sidebar_layout)

        content_wrap = QVBoxLayout()
        self.stack = AdaptiveStackedWidget()
        self.status = StatusBarLite()
        self.table_view = TableView()
        self.form_view = FormView()
        self.purchase_view = PurchaseCreateView(
            status=self.status, id_empleado=self.id_empleado, defer_load=True
        )
        self.purchase_view.ver_costos = auth["rol"] == "DUENO"
        self.sales_view = SalesView(
            status=self.status,
            id_empleado=self.id_empleado,
            cashier_name=self.nombre_empleado,
            defer_load=True,
        )
        self.inventory_view = InventoryView(status=self.status, defer_load=True)
        self.movement_view = MovementView(status=self.status, defer_load=True)
        self.dashboard_view = DashboardView(
            status=self.status,
            goto_inventory_low=self.go_inventory_low,
            goto_inventory_out=self.go_inventory_out,
            goto_sales_today=self.go_sales_today,
            defer_load=True,
        )
        self.reports_view = ReportsView(status=self.status, defer_load=True)
        self.cash_view = CashClosureView(self.id_empleado, status=self.status, defer_load=True)
        self.adjust_view = InventoryAdjustmentView(
            self.id_empleado, status=self.status, defer_load=True
        )
        self.backup_view = BackupManagementView(self.auth, status=self.status)

        for w in [
            self.dashboard_view,
            self.reports_view,
            self.cash_view,
            self.adjust_view,
            self.backup_view,
            self.table_view,
            self.form_view,
            self.purchase_view,
            self.sales_view,
            self.inventory_view,
            self.movement_view,
        ]:
            w.setMinimumSize(0, 0)
            w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.stack.addWidget(w)

        content_wrap.addWidget(self.stack)
        content_wrap.addWidget(self.status)
        content_container = QWidget()
        content_container.setLayout(content_wrap)

        main_layout.addWidget(sidebar)
        main_layout.addWidget(content_container)
        main_widget.setLayout(main_layout)
        self.setCentralWidget(main_widget)
        self.stack.setCurrentIndex(0)
        QTimer.singleShot(
            0,
            lambda: fit_window_to_screen(
                self, width_ratio=0.94, height_ratio=0.92, min_width=1180, min_height=760
            ),
        )
        QTimer.singleShot(0, self.dashboard_view.refresh)

    def _abrir_inventario(self, filtro):
        self.stack.setCurrentWidget(self.inventory_view)
        self.inventory_view.set_stock_filter(filtro)

    go_inventory_low = partialmethod(_abrir_inventario, "LOW")
    go_inventory_out = partialmethod(_abrir_inventario, "OUT")

    def go_sales_today(self):
        self.stack.setCurrentWidget(self.sales_view)
        today = QDate.currentDate()
        self.sales_view.date_from.setDate(today)
        self.sales_view.date_to.setDate(today)
        self.sales_view.refresh_all()

    def change_page(self):
        """Cambia la vista central al módulo seleccionado desde el menú lateral."""
        text = self.sender().text()
        try:
            if "Panel" in text:
                self.stack.setCurrentWidget(self.dashboard_view)
                self.dashboard_view.refresh()
            elif "Reportes" in text:
                self.stack.setCurrentWidget(self.reports_view)
                self.reports_view.refresh()
            elif "Corte" in text:
                self.stack.setCurrentWidget(self.cash_view)
                self.cash_view.refresh()
            elif "Ajuste" in text:
                self.stack.setCurrentWidget(self.adjust_view)
                self.adjust_view.refresh()
            elif "Ventas" in text:
                self.stack.setCurrentWidget(self.sales_view)
                self.sales_view.refresh_all()
            elif "Compras" in text:
                self.stack.setCurrentWidget(self.purchase_view)
                self.purchase_view.refresh()
            elif "Inventario" in text and "Mov" not in text:
                self.stack.setCurrentWidget(self.inventory_view)
                self.inventory_view.refresh()
            elif "Respaldos" in text:
                self.stack.setCurrentWidget(self.backup_view)
                self.backup_view.refresh()
            elif "Mov." in text:
                self.stack.setCurrentWidget(self.movement_view)
                self.movement_view.refresh()
        except Exception as exc:
            self._error_administracion(exc)

    def _confirm_delete(self, title: str, detail: str) -> bool:
        text = str(detail or "").strip()
        joined = f"{title or ''} {text}".casefold()
        if "reactivar" in joined:
            action = "reactivar este registro"
        elif "eliminar" in joined or "borrar" in joined:
            action = "eliminar este registro"
        else:
            action = "continuar con esta acción"
        clean_detail = text
        if clean_detail.casefold().startswith("¿seguro que deseas"):
            parts = clean_detail.split("\n\n", 1)
            clean_detail = parts[1].strip() if len(parts) > 1 else ""
            clean_detail = clean_detail.strip("¿? ")
            clean_detail = f"Registro: {clean_detail}" if clean_detail else ""
        return confirm_action(self, action, clean_detail or None)

    def _pick_record_from_query(self, title: str, sql: str, params=()):
        cols, rows = fetchall(sql, params)
        if not rows:
            show_warn(self, "Sin registros", "No hay registros para seleccionar.")
            return None
        dlg = RecordPickerDialog(title, cols, rows, self)
        if dlg.exec_() == QDialog.Accepted:
            return dlg.selected_record()
        return None

    def menu_action(self, action: str, *_):
        if not autorizar(self, self.id_empleado):
            return
        try:
            if action == "Historial Cliente":
                # 1) Elegir cliente
                record = self._pick_record_from_query(
                    "Seleccionar cliente",
                    sql_comun.SELECCIONAR_CONTACTO["cliente"],
                )
                if not record:
                    return
                id_cli = int(record["_id_cliente_real"])
                nombre_cli = str(record.get("nombre", ""))

                cols, rows = historial_cliente(id_cli)
                self.table_view.set_data(f"🧾 Historial de ventas — {nombre_cli}", cols, rows)

                # Botón para ver ticket completo de la venta seleccionada
                def _ver_detalle_venta_cliente():
                    """Documenta la función `_ver_detalle_venta_cliente` dentro del flujo general del sistema."""
                    id_venta = selected_row_id(self.table_view.table, "_id_venta_real")
                    if id_venta is None:
                        show_warn(self, "Selecciona una venta", "Selecciona una fila de la tabla.")
                        return
                    open_sale_ticket_dialog(
                        self, int(id_venta), title=f"Ticket de {nombre_cli} — venta #{id_venta}"
                    )

                self.table_view.configure_action("🧾 Ver ticket", _ver_detalle_venta_cliente)
                self.stack.setCurrentWidget(self.table_view)
                if not rows:
                    self.status.info(f"{nombre_cli} no tiene ventas registradas.")
                else:
                    self.status.info(f"{len(rows)} venta(s) encontrada(s) para {nombre_cli}.")
                return

            verbo, _, destino = action.partition(" ")
            for plural, (clave, id_key, icono, nombre, formulario) in _CATALOGOS.items():
                femenino = clave in ("categorias", "promociones")
                estado = "Desactivadas" if femenino else "Desactivados"
                desactivados = f"{plural} {estado}"
                config = CATALOGOS_QT[clave]
                if verbo == "Ver" and destino in (plural, desactivados):
                    inactivo = destino == desactivados
                    cols, rows = fetchall(config["inactivos" if inactivo else "activos"])
                    titulo = destino if not inactivo else f"{plural} {estado.lower()}"
                    self.table_view.set_data(f"{icono} {titulo}", cols, rows)
                    if inactivo:
                        self.table_view.configure_action(
                            "♻ Reactivar seleccionado",
                            partial(self._reactivar, clave, id_key, nombre, desactivados),
                        )
                    self.stack.setCurrentWidget(self.table_view)
                    self.status.info(f"{titulo} {'actualizadas' if femenino else 'actualizados'}.")
                    return
                if destino != nombre.capitalize():
                    continue
                if verbo in _MODOS:
                    formulario(self, _MODOS[verbo])
                elif verbo == "Reactivar":
                    if clave == "categorias":
                        self.menu_action(f"Ver {desactivados}")
                    else:
                        estado = "desactivada" if femenino else "desactivado"
                        fila = self._pick_record_from_query(
                            f"Seleccionar {nombre} {estado}", _SELECCION_REACTIVAR[clave]
                        )
                        if fila:
                            self._reactivar(clave, id_key, nombre, desactivados, fila)
                return
        except Exception as exc:
            self._error_administracion(exc)

    def _reactivar(self, clave, id_key, nombre, desactivados, fila=None):
        try:
            if fila is None:
                fila = registro_seleccionado(self.table_view.table)
            if not fila:
                show_warn(self, "Selecciona un registro", f"Selecciona un {nombre} de la lista de desactivados.")
                return
            registro = int(fila[id_key])
            detalle = fila.get("nombre") or nombre
            if not self._confirm_delete("Confirmar reactivación", f"¿Seguro que deseas reactivar?\n\n{detalle}"):
                return
            execute(CATALOGOS_QT[clave]["reactivar"], (registro,))
            self.status.info(f"{nombre.capitalize()} reactivado correctamente.")
            self.menu_action(f"Ver {desactivados}")
        except Exception as exc:
            self._error_administracion(exc)

    def _error_administracion(self, exc):
        logger.exception("No se pudo completar la operación del administrador")
        msg = friendly_db_error_message(exc)
        if msg:
            show_warn(self, "Operación no permitida", msg)
        else:
            show_error(self, "Error ❌", str(exc))

    logout = partialmethod(cerrar_sesion, "administrador")
