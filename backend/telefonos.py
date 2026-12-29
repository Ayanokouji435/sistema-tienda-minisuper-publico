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

    for tipo, actual in (("cliente", excluir_cliente), ("proveedor", excluir_proveedor)):
        if fetchone(
            f"""
            SELECT TOP 1 1 FROM dbo.{tipo}
            WHERE telefono=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
              AND (? IS NULL OR id_{tipo}<>?)
            """,
            (tel, actual, actual),
        ):
            return True
    return False


def validar_contacto(tel: str, tipo: str, registro_id: int | None = None) -> None:
    """La edición puede conservar el número propio, pero no el de otro contacto."""
    if not telefono_valido(tel):
        raise ValueError("El teléfono no es válido. Debe tener exactamente 10 dígitos.")
    if telefono_duplicado_global(tel, **{f"excluir_{tipo}": registro_id}):
        raise TelefonoDuplicado("El teléfono ya está registrado en el sistema.")


class TelefonoDuplicado(ValueError):
    """Número de teléfono utilizado por otro cliente o proveedor."""
