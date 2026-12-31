"""Descarga desde el canal estable. Solo el dueño puede solicitar la instalación."""

import hashlib
import json
import logging
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from urllib.request import urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

CANAL = "https://github.com/Ayanokouji435/sistema-tienda-minisuper-publico/releases"
LIMITE = 250 * 1024 * 1024
LOG = logging.getLogger(__name__)


def numero(version: str) -> tuple[int, ...]:
    if not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version):
        raise ValueError("Versión inválida")
    return tuple(map(int, version.split(".")))


@dataclass(frozen=True)
class Publicacion:
    version: str
    sha256: str
    bytes: int

    def coincide(self, archivo: Path) -> bool:
        if not archivo.is_file() or archivo.stat().st_size != self.bytes:
            return False
        with archivo.open("rb") as origen:
            return hashlib.file_digest(origen, "sha256").hexdigest() == self.sha256


def verificar(datos: bytes, clave: Ed25519PublicKey) -> Publicacion:
    doc = json.loads(datos)
    firma = bytes.fromhex(doc.pop("firma"))
    clave.verify(firma, json.dumps(doc, sort_keys=True, separators=(",", ":")).encode())
    publicacion = Publicacion(**doc)
    numero(publicacion.version)
    if not 0 < publicacion.bytes <= LIMITE or not re.fullmatch("[0-9a-f]{64}", publicacion.sha256):
        raise ValueError("Manifiesto inválido")
    return publicacion


def descargar(publicacion: Publicacion, archivo: Path) -> None:
    if publicacion.coincide(archivo):
        return
    archivo.parent.mkdir(parents=True, exist_ok=True)
    url = f"{CANAL}/download/v{publicacion.version}/MiniSuper-Instalador.exe"
    with tempfile.NamedTemporaryFile(dir=archivo.parent, suffix=".part", delete=False) as tmp:
        parcial = Path(tmp.name)
    try:
        with urlopen(url, timeout=25) as respuesta, parcial.open("wb") as salida:
            while bloque := respuesta.read(256 * 1024):
                if salida.tell() + len(bloque) > publicacion.bytes:
                    raise ValueError("Descarga demasiado grande")
                salida.write(bloque)
        if not publicacion.coincide(parcial):
            raise ValueError("Instalador incompleto o modificado")
        parcial.replace(archivo)
    finally:
        parcial.unlink(missing_ok=True)


class Actualizador:
    def __init__(self, actual: str, carpeta: Path, cerrar: Callable[[], None]):
        self.actual = actual
        self.archivo = carpeta / "MiniSuper-Instalador.exe"
        self.cerrar = cerrar
        self.disponible: Publicacion | None = None
        self.solicitada = False
        self._lock = threading.Lock()
        self._fin = threading.Event()

    def comprobar(self) -> None:
        publica = Path(__file__).with_name("editor.pub").read_text(encoding="ascii")
        with urlopen(f"{CANAL}/latest/download/actualizacion.json", timeout=10) as respuesta:
            version = verificar(
                respuesta.read(4096), Ed25519PublicKey.from_public_bytes(bytes.fromhex(publica))
            )
        if numero(version.version) > numero(self.actual):
            descargar(version, self.archivo)
            self.disponible = version
        else:
            self.archivo.unlink(missing_ok=True)

    def iniciar(self) -> None:
        def comprobar_periodicamente():
            while not self._fin.is_set():
                try:
                    self.comprobar()
                    if self.disponible:
                        return
                except (
                    HTTPException,
                    OSError,
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                    InvalidSignature,
                ) as exc:
                    LOG.warning("Actualizaciones no disponibles (%s)", type(exc).__name__)
                self._fin.wait(6 * 3600)

        threading.Thread(target=comprobar_periodicamente, daemon=True).start()

    def solicitar(self, version: str, antes_de_cerrar: Callable | None = None) -> bool:
        with self._lock:
            if self.solicitada or not self.disponible or version != self.disponible.version:
                return False
            if not self.disponible.coincide(self.archivo):
                return False
            self.solicitada = True
            try:
                if antes_de_cerrar:
                    antes_de_cerrar()
                self.cerrar()
            except Exception:
                self.solicitada = False
                raise
            return True

    def finalizar(self) -> None:
        self._fin.set()
        if self.solicitada and self.disponible and self.disponible.coincide(self.archivo):
            subprocess.Popen(
                [
                    str(self.archivo),
                    "/NORESTART",
                    "/NOCLOSEAPPLICATIONS",
                    f"/DIR={Path(sys.executable).parent}",
                ],
                cwd=self.archivo.parent,
            )
