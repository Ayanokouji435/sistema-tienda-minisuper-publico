from __future__ import annotations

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
    selected_row_id,
)
from desktop.qt.compras import PurchaseCreateView
from desktop.qt.dashboard import DashboardView
from desktop.qt.dialogos import (
    autorizar,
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

        btn_productos = QPushButton("🧺 Productos")
        menu_productos = QMenu(self)
        menu_productos.addAction("📋 Ver productos", lambda: self.menu_action("Ver Productos"))
        menu_productos.addAction(
            "➕ Agregar producto", lambda: self.menu_action("Agregar Producto")
        )
        menu_productos.addAction(
            "✏ Editar producto", lambda: self.menu_action("Modificar Producto")
        )
        menu_productos.addAction(
            "🗑 Eliminar producto", lambda: self.menu_action("Eliminar Producto")
        )
        menu_productos.addSeparator()
        menu_productos.addAction(
            "📂 Productos desactivados", lambda: self.menu_action("Ver Productos Desactivados")
        )
        menu_productos.addAction(
            "♻ Reactivar producto", lambda: self.menu_action("Reactivar Producto")
        )
        btn_productos.setMenu(menu_productos)
        sidebar_layout.addWidget(btn_productos)

        btn_categorias = QPushButton("🗂 Categorías")
        menu_cat = QMenu(self)
        menu_cat.addAction("📋 Ver categorías", lambda: self.menu_action("Ver Categorías"))
        menu_cat.addAction("➕ Agregar categoría", lambda: self.menu_action("Agregar Categoría"))
        menu_cat.addAction("✏ Editar categoría", lambda: self.menu_action("Modificar Categoría"))
        menu_cat.addAction("🗑 Eliminar categoría", lambda: self.menu_action("Eliminar Categoría"))
        menu_cat.addSeparator()
        menu_cat.addAction(
            "📂 Categorías desactivadas", lambda: self.menu_action("Ver Categorías Desactivadas")
        )
        menu_cat.addAction("♻ Reactivar categoría", lambda: self.menu_action("Reactivar Categoría"))
        btn_categorias.setMenu(menu_cat)
        sidebar_layout.addWidget(btn_categorias)

        btn_clientes = QPushButton("👥 Clientes")
        menu_clientes = QMenu(self)
        menu_clientes.addAction("📋 Ver clientes", lambda: self.menu_action("Ver Clientes"))
        menu_clientes.addAction("➕ Crear cliente", lambda: self.menu_action("Agregar Cliente"))
        menu_clientes.addAction("✏ Editar cliente", lambda: self.menu_action("Modificar Cliente"))
        menu_clientes.addAction("🗑 Eliminar cliente", lambda: self.menu_action("Eliminar Cliente"))
        menu_clientes.addSeparator()
        menu_clientes.addAction(
            "🧾 Historial de compras por cliente", lambda: self.menu_action("Historial Cliente")
        )
        menu_clientes.addSeparator()
        menu_clientes.addAction(
            "📂 Clientes desactivados", lambda: self.menu_action("Ver Clientes Desactivados")
        )
        menu_clientes.addAction(
            "♻ Reactivar cliente", lambda: self.menu_action("Reactivar Cliente")
        )
        btn_clientes.setMenu(menu_clientes)
        sidebar_layout.addWidget(btn_clientes)

        btn_prov = QPushButton("🚚 Proveedores")
        menu_prov = QMenu(self)
        menu_prov.addAction("📋 Ver proveedores", lambda: self.menu_action("Ver Proveedores"))
        menu_prov.addAction("➕ Crear proveedor", lambda: self.menu_action("Agregar Proveedor"))
        menu_prov.addAction("✏ Editar proveedor", lambda: self.menu_action("Modificar Proveedor"))
        menu_prov.addAction("🗑 Eliminar proveedor", lambda: self.menu_action("Eliminar Proveedor"))
        menu_prov.addSeparator()
        menu_prov.addAction(
            "📂 Proveedores desactivados", lambda: self.menu_action("Ver Proveedores Desactivados")
        )
        menu_prov.addAction(
            "♻ Reactivar proveedor", lambda: self.menu_action("Reactivar Proveedor")
        )
        btn_prov.setMenu(menu_prov)
        sidebar_layout.addWidget(btn_prov)

        btn_promo = QPushButton("🏷 Promociones")
        menu_promo = QMenu(self)
        menu_promo.addAction("📋 Ver promociones", lambda: self.menu_action("Ver Promociones"))
        menu_promo.addAction("➕ Crear promoción", lambda: self.menu_action("Crear Promoción"))
        menu_promo.addAction("✏ Editar promoción", lambda: self.menu_action("Modificar Promoción"))
        menu_promo.addAction("🗑 Eliminar promoción", lambda: self.menu_action("Borrar Promoción"))
        menu_promo.addSeparator()
        menu_promo.addAction(
            "📂 Promociones desactivadas", lambda: self.menu_action("Ver Promociones Desactivadas")
        )
        menu_promo.addAction(
            "♻ Reactivar promoción", lambda: self.menu_action("Reactivar Promoción")
        )
        btn_promo.setMenu(menu_promo)
        sidebar_layout.addWidget(btn_promo)

        btn_emp = QPushButton("👤 Empleados")
        menu_emp = QMenu(self)
        menu_emp.addAction("📋 Ver empleados", lambda: self.menu_action("Ver Empleados"))
        menu_emp.addAction("➕ Crear empleado", lambda: self.menu_action("Agregar Empleado"))
        menu_emp.addAction("✏ Editar empleado", lambda: self.menu_action("Modificar Empleado"))
        menu_emp.addAction("🗑 Eliminar empleado", lambda: self.menu_action("Eliminar Empleado"))
        menu_emp.addSeparator()
        menu_emp.addAction(
            "📂 Empleados desactivados", lambda: self.menu_action("Ver Empleados Desactivados")
        )
        menu_emp.addAction("♻ Reactivar empleado", lambda: self.menu_action("Reactivar Empleado"))
        btn_emp.setMenu(menu_emp)
        sidebar_layout.addWidget(btn_emp)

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

    def go_inventory_low(self):
        self.stack.setCurrentWidget(self.inventory_view)
        self.inventory_view.set_stock_filter("LOW")

    def go_inventory_out(self):
        self.stack.setCurrentWidget(self.inventory_view)
        self.inventory_view.set_stock_filter("OUT")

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
        except Exception as e:
            logger.exception("No se pudo completar la operación del administrador")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(self, "Operación no permitida", msg)
            else:
                show_error(self, "Error ❌", str(e))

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

    def menu_action(self, action: str):
        if not autorizar(self, self.id_empleado):
            return
        try:
            if action == "Ver Categorías":
                cols, rows = fetchall("""
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_categoria AS _id_categoria_real, nombre
                    FROM dbo.categoria
                    WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
                    ORDER BY nombre;
                """)
                self.table_view.set_data("🗂 Categorías", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Categorías actualizadas.")
                return

            if action == "Ver Categorías Desactivadas":
                cols, rows = fetchall("""
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_categoria AS _id_categoria_real, nombre
                    FROM dbo.categoria
                    WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
                    ORDER BY nombre;
                """)
                self.table_view.set_data("🗂 Categorías desactivadas", cols, rows)
                self.table_view.configure_action(
                    "♻ Reactivar seleccionado",
                    lambda: self._reactivate_selected_from_table(
                        mode_name="categoría",
                        id_key="_id_categoria_real",
                        name_key="nombre",
                        reactivate_sql="UPDATE dbo.categoria SET eliminado=0, id_estatus=1 WHERE id_categoria=?;",
                        refresh_action="Ver Categorías Desactivadas",
                    ),
                )
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Categorías desactivadas actualizadas.")
                return

            if action == "Ver Productos":
                cols, rows = fetchall("""
                    SELECT TOP 1000
                        p.id_producto, p.nombre, p.unidad_medida, p.codigo_barras, p.marca,
                        c.nombre AS categoria, p.precio_compra, p.precio_venta, p.stock, p.activo
                    FROM dbo.producto p
                    LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
                    WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
                    ORDER BY p.id_producto;
                """)
                self.table_view.set_data("🧺 Productos", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Productos actualizados.")
                return

            if action == "Ver Productos Desactivados":
                cols, rows = fetchall("""
                    SELECT TOP 1000
                        p.id_producto, p.nombre, p.unidad_medida, p.codigo_barras, p.marca,
                        c.nombre AS categoria, p.precio_compra, p.precio_venta, p.stock, p.activo
                    FROM dbo.producto p
                    LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
                    WHERE ISNULL(p.id_estatus,1)=2 OR ISNULL(p.eliminado,0)=1
                    ORDER BY p.id_producto;
                """)
                self.table_view.set_data("🧺 Productos desactivados", cols, rows)
                self.table_view.configure_action(
                    "♻ Reactivar seleccionado",
                    lambda: self._reactivate_selected_from_table(
                        mode_name="producto",
                        id_key="id_producto",
                        name_key="nombre",
                        reactivate_sql="UPDATE dbo.producto SET eliminado=0, id_estatus=1, activo=1, actualizado_en=SYSDATETIME() WHERE id_producto=?;",
                        refresh_action="Ver Productos Desactivados",
                    ),
                )
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Productos desactivados actualizados.")
                return

            if action == "Ver Clientes":
                cols, rows = fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY c.nombre) AS folio,
                        c.id_cliente AS _id_cliente_real,
                        c.nombre, c.telefono, c.creado_en, c.actualizado_en, e.nombre AS estatus
                    FROM dbo.cliente c
                    LEFT JOIN dbo.estatus e ON e.id_estatus = c.id_estatus
                    WHERE ISNULL(c.id_estatus,1)=1 AND ISNULL(c.eliminado,0)=0
                    ORDER BY c.nombre;
                """)
                self.table_view.set_data("👥 Clientes", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Clientes actualizado.")
                return

            if action == "Historial Cliente":
                # 1) Elegir cliente
                record = self._pick_record_from_query(
                    "Seleccionar cliente",
                    """
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY nombre) AS folio,
                        id_cliente AS _id_cliente_real,
                        nombre, telefono
                    FROM dbo.cliente
                    WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
                    ORDER BY nombre;
                    """,
                )
                if not record:
                    return
                id_cli = int(record["_id_cliente_real"])
                nombre_cli = str(record.get("nombre", ""))

                # 2) Cargar ventas del cliente
                cols, rows = fetchall(
                    """
                    SELECT
                        ROW_NUMBER() OVER (ORDER BY v.fecha DESC) AS N,
                        v.id_venta AS _id_venta_real,
                        CONVERT(VARCHAR(10), v.fecha, 23) AS fecha,
                        CONVERT(VARCHAR(8), v.fecha, 108) AS hora,
                        v.total,
                        ISNULL(v.metodo_pago, 'N/D') AS metodo_pago,
                        CASE
                            WHEN v.pago_recibido IS NOT NULL THEN v.pago_recibido
                            WHEN UPPER(ISNULL(v.metodo_pago,'')) = 'EFECTIVO' THEN NULL
                            ELSE v.total
                        END AS pago_recibido,
                        CASE
                            WHEN v.cambio IS NOT NULL THEN v.cambio
                            WHEN UPPER(ISNULL(v.metodo_pago,'')) = 'EFECTIVO' THEN NULL
                            ELSE 0
                        END AS cambio,
                        e.nombre AS empleado
                    FROM dbo.venta v
                    LEFT JOIN dbo.empleado e ON e.id_empleado = v.id_empleado
                    WHERE v.id_cliente = ?
                    ORDER BY v.fecha DESC;
                """,
                    (id_cli,),
                )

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

            if action == "Ver Proveedores":
                cols, rows = fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
                        p.id_proveedor AS _id_proveedor_real,
                        p.nombre, p.telefono, p.creado_en, p.actualizado_en, e.nombre AS estatus
                    FROM dbo.proveedor p
                    LEFT JOIN dbo.estatus e ON e.id_estatus = p.id_estatus
                    WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
                    ORDER BY p.nombre;
                """)
                self.table_view.set_data("🚚 Proveedores", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Proveedores actualizado.")
                return

            if action == "Ver Promociones":
                cols, rows = fetchall("""
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_promocion AS _id_promocion_real, nombre, tipo, valor, fecha_inicio, fecha_fin, activa, creado_en, actualizado_en
                    FROM dbo.promocion
                    WHERE ISNULL(eliminado,0)=0
                    ORDER BY nombre;
                """)
                self.table_view.set_data("🏷 Promociones", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Promociones actualizado.")
                return

            if action == "Ver Empleados":
                cols, rows = fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY emp.nombre) AS folio, emp.id_empleado AS _id_empleado_real, emp.nombre, emp.usuario, emp.rol,
                        emp.puede_ver_productos, emp.puede_ver_stock, emp.puede_ver_ventas,
                        emp.puede_crear_ventas, emp.puede_crear_compras,
                        emp.puede_editar_inventario, emp.puede_gestionar_promociones, emp.puede_gestionar_empleados,
                        ISNULL(emp.puede_gestionar_categorias,0) AS puede_gestionar_categorias,
                        ISNULL(emp.puede_ajustar_inventario,0) AS puede_ajustar_inventario,
                        ISNULL(emp.puede_exportar_reportes,0) AS puede_exportar_reportes,
                        emp.creado_en, emp.actualizado_en, e.nombre AS estatus
                    FROM dbo.empleado emp
                    LEFT JOIN dbo.estatus e ON e.id_estatus = emp.id_estatus
                    WHERE ISNULL(emp.id_estatus,1)=1 AND ISNULL(emp.eliminado,0)=0
                    ORDER BY emp.nombre;
                """)
                self.table_view.set_data("👤 Empleados", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Empleados actualizado.")
                return

            if action == "Ver Clientes Desactivados":
                cols, rows = fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY c.nombre) AS folio,
                        c.id_cliente AS _id_cliente_real,
                        c.nombre, c.telefono, c.creado_en, c.actualizado_en, e.nombre AS estatus
                    FROM dbo.cliente c
                    LEFT JOIN dbo.estatus e ON e.id_estatus = c.id_estatus
                    WHERE ISNULL(c.id_estatus,1)=2 OR ISNULL(c.eliminado,0)=1
                    ORDER BY c.nombre;
                """)
                self.table_view.set_data("👥 Clientes desactivados", cols, rows)
                self.table_view.configure_action(
                    "♻ Reactivar seleccionado",
                    lambda: self._reactivate_selected_from_table(
                        mode_name="cliente",
                        id_key="_id_cliente_real",
                        name_key="nombre",
                        reactivate_sql="UPDATE dbo.cliente SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_cliente=?;",
                        refresh_action="Ver Clientes Desactivados",
                    ),
                )
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Clientes desactivados actualizados.")
                return

            if action == "Ver Proveedores Desactivados":
                cols, rows = fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
                        p.id_proveedor AS _id_proveedor_real,
                        p.nombre, p.telefono, p.creado_en, p.actualizado_en, e.nombre AS estatus
                    FROM dbo.proveedor p
                    LEFT JOIN dbo.estatus e ON e.id_estatus = p.id_estatus
                    WHERE ISNULL(p.id_estatus,1)=2 OR ISNULL(p.eliminado,0)=1
                    ORDER BY p.nombre;
                """)
                self.table_view.set_data("🚚 Proveedores desactivados", cols, rows)
                self.table_view.configure_action(
                    "♻ Reactivar seleccionado",
                    lambda: self._reactivate_selected_from_table(
                        mode_name="proveedor",
                        id_key="_id_proveedor_real",
                        name_key="nombre",
                        reactivate_sql="UPDATE dbo.proveedor SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_proveedor=?;",
                        refresh_action="Ver Proveedores Desactivados",
                    ),
                )
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Proveedores desactivados actualizados.")
                return

            if action == "Ver Empleados Desactivados":
                cols, rows = fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY emp.nombre) AS folio, emp.id_empleado AS _id_empleado_real, emp.nombre, emp.usuario, emp.rol,
                        emp.puede_ver_productos, emp.puede_ver_stock, emp.puede_ver_ventas,
                        emp.puede_crear_ventas, emp.puede_crear_compras,
                        emp.puede_editar_inventario, emp.puede_gestionar_promociones, emp.puede_gestionar_empleados,
                        ISNULL(emp.puede_gestionar_categorias,0) AS puede_gestionar_categorias,
                        ISNULL(emp.puede_ajustar_inventario,0) AS puede_ajustar_inventario,
                        ISNULL(emp.puede_exportar_reportes,0) AS puede_exportar_reportes,
                        emp.creado_en, emp.actualizado_en, e.nombre AS estatus
                    FROM dbo.empleado emp
                    LEFT JOIN dbo.estatus e ON e.id_estatus = emp.id_estatus
                    WHERE ISNULL(emp.id_estatus,1)=2 OR ISNULL(emp.eliminado,0)=1
                    ORDER BY emp.nombre;
                """)
                self.table_view.set_data("👤 Empleados desactivados", cols, rows)
                self.table_view.configure_action(
                    "♻ Reactivar seleccionado",
                    lambda: self._reactivate_selected_from_table(
                        mode_name="empleado",
                        id_key="_id_empleado_real",
                        name_key="nombre",
                        reactivate_sql="UPDATE dbo.empleado SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME(), password_actualizada_en=SYSUTCDATETIME() WHERE id_empleado=? AND rol <> 'DUENO';",
                        refresh_action="Ver Empleados Desactivados",
                    ),
                )
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Empleados desactivados actualizados.")
                return

            if action == "Ver Promociones Desactivadas":
                cols, rows = fetchall("""
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_promocion AS _id_promocion_real, nombre, tipo, valor, fecha_inicio, fecha_fin, activa, creado_en, actualizado_en
                    FROM dbo.promocion
                    WHERE ISNULL(eliminado,0)=1 OR ISNULL(id_estatus,1)=2 OR ISNULL(activa,1)=0
                    ORDER BY nombre;
                """)
                self.table_view.set_data("🏷 Promociones desactivadas", cols, rows)
                self.table_view.configure_action(
                    "♻ Reactivar seleccionado",
                    lambda: self._reactivate_selected_from_table(
                        mode_name="promoción",
                        id_key="_id_promocion_real",
                        name_key="nombre",
                        reactivate_sql="UPDATE dbo.promocion SET eliminado=0, id_estatus=1, activa=1, actualizado_en=SYSDATETIME() WHERE id_promocion=?;",
                        refresh_action="Ver Promociones Desactivadas",
                    ),
                )
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Promociones desactivadas actualizadas.")
                return

            if action == "Reactivar Producto":
                record = self._pick_record_from_query(
                    "Seleccionar producto desactivado",
                    """
                    SELECT TOP 1000 id_producto, nombre, unidad_medida, codigo_barras, marca, stock
                    FROM dbo.producto
                    WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
                    ORDER BY nombre;
                    """,
                )
                if record:
                    pid = int(record["id_producto"])
                    nombre = str(record.get("nombre") or "producto")
                    if self._confirm_delete(
                        "Confirmar reactivación",
                        f"¿Seguro que deseas reactivar este producto?\n\n{nombre}",
                    ):
                        execute(
                            "UPDATE dbo.producto SET eliminado=0, id_estatus=1, activo=1, actualizado_en=SYSDATETIME() WHERE id_producto=?;",
                            (pid,),
                        )
                        self.status.info("Producto reactivado correctamente.")
                        self.menu_action("Ver Productos Desactivados")
                return

            if action == "Reactivar Cliente":
                record = self._pick_record_from_query(
                    "Seleccionar cliente desactivado",
                    """
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_cliente AS _id_cliente_real, nombre, telefono
                    FROM dbo.cliente
                    WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
                    ORDER BY nombre;
                    """,
                )
                if record:
                    cid = int(record["_id_cliente_real"])
                    nombre = str(record.get("nombre") or "cliente")
                    if self._confirm_delete(
                        "Confirmar reactivación",
                        f"¿Seguro que deseas reactivar este cliente?\n\n{nombre}",
                    ):
                        execute(
                            "UPDATE dbo.cliente SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_cliente=?;",
                            (cid,),
                        )
                        self.status.info("Cliente reactivado correctamente.")
                        self.menu_action("Ver Clientes Desactivados")
                return

            if action == "Reactivar Proveedor":
                record = self._pick_record_from_query(
                    "Seleccionar proveedor desactivado",
                    """
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_proveedor AS _id_proveedor_real, nombre, telefono
                    FROM dbo.proveedor
                    WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
                    ORDER BY nombre;
                    """,
                )
                if record:
                    pid = int(record["_id_proveedor_real"])
                    nombre = str(record.get("nombre") or "proveedor")
                    if self._confirm_delete(
                        "Confirmar reactivación",
                        f"¿Seguro que deseas reactivar este proveedor?\n\n{nombre}",
                    ):
                        execute(
                            "UPDATE dbo.proveedor SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_proveedor=?;",
                            (pid,),
                        )
                        self.status.info("Proveedor reactivado correctamente.")
                        self.menu_action("Ver Proveedores Desactivados")
                return

            if action == "Reactivar Empleado":
                record = self._pick_record_from_query(
                    "Seleccionar empleado desactivado",
                    """
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_empleado AS _id_empleado_real, nombre, usuario, rol
                    FROM dbo.empleado
                    WHERE rol <> 'DUENO' AND (id_estatus=2 OR eliminado=1)
                    ORDER BY nombre;
                    """,
                )
                if record:
                    eid = int(record["_id_empleado_real"])
                    nombre = str(record.get("nombre") or "empleado")
                    if self._confirm_delete(
                        "Confirmar reactivación",
                        f"¿Seguro que deseas reactivar este empleado?\n\n{nombre}",
                    ):
                        execute(
                            "UPDATE dbo.empleado SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME(), password_actualizada_en=SYSUTCDATETIME() WHERE id_empleado=? AND rol <> 'DUENO';",
                            (eid,),
                        )
                        self.status.info("Empleado reactivado correctamente.")
                        self.menu_action("Ver Empleados Desactivados")
                return

            if action == "Reactivar Promoción":
                record = self._pick_record_from_query(
                    "Seleccionar promoción desactivada",
                    """
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_promocion AS _id_promocion_real, nombre, tipo, valor, fecha_inicio, fecha_fin, activa
                    FROM dbo.promocion
                    WHERE ISNULL(eliminado,0)=1 OR ISNULL(id_estatus,1)=2 OR ISNULL(activa,1)=0
                    ORDER BY nombre;
                    """,
                )
                if record:
                    prid = int(record["_id_promocion_real"])
                    nombre = str(record.get("nombre") or "promoción")
                    if self._confirm_delete(
                        "Confirmar reactivación",
                        f"¿Seguro que deseas reactivar esta promoción?\n\n{nombre}",
                    ):
                        execute(
                            "UPDATE dbo.promocion SET eliminado=0, id_estatus=1, activa=1, actualizado_en=SYSDATETIME() WHERE id_promocion=?;",
                            (prid,),
                        )
                        self.status.info("Promoción reactivada correctamente.")
                        self.menu_action("Ver Promociones Desactivadas")
                return

            if action == "Agregar Categoría":
                productos.categoria(self, "create")
                return
            if action == "Modificar Categoría":
                productos.categoria(self, "edit")
                return
            if action == "Eliminar Categoría":
                productos.categoria(self, "delete")
                return
            if action == "Reactivar Categoría":
                self.menu_action("Ver Categorías Desactivadas")
                return

            if action == "Agregar Producto":
                productos.producto(self, "create")
                return
            if action == "Modificar Producto":
                productos.producto(self, "edit")
                return
            if action == "Eliminar Producto":
                productos.producto(self, "delete")
                return

            if action == "Agregar Cliente":
                contactos.cliente(self, "create")
                return
            if action == "Modificar Cliente":
                contactos.cliente(self, "edit")
                return
            if action == "Eliminar Cliente":
                contactos.cliente(self, "delete")
                return

            if action == "Agregar Proveedor":
                contactos.proveedor(self, "create")
                return
            if action == "Modificar Proveedor":
                contactos.proveedor(self, "edit")
                return
            if action == "Eliminar Proveedor":
                contactos.proveedor(self, "delete")
                return

            if action == "Crear Promoción":
                promociones.promocion(self, "create")
                return
            if action == "Modificar Promoción":
                promociones.promocion(self, "edit")
                return
            if action == "Borrar Promoción":
                promociones.promocion(self, "delete")
                return

            if action == "Agregar Empleado":
                empleados.empleado(self, "create")
                return
            if action == "Modificar Empleado":
                empleados.empleado(self, "edit")
                return
            if action == "Eliminar Empleado":
                empleados.empleado(self, "delete")
                return

        except Exception as e:
            logger.exception("No se pudo completar la operación del administrador")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(self, "Operación no permitida", msg)
            else:
                show_error(self, "Error ❌", str(e))

    def _reactivate_selected_from_table(
        self, mode_name: str, id_key: str, name_key: str, reactivate_sql: str, refresh_action: str
    ):
        try:
            record_id = selected_row_id(self.table_view.table, id_key)
            if record_id is None:
                show_warn(
                    self,
                    "Selecciona un registro",
                    f"Selecciona un {mode_name} de la lista de desactivados.",
                )
                return
            sel = (
                self.table_view.table.selectionModel().selectedRows()
                if self.table_view.table.selectionModel()
                else []
            )
            nombre = mode_name
            data = getattr(self.table_view.table, "_data", [])
            if sel:
                idx = sel[0].row()
                if 0 <= idx < len(data):
                    nombre = str(data[idx].get(name_key) or mode_name)
            if not self._confirm_delete(
                "Confirmar reactivación",
                f"¿Seguro que deseas reactivar este {mode_name}?\n\n{nombre}",
            ):
                return
            execute(reactivate_sql, (record_id,))
            self.status.info(f"{mode_name.capitalize()} reactivado correctamente.")
            self.menu_action(refresh_action)
        except Exception as e:
            logger.exception("No se pudo completar la operación del administrador")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(self, "Operación no permitida", msg)
            else:
                show_error(self, "Error ❌", str(e))

    def logout(self):
        if not confirm_action(self, "cerrar sesión"):
            return
        logger.info("Cierre de sesión administrador ID=%s", self.id_empleado)
        self.close()
        from .acceso import LoginWindow

        self.login_win = LoginWindow()
        self.login_win.show()
