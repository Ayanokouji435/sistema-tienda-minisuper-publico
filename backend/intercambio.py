"""Contrato común del servidor de sucursales y las cajas."""
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class Producto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    producto: str = Field(max_length=160)
    codigo: str | None = Field(max_length=40)
    unidad: str = Field(max_length=20)
    cantidad: int = Field(ge=0, le=2147483647)


class Resumen(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generado: datetime
    dia: date
    ventas: Decimal = Field(max_digits=24, decimal_places=2)
    productos: list[Producto] = Field(max_length=50000)


class Remota(Resumen):
    sede: str = Field(min_length=1, max_length=80)


class Red(BaseModel):
    model_config = ConfigDict(extra="forbid")
    local: str = Field(min_length=1, max_length=80)
    sedes: list[Remota] = Field(max_length=50)
