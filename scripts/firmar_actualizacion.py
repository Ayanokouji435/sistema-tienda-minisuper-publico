"""Firma la versión de Windows en el equipo del editor. Requiere pywin32 y cryptography."""

import hashlib
import json
import os
from pathlib import Path

import win32api
import win32crypt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]


def main():
    carpeta = ROOT / "dist" / "instalador"
    archivo = carpeta / "MiniSuper-Instalador.exe"
    protegida = Path(os.environ["LOCALAPPDATA"]) / "MiniSuper-Publicacion" / "editor.dpapi"
    privado = win32crypt.CryptUnprotectData(protegida.read_bytes(), None, None, None, 0)[1]
    clave = Ed25519PrivateKey.from_private_bytes(privado)
    publica = (ROOT / "desktop" / "editor.pub").read_text(encoding="ascii").strip()
    if clave.public_key().public_bytes_raw().hex() != publica:
        raise SystemExit("La clave no corresponde a este canal de publicación.")
    version = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf8"))["version"]
    info = win32api.GetFileVersionInfo(str(archivo), "\\")
    ms, ls = info["ProductVersionMS"], info["ProductVersionLS"]
    if version != f"{ms >> 16}.{ms & 65535}.{ls >> 16}":
        raise SystemExit("El instalador no coincide con la versión del proyecto.")
    with archivo.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    datos = {"version": version, "sha256": digest, "bytes": archivo.stat().st_size}
    mensaje = json.dumps(datos, sort_keys=True, separators=(",", ":")).encode()
    datos["firma"] = clave.sign(mensaje).hex()
    (carpeta / "actualizacion.json").write_text(json.dumps(datos, indent=2) + "\n", encoding="utf8")
    print(f"Firmado el manifiesto para la versión {version}.")


if __name__ == "__main__":
    main()
