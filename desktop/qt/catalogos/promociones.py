from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PyQt5.QtCore import QDate

from backend.db import (
    execute,
    fetchall,
    fetchone,
    sql_cursor,
)
from backend.formatos import safe_int
from desktop.qt.dialogos import (
    friendly_db_error_message,
    show_error,
    show_warn,
)

if TYPE_CHECKING:
    from desktop.qt.admin import AdminPanel


logger = logging.getLogger(__name__)


def _load_product_items() -> list[tuple[str, Any]]:
    _, rows = fetchall(
        "SELECT id_producto, nombre FROM dbo.producto WHERE activo=1 AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre;"
    )
    items = [("— Selecciona producto —", None)]
    for r in rows:
        items.append((f"{r[1]} (ID {r[0]})", int(r[0])))
    return items


def _guardar_promocion(vals: dict[str, Any], pid: int | None = None):
    if not vals["aplica_todos"] and not vals["id_producto"]:
        raise ValueError("Selecciona un producto o marca 'Aplicar a todos'.")
    if vals["tipo"] == "PORCENTAJE" and vals["valor"] > 100:
        raise ValueError("El descuento no puede superar el 100 %.")
    datos = (
        vals["tipo"],
        vals["valor"],
        vals["fecha_inicio"],
        vals["fecha_fin"],
        int(vals["activa"]),
    )
    with sql_cursor(commit=True) as cur:
        if pid is None:
            cur.execute(
                "INSERT dbo.promocion(nombre, tipo, valor, fecha_inicio, fecha_fin, activa) "
                "OUTPUT INSERTED.id_promocion VALUES(?, ?, ?, ?, ?, ?);",
                (vals["nombre"].strip(), *datos),
            )
            pid = cur.fetchval()
        else:
            cur.execute(
                "UPDATE dbo.promocion SET tipo=?, valor=?, fecha_inicio=?, fecha_fin=?, "
                "activa=?, actualizado_en=SYSDATETIME() WHERE id_promocion=? AND eliminado=0;",
                (*datos, pid),
            )
            if cur.rowcount != 1:
                raise ValueError("La promoción ya no está disponible.")
            cur.execute("DELETE FROM dbo.promocion_detalle WHERE id_promocion=?;", (pid,))
        if vals["aplica_todos"]:
            cur.execute(
                "INSERT dbo.promocion_detalle (id_promocion, id_producto, cantidad_min) "
                "SELECT ?, id_producto, ? FROM dbo.producto WHERE activo=1 AND id_estatus=1 AND eliminado=0;",
                (pid, vals["cantidad_min"]),
            )
        else:
            cur.execute(
                "INSERT dbo.promocion_detalle (id_promocion, id_producto, cantidad_min) VALUES(?, ?, ?);",
                (pid, vals["id_producto"], vals["cantidad_min"]),
            )


def promocion(panel: AdminPanel, mode: str):
    panel.form_view.clear_fields()
    panel.form_view.title.setText(
        {
            "create": "🏷 Crear promoción",
            "edit": "🏷 Editar promoción",
            "delete": "🏷 Eliminar promoción",
        }[mode]
    )

    if mode == "create":
        panel.form_view.add_lineedit("nombre", "Nombre:", "Nombre de la promoción")
        panel.form_view.add_combobox(
            "tipo",
            "Tipo:",
            [("PORCENTAJE", "PORCENTAJE"), ("FIJO", "FIJO")],
            default_value="PORCENTAJE",
        )
        panel.form_view.add_spindouble("valor", "Valor de descuento:", default=1.0, minv=0.01)
        panel.form_view.add_date("fecha_inicio", "Fecha inicio:", QDate.currentDate())
        panel.form_view.add_date("fecha_fin", "Fecha fin:", QDate.currentDate().addDays(7))
        panel.form_view.add_combobox("activa", "Activa:", [("No", 0), ("Sí", 1)], default_value=0)
        panel.form_view.add_checkbox("aplica_todos", "Aplicar a todos los productos:", False)
        panel.form_view.add_combobox(
            "id_producto", "Producto (si NO es todos):", _load_product_items(), None
        )
        panel.form_view.add_spinint("cantidad_min", "Cantidad mínima:", default=1, minv=1)

        def on_save(vals):
            try:
                nombre = vals["nombre"].strip()
                if nombre == "":
                    show_warn(panel, "Dato faltante", "El nombre es obligatorio.")
                    return
                existe = fetchone(
                    "SELECT 1 FROM dbo.promocion WHERE nombre=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
                    (nombre,),
                )
                if existe:
                    show_warn(
                        panel,
                        "Registro existente",
                        "El nombre ingresado no es válido porque ya existe.",
                    )
                    return
                _guardar_promocion(vals)
                panel.status.info("Promoción creada.")
                panel.menu_action("Ver Promociones")
            except Exception as e:
                logger.exception("Error al guardar en promociones")
                msg = friendly_db_error_message(e)
                if msg:
                    show_warn(panel, "Operación no permitida", msg)
                else:
                    show_error(panel, "Error ❌", str(e))

        panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
        panel.stack.setCurrentWidget(panel.form_view)
        return

    record = panel._pick_record_from_query(
        "Seleccionar promoción",
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_promocion AS _id_promocion_real, nombre, tipo, valor, fecha_inicio, fecha_fin, activa
        FROM dbo.promocion
        WHERE ISNULL(eliminado,0)=0
        ORDER BY nombre;
        """,
    )
    if not record:
        return
    pid = int(record["_id_promocion_real"])
    row = fetchone(
        "SELECT id_promocion, nombre, tipo, valor, fecha_inicio, fecha_fin, activa FROM dbo.promocion WHERE id_promocion=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
        (pid,),
    )
    if not row:
        show_warn(panel, "No existe", "No existe esa promoción.")
        return

    if mode == "delete":
        if not panel._confirm_delete(
            "Confirmar eliminación", f"¿Seguro que deseas eliminar la promoción:\n\n{row[1]}?"
        ):
            return
        execute(
            "UPDATE dbo.promocion SET eliminado=1, activa=0, actualizado_en=SYSDATETIME() WHERE id_promocion=?;",
            (pid,),
        )
        panel.status.info("Promoción eliminada lógicamente.")
        panel.menu_action("Ver Promociones")
        return

    det = fetchone(
        "SELECT TOP 1 id_producto, cantidad_min FROM dbo.promocion_detalle WHERE id_promocion=? ORDER BY id_producto;",
        (pid,),
    )
    cuenta_row = fetchone(
        "SELECT COUNT(*) FROM dbo.promocion_detalle WHERE id_promocion=?;", (pid,)
    )
    cuenta = safe_int(cuenta_row[0] if cuenta_row else 0)
    aplica_todos = bool(cuenta and cuenta > 1)

    panel.form_view.add_lineedit(
        "nombre", "Nombre:", "Nombre de la promoción", default=row[1] or "", read_only=True
    )
    panel.form_view.add_combobox(
        "tipo", "Tipo:", [("PORCENTAJE", "PORCENTAJE"), ("FIJO", "FIJO")], default_value=row[2]
    )
    panel.form_view.add_spindouble(
        "valor", "Valor de descuento:", default=float(row[3] or 0), minv=0.01
    )
    panel.form_view.add_date(
        "fecha_inicio", "Fecha inicio:", QDate.fromString(str(row[4]), "yyyy-MM-dd")
    )
    panel.form_view.add_date("fecha_fin", "Fecha fin:", QDate.fromString(str(row[5]), "yyyy-MM-dd"))
    panel.form_view.add_combobox(
        "activa", "Activa:", [("No", 0), ("Sí", 1)], default_value=int(row[6] or 0)
    )
    panel.form_view.add_checkbox("aplica_todos", "Aplicar a todos los productos:", aplica_todos)
    panel.form_view.add_combobox(
        "id_producto",
        "Producto (si NO es todos):",
        _load_product_items(),
        int(det[0]) if det else None,
    )
    panel.form_view.add_spinint(
        "cantidad_min", "Cantidad mínima:", default=int(det[1]) if det else 1, minv=1
    )

    def on_save(vals):
        try:
            _guardar_promocion(vals, pid)
            panel.status.info("Promoción editada.")
            panel.menu_action("Ver Promociones")
        except Exception as e:
            logger.exception("Error al guardar en promociones")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(panel, "Operación no permitida", msg)
            else:
                show_error(panel, "Error ❌", str(e))

    panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
    panel.stack.setCurrentWidget(panel.form_view)
