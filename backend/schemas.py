"""Modelos Pydantic del contrato API."""

from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LoginRequest(BaseModel):
    usuario: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class RegisterRequest(BaseModel):
    """Registro publico: los campos se validan en el router para dar errores 400 claros."""

    model_config = ConfigDict(extra="forbid")

    nombre: str = Field(default="", max_length=120)
    usuario: str = Field(default="", max_length=80)
    password: str = Field(default="", max_length=200)
    confirmar_password: str = Field(default="", max_length=200)


class RegisterResponse(BaseModel):
    mensaje: str


class PasswordResetRequest(BaseModel):
    usuario: str = Field(min_length=1, max_length=80)
    password_actual: str = Field(min_length=1, max_length=200)
    password_nueva: str = Field(min_length=1, max_length=200)
    confirmar: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict[str, Any]


class TableResponse(BaseModel):
    columns: list[str]
    rows: list[list[Any]]
    total: int


class IdRequest(BaseModel):
    id: int = Field(gt=0)


class CorteCreateRequest(BaseModel):
    total_fisico: float
    nota: str | None = Field(default=None, max_length=500)

    @field_validator("total_fisico", mode="before")
    @classmethod
    def _importe_valido(cls, value: Any) -> float:
        if value is None or isinstance(value, bool):
            raise ValueError("El total físico debe ser un número mayor o igual a 0.")
        try:
            numero = float(value)
        except (TypeError, ValueError):
            raise ValueError("El total físico debe ser un número mayor o igual a 0.")
        if not math.isfinite(numero) or numero < 0:
            raise ValueError("El total físico debe ser un número finito mayor o igual a 0.")
        return numero
