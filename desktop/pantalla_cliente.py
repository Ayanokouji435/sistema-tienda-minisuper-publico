"""Pantalla de texto para el cliente, alojada en la ventana de Windows de la caja."""


def _crear():
    # pywebview ya cargó WinForms en este punto. Crear otro WebView2 en modo
    # privado borraría también la cookie de sesión de la caja.
    from System.Drawing import Color, Font, FontStyle, Size
    from System.Windows.Forms import BorderStyle, DockStyle, Form, ScrollBars, TextBox

    ventana = Form()
    ventana.Text = "Resumen del pedido"
    ventana.Size = Size(680, 800)
    ventana.MinimumSize = Size(400, 400)
    visor = TextBox()
    visor.Multiline = True
    visor.ReadOnly = True
    visor.ScrollBars = ScrollBars.Vertical
    visor.Dock = DockStyle.Fill
    visor.BorderStyle = BorderStyle.FixedSingle
    visor.Font = Font("Segoe UI", 18, FontStyle.Bold)
    visor.BackColor = Color.FromArgb(16, 38, 64)
    visor.ForeColor = Color.White
    ventana.Controls.Add(visor)
    return ventana, visor


def conectar(principal):
    """Exponer únicamente el resumen. Windows cierra la ventana al salir de la caja."""
    ventana = visor = None

    def pantalla_cliente(texto, abrir):
        if not isinstance(abrir, bool) or not isinstance(texto, str) or len(texto) > 200_000:
            return False
        from System import Action
        from System.Windows.Forms import FormWindowState

        mostrado = False

        def actualizar():
            nonlocal ventana, visor, mostrado
            if not texto:
                if ventana is not None and not ventana.IsDisposed:
                    ventana.Close()
                ventana = visor = None
                return
            if ventana is None or ventana.IsDisposed:
                if not abrir:
                    return
                ventana, visor = _crear()
            visor.Text = "\r\n".join(texto.splitlines())
            if abrir:
                if not ventana.Visible:
                    ventana.Show(principal.native)
                elif ventana.WindowState == FormWindowState.Minimized:
                    ventana.WindowState = FormWindowState.Normal
                ventana.Activate()
            visor.Select(visor.TextLength, 0)
            visor.ScrollToCaret()
            mostrado = True

        principal.native.Invoke(Action(actualizar))
        return not texto or mostrado

    principal.expose(pantalla_cliente)
    principal.events.loaded += lambda: pantalla_cliente("", False)
