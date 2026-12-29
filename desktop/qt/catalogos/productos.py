from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt5.QtCore import QDate
from PyQt5.QtWidgets import (
    QMessageBox,
)

from backend import sql_comun
from backend.catalogos import CATALOGOS_QT
from backend.db import (
    execute,
    fetchone,
)
from backend.productos import insertar_producto
from desktop.qt.componentes import (
    bind_product_form_unit_labels,
)
from .comun import abrir_formulario, opciones
from desktop.qt.dialogos import (
    show_warn,
)


if TYPE_CHECKING:
    from desktop.qt.admin import AdminPanel


def categoria(panel: AdminPanel, mode: str):
    panel.form_view.clear_fields()
    panel.form_view.title.setText(
        {
            "create": "🗂 Agregar categoría",
            "edit": "🗂 Editar categoría",
            "delete": "🗂 Eliminar categoría",
        }[mode]
    )

    cid = None
    inicial = ""
    if mode != "create":
        record = panel._pick_record_from_query(
            "Seleccionar categoría",
            CATALOGOS_QT["categorias"]["activos"],
        )
        if not record:
            return
        cid = int(record["_id_categoria_real"])
        row = fetchone(
            "SELECT id_categoria, nombre FROM dbo.categoria WHERE id_categoria=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
            (cid,),
        )
        if not row:
            show_warn(panel, "No existe", "No existe esa categoría.")
            return

        if mode == "delete":
            if not panel._confirm_delete(
                "Confirmar eliminación", f"¿Seguro que deseas eliminar la categoría?\n\n{row[1]}"
            ):
                return
            execute(sql_comun.ELIMINAR_CATEGORIA, (cid,))
            panel.status.info("Categoría eliminada lógicamente.")
            panel.menu_action("Ver Categorías")
            return

        inicial = row[1] or ""

    panel.form_view.add_lineedit("nombre", "Nombre:", "Nombre de la categoría", default=inicial)

    def on_save(vals):
        nombre = vals["nombre"].strip()
        if not nombre:
            show_warn(panel, "Dato faltante", "El nombre de la categoría es obligatorio.")
            return
        excluir = "AND id_categoria<>?" if cid is not None else ""
        if fetchone(
            f"SELECT TOP 1 1 FROM dbo.categoria WHERE nombre=? {excluir} AND ISNULL(eliminado,0)=0;",
            (nombre, cid) if cid is not None else (nombre,),
        ):
            show_warn(panel, "Registro existente", "El nombre ingresado no es válido porque ya existe.")
            return
        if cid is None:
            execute("INSERT INTO dbo.categoria(nombre) VALUES(?);", (nombre,))
        else:
            execute("UPDATE dbo.categoria SET nombre=? WHERE id_categoria=?;", (nombre, cid))
        panel.status.info("Categoría creada." if cid is None else "Categoría editada.")
        panel.menu_action("Ver Categorías")

    abrir_formulario(panel, on_save)


def _validar_producto(panel, vals, pid=None):
    nombre = vals["nombre"].strip()
    if not nombre:
        show_warn(panel, "Dato faltante", "El nombre del producto es obligatorio.")
        return False
    if vals.get("id_categoria") is None:
        show_warn(panel, "Dato faltante", "La categoría es obligatoria.")
        return False
    if any(float(vals.get(k) or 0) < 0 for k in ("precio_compra", "precio_venta", "stock")):
        show_warn(panel, "Dato inválido", "El precio o inventario ingresado no es válido.")
        return False
    excluir = "AND id_producto<>?" if pid is not None else ""
    for campo, valor, titulo, mensaje in (
        ("codigo_barras", vals.get("codigo_barras"), "Código inválido", "El código de barras"),
        ("nombre", nombre, "Registro existente", "El nombre"),
    ):
        if valor and fetchone(
            f"SELECT TOP 1 1 FROM dbo.producto WHERE {campo}=? {excluir} AND ISNULL(eliminado,0)=0;",
            (valor, pid) if pid is not None else (valor,),
        ):
            show_warn(panel, titulo, f"{mensaje} ingresado no es válido porque ya existe.")
            return False
    return True


def producto(panel: AdminPanel, mode: str):
    panel.form_view.clear_fields()
    panel.form_view.title.setText(
        {
            "create": "🧺 Agregar producto",
            "edit": "🧺 Editar producto",
            "delete": "🧺 Eliminar producto",
        }[mode]
    )

    unidad_items = [("pieza", "pieza"), ("granel", "granel")]
    categoria_items = opciones(sql_comun.CATEGORIAS, "— Selecciona categoría —")
    proveedor_items = opciones(sql_comun.PROVEEDORES, "— Sin proveedor principal —")

    if mode == "create":
        panel.form_view.add_lineedit("nombre", "Nombre:", "Nombre del producto")
        panel.form_view.add_lineedit("codigo_barras", "Código de barras:", "Opcional")
        panel.form_view.add_lineedit("marca", "Marca:", "Opcional")
        panel.form_view.add_combobox("id_categoria", "Categoría:", categoria_items, None)
        panel.form_view.add_combobox("unidad_medida", "Unidad:", unidad_items, "pieza")
        panel.form_view.add_spindouble("precio_compra", "Precio compra:", default=0.0, minv=0.0)
        panel.form_view.add_spindouble("precio_venta", "Precio venta:", default=0.0, minv=0.0)
        panel.form_view.add_spindouble("stock", "Stock inicial:", default=0.0, minv=0.0, decimals=0)
        panel.form_view.add_spindouble(
            "stock_minimo", "Stock mínimo:", default=0.0, minv=0.0, decimals=0
        )
        panel.form_view.add_spindouble(
            "stock_maximo", "Stock máximo:", default=0.0, minv=0.0, decimals=0
        )
        panel.form_view.add_lineedit("ubicacion", "Ubicación:", "Opcional")
        panel.form_view.add_lineedit("contenido_neto", "Contenido neto:", "Opcional")
        panel.form_view.add_spindouble("costo_promedio", "Costo promedio:", default=0.0, minv=0.0)
        panel.form_view.add_date("fecha_caducidad", "Caducidad:")
        panel.form_view.add_combobox(
            "id_proveedor_principal", "Proveedor principal:", proveedor_items, None
        )
        panel.form_view.add_combobox("activo", "Activo:", [("Sí", 1), ("No", 0)], 1)

        def on_save(vals):
            if not _validar_producto(panel, vals):
                return
            new_id = insertar_producto(vals)
            panel.status.info(f"Producto agregado con ID {new_id}.")
            QMessageBox.information(
                panel,
                "Producto creado",
                f"Producto guardado correctamente.\nID asignado: {new_id}",
            )
            panel.menu_action("Ver Productos")

        bind_product_form_unit_labels(panel.form_view)
        abrir_formulario(panel, on_save)
        return

    record = panel._pick_record_from_query(
        "Seleccionar producto",
        """
        SELECT TOP 1000 id_producto, nombre, unidad_medida, codigo_barras, marca, precio_venta, stock
        FROM dbo.producto
        WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
        ORDER BY nombre;
        """,
    )
    if not record:
        return

    pid = int(record["id_producto"])
    row = fetchone(
        """
        SELECT id_producto, nombre, codigo_barras, marca, id_categoria, unidad_medida, precio_compra, precio_venta, stock, activo,
               ISNULL(stock_minimo,0), stock_maximo, ubicacion, contenido_neto, ISNULL(costo_promedio,0), fecha_caducidad, id_proveedor_principal
        FROM dbo.producto
        WHERE id_producto=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;
    """,
        (pid,),
    )
    if not row:
        show_warn(panel, "No existe", "No existe ese producto.")
        return

    if mode == "delete":
        if not panel._confirm_delete(
            "Confirmar eliminación", f"¿Seguro que deseas eliminar el producto?\n\n{row[1]}"
        ):
            return
        execute(
            sql_comun.ELIMINAR_PRODUCTO,
            (pid,),
        )
        panel.status.info("Producto eliminado lógicamente.")
        panel.menu_action("Ver Productos")
        return

    panel.form_view.add_lineedit("nombre", "Nombre:", "Nombre del producto", default=row[1] or "")
    panel.form_view.add_lineedit(
        "codigo_barras", "Código de barras:", "Opcional", default=row[2] or ""
    )
    panel.form_view.add_lineedit("marca", "Marca:", "Opcional", default=row[3] or "")
    panel.form_view.add_combobox("id_categoria", "Categoría:", categoria_items, row[4])
    panel.form_view.add_combobox("unidad_medida", "Unidad:", unidad_items, row[5])
    panel.form_view.add_spindouble(
        "precio_compra", "Precio compra:", default=float(row[6] or 0), minv=0.0
    )
    panel.form_view.add_spindouble(
        "precio_venta", "Precio venta:", default=float(row[7] or 0), minv=0.0
    )
    panel.form_view.add_spindouble(
        "stock", "Stock:", default=float(row[8] or 0), minv=0.0, decimals=0
    )
    panel.form_view.add_spindouble(
        "stock_minimo", "Stock mínimo:", default=float(row[10] or 0), minv=0.0, decimals=0
    )
    panel.form_view.add_spindouble(
        "stock_maximo", "Stock máximo:", default=float(row[11] or 0), minv=0.0, decimals=0
    )
    panel.form_view.add_lineedit("ubicacion", "Ubicación:", "Opcional", default=row[12] or "")
    panel.form_view.add_lineedit(
        "contenido_neto", "Contenido neto:", "Opcional", default=row[13] or ""
    )
    panel.form_view.add_spindouble(
        "costo_promedio", "Costo promedio:", default=float(row[14] or 0), minv=0.0
    )
    panel.form_view.add_date(
        "fecha_caducidad",
        "Caducidad:",
        QDate.fromString(str(row[15]), "yyyy-MM-dd") if row[15] else QDate.currentDate(),
    )
    panel.form_view.add_combobox(
        "id_proveedor_principal", "Proveedor principal:", proveedor_items, row[16]
    )
    panel.form_view.add_combobox("activo", "Activo:", [("Sí", 1), ("No", 0)], int(row[9] or 0))
    bind_product_form_unit_labels(panel.form_view)

    def on_save(vals):
        if not _validar_producto(panel, vals, pid):
            return
        nombre = vals["nombre"].strip()
        execute(
            """
            UPDATE dbo.producto
            SET nombre=?, codigo_barras=?, marca=?, id_categoria=?, unidad_medida=?,
                precio_compra=?, precio_venta=?, stock=?, stock_minimo=?, stock_maximo=?, ubicacion=?, contenido_neto=?, costo_promedio=?, fecha_caducidad=?, id_proveedor_principal=?, activo=?, actualizado_en=SYSDATETIME()
            WHERE id_producto=?;
        """,
            (
                nombre,
                vals.get("codigo_barras") or None,
                vals.get("marca") or None,
                int(vals["id_categoria"]),
                vals["unidad_medida"],
                float(vals.get("precio_compra") or 0),
                float(vals["precio_venta"]),
                round(float(vals["stock"])),
                float(vals.get("stock_minimo", 0)),
                float(vals["stock_maximo"])
                if vals.get("stock_maximo") not in (None, "")
                else None,
                vals.get("ubicacion") or None,
                vals.get("contenido_neto") or None,
                float(vals.get("costo_promedio", 0)),
                vals.get("fecha_caducidad") or None,
                int(vals["id_proveedor_principal"])
                if vals.get("id_proveedor_principal") is not None
                else None,
                int(vals["activo"]),
                pid,
            ),
        )
        panel.status.info("Producto editado.")
        panel.menu_action("Ver Productos")

    abrir_formulario(panel, on_save)
