"""Pruebas locales y de integración opcional con una base de pruebas migrada."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from unittest.mock import Mock, patch
from uuid import uuid4

import uvicorn
from fastapi import FastAPI

from backend import db, fechas, operaciones, respaldos, tickets
from backend.branding import Marca
from desktop import impresion
from desktop.main import ejecutar_interfaz, servidor_local


class TiendaTest(unittest.TestCase):
    def test_ventana_principal_usa_la_api_local_y_conecta_pantalla_cliente(self):
        visor = Mock(settings={})
        with (
            patch.dict(sys.modules, webview=visor),
            patch("backend.branding.leer_marca", return_value=Mock(titulo="Tienda de prueba")),
            patch("desktop.pantalla_cliente.conectar") as conectar,
            patch("desktop.main.INSTALADO", False),
        ):
            ejecutar_interfaz(17684, sin_ventana=False)
        visor.create_window.assert_called_once()
        self.assertEqual(visor.create_window.call_args.args, ("Tienda de prueba", "http://127.0.0.1:17684/"))
        conectar.assert_called_once_with(visor.create_window.return_value)
        self.assertTrue(visor.settings["ALLOW_DOWNLOADS"])
        visor.start.assert_called_once()

    def test_cierra_la_api_aunque_falle_la_ventana(self):
        eventos = []

        @asynccontextmanager
        async def ciclo(app):
            eventos.append("inicio")
            yield
            eventos.append("cierre")

        api = FastAPI(lifespan=ciclo)
        servidor = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=0, log_config=None))
        with self.assertRaisesRegex(RuntimeError, "ventana"), servidor_local(servidor, timeout=5):
            self.assertEqual(eventos, ["inicio"])
            raise RuntimeError("Falló la ventana")
        self.assertEqual(eventos, ["inicio", "cierre"])

    def test_no_abre_la_ventana_si_el_servidor_termina_al_arrancar(self):
        servidor = Mock(started=False)
        with (
            self.assertRaisesRegex(RuntimeError, "No se pudo iniciar"),
            servidor_local(servidor, timeout=5),
        ):
            self.fail("El servidor no arrancó")

    def test_api_carga_sin_interfaz_grafica(self):
        # Un proceso limpio también detecta importaciones indirectas de Qt en los routers.
        subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import sys\n"
                    "from backend.app import app\n"
                    "assert '/api/ventas' in app.openapi()['paths']\n"
                    "assert 'PyQt5' not in sys.modules"
                ),
            ],
            env={**os.environ, "JWT_SECRET": uuid4().hex},
            check=True,
            timeout=30,
        )

    def test_periodos_sin_qt(self):
        inicio, fin = date(2024, 3, 1), date(2024, 3, 2)
        self.assertEqual(fechas.get_period_dates("CUSTOM", inicio, fin)[:2], (inicio, fin))
        self.assertEqual(
            fechas.previous_period_range(inicio, fin),
            (date(2024, 2, 28), date(2024, 2, 29)),
        )

    def test_granel_y_descuentos(self):
        self.assertEqual(operaciones.total_linea(250, "granel", Decimal("19.50")), Decimal("4.88"))
        self.assertEqual(
            operaciones.total_linea(2, "pieza", Decimal("19.50"), Decimal("3.90")),
            Decimal("35.10"),
        )

    def test_ticket_con_marca_y_redondeo_por_partida(self):
        columnas = ["nombre", "unidad_medida", "cantidad", "precio", "descuento_aplicado"]
        partidas = [("Sal & limón", "granel", 250, 19.5, 0), ("Pan", "pieza", 2, 10, 1)]
        venta = (3, None, Decimal("23.88"), "EFECTIVO", "", "", 30, Decimal("6.12"))
        with (
            patch.object(tickets, "leer_marca", return_value=Marca("A < B", "", b"logo")),
            patch.object(tickets, "fetchone", return_value=venta),
            patch.object(tickets, "fetch_sale_detail", return_value=(columnas, partidas)),
        ):
            html = tickets.build_sale_ticket_html(3, "Caja")
        for texto in (
            "A &lt; B",
            "Sal &amp; limón",
            "data:image/png;base64,",
            "$23.88",
            "$4.88",
            "$6.12",
        ):
            self.assertIn(texto, html)
        self.assertNotIn("file://", html)

    def test_impresora_configurada_y_sin_dispositivos(self):
        with patch.dict(os.environ, {"TICKET_PRINTER_NAME": "caja"}):
            self.assertEqual(impresion.elegir_impresora(["PDF", "Caja"], "PDF"), "Caja")
            self.assertIsNone(impresion.elegir_impresora([], ""))

    def test_tarea_usa_lanzador_y_respeta_nombre(self):
        with TemporaryDirectory() as tmp, patch.object(respaldos, "RESPALDOS_BD_DIR", tmp), patch.dict(os.environ, {"BACKUP_TASK_NAME": "Tienda"}):
            tarea = respaldos.configuracion_tarea()
        self.assertEqual(tarea["nombre"], "Tienda")
        self.assertTrue(tarea["comando"].startswith(f'"{sys.executable}"'))
        self.assertTrue(tarea["comando"].endswith('main.py" --backup-auto'))

    def test_tarea_diaria_sin_dia_semanal_y_copia_verificada(self):
        with TemporaryDirectory() as tmp, patch.object(respaldos, "RESPALDOS_BD_DIR", tmp):
            ruta = Path(tmp) / "prueba.bak"
            ruta.write_bytes(b"contenido-simulado")
            destino = Path(tmp) / "disco"
            destino.mkdir()
            tarea = respaldos.configuracion_tarea("DAILY", "20:45", str(destino))
            with patch.object(subprocess, "run", return_value=Mock(returncode=0)) as programa:
                respaldos._instalar_en_windows(tarea)
            args = programa.call_args.args[0]
            self.assertNotIn("/D", args)
            self.assertIn("DAILY", args)
            self.assertIn("20:45", args)
            local = dict(ruta=str(ruta), nombre=ruta.name, tamano_bytes=ruta.stat().st_size)
            with (
                patch.object(respaldos, "configuracion_tarea", return_value=tarea),
                patch.object(respaldos, "_crear_respaldo_bd", return_value=local),
                patch.object(respaldos, "registrar_historial_respaldo_bd") as bitacora,
            ):
                resultado = respaldos.crear_respaldo_automatico_bd()
                self.assertEqual(Path(resultado["externa"]).read_bytes(), ruta.read_bytes())
                tarea["externa"] = str(Path(tmp) / "desconectado")
                with self.assertRaises(RuntimeError):
                    respaldos.crear_respaldo_automatico_bd()
                self.assertTrue(ruta.is_file())
                self.assertEqual(bitacora.call_args.args[2], "ERROR")

    def test_lectura_termina_transaccion_antes_de_reutilizar(self):
        conn = Mock()
        with patch.object(db, "_connection_pool") as pool:
            pool.acquire.return_value = conn
            with db.sql_cursor():
                pass
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()
        pool.release.assert_called_once_with(conn)

    def test_error_al_confirmar_no_repite_escritura(self):
        conn = Mock()
        conn.commit.side_effect = RuntimeError("connection reset")
        with (
            patch.object(db, "_connection_pool", db._ConnectionPool(1)),
            patch.object(db, "create_connection", return_value=conn),
            self.assertRaises(RuntimeError),
        ):
            db.execute("INSERT INTO prueba VALUES (1)")
        conn.cursor.return_value.execute.assert_called_once()
        conn.rollback.assert_called_once()
        conn.close.assert_called_once()


@unittest.skipUnless(db.DB_NAME.lower().endswith("_test"), "Requiere DB_NAME con sufijo _test")
class OperacionesSQLTest(unittest.TestCase):
    def test_compra_venta_y_movimientos(self):
        # La conexión se revierte al salir. Las identidades pueden avanzar.
        with db.sql_cursor() as cur:
            self.assertTrue(cur.execute("SELECT DB_NAME()").fetchval().lower().endswith("_test"))
            empleado = cur.execute(
                "SELECT TOP 1 id_empleado FROM empleado WHERE rol='DUENO'"
            ).fetchval()
            cliente = cur.execute("SELECT TOP 1 id_cliente FROM cliente").fetchval()
            cur.execute(
                "IF NOT EXISTS (SELECT 1 FROM dbo.turno_caja WHERE id_empleado=? AND cierre IS NULL) "
                "INSERT dbo.turno_caja(id_empleado,apertura,fondo) VALUES (?,SYSDATETIME(),0)",
                empleado, empleado,
            )
            nombre = uuid4().hex
            proveedor = cur.execute(
                "INSERT proveedor(nombre) OUTPUT INSERTED.id_proveedor VALUES (?)", nombre
            ).fetchval()
            categoria = cur.execute(
                "INSERT categoria(nombre) OUTPUT INSERTED.id_categoria VALUES (?)", nombre
            ).fetchval()
            producto = cur.execute(
                "INSERT producto(nombre, precio_venta, id_categoria, stock) "
                "OUTPUT INSERTED.id_producto VALUES (?, 12.50, ?, 5)",
                nombre,
                categoria,
            ).fetchval()
            item = {
                "id_producto": producto,
                "cantidad": 2,
                "costo": 8,
                "tipo_unidad_compra": "pieza",
            }
            compra, total = operaciones.guardar_compra(
                cur, empleado=empleado, proveedor=proveedor, detalle=[item, item], factura="x" * 325
            )
            self.assertEqual(total, Decimal(32))
            self.assertEqual(
                cur.execute(
                    "SELECT LEN(numero_factura) FROM compra WHERE id_compra=?", compra
                ).fetchval(),
                325,
            )
            venta = operaciones.guardar_venta(
                cur,
                empleado=empleado,
                cliente=cliente,
                metodo="EFECTIVO",
                detalle=[{"id_producto": producto, "cantidad": 2, "precio": 12.5}],
                pago=Decimal(30),
                cambio=Decimal(5),
            )
            self.assertEqual(
                cur.execute("SELECT total FROM venta WHERE id_venta=?", venta).fetchval(), 25
            )
            self.assertEqual(
                cur.execute("SELECT stock FROM producto WHERE id_producto=?", producto).fetchval(),
                7,
            )
            filas = cur.execute(
                "SELECT tipo, SUM(cantidad) FROM movimiento_inventario WHERE id_producto=? GROUP BY tipo",
                producto,
            ).fetchall()
            self.assertEqual(dict(filas), {"E": 4, "S": 2})
        self.assertIsNone(db.fetchone("SELECT id_producto FROM producto WHERE nombre=?", (nombre,)))
