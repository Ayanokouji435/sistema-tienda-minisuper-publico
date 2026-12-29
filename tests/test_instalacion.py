"""Regresiones del asistente de instalación y de las exportaciones de la tienda."""

import io
import os
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook
from PIL import Image

from backend import branding
from backend.routers import exportes_router as exportes
from desktop import asistente


class InstalacionTest(unittest.TestCase):
    def setUp(self):
        carpeta = TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        entorno = patch.dict(
            os.environ,
            DB_NAME="instalacion_test",
            TIENDA_BRANDING_FILE=os.path.join(carpeta.name, "identidad.json"),
        )
        entorno.start()
        self.addCleanup(entorno.stop)
        self.datos = {
            "tienda": "  Mercado   local  ",
            "subtitulo": "Centro",
            "nombre": "Responsable",
            "usuario": "titular",
            "password": "Clave123456",
            "confirmacion": "Clave123456",
        }

    def test_formulario_invalido_no_crea_cuenta(self):
        with patch.object(asistente.crear_dueno, "registrar_dueno") as registrar:
            for campo, valor in (("tienda", "   "), ("subtitulo", "A" * 71), ("confirmacion", "")):
                with self.subTest(campo=campo), self.assertRaises(ValueError):
                    asistente.guardar_tienda({**self.datos, campo: valor}, {})
            registrar.assert_not_called()

    def test_dueno_existente_conserva_identidad(self):
        anterior = branding.actualizar_marca(nombre="Existente")
        with (
            patch.object(asistente.crear_dueno, "registrar_dueno", side_effect=SystemExit),
            self.assertRaises(SystemExit),
        ):
            asistente.guardar_tienda(self.datos, {})
        self.assertEqual(branding.leer_marca(), anterior)

    def test_identidad_y_logo_en_exportaciones(self):
        salida = io.BytesIO()
        imagen = Image.new("RGBA", (100, 48), "green")
        imagen.putpixel((0, 0), (0, 0, 0, 0))
        imagen.save(salida, "PNG")
        logo = branding.normalizar_logo(salida.getvalue())
        with patch.object(asistente.crear_dueno, "registrar_dueno") as registrar:
            asistente.guardar_tienda(self.datos, {"principal": logo, "secundario": None})
            registrar.call_args.kwargs["guardar_identidad"]()
        marca = branding.leer_marca()
        self.assertEqual(marca.titulo, "Mercado local · Centro")
        self.assertEqual(marca.logo("secundario"), logo)
        datos = {
            "historial_cols": ["folio", "_id_venta_real", "total", "metodo_pago"],
            "historial_rows": [(1, 42, 25.50, "EFECTIVO")],
        }
        args = ("ventas", datos, "2026-01-01", "2026-01-10")
        wb = load_workbook(
            io.BytesIO(exportes._workbook_bytes(exportes._construir_workbook(*args)))
        )
        self.assertEqual(wb["Resumen"]["A3"].value, marca.titulo)
        self.assertEqual(len(wb["Resumen"]._images), 1)
        self.assertEqual(wb["Ventas"]["A3"].value, "Totales")
        self.assertIsNone(wb["Ventas"]["B3"].value)
        self.assertEqual(wb["Ventas"]["C3"].value, "=SUM(C2:C2)")
        self.assertEqual(wb["Ventas"]["D2"].value, "EFECTIVO")
        self.assertIn(b"/Subtype /Image", exportes._pdf_bytes(*args))

    def test_sin_logo_solo_se_muestra_el_nombre(self):
        datos = branding.Marca().datos_publicos()
        self.assertEqual(datos["nombre"], "Sistema Tienda MiniSuper")
        self.assertEqual(datos["subtitulo"], "")
        self.assertFalse(datos["logo_principal"] or datos["logo_secundario"])
        self.assertIsNone(exportes._logo_reader())

    def test_transparencia_y_contenido_visible_obligatorios(self):
        for color in ("white", (0, 0, 0, 0)):
            salida = io.BytesIO()
            Image.new("RGBA", (16, 16), color).save(salida, "PNG")
            with self.assertRaisesRegex(ValueError, "transparente"):
                branding.normalizar_logo(salida.getvalue())

    def test_empleados_sin_segundo_dueno_ni_usuarios_duplicados(self):
        crear = asistente.crear_dueno
        with patch.object(crear, "_conectar") as conectar:
            for usuario, rol in [("segundo", "DUENO"), ("TITULAR", "CAJERO"), ("otro", "ADMIN")]:
                extra = crear.Cuenta(usuario, "Persona", self.datos["password"], rol)
                with self.subTest(rol=rol), self.assertRaises(SystemExit):
                    asistente.guardar_tienda(self.datos, {}, (extra,))
            conectar.assert_not_called()

    def test_fallo_al_guardar_revierte_todas_las_cuentas(self):
        crear = asistente.crear_dueno
        extra = crear.Cuenta("caja", "Auxiliar", self.datos["password"], "CAJERO")
        with (
            patch.object(crear, "_conectar") as conectar,
            patch.object(crear, "_validar_esquema"),
            patch.object(crear, "_sembrar_catalogos_minimos"),
            patch.object(branding, "actualizar_marca", side_effect=OSError),
            patch.object(crear.bcrypt, "hashpw", return_value=b"hash"),
        ):
            cn = conectar.return_value
            cursor = cn.cursor.return_value
            cursor.execute.return_value.fetchone.return_value = None
            with self.assertRaises(OSError):
                asistente.guardar_tienda(self.datos, {}, (extra,))
            altas = [
                c.args[1]
                for c in cursor.execute.call_args_list
                if "INSERT INTO dbo.empleado" in c.args[0]
            ]
            self.assertEqual([a[3] for a in altas], ["DUENO", "CAJERO"])
            self.assertFalse(altas[1][4 + crear.CAMPOS.index("puede_gestionar_empleados")])
            cn.rollback.assert_called_once()
            cn.commit.assert_not_called()

    def test_archivo_invalido_no_se_acepta_como_logo(self):
        with self.assertRaises(ValueError):
            branding.normalizar_logo(b"texto")
        with self.assertRaises(ValueError):
            branding.normalizar_logo(b"0" * (branding.MAX_LOGO_BYTES + 1))
