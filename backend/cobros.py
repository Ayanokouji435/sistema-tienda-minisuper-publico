"""Configuración compartida y comprobantes de cobros confirmados en caja."""

import base64
import re
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from reportlab.graphics import renderSVG
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing

from .ajustes import guardar_ajuste
from . import db, pasarelas
from .fechas import get_cdmx_now_naive

# El punto impide sobrescribir esta clave desde la ruta genérica de ajustes.
CLAVE = "cobros.v1"
DOMINIOS = {
    "CLIP": {"clip.mx", "www.clip.mx", "link.clip.mx", "pago.clip.mx"},
    "MERCADO_PAGO": {"mpago.la", "link.mercadopago.com.mx", "www.mercadopago.com.mx",
                     "mercadopago.com.mx", "link.mercadopago.com"},
}


class Configuracion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    tarjeta: Literal["", "TERMINAL", "CLIP", "MERCADO_PAGO", "POINT"] = ""
    terminal: str = Field(default="", max_length=120)
    enlace: str = Field(default="", max_length=400)
    transferencia: bool = Field(default=False, strict=True)
    banco: str = Field(default="", max_length=60)
    titular: str = Field(default="", max_length=100)
    clabe: str = Field(default="", max_length=24)
    tarjeta_automatica: bool = Field(default=False, strict=True)
    spei_automatico: bool = Field(default=False, strict=True)
    mp_token: SecretStr | None = Field(default=None, exclude=True)
    clip_key: SecretStr | None = Field(default=None, exclude=True)
    clip_secret: SecretStr | None = Field(default=None, exclude=True)


class Ajustes(Configuracion):
    version: str = ""

    def proveedor(self, metodo):
        if metodo == "TARJETA" and self.tarjeta_automatica:
            return pasarelas.MP if self.tarjeta == "POINT" else self.tarjeta
        if metodo == "TRANSFERENCIA" and self.spei_automatico:
            return pasarelas.MP
        return None


def validar(config: Configuracion) -> Ajustes:
    datos = Ajustes(**config.model_dump(), version=uuid4().hex)
    if datos.tarjeta_automatica and datos.tarjeta not in (*DOMINIOS, "POINT"):
        raise HTTPException(422, "Selecciona Clip o Mercado Pago para tarjeta automática.")
    if datos.spei_automatico and not datos.transferencia:
        raise HTTPException(422, "Activa transferencias para utilizar SPEI automático.")
    if datos.tarjeta == "POINT":
        if not datos.tarjeta_automatica or not re.fullmatch(r"[A-Za-z0-9_-]+__[A-Za-z0-9_-]+", datos.terminal):
            raise HTTPException(422, "Selecciona confirmación automática y escribe el ID completo de la terminal Point.")
        if "__SBX" in datos.terminal.upper():
            raise HTTPException(422, "Elige una terminal de producción. La caja no acepta cobros de prueba.")
    elif datos.tarjeta != "TERMINAL":
        datos.terminal = ""
    elif not datos.terminal or len(datos.terminal)>60:
        raise HTTPException(422, "Escribe el nombre de la terminal o del banco.")
    if datos.tarjeta in DOMINIOS and not datos.tarjeta_automatica:
        if re.search(r"[\s\\\x00-\x1f\x7f]", datos.enlace):
            raise HTTPException(422, "Revisa el enlace de cobro.")
        try:
            url = urlsplit(datos.enlace)
        except ValueError as exc:
            raise HTTPException(422, "Revisa el enlace de cobro.") from exc
        if (url.scheme != "https" or url.netloc.lower() not in DOMINIOS[datos.tarjeta]
                or not url.path.strip("/")):
            raise HTTPException(422, "Usa el enlace HTTPS de cobro del proveedor seleccionado.")
    else:
        datos.enlace = ""
    if datos.transferencia and not datos.spei_automatico:
        if not datos.banco or not datos.titular:
            raise HTTPException(422, "Escribe el banco y el titular de la cuenta.")
        datos.clabe = datos.clabe.replace(" ", "").replace("-", "")
        if not re.fullmatch(r"[0-9]{18}", datos.clabe) or len(set(datos.clabe)) == 1:
            raise HTTPException(422, "La CLABE debe tener 18 dígitos válidos.")
        suma = sum(int(d) * (3, 7, 1)[i % 3] for i, d in enumerate(datos.clabe[:17]))
        if (-suma) % 10 != int(datos.clabe[-1]):
            raise HTTPException(422, "El dígito verificador de la CLABE es incorrecto.")
    else:
        datos.banco = datos.titular = datos.clabe = ""
    return datos


def guardar(config: Configuracion) -> Ajustes:
    datos = validar(config)

    def clave(campo):
        return campo.get_secret_value().strip() if campo else ""

    with db.sql_cursor(commit=True) as cur:
        # Los escritorios ya instalados no vuelven a ejecutar el asistente inicial.
        if datos.tarjeta or datos.transferencia:
            carpeta = Path(__file__).resolve().parents[1] / "sql/migrations"
            for archivo in ("0006_cobros.up.sql", "0007_ordenes_cobro.up.sql"):
                cur.execute((carpeta / archivo).read_text(encoding="utf-8"))
        proveedores = {datos.proveedor("TARJETA"), datos.proveedor("TRANSFERENCIA")}
        # Serializa el cambio con la segunda lectura de configuración al emitir el QR.
        cur.execute("SELECT clave FROM dbo.app_config WITH (UPDLOCK,HOLDLOCK) WHERE clave=?", CLAVE).fetchone()
        for proveedor, reemplazo in (
            (pasarelas.MP, clave(config.mp_token)),
            (pasarelas.CLIP, clave(config.clip_key) or clave(config.clip_secret)),
        ):
            if proveedor in proveedores and reemplazo and cur.execute(
                "SELECT TOP 1 1 FROM dbo.orden_cobro WITH (HOLDLOCK) "
                "WHERE proveedor=? AND estado='PENDIENTE' UNION ALL "
                "SELECT TOP 1 1 FROM dbo.reembolso_proveedor WITH (HOLDLOCK) "
                "WHERE proveedor=? AND estado='PENDIENTE'", proveedor, proveedor,
            ).fetchval():
                try:
                    pasarelas.acceso(cur, proveedor)
                except HTTPException:
                    # Permitir recuperar el acceso tras una restauración en otro equipo.
                    continue
                raise HTTPException(409, "Resuelve los cobros y reembolsos pendientes antes de sustituir las credenciales.")
        if pasarelas.MP in proveedores:
            pasarelas.guardar_acceso(cur, pasarelas.MP, clave(config.mp_token))
        if pasarelas.CLIP in proveedores:
            pasarelas.guardar_acceso(cur, pasarelas.CLIP, clave(config.clip_key), clave(config.clip_secret))
        guardar_ajuste(cur, CLAVE, datos.model_dump_json())
    return datos


def leer(cur) -> Ajustes:
    cur.execute("SELECT valor FROM dbo.app_config WITH (HOLDLOCK) WHERE clave=?", (CLAVE,))
    fila = cur.fetchone()
    return Ajustes.model_validate_json(fila[0]) if fila and fila[0] else Ajustes()


def generar_qr(enlace):
    dibujo = Drawing(320, 320)
    dibujo.add(QrCodeWidget(enlace, barWidth=320, barHeight=320))
    svg = renderSVG.drawToString(dibujo).encode("utf-8")
    return "data:image/svg+xml;base64," + base64.b64encode(svg).decode("ascii")


def para_caja(datos: Ajustes) -> dict:
    resultado = datos.model_dump()
    if datos.enlace:
        resultado["qr"] = generar_qr(datos.enlace)
    return resultado


def registrar(cur, venta: int, metodo: str, version: str, referencia: str) -> None:
    datos = leer(cur)
    if datos.proveedor(metodo):
        raise HTTPException(409, "Este método requiere la confirmación automática del proveedor.")
    canal = datos.tarjeta if metodo == "TARJETA" else ("SPEI" if datos.transferencia else "")
    if not canal or not version or version != datos.version:
        raise HTTPException(409, "El método de cobro cambió o está desactivado. Revisa la configuración antes de continuar.")
    referencia = referencia.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._/-]{2,63}", referencia):
        raise HTTPException(422, "Revisa la referencia del cobro. Usa de 3 a 64 caracteres.")
    if metodo == "TARJETA" and re.fullmatch(r"\d{13,19}", re.sub(r"[-./_]", "", referencia)):
        raise HTTPException(422, "Usa el folio de autorización, nunca un número de tarjeta.")
    guardar_referencia(cur, venta, canal, referencia)


def guardar_referencia(cur, venta, canal, referencia):
    periodo = get_cdmx_now_naive().date() if canal == "TERMINAL" else date(1900, 1, 1)
    cur.execute(
        "SELECT id_venta FROM dbo.cobro_electronico WITH (UPDLOCK,HOLDLOCK) "
        "WHERE canal=? AND referencia=? AND periodo=?", (canal, referencia, periodo),
    )
    if cur.fetchone():
        raise HTTPException(409, "Esa referencia ya se registró. Revisa el historial antes de volver a cobrar.")
    cur.execute(
        "INSERT dbo.cobro_electronico(id_venta,canal,referencia,periodo) VALUES (?,?,?,?)",
        (venta, canal, referencia, periodo),
    )
