"""Regresiones del asistente de instalación y de las exportaciones de la tienda."""

import io
import os
import socket
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook
from PIL import Image

from backend import branding
from backend.routers import exportes_router as exportes
from desktop import asistente, main, setup_runtime


class ComprobacionEscritorioTest(unittest.TestCase):
    def probar(self, **cambios):
        recursos = {
            "/api/salud": b'{"inicializado":true,"db_lista":true,"esquema_listo":true}',
            "/api/salud/db": b'{"status":"ok"}',
            "/": b'<script src="/assets/main-a.js"></script><link href="/assets/main-b.css">',
            "/assets/main-a.js": b"const estado = 1",
            "/assets/main-b.css": b"body{margin:0}",
            **cambios,
        }
        with patch("http.client.HTTPConnection") as conexion, patch.object(main, "log") as log:
            cliente = conexion.return_value
            respuesta = cliente.getresponse.return_value
            respuesta.status = 200
            respuesta.read.side_effect = lambda: recursos[cliente.request.call_args.args[1]]
            main.comprobar_servicio(16382)
            log.assert_called_once()
            self.assertEqual(cliente.close.call_count, 5)
            conexion.assert_called_with("127.0.0.1", 16382, timeout=15)

    def test_servicio_y_recursos_disponibles(self):
        self.probar()

    def test_falla_con_sql_desconectado_o_recursos_ausentes(self):
        for ruta, contenido in [
            ("/api/salud/db", b'{"status":"error"}'),
            ("/api/salud", b'{"esquema_listo":false}'),
            ("/", b'<div id="root"></div>'),
            ("/assets/main-a.js", b"<!doctype html>"),
            ("/assets/main-b.css", b""),
        ]:
            with self.subTest(ruta=ruta), self.assertRaises(RuntimeError):
                self.probar(**{ruta: contenido})


class PreparacionAutomaticaTest(unittest.TestCase):
    def setUp(self):
        datos = Path(self.enterContext(TemporaryDirectory()))
        self.config = datos / ".env"
        self.listo = datos / "configurado-0005"
        self.enterContext(patch.multiple(setup_runtime, DATA=datos, CONFIG=self.config, READY=self.listo))
        self.enterContext(patch.dict(os.environ))
        self.enterContext(patch.object(main, "INSTALADO", True))
        self.enterContext(patch.object(main, "configurar_logging"))
        # Click carga otras funciones de shell32 al iniciar Uvicorn en Windows.
        if os.name == "nt":
            self.enterContext(patch("ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID"))
        else:
            self.enterContext(patch("ctypes.windll", create=True))
        self.enterContext(patch.object(setup_runtime, "instancia_unica", return_value=True))
        self.enterContext(patch("sys.argv", ["MiniSuper.exe", "--configurar"]))

    def test_puerto_ocupado_se_resuelve_solo_y_se_conserva_la_configuracion(self):
        with socket.socket() as ocupado:
            ocupado.bind(("127.0.0.1", 0))
            ocupado.listen()
            puerto = str(ocupado.getsockname()[1])
            with patch.object(setup_runtime, "PORT", puerto):
                setup_runtime.crear_configuracion()
                alternativo = os.environ["DB_DOCKER_PORT"]
                self.assertNotEqual(alternativo, puerto)
                self.assertEqual(os.environ["DB_SERVER"], "127.0.0.1," + alternativo)
        original = self.config.read_bytes()
        with patch.object(setup_runtime, "_puerto_nuevo") as elegir:
            setup_runtime.crear_configuracion()
            elegir.assert_not_called()
        self.assertEqual(self.config.read_bytes(), original)

    def test_no_sustituye_una_configuracion_perdida_o_incompleta(self):
        self.listo.touch()
        with self.assertRaisesRegex(RuntimeError, "recuperar"):
            setup_runtime.crear_configuracion()
        self.assertFalse(self.config.exists())
        self.config.write_text("DB_NAME=otra", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "incompleta"):
            setup_runtime.crear_configuracion()
        self.assertEqual(self.config.read_text(), "DB_NAME=otra")

    def test_respaldo_instalado_no_inicia_otra_base_si_falta_terminar_el_alta(self):
        for argumento in ("--backup-auto", "--respaldo-automatico"):
            with (
                self.subTest(argumento=argumento),
                patch("sys.argv", ["MiniSuper.exe", argumento]),
                patch.object(main, "asegurar_base_de_datos") as iniciar,
                patch.object(main, "ejecutar_backup_auto", return_value=0) as guardar,
            ):
                with self.assertRaisesRegex(RuntimeError, "configura"):
                    main.main()
                iniciar.assert_not_called()
                guardar.assert_not_called()

    def test_cierre_del_asistente_sin_guardar_deja_instalacion_pendiente(self):
        with (
            patch.object(setup_runtime, "configurar_con_ventana", return_value=False),
            patch.object(main, "asegurar_base_de_datos") as iniciar,
            self.assertRaises(SystemExit) as salida,
        ):
            main.main()
        self.assertEqual(salida.exception.code, 2)
        iniciar.assert_not_called()

    def test_actualizacion_comprueba_api_y_conserva_el_dueno(self):
        setup_runtime.crear_configuracion()
        self.listo.touch()
        with (
            patch.object(setup_runtime, "configurar_con_ventana") as alta,
            patch.object(main, "asegurar_base_de_datos"),
            patch("scripts.migrar.aplicar", return_value=0) as migrar,
            patch.object(main, "servidor_local"),
            patch.object(main, "comprobar_servicio", side_effect=RuntimeError("Sin API")) as comprobar,
            patch.object(main, "ejecutar_interfaz") as abrir,
            self.assertRaisesRegex(RuntimeError, "Sin API"),
        ):
            main.main()
        alta.assert_not_called()
        migrar.assert_called_once_with(setup_runtime.DATABASE)
        comprobar.assert_called_once()
        abrir.assert_not_called()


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
        self.assertEqual(wb["Ventas"]["C3"].value, "=SUBTOTAL(109,C2:C2)")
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
