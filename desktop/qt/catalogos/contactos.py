from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from backend import sql_comun
from backend.db import (
    execute,
    fetchone,
)
from backend.telefonos import validar_contacto
from desktop.qt.dialogos import show_warn
from .comun import abrir_formulario

if TYPE_CHECKING:
    from desktop.qt.admin import AdminPanel


def _contacto(panel: AdminPanel, mode: str, *, tipo: str):
    # Los identificadores SQL proceden únicamente de estos dos catálogos.
    icono, plural, eliminar = {
        "cliente": ("👥", "Clientes", sql_comun.ELIMINAR_CLIENTE),
        "proveedor": ("🚚", "Proveedores", sql_comun.ELIMINAR_PROVEEDOR),
    }[tipo]
    accion = {"create": "Crear", "edit": "Editar", "delete": "Eliminar"}[mode]
    form = panel.form_view
    form.clear_fields()
    form.title.setText(f"{icono} {accion} {tipo}")
    menu = f"Ver {plural}"
    id_contacto = None
    nombre = telefono = ""
    activos = "ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0"

    if mode != "create":
        registro = panel._pick_record_from_query(
            f"Seleccionar {tipo}", sql_comun.SELECCIONAR_CONTACTO[tipo],
        )
        if not registro:
            return
        id_contacto = int(registro[f"_id_{tipo}_real"])
        fila = fetchone(
            f"SELECT nombre, telefono FROM dbo.{tipo} WHERE id_{tipo}=? AND {activos};",
            (id_contacto,),
        )
        if not fila:
            show_warn(panel, "No existe", f"No existe ese {tipo}.")
            return
        nombre, telefono = fila
        if mode == "delete":
            if panel._confirm_delete(
                "Confirmar eliminación", f"¿Seguro que deseas eliminar al {tipo}:\n\n{nombre}?"
            ):
                execute(eliminar, (id_contacto,))
                panel.status.info(f"{tipo.capitalize()} eliminado lógicamente.")
                panel.menu_action(menu)
            return

    form.add_lineedit(
        "nombre", "Nombre:", f"Nombre del {tipo}", default=nombre or "", read_only=mode == "edit"
    )
    form.add_lineedit("telefono", "Teléfono:", "Solo números (10 dígitos)", default=telefono or "")

    def on_save(vals):
        tel = vals.get("telefono", "")
        nuevo = vals["nombre"].strip() if mode == "create" else None
        if nuevo == "":
            show_warn(panel, "Dato faltante", "El nombre es obligatorio.")
            return
        try:
            validar_contacto(tel, tipo, id_contacto)
        except ValueError as exc:
            show_warn(panel, "Teléfono inválido", str(exc))
            return
        if mode == "create":
            if fetchone(f"SELECT 1 FROM dbo.{tipo} WHERE nombre=? AND {activos};", (nuevo,)):
                show_warn(panel, "Registro existente", "El nombre ingresado no es válido porque ya existe.")
                return
            execute(f"INSERT INTO dbo.{tipo}(nombre, telefono) VALUES(?, ?);", (nuevo, tel or None))
        else:
            execute(
                f"UPDATE dbo.{tipo} SET telefono=?, actualizado_en=SYSDATETIME() WHERE id_{tipo}=?;",
                (tel or None, id_contacto),
            )
        panel.status.info(f"{tipo.capitalize()} {'creado' if mode == 'create' else 'editado'}.")
        panel.menu_action(menu)

    abrir_formulario(panel, on_save)


cliente = partial(_contacto, tipo="cliente")
proveedor = partial(_contacto, tipo="proveedor")
