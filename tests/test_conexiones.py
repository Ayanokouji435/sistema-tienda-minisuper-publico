"""Conexiones a SQL Server sin depender de un controlador ni de Docker en ejecución."""

import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import pyodbc

from backend import bootstrap, db

DRIVER = "ODBC Driver 18 for SQL Server"


class ConexionesTest(unittest.TestCase):
    def setUp(self):
        self.pool = db._ConnectionPool(2)
        self.enterContext(patch.object(db, "_connection_pool", self.pool))
        self.enterContext(
            patch.object(db, "_candidate_sql_drivers", return_value=[DRIVER, "SQL Server"])
        )
        self.connect = self.enterContext(patch.object(pyodbc, "connect"))
        self.sleep = self.enterContext(patch.object(db.time, "sleep"))
        self.addCleanup(self.pool.close_idle)

    def test_espera_transitoria_reintenta_el_mismo_driver_antes_de_escribir(self):
        conn = Mock()
        self.connect.side_effect = [
            pyodbc.OperationalError("08001", "Proveedor de TCP: Error de tiempo de espera [258]"),
            conn,
        ]
        with self.assertLogs(db.logger, "WARNING"):
            db.execute("INSERT INTO prueba VALUES (1)")
        self.assertEqual(self.connect.call_count, 2)
        for call in self.connect.call_args_list:
            self.assertIn(DRIVER, call.args[0])
            self.assertEqual(call.kwargs["timeout"], db.DB_TIMEOUT)
        self.assertEqual(conn.timeout, db.DB_QUERY_TIMEOUT)
        conn.cursor.return_value.execute.assert_called_once()
        conn.commit.assert_called_once()

    def test_error_persistente_agota_intentos_y_libera_apertura(self):
        self.connect.side_effect = pyodbc.OperationalError("HYT00", "Tiempo agotado")
        with self.assertLogs(db.logger, "WARNING"), self.assertRaisesRegex(RuntimeError, "HYT00"):
            db.fetchone("SELECT 1")
        self.assertEqual(self.connect.call_count, db.DB_RETRY_ATTEMPTS)
        self.connect.side_effect = None
        self.assertIs(self.pool.acquire(), self.connect.return_value)
        self.pool.release(self.connect.return_value)

    def test_espera_si_el_motor_acepta_conexiones_antes_de_recuperar_la_base(self):
        conexion = Mock()
        self.connect.side_effect = [
            pyodbc.InterfaceError("28000", "Login failed (18456); Cannot open database (4060)"),
            conexion,
        ]
        with self.assertLogs(db.logger, "WARNING"):
            db.wait_for_db(retries=2, delay=3)
        self.sleep.assert_called_once_with(3)
        self.assertEqual(self.connect.call_count, 2)
        conexion.close.assert_called_once()

    def test_credenciales_invalidas_no_se_reintentan(self):
        self.connect.side_effect = pyodbc.Error("28000", "Acceso denegado (18456)")
        with self.assertRaisesRegex(RuntimeError, "28000"):
            db.wait_for_db()
        self.connect.assert_called_once()
        self.sleep.assert_not_called()

    def test_sondeo_descarta_la_sesion_rota_y_detecta_el_regreso_de_sql(self):
        anterior, nueva = Mock(), Mock()
        self.connect.side_effect = [
            anterior,
            pyodbc.OperationalError("08001", "Servidor en reinicio"),
            nueva,
        ]
        self.pool.release(self.pool.acquire())
        anterior.cursor.side_effect = pyodbc.OperationalError("08S01", "Conexión perdida")
        nueva.cursor.return_value.execute.return_value.fetchval.return_value = 1
        self.assertFalse(bootstrap.db_conectada())
        anterior.close.assert_called_once()
        self.assertEqual(self.connect.call_args.kwargs["timeout"], 1)
        self.sleep.assert_not_called()
        self.assertTrue(bootstrap.db_conectada())
        self.assertIs(self.pool.acquire(), nueva)
        self.pool.release(nueva)

    def test_corte_durante_confirmacion_no_reenvia_la_venta(self):
        conn = self.connect.return_value
        conn.commit.side_effect = pyodbc.OperationalError("08S01", "Conexión perdida")
        with self.assertRaises(db.DatabaseUnavailable):
            db.execute("INSERT INTO prueba VALUES (1)")
        conn.cursor.return_value.execute.assert_called_once()
        conn.commit.assert_called_once()
        conn.close.assert_called_once()
        self.connect.assert_called_once()

    def test_reemplaza_sesion_caducada_sin_descartar_las_sanas(self):
        sana, caducada, nueva = Mock(), Mock(), Mock()
        self.connect.side_effect = [sana, caducada, nueva]
        self.pool.acquire()
        self.pool.acquire()
        self.pool.release(sana)
        self.pool.release(caducada)
        caducada.cursor.side_effect = pyodbc.Error("08S01", "Conexión perdida")
        self.assertIs(self.pool.acquire(), sana)
        caducada.close.assert_called_once()
        self.assertIs(self.pool.acquire(), nueva)
        self.pool.release(sana)
        self.pool.release(nueva)

    def test_reutiliza_una_sesion_mientras_se_abre_otra(self):
        inicio = threading.Event()
        terminar = threading.Event()
        primera = self.pool.acquire()

        def apertura(*args, **kwargs):
            inicio.set()
            self.assertTrue(terminar.wait(5))
            return Mock()

        self.connect.side_effect = apertura
        with ThreadPoolExecutor(max_workers=2) as executor:
            segunda = executor.submit(self.pool.acquire)
            try:
                self.assertTrue(inicio.wait(3))
                espera = executor.submit(self.pool.acquire)
                self.pool.release(primera)
                self.assertIs(espera.result(timeout=3), primera)
            finally:
                terminar.set()
            self.pool.release(segunda.result(timeout=3))
            self.pool.release(primera)
        self.assertEqual(self.connect.call_count, 2)

    def test_si_falla_una_apertura_opcional_reutiliza_la_sesion_devuelta(self):
        primera = self.pool.acquire()

        def interrumpir(*args, **kwargs):
            self.pool.release(primera)
            raise pyodbc.OperationalError("08001", "Tiempo de espera agotado")

        self.connect.side_effect = interrumpir
        with self.assertLogs(db.logger, "WARNING"):
            recuperada = self.pool.acquire()
        self.assertIs(recuperada, primera)
        self.assertEqual(self.connect.call_count, 2)
        self.assertEqual(self.connect.call_args.kwargs["timeout"], 1)
        self.pool.release(recuperada)

    def test_limite_de_sesiones_y_mantenimiento_con_una_consulta_en_curso(self):
        self.connect.side_effect = [Mock(), Mock()]
        primera = self.pool.acquire()
        segunda = self.pool.acquire()
        self.pool.close_idle()
        primera.close.assert_not_called()
        segunda.close.assert_not_called()
        with ThreadPoolExecutor(max_workers=1) as executor:
            espera = executor.submit(self.pool.acquire)
            self.pool.release(primera)
            self.assertIs(espera.result(timeout=3), primera)
        self.pool.release(primera)
        self.pool.release(segunda)
        self.assertEqual(self.connect.call_count, 2)
