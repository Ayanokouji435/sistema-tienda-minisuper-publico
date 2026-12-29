from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi import HTTPException
from PyQt5.QtWidgets import (
    QComboBox,
    QLabel,
)

from backend.credenciales import ROLES_PREDEFINIDOS, hash_password
from backend.db import (
    execute,
    fetchone,
)
from backend.permisos import CAMPOS
from backend.seguridad import validar_password_nueva
from desktop.qt.dialogos import (
    autorizar,
    friendly_db_error_message,
    show_error,
    show_warn,
)
from desktop.qt.estilos import DARK_BORDER, DARK_FIELD

if TYPE_CHECKING:
    from desktop.qt.admin import AdminPanel


logger = logging.getLogger(__name__)


def empleado(panel: AdminPanel, mode: str):
    panel.form_view.clear_fields()
    panel.form_view.title.setText(
        {
            "create": "👤 Crear empleado",
            "edit": "👤 Editar empleado",
            "delete": "👤 Eliminar empleado",
        }[mode]
    )

    def _build_priv_text(rol: str) -> str:

        p = ROLES_PREDEFINIDOS.get(rol, {})
        labels = [
            ("Ver productos", p.get("puede_ver_productos", False)),
            ("Ver stock", p.get("puede_ver_stock", False)),
            ("Ver ventas", p.get("puede_ver_ventas", False)),
            ("Crear ventas", p.get("puede_crear_ventas", False)),
            ("Crear compras", p.get("puede_crear_compras", False)),
            ("Editar inventario", p.get("puede_editar_inventario", False)),
            ("Ajustar inventario", p.get("puede_ajustar_inventario", False)),
            ("Gestionar promociones", p.get("puede_gestionar_promociones", False)),
            ("Gestionar categorías", p.get("puede_gestionar_categorias", False)),
            ("Exportar reportes", p.get("puede_exportar_reportes", False)),
        ]
        lines = [("✅" if v else "❌") + "  " + n for n, v in labels]
        mid = len(lines) // 2
        col1, col2 = lines[:mid], lines[mid:]
        rows = [f"{a:<35}{b}" for a, b in zip(col1, col2)]
        if len(col1) > len(col2):
            rows.append(col1[-1])
        return "\n".join(rows)

    def add_emp_fields(defaults=None, editable_name=False):

        defaults = defaults or {}
        panel.form_view.add_lineedit(
            "nombre",
            "Nombre:",
            "Nombre del empleado",
            default=defaults.get("nombre", ""),
            read_only=not editable_name,
        )
        panel.form_view.add_lineedit(
            "usuario", "Usuario:", "Usuario único", default=defaults.get("usuario", "")
        )
        panel.form_view.add_lineedit(
            "password", "Contraseña:", "Deja vacío para conservar", is_password=True
        )
        rol_actual = defaults.get("rol", "CAJERO")
        if rol_actual not in ROLES_PREDEFINIDOS:
            rol_actual = "CAJERO"
        panel.form_view.add_combobox(
            "rol",
            "Rol:",
            [(r, r) for r in ROLES_PREDEFINIDOS],
            default_value=rol_actual,
        )
        # Label de privilegios — solo lectura, se actualiza al cambiar rol
        panel._priv_label = QLabel(_build_priv_text(rol_actual))
        panel._priv_label.setStyleSheet(
            f"font-family: monospace; font-size: 12px; padding: 10px; "
            f"background: {DARK_FIELD}; border: 1px solid {DARK_BORDER}; border-radius: 8px;"
        )
        lbl_titulo = QLabel("Privilegios del rol seleccionado:")
        lbl_titulo.setStyleSheet("font-weight: bold; margin-top: 8px;")
        panel.form_view.form.addRow(lbl_titulo)
        panel.form_view.form.addRow(panel._priv_label)
        # Conectar cambio de rol al label
        cmb_rol = panel.form_view.get_field("rol")
        if isinstance(cmb_rol, QComboBox):
            cmb_rol.currentIndexChanged.connect(
                lambda _: panel._priv_label.setText(
                    _build_priv_text(cmb_rol.currentData() or cmb_rol.currentText())
                )
            )

    if mode == "create":
        add_emp_fields({}, editable_name=True)

        def on_save(vals):
            try:
                nombre = vals["nombre"].strip()
                usuario = vals["usuario"].strip()
                pwd = vals["password"]
                if nombre == "" or usuario == "" or pwd == "":
                    show_warn(
                        panel, "Dato faltante", "Nombre, usuario y contraseña son obligatorios."
                    )
                    return
                if vals.get("rol") not in ROLES_PREDEFINIDOS:
                    show_warn(
                        panel,
                        "No permitido",
                        "No se puede asignar el rol de Dueño a otros empleados.",
                    )
                    return
                existe_nombre = fetchone(
                    "SELECT 1 FROM dbo.empleado WHERE nombre=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
                    (nombre,),
                )
                if existe_nombre:
                    show_warn(
                        panel,
                        "Registro existente",
                        "El nombre ingresado no es válido porque ya existe.",
                    )
                    return
                existe_usuario = fetchone(
                    "SELECT 1 FROM dbo.empleado WHERE usuario=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
                    (usuario,),
                )
                if existe_usuario:
                    show_warn(
                        panel,
                        "Registro existente",
                        "El usuario ingresado no es válido porque ya existe.",
                    )
                    return
                if not autorizar(panel, panel.id_empleado):
                    return
                validar_password_nueva(pwd, usuario)
                permisos = ROLES_PREDEFINIDOS[vals["rol"]]
                execute(
                    """
                    INSERT INTO dbo.empleado(
                        nombre, usuario, [password], password_hash, rol,
                        puede_ver_productos, puede_ver_stock, puede_ver_ventas,
                        puede_crear_ventas, puede_crear_compras,
                        puede_editar_inventario, puede_gestionar_promociones, puede_gestionar_empleados,
                        puede_gestionar_categorias, puede_ajustar_inventario, puede_exportar_reportes
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                    (
                        nombre,
                        usuario,
                        "",
                        hash_password(pwd),
                        vals["rol"],
                        int(permisos["puede_ver_productos"]),
                        int(permisos["puede_ver_stock"]),
                        int(permisos["puede_ver_ventas"]),
                        int(permisos["puede_crear_ventas"]),
                        int(permisos["puede_crear_compras"]),
                        int(permisos["puede_editar_inventario"]),
                        int(permisos["puede_gestionar_promociones"]),
                        int(permisos["puede_gestionar_empleados"]),
                        int(permisos["puede_gestionar_categorias"]),
                        int(permisos["puede_ajustar_inventario"]),
                        int(permisos["puede_exportar_reportes"]),
                    ),
                )
                panel.status.info("Empleado creado.")
                panel.menu_action("Ver Empleados")
            except HTTPException as exc:
                show_warn(panel, "Contraseña inválida", exc.detail)
            except Exception as e:
                logger.exception("Error al guardar en empleados")
                msg = friendly_db_error_message(e)
                if msg:
                    show_warn(panel, "Operación no permitida", msg)
                else:
                    show_error(panel, "Error ❌", str(e))

        panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
        panel.stack.setCurrentWidget(panel.form_view)
        return

    record = panel._pick_record_from_query(
        "Seleccionar empleado",
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_empleado AS _id_empleado_real, nombre, usuario, rol
        FROM dbo.empleado
        WHERE id_estatus=1 AND ISNULL(eliminado,0)=0 AND rol <> 'DUENO'
        ORDER BY nombre;
        """,
    )
    if not record:
        return
    eid = int(record["_id_empleado_real"])
    row = fetchone(
        "SELECT nombre, usuario, rol FROM dbo.empleado "
        "WHERE id_empleado=? AND id_estatus=1 AND ISNULL(eliminado,0)=0 AND rol <> 'DUENO';",
        (eid,),
    )
    if not row:
        show_warn(panel, "No existe", "No existe ese empleado.")
        return

    if mode == "delete":
        if not panel._confirm_delete(
            "Confirmar eliminación", f"¿Seguro que deseas eliminar al empleado:\n\n{row[0]}?"
        ):
            return
        if not autorizar(panel, panel.id_empleado):
            return
        execute(
            "UPDATE dbo.empleado SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME(), "
            "password_actualizada_en=SYSUTCDATETIME() WHERE id_empleado=? AND rol <> 'DUENO';",
            (eid,),
        )
        panel.status.info("Empleado eliminado lógicamente.")
        panel.menu_action("Ver Empleados")
        return

    defaults = {"nombre": row[0], "usuario": row[1], "rol": row[2]}
    add_emp_fields(defaults, editable_name=False)

    def on_save(vals):
        try:
            usuario = vals["usuario"].strip()
            pwd = vals["password"]
            if usuario == "":
                show_warn(panel, "Dato faltante", "El usuario es obligatorio.")
                return
            if vals.get("rol") not in ROLES_PREDEFINIDOS:
                show_warn(
                    panel,
                    "No permitido",
                    "No se puede asignar el rol de Dueño a otros empleados.",
                )
                return
            existe = fetchone(
                "SELECT 1 FROM dbo.empleado WHERE usuario=? AND id_empleado<>? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;",
                (usuario, eid),
            )
            if existe:
                show_warn(
                    panel,
                    "Registro existente",
                    "El usuario ingresado no es válido porque ya existe en otro empleado.",
                )
                return
            if not autorizar(panel, panel.id_empleado):
                return
            asignaciones = [
                "usuario=?",
                "actualizado_en=SYSDATETIME()",
                "password_actualizada_en=SYSUTCDATETIME()",
            ]
            valores = [usuario]
            if pwd:
                validar_password_nueva(pwd, usuario)
                asignaciones.extend(["[password]=''", "password_hash=?"])
                valores.append(hash_password(pwd))
            # Conservar personalizaciones del dueño al editar solo el nombre de acceso o la clave.
            if vals["rol"] != defaults["rol"]:
                asignaciones.append("rol=?")
                valores.append(vals["rol"])
                asignaciones.extend(f"{campo}=?" for campo in CAMPOS)
                valores.extend(int(ROLES_PREDEFINIDOS[vals["rol"]][campo]) for campo in CAMPOS)
            execute(
                f"UPDATE dbo.empleado SET {', '.join(asignaciones)} "
                "WHERE id_empleado=? AND rol <> 'DUENO' AND id_estatus=1 AND eliminado=0;",
                (*valores, eid),
            )
            panel.status.info("Empleado editado.")
            panel.menu_action("Ver Empleados")
        except HTTPException as exc:
            show_warn(panel, "Contraseña inválida", exc.detail)
        except Exception as e:
            logger.exception("Error al guardar en empleados")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(panel, "Operación no permitida", msg)
            else:
                show_error(panel, "Error ❌", str(e))

    panel.form_view.set_handlers(on_save, lambda: panel.stack.setCurrentIndex(0))
    panel.stack.setCurrentWidget(panel.form_view)
