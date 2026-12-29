from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PyQt5.QtCore import QDate
from PyQt5.QtWidgets import (
    QMessageBox,
)

from backend.db import (
    execute,
    fetchall,
    fetchone,
)
from backend.productos import insertar_producto
from desktop.qt.componentes import (
    bind_product_form_unit_labels,
)
from desktop.qt.dialogos import (
    friendly_db_error_message,
    show_error,
    show_warn,
)

logger = logging.getLogger(__name__)


if TYPE_CHECKING:
    from desktop.qt.admin import AdminPanel


def _load_categoria_items() -> list[tuple[str, Any]]:
    items = [("— Selecciona categoría —", None)]
    try:
        _, rows = fetchall(
            "SELECT id_categoria, nombre FROM dbo.categoria WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre;"
        )
        for r in rows:
            items.append((str(r[1]), int(r[0])))
    except Exception:
        logger.exception("No se pudo cargar catálogo de categorías")
    return items


def _load_proveedor_items() -> list[tuple[str, Any]]:
    items = [("— Sin proveedor principal —", None)]
    try:
        _, rows = fetchall(
            "SELECT id_proveedor, nombre FROM dbo.proveedor WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre;"
        )
        for r in rows:
            items.append((str(r[1]), int(r[0])))
    except Exception:
        logger.exception("No se pudo cargar catálogo de proveedores")
    return items


def categoria(panel: AdminPanel, mode: str):
    panel.form_view.clear_fields()
    panel.form_view.title.setText(
        {
            "create": "🗂 Agregar categoría",
            "edit": "🗂 Editar categoría",
            "delete": "🗂 Eliminar categoría",
        }[mode]
    )

    if mode == "create":
        panel.form_view.add_lineedit("nombre", "Nombre:", "Nombre de la categoría")

        def on_save(vals):
            try:
                nombre = vals["nombre"].strip()
                if nombre == "":
                    show_warn(panel, "Dato faltante", "El nombre de la categoría es obligatorio.")
                    return
                existe = fetchone(
                    "SELECT TOP 1 1 FROM dbo.categoria WHERE nombre=? AND ISNULL(eliminado,0)=0;",
                    (nombre,),
                )
                if existe:
                    show_warn(
                        panel,
                        "Registro existente",
                        "El nombre ingresado no es válido porque ya existe.",
                    )
                    return
                execute("INSERT INTO dbo.categoria(nombre) VALUES(?);", (nombre,))
                panel.status.info("Categoría creada.")
                panel.menu_action("Ver Categorías")
            except Exception as e:
                logger.exception("Error al guardar en productos")
                show_error(panel, "Error ❌", str(e))

        panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
        panel.stack.setCurrentWidget(panel.form_view)
        return

    record = panel._pick_record_from_query(
        "Seleccionar categoría",
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_categoria AS _id_categoria_real, nombre
        FROM dbo.categoria
        WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
        ORDER BY nombre;
        """,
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
        execute("UPDATE dbo.categoria SET eliminado=1, id_estatus=2 WHERE id_categoria=?;", (cid,))
        panel.status.info("Categoría eliminada lógicamente.")
        panel.menu_action("Ver Categorías")
        return

    panel.form_view.add_lineedit(
        "nombre", "Nombre:", "Nombre de la categoría", default=row[1] or ""
    )

    def on_save(vals):
        try:
            nombre = vals["nombre"].strip()
            if nombre == "":
                show_warn(panel, "Dato faltante", "El nombre de la categoría es obligatorio.")
                return
            existe = fetchone(
                "SELECT TOP 1 1 FROM dbo.categoria WHERE nombre=? AND id_categoria<>? AND ISNULL(eliminado,0)=0;",
                (nombre, cid),
            )
            if existe:
                show_warn(
                    panel,
                    "Registro existente",
                    "El nombre ingresado no es válido porque ya existe.",
                )
                return
            execute("UPDATE dbo.categoria SET nombre=? WHERE id_categoria=?;", (nombre, cid))
            panel.status.info("Categoría editada.")
            panel.menu_action("Ver Categorías")
        except Exception as e:
            logger.exception("Error al guardar en productos")
            show_error(panel, "Error ❌", str(e))

    panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
    panel.stack.setCurrentWidget(panel.form_view)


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
    categoria_items = _load_categoria_items()
    proveedor_items = _load_proveedor_items()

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
            try:
                nombre = vals["nombre"].strip()
                if nombre == "":
                    show_warn(panel, "Dato faltante", "El nombre del producto es obligatorio.")
                    return
                if vals.get("id_categoria") is None:
                    show_warn(panel, "Dato faltante", "La categoría es obligatoria.")
                    return
                if (
                    float(vals.get("precio_compra") or 0) < 0
                    or float(vals.get("precio_venta") or 0) < 0
                    or float(vals.get("stock") or 0) < 0
                ):
                    show_warn(
                        panel, "Dato inválido", "El precio o inventario ingresado no es válido."
                    )
                    return
                if vals.get("codigo_barras"):
                    dup_cb = fetchone(
                        "SELECT TOP 1 1 FROM dbo.producto WHERE codigo_barras=? AND ISNULL(eliminado,0)=0;",
                        (vals["codigo_barras"],),
                    )
                    if dup_cb:
                        show_warn(
                            panel,
                            "Código inválido",
                            "El código de barras ingresado no es válido porque ya existe.",
                        )
                        return
                existe = fetchone(
                    "SELECT TOP 1 1 FROM dbo.producto WHERE nombre=? AND ISNULL(eliminado,0)=0;",
                    (nombre,),
                )
                if existe:
                    show_warn(
                        panel,
                        "Registro existente",
                        "El nombre ingresado no es válido porque ya existe.",
                    )
                    return
                new_id = insertar_producto(vals)
                panel.status.info(f"Producto agregado con ID {new_id}.")
                QMessageBox.information(
                    panel,
                    "Producto creado",
                    f"Producto guardado correctamente.\nID asignado: {new_id}",
                )
                panel.menu_action("Ver Productos")
            except Exception as e:
                logger.exception("Error al guardar en productos")
                msg = friendly_db_error_message(e)
                if msg:
                    show_warn(panel, "Operación no permitida", msg)
                else:
                    show_error(panel, "Error ❌", str(e))

        bind_product_form_unit_labels(panel.form_view)
        panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
        panel.stack.setCurrentWidget(panel.form_view)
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
            "UPDATE dbo.producto SET eliminado=1, id_estatus=2, activo=0, actualizado_en=SYSDATETIME() WHERE id_producto=?;",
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
        try:
            nombre = vals["nombre"].strip()
            if nombre == "":
                show_warn(panel, "Dato faltante", "El nombre del producto es obligatorio.")
                return
            if vals.get("id_categoria") is None:
                show_warn(panel, "Dato faltante", "La categoría es obligatoria.")
                return
            if (
                float(vals.get("precio_compra") or 0) < 0
                or float(vals.get("precio_venta") or 0) < 0
                or float(vals.get("stock") or 0) < 0
            ):
                show_warn(panel, "Dato inválido", "El precio o inventario ingresado no es válido.")
                return
            if vals.get("codigo_barras"):
                dup_cb = fetchone(
                    "SELECT TOP 1 1 FROM dbo.producto WHERE codigo_barras=? AND id_producto<>? AND ISNULL(eliminado,0)=0;",
                    (vals["codigo_barras"], pid),
                )
                if dup_cb:
                    show_warn(
                        panel,
                        "Código inválido",
                        "El código de barras ingresado no es válido porque ya existe.",
                    )
                    return
            existe = fetchone(
                "SELECT TOP 1 1 FROM dbo.producto WHERE nombre=? AND id_producto<>? AND ISNULL(eliminado,0)=0;",
                (nombre, pid),
            )
            if existe:
                show_warn(
                    panel,
                    "Registro existente",
                    "El nombre ingresado no es válido porque ya existe.",
                )
                return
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
        except Exception as e:
            logger.exception("Error al guardar en productos")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(panel, "Operación no permitida", msg)
            else:
                show_error(panel, "Error ❌", str(e))

    panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
    panel.stack.setCurrentWidget(panel.form_view)
