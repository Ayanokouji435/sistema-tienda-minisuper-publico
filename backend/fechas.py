from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    CDMX_TZ = ZoneInfo("America/Mexico_City")
except ZoneInfoNotFoundError:
    CDMX_TZ = timezone(timedelta(hours=-6))


def desde_utc(fecha: datetime) -> datetime:
    return fecha.replace(tzinfo=timezone.utc).astimezone(CDMX_TZ).replace(tzinfo=None)


def get_cdmx_now() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Ciudad de México."""
    return datetime.now(CDMX_TZ)


def get_cdmx_now_naive() -> datetime:
    """Devuelve la fecha y hora CDMX sin información de zona para guardado o compatibilidad con SQL."""
    now = get_cdmx_now()
    return now.replace(tzinfo=None)


def daterange_to_str(start_date: date, end_date: date) -> tuple[str, str]:
    """Construye una cadena descriptiva a partir de un rango de fechas."""
    return start_date.isoformat(), end_date.isoformat()


def get_period_dates(
    period_key: str, custom_from: date | None = None, custom_to: date | None = None
) -> tuple[date, date, str]:
    """Devuelve fechas de inicio y fin según el periodo de reporte seleccionado."""
    today = get_cdmx_now().date()
    if period_key == "HOY":
        return today, today, "Hoy"
    if period_key == "SEMANA":
        start = today - timedelta(days=today.weekday())
        return start, today, "Esta semana"
    if period_key == "QUINCENA":
        if today.day <= 15:
            start = today.replace(day=1)
            end = today
        else:
            start = today.replace(day=16)
            end = today
        return start, end, "Quincena actual"
    if period_key == "MES":
        start = today.replace(day=1)
        return start, today, "Este mes"
    if period_key == "MES_ANTERIOR":
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        start_prev = last_prev.replace(day=1)
        return start_prev, last_prev, "Mes anterior"
    if period_key == "CUSTOM" and custom_from and custom_to:
        return custom_from, custom_to, "Rango personalizado"
    return today, today, "Hoy"


def previous_period_range(start_date: date, end_date: date) -> tuple[date, date]:
    """Calcula el rango anterior equivalente al periodo actual."""
    days = (end_date - start_date).days + 1
    prev_end = start_date - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    return prev_start, prev_end


def percent_change(current: float, previous: float) -> float | None:
    """La base cero no admite una variación relativa; indicar la mejora con signo positivo."""
    if previous == 0:
        return None
    return ((current - previous) / abs(previous)) * 100.0
