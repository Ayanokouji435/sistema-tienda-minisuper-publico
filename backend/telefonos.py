from __future__ import annotations

from backend.db import fetchone


def telefono_valido(tel: str) -> bool:
    """Valida que un teléfono tenga un formato aceptable para el sistema."""
    if tel is None:
        return True
    tel = tel.strip()
    if tel == "":
        return True
    return tel.isdigit() and len(tel) == 10


def telefono_duplicado_global(
    tel: str, excluir_cliente: int | None = None, excluir_proveedor: int | None = None
) -> bool:
    """Comprueba si un teléfono ya existe en varias entidades donde debe ser único."""
    tel = (tel or "").strip()
    if tel == "":
        return False

    row = fetchone(
        """
        SELECT TOP 1 1
        FROM dbo.cliente
        WHERE telefono=?
          AND ISNULL(id_estatus,1)=1
          AND ISNULL(eliminado,0)=0
          AND (? IS NULL OR id_cliente<>?)
        """,
        (tel, excluir_cliente, excluir_cliente),
    )
    if row:
        return True

    row = fetchone(
        """
        SELECT TOP 1 1
        FROM dbo.proveedor
        WHERE telefono=?
          AND ISNULL(id_estatus,1)=1
          AND ISNULL(eliminado,0)=0
          AND (? IS NULL OR id_proveedor<>?)
        """,
        (tel, excluir_proveedor, excluir_proveedor),
    )
    return row is not None
