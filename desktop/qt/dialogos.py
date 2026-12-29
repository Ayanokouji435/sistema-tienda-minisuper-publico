from __future__ import annotations

import logging

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QMessageBox, QPushButton

from backend import permisos

logger = logging.getLogger(__name__)

_MSGBOX_BUTTON_TEXTS = {
    QMessageBox.Yes: "Sí",
    QMessageBox.No: "No",
    QMessageBox.Ok: "Aceptar",
    QMessageBox.Cancel: "Cancelar",
    QMessageBox.Save: "Guardar",
    QMessageBox.Discard: "Descartar",
}


def _localize_message_box_buttons(msg: QMessageBox):
    """Aplica etiquetas en espanol a botones estandar de QMessageBox."""
    try:
        for standard_button, label in _MSGBOX_BUTTON_TEXTS.items():
            button = msg.button(standard_button)
            if button is not None:
                button.setText(label)
        for button in msg.findChildren(QPushButton):
            text = (button.text() or "").strip().lower()
            if "hide" in text and ("detail" in text or "detalle" in text):
                button.setText("Ocultar detalles")
            elif "detail" in text or "detalle" in text:
                button.setText("Ver detalles")
            if ("detail" in text or "detalle" in text) and not button.property("_boton_detalle_es"):
                button.setProperty("_boton_detalle_es", True)
                button.clicked.connect(
                    lambda _checked=False, m=msg: QTimer.singleShot(
                        0, lambda: _localize_message_box_buttons(m)
                    )
                )
    except Exception:
        logger.exception("No se pudieron traducir los botones del dialogo")


def _exec_message_box(
    parent,
    icon,
    title: str,
    text: str,
    buttons=QMessageBox.Ok,
    default_button=QMessageBox.NoButton,
    detailed_text: str | None = None,
):
    """Muestra un QMessageBox con botones localizados en espanol."""
    msg = QMessageBox(parent)
    msg.setIcon(icon)
    msg.setWindowTitle(str(title or "Aviso"))
    msg.setText(str(text or ""))
    if detailed_text:
        msg.setDetailedText(str(detailed_text))
    msg.setStandardButtons(buttons)
    if default_button != QMessageBox.NoButton:
        msg.setDefaultButton(default_button)
    _localize_message_box_buttons(msg)
    QTimer.singleShot(0, lambda: _localize_message_box_buttons(msg))
    return msg.exec_()


def _qmessagebox_information(
    parent, title, text, buttons=QMessageBox.Ok, defaultButton=QMessageBox.NoButton
):
    return _exec_message_box(parent, QMessageBox.Information, title, text, buttons, defaultButton)


def _qmessagebox_warning(
    parent, title, text, buttons=QMessageBox.Ok, defaultButton=QMessageBox.NoButton
):
    return _exec_message_box(parent, QMessageBox.Warning, title, text, buttons, defaultButton)


def _qmessagebox_critical(
    parent, title, text, buttons=QMessageBox.Ok, defaultButton=QMessageBox.NoButton
):
    return _exec_message_box(parent, QMessageBox.Critical, title, text, buttons, defaultButton)


def _qmessagebox_question(
    parent,
    title,
    text,
    buttons=QMessageBox.Yes | QMessageBox.No,
    defaultButton=QMessageBox.NoButton,
):
    return _exec_message_box(parent, QMessageBox.Question, title, text, buttons, defaultButton)


QMessageBox.information = staticmethod(_qmessagebox_information)

QMessageBox.warning = staticmethod(_qmessagebox_warning)

QMessageBox.critical = staticmethod(_qmessagebox_critical)

QMessageBox.question = staticmethod(_qmessagebox_question)


def confirm_action(
    parent, action: str, detail: str | None = None, default_button=QMessageBox.No
) -> bool:
    """Confirma una accion sensible con una redaccion explicita y consistente."""
    body = f"¿Estás seguro de que deseas {action}? Esta operación no se puede deshacer."
    if detail:
        body += f"\n\n{detail}"
    return (
        QMessageBox.question(
            parent,
            "¿Confirmar acción?",
            body,
            QMessageBox.Yes | QMessageBox.No,
            default_button,
        )
        == QMessageBox.Yes
    )


def show_error(parent, title: str, detail: str):
    """Muestra un mensaje de error estándar al usuario."""
    title = title or "Error"
    detail = str(detail or "Ocurrió un problema inesperado. Intenta nuevamente.")
    detail = friendly_db_error_message(detail) or detail
    logger.error("%s - %s", title, detail)
    QMessageBox.critical(parent, title, detail)


def show_warn(parent, title: str, detail: str):
    """Muestra un mensaje de advertencia estándar al usuario."""
    title = title or "Aviso"
    detail = str(detail or "Revisa la información ingresada e intenta nuevamente.")
    detail = friendly_db_error_message(detail) or detail
    logger.warning("%s - %s", title, detail)
    QMessageBox.warning(parent, title, detail)


def friendly_db_error_message(err: Exception | str) -> str | None:
    """Convierte errores crudos de base de datos en mensajes más comprensibles."""
    s = str(err)
    s_lower = s.lower()
    if (
        "im002" in s_lower
        or "sqldriverconnect" in s_lower
        or "data source name not found" in s_lower
        or "no se encuentra el nombre del origen" in s_lower
    ):
        return (
            "No se pudo abrir la conexión con SQL Server porque Windows no encontró el driver ODBC configurado. "
            "Este archivo ya intenta usar ODBC Driver 18, ODBC Driver 17, Native Client y el driver legacy 'SQL Server'. "
            "Si sigue fallando, instala Microsoft ODBC Driver 17/18 o ajusta DB_DRIVER en el archivo .env."
        )
    if "login failed" in s_lower or "error de inicio de sesión" in s_lower:
        return "SQL Server rechazó el usuario o la contraseña. Revisa DB_USER y DB_PASS en el archivo .env."
    if (
        "server is not found" in s_lower
        or "no se puede encontrar el servidor" in s_lower
        or "timeout" in s_lower
    ):
        return "No se encontró SQL Server en el servidor configurado. Revisa que SQL Server esté encendido y que DB_SERVER sea correcto."
    if "Stock insuficiente" in s or "stock negativo" in s:
        return "Cantidad insuficiente en inventario. Revisa la existencia disponible antes de continuar."
    if "UNIQUE KEY" in s or "duplicate key" in s_lower:
        return "El dato ingresado ya existe y no se puede repetir."
    if "CK_producto_stock" in s:
        return "La existencia ingresada no es válida; no puede quedar en negativo."
    if "CK_producto_precio_venta" in s:
        return "El precio de venta ingresado no es válido; no puede ser negativo."
    if "promoción inválida" in s_lower or "promocion invalida" in s_lower:
        return "La promoción no es válida para este producto, fecha o cantidad."
    if "producto inactivo" in s_lower:
        return "El producto está desactivado y no se puede vender."
    return None


def autorizar(parent, empleado: int, *acciones: str, precio_libre: bool = False) -> bool:
    """Volver a comprobar permisos en SQL aunque la ventana ya estuviera abierta."""
    try:
        actor = permisos.cuenta(empleado)
    except Exception:
        logger.exception("No se pudo consultar el acceso de la sesión")
        show_error(parent, "Sin conexión", "No se pudo verificar el acceso.")
        return False
    sesion = getattr(parent.window(), "auth", {})
    inicio = sesion.get("_inicio")
    cambio = actor and actor["password_actualizada_en"]
    if inicio and cambio and inicio < cambio:
        show_warn(parent, "Sesión vencida", "Vuelve a iniciar sesión.")
        return False
    if (
        actor
        and permisos.permitido(actor, *acciones)
        and (not precio_libre or actor["rol"] in permisos.PRECIO_LIBRE)
    ):
        return True
    show_warn(parent, "Acceso restringido", "No tienes permiso para esta operación.")
    return False


def cerrar_sesion(panel, perfil, *_):
    if not confirm_action(panel, "cerrar sesión"):
        return
    logger.info("Cierre de sesión %s ID=%s", perfil, panel.id_empleado)
    panel.close()
    from .acceso import LoginWindow

    panel.login_win = LoginWindow()
    panel.login_win.show()
