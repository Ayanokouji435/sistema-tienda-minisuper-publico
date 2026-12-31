"""Reglas de acceso con perfiles sintéticos, sin credenciales de la tienda."""

import os
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError

from backend import permisos, seguridad
from backend.credenciales import ROLES_PREDEFINIDOS
from backend.schemas import RegisterRequest

with patch.dict(os.environ, {"JWT_SECRET": uuid4().hex}):
    from backend import auth
    from backend.app import app
    from backend.routers import (
        catalogos_router, exportes_router, historial_router, operaciones_router, respaldos_router,
        ventas_write_router,
    )
    from backend.routers.filtros import rango_fechas


def perfil(rol, numero=1, **cambios):
    return {"id_empleado": numero, "rol": rol, **ROLES_PREDEFINIDOS.get(rol, {}), **cambios}


class PermisosTest(unittest.TestCase):
    def test_solo_las_rutas_publicas_prescinden_de_sesion(self):
        publicas = {
            ("post", "/api/auth/login"),
            ("post", "/api/auth/register"),
            ("get", "/api/auth/register-status"),
            ("post", "/api/auth/logout"),
            ("get", "/api/identidad"),
            ("get", "/api/identidad/logo/{tipo}"),
            ("get", "/api/salud"),
            ("get", "/api/salud/db"),
            ("get", "/api/salud/migracion-granel"),
            ("get", "/api/salud/esquema"),
            ("get", "/api/health"),
            ("get", "/api/health/db"),
        }
        sin_sesion = {
            (metodo, ruta)
            for ruta, operaciones in app.openapi()["paths"].items()
            for metodo, operacion in operaciones.items()
            if not operacion.get("security")
        }
        self.assertEqual(sin_sesion, publicas)

    def test_historial_compartido_conserva_permisos_por_ruta(self):
        rutas = {ruta.path: ruta for ruta in historial_router.router.routes}
        for tipo, clave, permiso in (
            ("ventas", "id_venta", "puede_ver_ventas"),
            ("compras", "id_compra", "puede_crear_compras"),
        ):
            for sufijo in ("", "/{" + clave + "}/detalle"):
                with self.subTest(tipo=tipo, detalle=bool(sufijo)):
                    caja = rutas[f"/api/{tipo}" + (sufijo or "/historial")]
                    reporte = rutas[f"/api/reportes/{tipo}" + sufijo]
                    self.assertIs(caja.endpoint, reporte.endpoint)
                    autorizar = caja.dependencies[0].dependency
                    empleado = perfil("CAJERO", **{permiso: True})
                    self.assertIs(autorizar(empleado), empleado)
                    for control, usuario in (
                        (autorizar, {**empleado, permiso: False}),
                        (reporte.dependencies[0].dependency, empleado),
                    ):
                        with self.assertRaises(HTTPException) as error:
                            control(usuario)
                        self.assertEqual(error.exception.status_code, 403)

    def test_ambas_rutas_de_restauracion_exigen_confirmacion(self):
        rutas = {ruta.path: ruta.endpoint for ruta in respaldos_router.router.routes}
        datos = respaldos_router.RestaurarConfirmadoRequest(ruta="prueba.bak", password="incorrecta")
        for nombre in ("restaurar", "restaurar-confirmado"):
            with (
                self.subTest(nombre=nombre),
                patch.object(respaldos_router, "_ip_solicitud", return_value="127.0.0.1"),
                patch.object(respaldos_router, "_confirmar_password_dueno", side_effect=HTTPException(403)),
                patch.object(respaldos_router, "_restaurar_con_red") as restaurar,
            ):
                with self.assertRaises(HTTPException) as error:
                    rutas[f"/api/respaldos/{nombre}"](datos, None, perfil("DUENO"))
                self.assertEqual(error.exception.status_code, 403)
                restaurar.assert_not_called()

    def test_rango_fechas_permite_limites_abiertos_y_rechaza_fechas_invalidas(self):
        self.assertEqual(rango_fechas("", " 2024-02-29 "), ("", "2024-02-29"))
        self.assertEqual(rango_fechas("2024-01-01", ""), ("2024-01-01", ""))
        for inicio, fin in (("2025-02-29", ""), ("", "invalida"), ("2025-02-02", "2025-02-01")):
            with self.subTest(inicio=inicio, fin=fin), self.assertRaises(HTTPException) as error:
                rango_fechas(inicio, fin)
            self.assertEqual(error.exception.status_code, 400)

    def test_actualizar_acceso_caduca_la_sesion_anterior(self):
        usuario = perfil("CAJERO", usuario="caja", nombre="Caja")
        inicio = datetime.now(UTC) - timedelta(minutes=1)
        token = auth.create_access_token(usuario, inicio=inicio)
        actual = {**usuario, "password_actualizada_en": datetime.now(UTC)}
        with (
            patch.object(permisos, "cuenta", return_value=actual),
            self.assertRaises(HTTPException) as error,
        ):
            auth.get_current_user(token)
        self.assertEqual(error.exception.status_code, 401)

    def test_administracion_solo_del_dueno(self):
        titular = perfil("DUENO")
        self.assertIs(auth.require_admin(titular), titular)
        for rol in ROLES_PREDEFINIDOS:
            with self.subTest(rol=rol), self.assertRaises(HTTPException) as error:
                auth.require_admin(perfil(rol))
            self.assertEqual(error.exception.status_code, 403)

    def test_solo_el_dueno_delega_gestion(self):
        gestor = perfil("SUPERVISOR", puede_gestionar_empleados=True)
        otro = perfil("CAJERO", 2, puede_gestionar_empleados=True)
        self.assertTrue(permisos.puede_administrar(perfil("DUENO"), otro))
        self.assertTrue(permisos.puede_administrar(gestor, perfil("CAJERO", 2)))
        for cuenta in (gestor, otro, perfil("DUENO", 3)):
            with self.subTest(rol=cuenta["rol"]):
                self.assertFalse(permisos.puede_administrar(gestor, cuenta))

    def test_gestor_limitado_a_sus_permisos_y_rol(self):
        gestor = perfil("CAJERO", puede_gestionar_empleados=True)
        self.assertTrue(permisos.puede_administrar(gestor, perfil("CAJERO", 2)))
        self.assertFalse(permisos.puede_administrar(gestor, perfil("BODEGUERO", 2)))
        self.assertFalse(permisos.puede_administrar(gestor, {"rol": "SUPERVISOR"}))
        self.assertFalse(permisos.puede_administrar(gestor, {"puede_ajustar_inventario": 1}))

    def test_la_cuenta_del_dueno_no_se_modifica_en_catalogos(self):
        titular = perfil("DUENO")
        self.assertFalse(permisos.puede_administrar(titular, titular))
        self.assertFalse(permisos.puede_administrar(titular, {"rol": "DUENO"}))

    def test_permisos_actuales_prevalecen(self):
        usuario = perfil("CAJERO", permisos={"puede_crear_ventas": False})
        self.assertFalse(permisos.permitido(usuario, "puede_crear_ventas"))
        self.assertFalse(permisos.permitido(usuario, "desconocido"))
        for rol, campos in ROLES_PREDEFINIDOS.items():
            with self.subTest(rol=rol):
                self.assertEqual(set(campos), set(permisos.CAMPOS))

    def test_consulta_filtra_costos_y_existencias(self):
        columnas = ["nombre", "precio_venta", "precio_compra", "costo_promedio", "stock"]
        filas = [("Pan", 10, 6, 7, 40)]
        with patch.object(catalogos_router.db, "fetchall", return_value=(columnas, filas)):
            for rol, esperadas in (
                ("PROMOTOR", ["nombre", "precio_venta"]),
                ("CAJERO", ["nombre", "precio_venta", "stock"]),
                ("DUENO", columnas),
            ):
                with self.subTest(rol=rol):
                    tabla = catalogos_router.listar("productos", perfil(rol))
                    self.assertEqual(tabla["columns"], esperadas)
                    self.assertEqual(len(tabla["rows"][0]), len(esperadas))

    def test_existencias_del_carrito_no_habilitan_costos_ni_stock_del_catalogo(self):
        columnas = ["nombre", "_PRECIO_COMPRA", "costo_promedio", "stock", "stock_minimo", "stock_maximo"]
        filas = [("Pan", 5, 6, 20, 2, 40)]
        usuario = perfil("CAJERO", puede_ver_stock=False)
        with (
            patch.object(catalogos_router.db, "fetchall", return_value=(columnas, filas)),
            patch.object(operaciones_router.inventario, "productos", return_value=(columnas, filas)),
        ):
            catalogo = catalogos_router.listar("productos", usuario)
            inventario = operaciones_router.productos_inventario(usuario)
            carrito = ventas_write_router.productos_para_carrito(usuario)
        self.assertEqual(catalogo, {"columns": ["nombre"], "rows": [["Pan"]], "total": 1})
        self.assertEqual(inventario, catalogo)
        self.assertEqual(carrito["columns"], ["nombre", "stock", "stock_minimo", "stock_maximo"])
        self.assertEqual(carrito["rows"], [["Pan", 20, 2, 40]])

    def test_exportaciones_respetan_permisos_de_cada_vista(self):
        with patch.object(operaciones_router.db, "fetchall") as consulta:
            for vista in ("movimientos", "ajustes"):
                with self.subTest(vista=vista), self.assertRaises(HTTPException) as error:
                    operaciones_router.exportar_inventario_xlsx(perfil("CAJERO"), vista)
                self.assertEqual(error.exception.status_code, 403)
            consulta.assert_not_called()

    def test_registro_cerrado_por_defecto(self):
        with (
            patch.dict(os.environ, {"ALLOW_PUBLIC_REGISTER": ""}),
            self.assertRaises(HTTPException) as error,
        ):
            seguridad.registrar_consulta("Empleado", "empleado", "", "")
        self.assertEqual(error.exception.status_code, 403)
        with self.assertRaises(ValidationError):
            RegisterRequest(rol="CAJERO")

    def test_exportar_reportes_exige_acceso_a_los_datos(self):
        usuario = perfil("CAJERO", puede_exportar_reportes=True)
        with patch.object(exportes_router, "_recoger_datos") as consulta:
            for tipo in ("compras", "reporte", "corte"):
                with self.subTest(tipo=tipo), self.assertRaises(HTTPException) as error:
                    exportes_router.exportar(tipo, usuario)
                self.assertEqual(error.exception.status_code, 403)
            consulta.assert_not_called()
