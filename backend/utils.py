"""Conversiones para que los datos de SQL Server (Decimal, fechas, tuplas) viajen bien por JSON."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

import pyodbc


def centavos(valor: Decimal) -> Decimal:
    """Redondeo comercial, incluido el medio centavo de una partida a granel."""
    return valor.quantize(Decimal("0.01"), ROUND_HALF_UP)


def numero_finito(valor: Any, mensaje: str, *, no_finito: str | None = None) -> Decimal:
    if valor is None or isinstance(valor, bool):
        raise ValueError(mensaje)
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(mensaje) from exc
    if not numero.is_finite():
        raise ValueError(no_finito or mensaje)
    return numero


def sql_listado(sql: str, completo: bool) -> str:
    """Quita el límite inicial para las descargas y vistas con paginación local."""
    if not completo:
        return sql
    return re.sub(r"^(\s*SELECT)\s+TOP\s+\d+\s+", r"\1 ", sql, count=1, flags=re.IGNORECASE)


def json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (str, bytes, memoryview)):
        return value
    # pyodbc.Row es una secuencia, pero no hereda de tuple/list.
    if isinstance(value, pyodbc.Row):
        return [json_safe(item) for item in value]
    if isinstance(value, (list, set, frozenset)) or (
        isinstance(value, Sequence) and not isinstance(value, (str, bytes))
    ):
        return [json_safe(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    return value


def texto_excel_seguro(value: Any) -> Any:
    """Evita que un texto se convierta en fórmula al abrir un XLSX en Excel."""
    if value is None:
        return ""
    if isinstance(value, (int, float, bool, datetime, date)):
        return value
    texto = str(value)
    if texto.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + texto
    return texto


def table_payload(columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> dict[str, Any]:
    clean_rows = [[json_safe(cell) for cell in row] for row in rows]
    return {"columns": [str(c) for c in columns], "rows": clean_rows, "total": len(clean_rows)}


def tabla_productos(columns, rows, *, ver_costos: bool, ver_stock: bool) -> dict[str, Any]:
    """Aplica en una sola pasada la visibilidad autorizada por cada consulta."""
    tabla = table_payload(columns, rows)
    ocultas = set()
    if not ver_costos:
        ocultas.update(("precio_compra", "costo_promedio"))
    if not ver_stock:
        ocultas.update(("stock", "stock_minimo", "stock_maximo"))
    return ocultar_columnas(tabla, ocultas) if ocultas else tabla


def ocultar_columnas(tabla: Mapping[str, Any], nombres: set[str]) -> dict[str, Any]:
    """Quita columnas sensibles de un payload ya construido con table_payload."""
    columnas = [str(c) for c in tabla.get("columns", [])]
    indices = [i for i, col in enumerate(columnas) if col.lstrip("_").lower() in nombres]
    if not indices:
        return dict(tabla)
    filas = [
        [valor for i, valor in enumerate(fila) if i not in indices]
        for fila in tabla.get("rows", [])
    ]
    return {
        "columns": [col for i, col in enumerate(columnas) if i not in indices],
        "rows": filas,
        "total": len(filas),
    }
