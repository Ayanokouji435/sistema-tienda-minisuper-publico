# -*- mode: python ; coding: utf-8 -*-
import json
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules
from PyInstaller.utils.win32 import versioninfo as vi

version = json.loads((Path(SPECPATH) / "frontend/package.json").read_text(encoding="utf-8"))["version"]
version_parts = (*map(int, version.split(".")), 0)
version_info = vi.VSVersionInfo(
    ffi=vi.FixedFileInfo(filevers=version_parts, prodvers=version_parts),
    kids=[
        vi.StringFileInfo([vi.StringTable("080A04B0", [
            vi.StringStruct("FileDescription", "Sistema Tienda MiniSuper"),
            vi.StringStruct("FileVersion", version),
            vi.StringStruct("ProductName", "Sistema Tienda MiniSuper"),
            vi.StringStruct("ProductVersion", version),
            vi.StringStruct("OriginalFilename", "MiniSuper.exe"),
        ])]),
        vi.VarFileInfo([vi.VarStruct("Translation", [2058, 1200])]),
    ],
)

datas = [
    ("THIRD_PARTY_NOTICES.md", "."),
    ("desktop/tienda.ico", "desktop"),
    ("desktop/editor.pub", "desktop"),
    ("frontend/dist", "frontend/dist"),
    ("compose.yaml", "."),
    ("sql/233.sql", "sql"),
    ("sql/migrations/*.sql", "sql/migrations"),
]
binaries = []
hiddenimports = ["webview.platforms.winforms"]
# El registro de widgets de ReportLab carga los códigos por nombre al importar QR.
hiddenimports += collect_submodules("reportlab.graphics.barcode", filter=lambda name: not name.endswith(".test"))
for package in ("webview", "pythonnet", "clr_loader", "uvicorn"):
    package_data, package_binaries, package_imports = collect_all(package)
    datas.extend(package_data)
    binaries.extend(package_binaries)
    hiddenimports.extend(package_imports)

a = Analysis(
    ["desktop\\main.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # MiniSuper no utiliza operaciones ImageMath (CVE-2026-137940).
    excludes=["PIL.ImageMath", "PIL._imagingmath"],
    noarchive=False,
    optimize=0,
)
# La copia incluida con Qt 5.15.2 (14.26) provoca un cierre al cargar
# ODBC Driver 18. Windows ya proporciona el runtime requerido por ODBC.
a.binaries = [
    entry for entry in a.binaries
    if entry[0].replace("\\", "/").lower() != "pyqt5/qt5/bin/msvcp140.dll"
]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MiniSuper",
    icon="desktop/tienda.ico",
    version=version_info,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="MiniSuper",
)
