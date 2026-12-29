from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from backend.db import (
    execute,
    fetchone,
)
from backend.telefonos import telefono_duplicado_global, telefono_valido
from desktop.qt.dialogos import (
    friendly_db_error_message,
    show_error,
    show_warn,
)

if TYPE_CHECKING:
    from desktop.qt.admin import AdminPanel


logger = logging.getLogger(__name__)


def cliente(panel: AdminPanel, mode: str):
    panel.form_view.clear_fields()
    panel.form_view.title.setText(
        {
            "create": "👥 Crear cliente",
            "edit": "👥 Editar cliente",
            "delete": "👥 Eliminar cliente",
        }[mode]
    )

    if mode == "create":
        panel.form_view.add_lineedit("nombre", "Nombre:", "Nombre del cliente")
        panel.form_view.add_lineedit("telefono", "Teléfono:", "Solo números (10 dígitos)")

        def on_save(vals):
            try:
                tel = vals.get("telefono", "")
                nombre = vals["nombre"].strip()
                if nombre == "":
                    show_warn(panel, "Dato faltante", "El nombre es obligatorio.")
                    return
                if not telefono_valido(tel):
                    show_warn(
                        panel,
                        "Teléfono inválido",
                        "El teléfono ingresado no es válido. Debe tener exactamente 10 dígitos.",
                    )
                    return
                if telefono_duplicado_global(tel):
                    show_warn(
                        panel,
                        "Teléfono inválido",
                        "El teléfono ingresado no es válido porque ya existe.",
                    )
                    return
                existe = fetchone(
                    "SELECT 1 FROM dbo.cliente WHERE nombre=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
                    (nombre,),
                )
                if existe:
                    show_warn(
                        panel,
                        "Registro existente",
                        "El nombre ingresado no es válido porque ya existe.",
                    )
                    return
                execute(
                    "INSERT INTO dbo.cliente(nombre, telefono) VALUES(?, ?);",
                    (nombre, tel if tel else None),
                )
                panel.status.info("Cliente creado.")
                panel.menu_action("Ver Clientes")
            except Exception as e:
                logger.exception("Error al guardar en contactos")
                msg = friendly_db_error_message(e)
                if msg:
                    show_warn(panel, "Operación no permitida", msg)
                else:
                    show_error(panel, "Error ❌", str(e))

        panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
        panel.stack.setCurrentWidget(panel.form_view)
        return

    record = panel._pick_record_from_query(
        "Seleccionar cliente",
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_cliente AS _id_cliente_real, nombre, telefono
        FROM dbo.cliente
        WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
        ORDER BY nombre;
        """,
    )
    if not record:
        return
    cid = int(record["_id_cliente_real"])
    row = fetchone(
        "SELECT id_cliente, nombre, telefono FROM dbo.cliente WHERE id_cliente=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
        (cid,),
    )
    if not row:
        show_warn(panel, "No existe", "No existe ese cliente.")
        return

    if mode == "delete":
        if not panel._confirm_delete(
            "Confirmar eliminación", f"¿Seguro que deseas eliminar al cliente:\n\n{row[1]}?"
        ):
            return
        execute(
            "UPDATE dbo.cliente SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME() WHERE id_cliente=?;",
            (cid,),
        )
        panel.status.info("Cliente eliminado lógicamente.")
        panel.menu_action("Ver Clientes")
        return

    panel.form_view.add_lineedit(
        "nombre", "Nombre:", "Nombre del cliente", default=row[1] or "", read_only=True
    )
    panel.form_view.add_lineedit(
        "telefono", "Teléfono:", "Solo números (10 dígitos)", default=row[2] or ""
    )

    def on_save(vals):
        try:
            tel = vals.get("telefono", "")
            if not telefono_valido(tel):
                show_warn(
                    panel,
                    "Teléfono inválido",
                    "El teléfono ingresado no es válido. Debe tener exactamente 10 dígitos.",
                )
                return
            if telefono_duplicado_global(tel, excluir_cliente=cid):
                show_warn(
                    panel,
                    "Teléfono inválido",
                    "El teléfono ingresado no es válido porque ya existe.",
                )
                return
            execute(
                "UPDATE dbo.cliente SET telefono=?, actualizado_en=SYSDATETIME() WHERE id_cliente=?;",
                (tel if tel else None, cid),
            )
            panel.status.info("Cliente editado.")
            panel.menu_action("Ver Clientes")
        except Exception as e:
            logger.exception("Error al guardar en contactos")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(panel, "Operación no permitida", msg)
            else:
                show_error(panel, "Error ❌", str(e))

    panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
    panel.stack.setCurrentWidget(panel.form_view)


def proveedor(panel: AdminPanel, mode: str):
    panel.form_view.clear_fields()
    panel.form_view.title.setText(
        {
            "create": "🚚 Crear proveedor",
            "edit": "🚚 Editar proveedor",
            "delete": "🚚 Eliminar proveedor",
        }[mode]
    )

    if mode == "create":
        panel.form_view.add_lineedit("nombre", "Nombre:", "Nombre del proveedor")
        panel.form_view.add_lineedit("telefono", "Teléfono:", "Solo números (10 dígitos)")

        def on_save(vals):
            try:
                tel = vals.get("telefono", "")
                nombre = vals["nombre"].strip()
                if nombre == "":
                    show_warn(panel, "Dato faltante", "El nombre es obligatorio.")
                    return
                if not telefono_valido(tel):
                    show_warn(
                        panel,
                        "Teléfono inválido",
                        "El teléfono ingresado no es válido. Debe tener exactamente 10 dígitos.",
                    )
                    return
                if telefono_duplicado_global(tel):
                    show_warn(
                        panel,
                        "Teléfono inválido",
                        "El teléfono ingresado no es válido porque ya existe.",
                    )
                    return
                existe = fetchone(
                    "SELECT 1 FROM dbo.proveedor WHERE nombre=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
                    (nombre,),
                )
                if existe:
                    show_warn(
                        panel,
                        "Registro existente",
                        "El nombre ingresado no es válido porque ya existe.",
                    )
                    return
                execute(
                    "INSERT INTO dbo.proveedor(nombre, telefono) VALUES(?, ?);",
                    (nombre, tel if tel else None),
                )
                panel.status.info("Proveedor creado.")
                panel.menu_action("Ver Proveedores")
            except Exception as e:
                logger.exception("Error al guardar en contactos")
                msg = friendly_db_error_message(e)
                if msg:
                    show_warn(panel, "Operación no permitida", msg)
                else:
                    show_error(panel, "Error ❌", str(e))

        panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
        panel.stack.setCurrentWidget(panel.form_view)
        return

    record = panel._pick_record_from_query(
        "Seleccionar proveedor",
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_proveedor AS _id_proveedor_real, nombre, telefono
        FROM dbo.proveedor
        WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
        ORDER BY nombre;
        """,
    )
    if not record:
        return
    pid = int(record["_id_proveedor_real"])
    row = fetchone(
        "SELECT id_proveedor, nombre, telefono FROM dbo.proveedor WHERE id_proveedor=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
        (pid,),
    )
    if not row:
        show_warn(panel, "No existe", "No existe ese proveedor.")
        return

    if mode == "delete":
        if not panel._confirm_delete(
            "Confirmar eliminación", f"¿Seguro que deseas eliminar al proveedor:\n\n{row[1]}?"
        ):
            return
        execute(
            "UPDATE dbo.proveedor SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME() WHERE id_proveedor=?;",
            (pid,),
        )
        panel.status.info("Proveedor eliminado lógicamente.")
        panel.menu_action("Ver Proveedores")
        return

    panel.form_view.add_lineedit(
        "nombre", "Nombre:", "Nombre del proveedor", default=row[1] or "", read_only=True
    )
    panel.form_view.add_lineedit(
        "telefono", "Teléfono:", "Solo números (10 dígitos)", default=row[2] or ""
    )

    def on_save(vals):
        try:
            tel = vals.get("telefono", "")
            if not telefono_valido(tel):
                show_warn(
                    panel,
                    "Teléfono inválido",
                    "El teléfono ingresado no es válido. Debe tener exactamente 10 dígitos.",
                )
                return
            if telefono_duplicado_global(tel, excluir_proveedor=pid):
                show_warn(
                    panel,
                    "Teléfono inválido",
                    "El teléfono ingresado no es válido porque ya existe.",
                )
                return
            execute(
                "UPDATE dbo.proveedor SET telefono=?, actualizado_en=SYSDATETIME() WHERE id_proveedor=?;",
                (tel if tel else None, pid),
            )
            panel.status.info("Proveedor editado.")
            panel.menu_action("Ver Proveedores")
        except Exception as e:
            logger.exception("Error al guardar en contactos")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(panel, "Operación no permitida", msg)
            else:
                show_error(panel, "Error ❌", str(e))

    panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
    panel.stack.setCurrentWidget(panel.form_view)
