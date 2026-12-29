"""Fechas de consulta comunes a inventario, informes y exportaciones."""

from datetime import date

from fastapi import HTTPException, status


def fecha_iso(valor: str, nombre: str) -> str:
    texto = (valor or "").strip()
    if not texto:
        return ""
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{nombre} debe tener el formato YYYY-MM-DD.",
        ) from exc


def rango_fechas(desde: str, hasta: str) -> tuple[str, str]:
    inicio, fin = fecha_iso(desde, "desde"), fecha_iso(hasta, "hasta")
    if inicio and fin and inicio > fin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La fecha 'desde' no puede ser posterior a 'hasta'.",
        )
    return inicio, fin
