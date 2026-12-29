"""Primera instalación de Mini Super. El instalador y el primer inicio comparten este asistente."""

from __future__ import annotations

import logging
import os
import tkinter as tk
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from backend import branding
from desktop import setup_runtime as runtime
from scripts import crear_dueno

LOG = logging.getLogger(__name__)


def leer_logo(ruta: Path) -> bytes:
    with ruta.open("rb") as archivo:
        return branding.normalizar_logo(archivo.read(branding.MAX_LOGO_BYTES + 1))


def guardar_tienda(datos: dict[str, str], logos: dict[str, bytes | None]) -> None:
    textos = branding.textos_marca(datos["tienda"], datos["subtitulo"])
    if datos["password"] != datos["confirmacion"]:
        raise ValueError("Las contraseñas no coinciden.")

    def guardar_identidad() -> None:
        branding.actualizar_marca(**textos, **logos)

    crear_dueno.registrar_dueno(
        os.environ["DB_NAME"],
        datos["usuario"].strip(),
        datos["nombre"].strip(),
        datos["password"],
        guardar_identidad=guardar_identidad,
    )


class Asistente:
    def __init__(self, archivo_compose: Path):
        self.compose = archivo_compose
        self.listo = False
        self.tarea: Future | None = None
        self.progreso = ""
        self.ui = tk.Tk()
        self.ui.withdraw()
        self.ui.title("Mini Super · Configuración")
        self.ui.resizable(False, False)
        self.ui.protocol("WM_DELETE_WINDOW", self.cerrar)
        self.ui.option_add("*Font", "{Segoe UI} 10")
        self.ui.configure(bg="white")
        self.entradas: dict[str, ttk.Entry] = {}
        self.logos: dict[str, bytes | None] = {"principal": None, "secundario": None}
        self.vistas: dict[str, tk.Label] = {}
        self.imagenes: dict[str, tk.PhotoImage] = {}

        cabecera = tk.Frame(self.ui, bg="#172143", padx=26, pady=18)
        cabecera.pack(fill="x")
        self.paso = tk.Label(cabecera, fg="#a5b4fc", bg="#172143", font=("Segoe UI", 10, "bold"))
        self.paso.pack(anchor="w")
        self.titulo = tk.Label(cabecera, fg="white", bg="#172143", font=("Segoe UI", 18, "bold"))
        self.titulo.pack(anchor="w", pady=(4, 0))
        panel = tk.Frame(self.ui, bg="white", padx=26, pady=16)
        panel.pack(fill="both", expand=True)
        self.ayuda = tk.Label(panel, bg="white", fg="#475569", wraplength=490, justify="left")
        self.ayuda.pack(anchor="w", pady=(0, 10))
        self.barra = ttk.Progressbar(panel, length=490, mode="indeterminate")
        self.tienda = tk.Frame(panel, bg="white")
        self.cuenta = tk.Frame(panel, bg="white")
        self.campo(self.tienda, "tienda", "Nombre de la tienda")
        self.campo(self.tienda, "subtitulo", "Subtítulo (opcional)")
        self.fila_logo("principal", "Logo de la tienda", "Menú y tickets")
        self.fila_logo("secundario", "Logo de reportes", "Acceso, PDF y Excel")
        self.campo(self.cuenta, "nombre", "Nombre del dueño")
        self.campo(self.cuenta, "usuario", "Usuario de acceso")
        self.campo(self.cuenta, "password", "Contraseña", secreto=True)
        self.campo(self.cuenta, "confirmacion", "Repetir contraseña", secreto=True)
        self.aviso = tk.Label(panel, bg="white", fg="#b42318", wraplength=490, justify="left")
        self.aviso.pack(side="bottom", anchor="w", pady=(8, 0))
        acciones = tk.Frame(self.ui, bg="#f1f5f9", padx=26, pady=14)
        acciones.pack(fill="x")
        self.atras = ttk.Button(acciones, text="Atrás", command=self.mostrar_tienda)
        self.continuar = tk.Button(
            acciones,
            text="Reintentar",
            command=self.preparar,
            fg="white",
            bg="#4338ca",
            font=("Segoe UI", 10, "bold"),
            activebackground="#3730a3",
            activeforeground="white",
            relief="flat",
            padx=20,
            pady=7,
            cursor="hand2",
        )
        self.continuar.pack(side="right")
        self.ui.bind("<Return>", lambda _: self.continuar.invoke())

    def campo(self, panel: tk.Frame, clave: str, texto: str, secreto: bool = False) -> None:
        fila = panel.grid_size()[1]
        tk.Label(panel, text=texto, bg="white", fg="#172143").grid(row=fila, column=0, sticky="w")
        entrada = ttk.Entry(panel, width=33, show="•" if secreto else "")
        entrada.grid(row=fila, column=1, sticky="ew", padx=(16, 0), pady=7, ipady=3)
        panel.columnconfigure(1, weight=1)
        self.entradas[clave] = entrada

    def fila_logo(self, tipo: str, titulo: str, uso: str) -> None:
        fila = tk.Frame(self.tienda, bg="#f1f5f9", padx=10, pady=8)
        fila.grid(row=self.tienda.grid_size()[1], column=0, columnspan=2, sticky="ew", pady=(9, 0))
        cuadro = tk.Frame(fila, width=62, height=60, bg="white")
        cuadro.pack(side="left", padx=(0, 12))
        cuadro.pack_propagate(False)
        vista = tk.Label(cuadro, text="—", bg="white", fg="#64748b")
        vista.pack(fill="both", expand=True)
        self.vistas[tipo] = vista
        ttk.Button(
            fila, text="Quitar", width=7, command=lambda: self.cambiar_logo(tipo, None)
        ).pack(side="right")
        ttk.Button(fila, text="Elegir…", width=9, command=lambda: self.elegir_logo(tipo)).pack(
            side="right", padx=6
        )
        tk.Label(fila, text=titulo, bg="#f1f5f9", fg="#172143", font=("Segoe UI", 10, "bold")).pack(
            anchor="w"
        )
        tk.Label(fila, text=uso, bg="#f1f5f9", fg="#475569").pack(anchor="w")

    def elegir_logo(self, tipo: str) -> None:
        ruta = filedialog.askopenfilename(
            parent=self.ui,
            title="Elegir logotipo",
            filetypes=[("Imágenes", "*.png *.jpg *.jpeg *.webp")],
        )
        if ruta:
            self.cambiar_logo(tipo, Path(ruta))

    def cambiar_logo(self, tipo: str, ruta: Path | None) -> None:
        try:
            datos = leer_logo(ruta) if ruta else None
            if datos:
                imagen = tk.PhotoImage(master=self.ui, data=datos)
                self.imagenes[tipo] = imagen.subsample(
                    (max(imagen.width(), imagen.height()) + 55) // 56
                )
            else:
                self.imagenes.pop(tipo, None)
        except (OSError, ValueError, tk.TclError) as exc:
            self.aviso.configure(
                text=str(exc) if isinstance(exc, ValueError) else "No se pudo leer el logo."
            )
            return
        self.logos[tipo] = datos
        for clave, vista in self.vistas.items():
            vista.configure(image=self.imagenes.get(clave, self.imagenes.get("principal", "")))
        self.aviso.configure(text="")

    def pagina(self, paso: str, titulo: str, ayuda: str) -> None:
        self.paso.configure(text="MINI SUPER    /    " + paso)
        self.titulo.configure(text=titulo)
        self.ayuda.configure(text=ayuda)
        self.aviso.configure(text="")
        self.tienda.pack_forget()
        self.cuenta.pack_forget()
        self.atras.pack_forget()
        self.barra.pack_forget()

    def mostrar_tienda(self) -> None:
        self.pagina(
            "1 DE 2",
            "Personaliza tu tienda",
            "Puedes usar un solo logo para todo o elegir otro para los reportes. "
            "Ambos son opcionales. PNG, JPG o WebP de hasta 2 MB.",
        )
        self.tienda.pack(fill="x")
        self.continuar.configure(text="Continuar", command=self.mostrar_cuenta, state="normal")
        self.entradas["tienda"].focus_set()

    def mostrar_cuenta(self) -> None:
        try:
            marca = branding.textos_marca(
                self.entradas["tienda"].get(), self.entradas["subtitulo"].get()
            )
        except ValueError as exc:
            self.aviso.configure(text=str(exc))
            return
        self.pagina(
            "2 DE 2",
            "Crea la cuenta del dueño",
            f"{marca['nombre']} · Usa de 3 a 80 letras o números para el usuario. También se admiten "
            "puntos, guiones y guiones bajos. La contraseña necesita al menos 10 caracteres.",
        )
        self.cuenta.pack(fill="x")
        self.atras.pack(side="left")
        self.continuar.configure(text="Guardar y terminar", command=self.guardar, state="normal")
        self.entradas["nombre"].focus_set()

    def guardar(self) -> None:
        datos = {clave: entrada.get() for clave, entrada in self.entradas.items()}
        self.pagina("2 DE 2", "Guardando tu tienda", "Preparando la cuenta del dueño…")
        self.esperar(self.trabajador.submit(guardar_tienda, datos, self.logos.copy()), True)

    def preparar(self) -> None:
        self.pagina("INSTALACIÓN", "Preparamos tu tienda", "Comprobando la instalación…")
        self.esperar(
            self.trabajador.submit(runtime.preparar_base, self.compose, self.avance), False
        )

    def avance(self, texto: str) -> None:
        self.progreso = texto

    def esperar(self, tarea: Future, guardando: bool) -> None:
        self.tarea = tarea
        self.continuar.configure(state="disabled")
        self.barra.pack(fill="x")
        self.barra.start(12)

        def revisar() -> None:
            if not guardando:
                self.ayuda.configure(text=self.progreso)
            if not tarea.done():
                self.ui.after(150, revisar)
                return
            self.barra.stop()
            try:
                existente = tarea.result()
                if not guardando and not existente:
                    self.mostrar_tienda()
                    return
                runtime.READY.touch()
            except (Exception, SystemExit) as exc:
                if guardando:
                    self.mostrar_cuenta()
                else:
                    self.continuar.configure(state="normal")
                if isinstance(exc, (ValueError, RuntimeError, SystemExit)):
                    self.aviso.configure(text=str(exc))
                else:
                    LOG.exception("Falló la configuración")
                    self.aviso.configure(
                        text="No se pudo completar la configuración. Revisa el registro e inténtalo de nuevo."
                    )
                return
            self.listo = True
            self.ui.destroy()

        self.ui.after(150, revisar)

    def cerrar(self) -> None:
        if self.tarea and not self.tarea.done():
            messagebox.showinfo(
                "Mini Super", "Espera a que termine el paso actual para cerrar.", parent=self.ui
            )
        else:
            self.ui.destroy()

    def ejecutar(self) -> bool:
        with ThreadPoolExecutor(max_workers=1) as self.trabajador:
            self.preparar()
            self.ui.update_idletasks()
            x = max(0, (self.ui.winfo_screenwidth() - self.ui.winfo_reqwidth()) // 2)
            y = max(0, (self.ui.winfo_screenheight() - 560) // 2)
            self.ui.geometry(f"+{x}+{y}")
            self.ui.deiconify()
            self.ui.mainloop()
        return self.listo
