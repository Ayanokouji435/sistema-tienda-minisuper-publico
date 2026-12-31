"""Validación del canal de actualizaciones sin descargar ni ejecutar programas."""

import hashlib
import io
import json
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from desktop import actualizaciones as actual


class ActualizacionesTest(unittest.TestCase):
    def setUp(self):
        carpeta = TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.cerrar = Mock()
        self.gestor = actual.Actualizador("1.0.3", Path(carpeta.name), self.cerrar)
        self.payload = b"contenido de prueba"
        self.clave = Ed25519PrivateKey.generate()
        self.datos = {
            "version": "1.0.10",
            "sha256": hashlib.sha256(self.payload).hexdigest(),
            "bytes": len(self.payload),
        }
        self.datos["firma"] = self.clave.sign(
            json.dumps(self.datos, sort_keys=True, separators=(",", ":")).encode()
        ).hex()

    @contextmanager
    def canal(self, instalador):
        respuestas = [io.BytesIO(json.dumps(self.datos).encode()), io.BytesIO(instalador)]
        with (
            patch.object(
                Path, "read_text", return_value=self.clave.public_key().public_bytes_raw().hex()
            ),
            patch.object(actual, "urlopen", side_effect=respuestas) as red,
        ):
            yield red

    def test_firma_invalida_no_descarga(self):
        self.datos["version"] = "2.0.0"
        with self.canal(self.payload) as red, self.assertRaises(InvalidSignature):
            self.gestor.comprobar()
        self.assertEqual(red.call_count, 1)
        self.assertIsNone(self.gestor.disponible)

    def test_rechaza_descargas_incompletas_alteradas_y_excesivas(self):
        for datos in (self.payload[:-1], b"x" * len(self.payload), self.payload + b"x"):
            with (
                self.subTest(longitud=len(datos)),
                self.canal(datos),
                self.assertRaises(ValueError),
            ):
                self.gestor.comprobar()
            self.assertFalse(self.gestor.archivo.exists())
            self.assertEqual(list(self.gestor.archivo.parent.iterdir()), [])

    def test_cancelar_actualizacion_si_falla_prueba_del_respaldo(self):
        with self.canal(self.payload):
            self.gestor.comprobar()
        def fallo():
            raise RuntimeError("Sin espacio")
        with self.assertRaises(RuntimeError):
            self.gestor.solicitar("1.0.10", fallo)
        self.cerrar.assert_not_called()
        self.assertFalse(self.gestor.solicitada)

    def test_solo_version_posterior(self):
        for instalada in ("1.0.10", "1.1.0"):
            self.gestor.actual = instalada
            with self.canal(self.payload) as red:
                self.gestor.comprobar()
                self.assertEqual(red.call_count, 1)
            self.assertIsNone(self.gestor.disponible)

    @patch.object(actual.subprocess, "Popen")
    def test_descargar_y_salir_no_instala(self, abrir):
        with self.canal(self.payload):
            self.gestor.comprobar()
        self.assertIsNotNone(self.gestor.disponible)
        self.assertFalse(self.gestor.solicitar("9.9.9"))
        self.gestor.finalizar()
        self.cerrar.assert_not_called()
        abrir.assert_not_called()

    @patch.object(actual.subprocess, "Popen")
    def test_solicitud_unica_y_revalidacion_al_salir(self, abrir):
        with self.canal(self.payload):
            self.gestor.comprobar()
        self.assertTrue(self.gestor.solicitar("1.0.10"))
        self.assertFalse(self.gestor.solicitar("1.0.10"))
        self.cerrar.assert_called_once()
        abrir.assert_not_called()
        self.gestor.archivo.write_bytes(b"alterado")
        self.gestor.finalizar()
        abrir.assert_not_called()

    @patch.object(actual.subprocess, "Popen")
    def test_lanza_solo_el_instalador_verificado(self, abrir):
        with self.canal(self.payload):
            self.gestor.comprobar()
        self.assertTrue(self.gestor.solicitar("1.0.10"))
        self.gestor.finalizar()
        abrir.assert_called_once()
        self.assertEqual(abrir.call_args.args[0][0], str(self.gestor.archivo))
