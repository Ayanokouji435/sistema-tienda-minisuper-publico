"""Pruebas del ciclo de vida de la pantalla del cliente sin abrir ventanas reales."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from desktop import pantalla_cliente


class PantallaClienteTest(unittest.TestCase):
    def setUp(self):
        estados = SimpleNamespace(Minimized=1, Normal=0)
        modulos = {
            "System": SimpleNamespace(Action=lambda fn: fn),
            "System.Windows.Forms": SimpleNamespace(FormWindowState=estados),
        }
        self.enterContext(patch.dict("sys.modules", modulos))
        self.crear = self.enterContext(patch.object(pantalla_cliente, "_crear"))
        self.ventana = MagicMock(IsDisposed=False, Visible=False)
        self.visor = MagicMock()
        self.crear.return_value = self.ventana, self.visor
        self.caja = MagicMock()
        self.caja.native.Invoke.side_effect = lambda fn: fn()
        self.evento_carga = self.caja.events.loaded
        pantalla_cliente.conectar(self.caja)
        self.mostrar = self.caja.expose.call_args.args[0]

    def test_actualiza_solo_texto_y_reutiliza_la_ventana(self):
        self.assertFalse(self.mostrar("Total", False))
        self.crear.assert_not_called()
        self.assertTrue(self.mostrar("<img>\n$12.50", True))
        self.assertEqual(self.visor.Text, "<img>\r\n$12.50")
        self.ventana.Show.assert_called_once_with(self.caja.native)
        self.ventana.Visible = True
        self.assertTrue(self.mostrar("$25.00", False))
        self.assertEqual(self.visor.Text, "$25.00")
        self.ventana.Activate.assert_called_once()
        self.ventana.WindowState = 1
        self.assertTrue(self.mostrar("$25.00", True))
        self.assertEqual(self.ventana.WindowState, 0)
        self.crear.assert_called_once()
        self.ventana.Show.assert_called_once()

    def test_terminar_venta_o_recargar_borra_el_pedido(self):
        self.mostrar("Pedido", True)
        self.assertTrue(self.mostrar("", False))
        self.assertFalse(self.mostrar("Actualización tardía", False))
        self.ventana.Close.assert_called_once()
        self.mostrar("Nuevo pedido", True)
        recargar = self.evento_carga.__iadd__.call_args.args[0]
        recargar()
        self.assertEqual(self.ventana.Close.call_count, 2)
        self.assertFalse(self.mostrar("Pedido anterior", False))

    def test_cerrar_manualmente_no_reabre_automaticamente(self):
        self.mostrar("Pedido", True)
        self.ventana.IsDisposed = True
        self.assertFalse(self.mostrar("Otro importe", False))
        self.crear.assert_called_once()
        self.ventana.Close.assert_not_called()

    def test_descarta_parametros_invalidos(self):
        for texto, abrir in [(None, True), ("Pedido", 1), ("a" * 200001, True)]:
            self.assertFalse(self.mostrar(texto, abrir))
        self.caja.native.Invoke.assert_not_called()
