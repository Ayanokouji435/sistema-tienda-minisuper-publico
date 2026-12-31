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


def validar_limites(inicio: date | None, fin: date | None, *, comparar: bool = False) -> None:
    # SQL datetime empieza en 1753 y las consultas usan el día siguiente como límite exclusivo.
    minimo = date(1753, 1, 1)
    if (inicio and inicio < minimo) or (fin and (fin < minimo or fin == date.max)):
        raise HTTPException(400, "Usa fechas desde 1753-01-01 y termina antes de 9999-12-31.")
    if inicio and fin:
        if inicio > fin:
            raise HTTPException(400, "La fecha 'desde' no puede ser posterior a 'hasta'.")
        if comparar and (inicio - minimo).days <= (fin - inicio).days:
            raise HTTPException(400, "El periodo anterior queda fuera del intervalo de fechas admitido.")


def rango_fechas(desde: str, hasta: str, *, completo: bool = False, comparar: bool = False) -> tuple[str, str]:
    inicio, fin = fecha_iso(desde, "desde"), fecha_iso(hasta, "hasta")
    if (completo or comparar) and not (inicio and fin):
        raise HTTPException(400, "Indica ambas fechas del periodo.")
    validar_limites(date.fromisoformat(inicio) if inicio else None,
                    date.fromisoformat(fin) if fin else None, comparar=comparar)
    return inicio, fin
