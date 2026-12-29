"""Manejo de los formularios del catálogo de escritorio."""

import logging

from backend.db import fetchall
from desktop.qt.dialogos import friendly_db_error_message, show_error, show_warn

logger = logging.getLogger(__name__)


def abrir_formulario(panel, guardar):
    def al_guardar(valores):
        try:
            guardar(valores)
        except Exception as exc:
            logger.exception("Error al guardar en %s", guardar.__module__)
            mensaje = friendly_db_error_message(exc)
            if mensaje:
                show_warn(panel, "Operación no permitida", mensaje)
            else:
                show_error(panel, "Error ❌", str(exc))

    panel.form_view.set_handlers(al_guardar, lambda: panel.stack.setCurrentIndex(0))
    panel.stack.setCurrentWidget(panel.form_view)


def opciones(sql, inicial=None, *, obligatorio=False, mostrar_id=False):
    items = [] if inicial is None else [(inicial, None)]
    try:
        _, filas = fetchall(sql)
        for clave, nombre in filas:
            etiqueta = f"{nombre} (ID {clave})" if mostrar_id else str(nombre)
            items.append((etiqueta, int(clave)))
    except Exception:
        if obligatorio:
            raise
        logger.exception("No se pudo cargar el catálogo")
    return items
