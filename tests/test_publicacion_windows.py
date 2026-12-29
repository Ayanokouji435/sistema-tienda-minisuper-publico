"""Comprueba la entrega sin usar la identidad del editor ni publicar en GitHub."""

import io
import json
import os
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import compilar_windows as windows


class PublicacionWindowsTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))
        self.raiz = Path(self.enterContext(TemporaryDirectory()))
        self.manual = self.raiz / windows.MANUAL.name
        self.manual.write_bytes(b"%PDF-1.4")
        self.huella = "AB" * 20
        self.enterContext(patch.dict(os.environ, SystemRoot=r"C:\Windows"))
        self.enterContext(patch.multiple(windows, DIST=self.raiz / "dist", MANUAL=self.manual))
        self.enterContext(patch.object(windows.canal, "version_proyecto", return_value="1.2.3"))
        self.enterContext(patch.object(windows.canal, "comprobar_version"))
        self.ejecutar = self.enterContext(patch.object(windows, "ejecutar"))
        self.enterContext(patch.object(windows, "compilador", return_value="iscc"))
        self.enterContext(patch.object(windows, "herramienta", return_value="npm.cmd"))

    def test_firma_aplicacion_antes_de_inno_y_verifica_el_paquete_despues(self):
        windows.compilar(self.raiz, self.raiz, self.huella)
        firma, inno, verificacion = [c.args for c in self.ejecutar.call_args_list[-3:]]
        self.assertIn("Firmar", firma)
        self.assertEqual(firma[-1], self.raiz / "MiniSuper/MiniSuper.exe")
        self.assertIn("/DFirmaMiniSuper", inno)
        self.assertIn(self.huella, inno[-2])
        self.assertTrue(inno[-2].endswith(" $f"))
        self.assertIn("Verificar", verificacion)
        self.assertEqual(verificacion[-1], self.raiz / windows.INSTALADOR)

    def test_local_no_solicita_certificado(self):
        with patch("sys.argv", ["build"]), patch.object(windows, "comprobar_entorno") as detectar:
            windows.main()
        detectar.assert_not_called()
        self.assertEqual(self.ejecutar.call_args.args[0], "iscc")
        self.assertNotIn("/DFirmaMiniSuper", self.ejecutar.call_args.args)

    def test_error_de_firma_no_continua_sin_certificado(self):
        self.ejecutar.side_effect = [None, None, None, subprocess.CalledProcessError(1, "firma")]
        with patch.object(windows.canal, "firmar") as manifiesto, self.assertRaises(subprocess.CalledProcessError):
            windows.preparar_firmado(self.huella, Ed25519PrivateKey.generate())
        manifiesto.assert_not_called()
        self.assertFalse(list(windows.DIST.rglob("*.exe")))
        self.assertEqual(self.ejecutar.call_count, 4)

    def test_huella_invalida_no_llega_al_compilador(self):
        for valor in ("", "A" * 39, "$f", self.huella + " /a"):
            with self.subTest(valor=valor), self.assertRaises(ValueError):
                windows.opciones_firma(valor)

    def test_modos_locales_no_publican(self):
        for modo in ("--comprobar", "--firmar"):
            with (self.subTest(modo=modo), patch("sys.argv", ["build", modo]),
                  patch.object(windows, "comprobar_versiones"),
                  patch.object(windows, "comprobar_entorno", return_value=(self.huella, None)),
                  patch.object(windows, "preparar_firmado") as generar,
                  patch.object(windows, "publicar") as publicar):
                windows.main()
                if modo == "--firmar":
                    generar.assert_called_once_with(self.huella, None)
                else:
                    generar.assert_not_called()
                publicar.assert_not_called()

    def test_versiones_del_proyecto_coinciden(self):
        paquete = windows.ROOT / "frontend/package.json"
        version = json.loads(paquete.read_text(encoding="utf-8"))["version"]
        windows.comprobar_versiones(version)
        with self.assertRaises(RuntimeError):
            windows.comprobar_versiones("0.0.0")

    def test_sin_certificado_no_hay_entrega(self):
        with (patch("sys.argv", ["build", "--publicar"]),
              patch.object(windows, "comprobar_versiones"),
              patch.object(windows, "comprobar_entorno", side_effect=RuntimeError("Sin certificado")),
              self.assertRaisesRegex(RuntimeError, "Sin certificado")):
            windows.main()
        self.ejecutar.assert_not_called()

    def paquete(self):
        def simular(destino, paquetes, huella):
            destino.mkdir()
            (destino / windows.INSTALADOR).write_bytes(b"contenido final del instalador")

        with patch.object(windows, "compilar", side_effect=simular):
            return windows.preparar_firmado(self.huella, Ed25519PrivateKey.generate())

    def test_cambio_tras_generar_el_manifiesto_interrumpe_la_entrega(self):
        firmar = windows.canal.firmar

        def cambiar(carpeta, clave):
            firmar(carpeta, clave)
            (carpeta / windows.INSTALADOR).write_bytes(b"modificado")

        with patch.object(windows.canal, "firmar", side_effect=cambiar), self.assertRaises(RuntimeError):
            self.paquete()
        self.assertFalse(list(windows.DIST.rglob("*.exe")))

    def test_rechaza_version_repetida_o_anterior(self):
        with (patch.object(windows, "salida", side_effect=["", "abc", "abc"] * 2),
              patch.object(windows, "github", return_value={"tag_name": "v1.2.3"})):
            for version in ("1.2.3", "1.2.2"):
                with self.assertRaisesRegex(RuntimeError, "posterior"):
                    windows.validar_origen(version)

    def test_rechaza_codigo_pendiente_etiquetas_y_borradores_existentes(self):
        for respuestas in ([" M README.md"], ["", "abc", "def"],
                           ["", "abc", "abc", "ref"], ["", "abc", "abc", "", "v1.2.3"]):
            with (self.subTest(respuestas=respuestas),
                  patch.object(windows, "salida", side_effect=respuestas),
                  patch.object(windows, "github", return_value={"tag_name": "v1.2.2"}),
                  self.assertRaises(RuntimeError)):
                windows.validar_origen("1.2.3")

    def test_solo_publica_borrador_con_tres_archivos_verificados(self):
        carpeta = self.paquete()
        archivos = [{"name": n, "digest": h, "state": "uploaded"} for n, h in windows.huellas(carpeta).items()]
        self.assertEqual({f.name for f in carpeta.iterdir()}, set(windows.ARCHIVOS))
        borrador = dict(isDraft=True, isPrerelease=False, targetCommitish="abc",
                        tagName="v1.2.3", assets=archivos)
        with (patch.object(windows, "validar_origen", return_value="abc"),
              patch.object(windows, "github", side_effect=[borrador, {"tag_name": "v1.2.3"}])):
            windows.publicar(carpeta, "1.2.3", "abc")
        crear, publicar = self.ejecutar.call_args_list
        self.assertIn("--draft", crear.args)
        self.assertIn("--latest", publicar.args)
        for cambio in (dict(assets=archivos[1:]), dict(assets=[*archivos[:2], dict(archivos[2], digest=None)]),
                       dict(isDraft=False), dict(targetCommitish="otro")):
            self.ejecutar.reset_mock()
            with (patch.object(windows, "validar_origen", return_value="abc"),
                  patch.object(windows, "github", return_value=borrador | cambio),
                  self.assertRaises(RuntimeError)):
                windows.publicar(carpeta, "1.2.3", "abc")
            self.ejecutar.assert_called_once()
            self.assertIn("--draft", self.ejecutar.call_args.args)
