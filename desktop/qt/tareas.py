from __future__ import annotations

import logging
from typing import ClassVar

from PyQt5.QtCore import QThread, pyqtSignal

from desktop.qt.dialogos import show_error

logger = logging.getLogger(__name__)


class DataWorker(QThread):
    """Ejecuta una función de carga de datos en un hilo secundario.

    Señales:
        resultado (object): emitida con el valor retornado por `fn`.
        error     (str):    emitida si `fn` lanza una excepción.

    Uso seguro:
        Siempre guardar la referencia en un atributo de instancia para evitar que
        el GC destruya el objeto mientras el hilo todavía está corriendo.
        Llamar a `safe_start` en lugar de `start` para desconectar workers anteriores.
    """

    resultado = pyqtSignal(object)
    error = pyqtSignal(str)

    # Registro global de workers activos para que el GC no los destruya prematuramente
    _active: ClassVar[list[DataWorker]] = []

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._cancel_requested = False

    def run(self):
        try:
            result = self._fn(*self._args, **self._kwargs)
            if not self._cancel_requested:
                self.resultado.emit(result)
        except Exception as exc:
            logger.exception("DataWorker error en %s", self._fn.__name__)
            if not self._cancel_requested:
                self.error.emit(str(exc))
        finally:
            # Eliminar de la lista de activos cuando termina
            try:
                DataWorker._active.remove(self)
            except ValueError:
                pass

    def cancel(self):
        """Marca el worker como obsoleto para ignorar su resultado."""
        self._cancel_requested = True

    def safe_start(self):
        """Registra el worker en la lista de activos y lo inicia."""
        DataWorker._active.append(self)
        self.finished.connect(self.deleteLater)
        self.start()


def start_managed_worker(owner, attr_name: str, worker: DataWorker, on_result, on_error=None):
    """Arranca un worker y evita que resultados viejos pisen la UI."""
    previous = getattr(owner, attr_name, None)
    if isinstance(previous, DataWorker) and previous.isRunning():
        previous.cancel()

    token_attr = f"{attr_name}_token"
    token = object()
    setattr(owner, token_attr, token)
    setattr(owner, attr_name, worker)

    def _is_current() -> bool:
        return (
            getattr(owner, token_attr, None) is token and getattr(owner, attr_name, None) is worker
        )

    def _handle_result(result):
        if _is_current():
            on_result(result)

    def _handle_error(error):
        if _is_current():
            if on_error:
                on_error(error)
            else:
                show_error(owner, "Error", error)

    def _cleanup():
        if getattr(owner, attr_name, None) is worker:
            setattr(owner, attr_name, None)

    worker.resultado.connect(_handle_result)
    worker.error.connect(_handle_error)
    worker.finished.connect(_cleanup)
    worker.safe_start()
    return worker


def start_coalesced_worker(owner, attr_name: str, worker: DataWorker, on_result, on_error=None):
    """Ejecuta solo un worker por vista y deja pendiente la ultima recarga solicitada."""
    previous = getattr(owner, attr_name, None)
    pending_attr = f"{attr_name}_pending"
    if isinstance(previous, DataWorker) and previous.isRunning():
        previous.cancel()
        setattr(owner, pending_attr, (worker, on_result, on_error))
        return previous

    setattr(owner, pending_attr, None)
    active = start_managed_worker(owner, attr_name, worker, on_result, on_error)

    def _start_pending():
        pending = getattr(owner, pending_attr, None)
        if pending is None:
            return
        setattr(owner, pending_attr, None)
        next_worker, next_result, next_error = pending
        start_coalesced_worker(owner, attr_name, next_worker, next_result, next_error)

    active.finished.connect(_start_pending)
    return active
