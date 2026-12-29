"""Compilación local y publicación firmada de la edición de Windows."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from desktop import actualizaciones
from scripts import firmar_actualizacion as canal

ROOT = canal.ROOT
DIST = ROOT / "dist"
REPO = actualizaciones.CANAL.removeprefix("https://github.com/").removesuffix("/releases")
MANUAL = ROOT / "manual" / "Manual_Usuario_MiniSuper.pdf"
INSTALADOR = "MiniSuper-Instalador.exe"
MANIFIESTO = "actualizacion.json"
ARCHIVOS = (INSTALADOR, MANIFIESTO, MANUAL.name)


def salida(*args):
    return subprocess.check_output(args, cwd=ROOT, encoding="utf-8").strip()


def ejecutar(*args, cwd=ROOT):
    subprocess.run(args, cwd=cwd, check=True)


def herramienta(nombre):
    ruta = shutil.which(nombre)
    if not ruta:
        raise RuntimeError(f"No se encontró {nombre}. Revisa la guía de instalación.")
    return ruta


def compilador():
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        ruta = Path(os.environ.get(variable, "")) / "Inno Setup 6" / "ISCC.exe"
        if ruta.is_file():
            return str(ruta)
    return herramienta("ISCC.exe")


def comando_firma(accion, huella=None):
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    args = [str(shell), "-NoProfile", "-File", str(ROOT / "scripts/firma_windows.ps1"), "-Accion", accion]
    if accion != "Detectar":
        if not re.fullmatch("[A-F0-9]{40}", huella or ""):
            raise ValueError("Huella de certificado no válida.")
        args += ["-Huella", huella, "-Archivo"]
    return args


def comprobar_versiones(version):
    actualizaciones.numero(version)
    lock = json.loads((ROOT / "frontend/package-lock.json").read_text(encoding="utf-8"))
    if lock["version"] != version or lock["packages"][""]["version"] != version:
        raise RuntimeError("La versión de package-lock.json difiere de package.json.")
    for ruta, patron in (
        ("desktop/installer.iss", r'^#define Version "([^"]+)"'),
        ("backend/app.py", r'^\s*version\s*=\s*["\x27]([^"\x27]+)["\x27]'),
    ):
        versiones = re.findall(patron, (ROOT / ruta).read_text(encoding="utf-8-sig"), re.MULTILINE)
        if versiones != [version]:
            raise RuntimeError(f"Comprueba la versión en {ruta}. Se esperaba {version}.")


def opciones_firma(huella):
    # Inno sustituye $f por la ruta entre comillas, tanto para Setup como para Uninstall.
    comando = " ".join('$q' + arg.replace('$', '$$') + '$q' for arg in comando_firma("Firmar", huella))
    return ["/DFirmaMiniSuper", f"/SMiniSuper={comando} $f"]


def compilar(destino, paquetes, huella=None):
    npm = herramienta("npm.cmd")
    iscc = compilador()
    ejecutar(npm, "ci", cwd=ROOT / "frontend")
    ejecutar(npm, "run", "build", cwd=ROOT / "frontend")
    ejecutar(sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", paquetes, "MiniSuper.spec")
    app = paquetes / "MiniSuper"
    opciones = []
    if huella is not None:
        opciones = opciones_firma(huella)
        canal.comprobar_version(app / "MiniSuper.exe", canal.version_proyecto())
        ejecutar(*comando_firma("Firmar", huella), app / "MiniSuper.exe")
    destino.mkdir(parents=True, exist_ok=True)
    ejecutar(iscc, "/Q", f"/O{destino}", f"/DCarpetaApp={app}", *opciones, "desktop/installer.iss")
    if huella is not None:
        ejecutar(*comando_firma("Verificar", huella), destino / INSTALADOR)
    print("Instalador generado:", destino / INSTALADOR)


def huellas(carpeta):
    resultado = {}
    for nombre in ARCHIVOS:
        with (carpeta / nombre).open("rb") as entrada:
            resultado[nombre] = "sha256:" + hashlib.file_digest(entrada, "sha256").hexdigest()
    return resultado


def preparar_firmado(huella, clave):
    version = canal.version_proyecto()
    raiz = DIST / "firmados"
    raiz.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=raiz, prefix="compilando-") as tmp:
        carpeta = Path(tmp) / "entrega"
        compilar(carpeta, Path(tmp) / "app", huella)
        shutil.copyfile(MANUAL, carpeta / MANUAL.name)
        canal.firmar(carpeta, clave)
        datos = actualizaciones.verificar((carpeta / MANIFIESTO).read_bytes(), clave.public_key())
        if datos.version != version or not datos.coincide(carpeta / INSTALADOR):
            raise RuntimeError("El manifiesto no corresponde al instalador firmado.")
        # Conservar entregas anteriores y mover el conjunto únicamente cuando ya esté verificado.
        destino = raiz / f"v{version}-{datos.sha256[:12]}"
        carpeta.rename(destino)
    print("Paquete verificado:", destino)
    return destino


def github(*args):
    return json.loads(salida("gh", *args))


def comprobar_entorno(github_requerido):
    compilador()
    herramienta("npm.cmd")
    for modulo in ("win32api", "win32crypt", "PyInstaller"):
        if not find_spec(modulo):
            raise RuntimeError(f"Falta {modulo}. Instala scripts/requirements-publicacion.txt.")
    if not MANUAL.is_file():
        raise RuntimeError("Falta el manual de usuario.")
    if github_requerido:
        herramienta("git.exe")
        herramienta("gh.exe")
        if salida("gh", "api", f"repos/{REPO}", "--jq", ".permissions.push") != "true":
            raise RuntimeError("La cuenta de GitHub no tiene permiso de publicación.")
        print("Acceso a GitHub comprobado.")
    clave = canal.cargar_clave()
    print("Herramientas y clave del canal disponibles.", flush=True)
    huella = salida(*comando_firma("Detectar"))
    if not re.fullmatch("[A-F0-9]{40}", huella):
        raise RuntimeError("No se pudo identificar el certificado.")
    print("Certificado de firma disponible:", huella)
    return huella, clave


def validar_origen(version):
    if salida("git", "status", "--porcelain"):
        raise RuntimeError("Guarda los cambios en Git antes de publicar.")
    commit = salida("git", "rev-parse", "HEAD")
    if salida("gh", "api", f"repos/{REPO}/commits/main", "--jq", ".sha") != commit:
        raise RuntimeError("El código local debe coincidir con main en GitHub.")
    ultima = github("api", f"repos/{REPO}/releases/latest")["tag_name"]
    if actualizaciones.numero(version) <= actualizaciones.numero(ultima.removeprefix("v")):
        raise RuntimeError(f"El canal ya publica {ultima}. Usa una versión posterior.")
    if salida("git", "ls-remote", f"https://github.com/{REPO}.git", f"refs/tags/v{version}"):
        raise RuntimeError(f"Ya existe la etiqueta v{version}.")
    borradores = salida("gh", "api", "--paginate", f"repos/{REPO}/releases",
                        "--jq", ".[] | select(.draft) | .tag_name")
    if f"v{version}" in borradores.splitlines():
        raise RuntimeError(f"Ya existe un borrador de v{version}. Revísalo en GitHub.")
    return commit


def publicar(carpeta, version, commit):
    if validar_origen(version) != commit or canal.version_proyecto() != version:
        raise RuntimeError("El código o la versión cambiaron durante la compilación.")
    tag = "v" + version
    esperadas = huellas(carpeta)
    repo = ["--repo", REPO]
    ejecutar("gh", "release", "create", tag, *repo, "--draft", "--target", commit,
             "--title", f"Sistema Tienda MiniSuper {version} para Windows", "--generate-notes",
             "--notes", "Descarga MiniSuper-Instalador.exe para Windows x64. El manual viene incluido. "
             "Antes de actualizar, realiza un respaldo y cierra la caja.",
             *(carpeta / nombre for nombre in ARCHIVOS))
    borrador = github("release", "view", tag, *repo, "--json", "assets,isDraft,isPrerelease,targetCommitish,tagName")
    recibidas = {a["name"]: a.get("digest") for a in borrador["assets"] if a["state"] == "uploaded"}
    if (not borrador["isDraft"] or borrador["isPrerelease"] or borrador["targetCommitish"] != commit
            or borrador["tagName"] != tag or len(borrador["assets"]) != len(ARCHIVOS)
            or recibidas != esperadas):
        raise RuntimeError("No se publicó. Revisa la versión y los archivos del borrador en GitHub.")
    ejecutar("gh", "release", "edit", tag, *repo, "--draft=false", "--latest")
    if github("api", f"repos/{REPO}/releases/latest")["tag_name"] != tag:
        raise RuntimeError("Se publicó el paquete, pero GitHub aún no lo muestra como última versión.")
    print(f"Publicada {actualizaciones.CANAL}/tag/{tag}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modos = parser.add_mutually_exclusive_group()
    modos.add_argument("--comprobar", action="store_true", help="Diagnosticar la firma sin generar archivos")
    modos.add_argument("--firmar", action="store_true", help="Compilar y firmar sin publicar")
    modos.add_argument("--publicar", action="store_true", help="Compilar, firmar y publicar en el canal estable")
    args = parser.parse_args()
    if not any(vars(args).values()):
        compilar(DIST / "instalador", DIST)
        return

    version = canal.version_proyecto()
    comprobar_versiones(version)
    huella, clave = comprobar_entorno(args.publicar or args.comprobar)
    if args.comprobar:
        return
    commit = validar_origen(version) if args.publicar else None
    carpeta = preparar_firmado(huella, clave)
    if args.publicar:
        publicar(carpeta, version, commit)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"Se detuvo {Path(exc.cmd[0]).name} con código {exc.returncode}.")
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(f"No se completó la operación. {exc}")
