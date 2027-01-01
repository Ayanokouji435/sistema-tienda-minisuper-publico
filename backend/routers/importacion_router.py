"""Carga transaccional de productos y precios, con vista previa por código de barras."""

from decimal import Decimal
from io import BytesIO
from typing import Annotated, Literal
from zipfile import ZipFile

from fastapi import APIRouter, File, HTTPException, Response, UploadFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from reportlab.graphics.barcode.code128 import Code128
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas

from .. import db, productos
from ..auth import Administrador
from ..branding import leer_marca
from ..excel import MARINO, preparar_hoja
from ..schemas import CodigoBarras, NombreProducto, StockInicial
from ..utils import json_safe

router = APIRouter(prefix="/api/abasto", tags=["importacion"])
CABECERA = ("Código", "Producto", "Categoría", "Unidad", "Costo", "Precio", "Stock inicial", "Stock mínimo")
Precio = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class Producto(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    codigo: CodigoBarras = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9./_-]*$")
    nombre: NombreProducto = Field(min_length=1)
    categoria: str = Field(min_length=1, max_length=120)
    unidad: str = Field(pattern=r"^(pieza|granel)$")
    costo: Precio
    precio: Precio = Field(gt=0)
    stock: StockInicial
    minimo: int = Field(ge=0, le=2147483647, strict=True)


class Fila(Producto):
    id: int | None = None
    precio_anterior: Precio | None = None
    costo_anterior: Precio | None = None


class Importacion(BaseModel):
    filas: list[Fila] = Field(min_length=1, max_length=1000)


@router.get("/plantilla")
def plantilla(_user: Administrador):
    wb = Workbook()
    ws = wb.active
    ws.title = "Productos"
    preparar_hoja(ws, leer_marca().titulo, "Importación")
    ws.append(CABECERA)
    ws.freeze_panes = "A2"
    for celda in ws[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor=MARINO)
        ws.column_dimensions[celda.column_letter].width = 32 if celda.column == 2 else 20
    ws.row_dimensions[1].height = 25
    for i in range(2, 1002):
        ws.cell(i, 1).number_format = "@"
        for j in (5, 6):
            ws.cell(i, j).number_format = "0.00"
    instrucciones = wb.create_sheet("Instrucciones")
    instrucciones.column_dimensions["A"].width = 112
    for texto in [
        "Completa la hoja Productos. Hasta 1,000 filas sin fórmulas.",
        "Código único como texto. Conserva los ceros iniciales. Escribe una categoría activa de la tienda.",
        "Unidad pieza o granel. Para granel escribe cantidades en gramos y precios por kilogramo.",
        "Para actualizar precios usa el mismo código, nombre, categoría y unidad. Pon 0 en ambos campos de stock.",
        "Las actualizaciones conservan las existencias, el mínimo y el costo promedio.",
    ]:
        instrucciones.append([texto])
    salida = BytesIO()
    wb.save(salida)
    return Response(salida.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def leer_filas(contenido):
    if len(contenido) > 2_000_000:
        raise HTTPException(413, "El archivo supera 2 MB.")
    try:
        with ZipFile(BytesIO(contenido)) as archivo:
            if len(archivo.infolist()) > 100 or sum(f.file_size for f in archivo.infolist()) > 15_000_000:
                raise HTTPException(413, "El contenido del libro supera el límite de la plantilla.")
        wb = load_workbook(BytesIO(contenido), read_only=True, data_only=False, keep_links=False)
        try:
            ws = wb["Productos"]
            if (ws.max_row or 0) > 1001 or (ws.max_column or 0) > 8:
                raise HTTPException(422, "La plantilla admite ocho columnas y 1,000 productos.")
            filas = ws.iter_rows(max_col=8, max_row=1002, values_only=True)
            if tuple(next(filas)) != CABECERA:
                raise HTTPException(422, "Conserva los encabezados de la plantilla.")
            resultado = []
            for i, valores in enumerate(filas, 2):
                if all(v is None for v in valores):
                    continue
                if i > 1001 or any(isinstance(v, str) and v.lstrip().startswith("=") for v in valores):
                    raise HTTPException(422, f"Fila {i}. Revisa el límite de filas y elimina las fórmulas.")
                try:
                    producto = Producto(**dict(zip(Producto.model_fields, valores)))
                    producto.nombre.encode("cp1252")
                    producto.categoria.encode("cp1252")
                except (ValidationError, UnicodeError) as exc:
                    campo = exc.errors()[0]["loc"][0] if isinstance(exc, ValidationError) else "texto"
                    raise HTTPException(422, f"Fila {i}. Revisa el campo {campo} y el formato de la plantilla.") from None
                resultado.append(producto)
            if not resultado:
                raise HTTPException(422, "No hay productos en el libro.")
            return resultado
        finally:
            wb.close()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "No se pudo leer el libro. Usa la plantilla de Excel de MiniSuper.") from None


def revisar(cur, producto):
    try:
        producto.nombre.encode("cp1252")
        producto.categoria.encode("cp1252")
    except UnicodeError:
        raise HTTPException(422, "Revisa los caracteres del producto y la categoría.") from None
    productos.validar_precio(producto.precio, producto.unidad)
    categoria = cur.execute(
        "SELECT id_categoria FROM dbo.categoria WITH (HOLDLOCK) WHERE nombre=? "
        "AND id_estatus=1 AND ISNULL(eliminado,0)=0", producto.categoria,
    ).fetchall()
    if len(categoria) != 1:
        raise HTTPException(422, f"{producto.codigo} · Debe existir una sola categoría activa con ese nombre.")
    categoria = categoria[0][0]
    existente = cur.execute(
        "SELECT id_producto,nombre,id_categoria,unidad_medida,precio_venta,precio_compra,activo,eliminado,id_estatus "
        "FROM dbo.producto WITH (UPDLOCK,HOLDLOCK) WHERE codigo_barras=?", producto.codigo,
    ).fetchone()
    if not existente and cur.execute(
        "SELECT 1 FROM dbo.producto WITH (UPDLOCK,HOLDLOCK) WHERE nombre=?", producto.nombre,
    ).fetchval():
        raise HTTPException(409, f"{producto.codigo} · El nombre ya está registrado con otro código.")
    if existente:
        if (not existente.activo or existente.eliminado or existente.id_estatus != 1
                or existente.nombre != producto.nombre or existente.id_categoria != categoria
                or existente.unidad_medida.lower() != producto.unidad):
            raise HTTPException(409, f"{producto.codigo} · El código corresponde a otro producto o está inactivo.")
        if producto.stock or producto.minimo:
            raise HTTPException(422, f"{producto.codigo} · Para actualizar precios usa cero en stock y mínimo.")
    return categoria, Fila(
        **producto.model_dump(include=set(Producto.model_fields)),
        id=existente.id_producto if existente else None,
        precio_anterior=existente.precio_venta if existente else None,
        costo_anterior=existente.precio_compra if existente else None,
    )


def comprobar_codigos(filas):
    if len({p.codigo.casefold() for p in filas}) != len(filas):
        raise HTTPException(422, "Hay códigos de barras repetidos en el archivo.")
    if len({p.nombre.casefold() for p in filas}) != len(filas):
        raise HTTPException(422, "Hay nombres de productos repetidos en el archivo.")


@router.post("/revisar")
def previsualizar(archivo: Annotated[UploadFile, File()], _user: Administrador):
    filas = leer_filas(archivo.file.read(2_000_001))
    comprobar_codigos(filas)
    with db.sql_cursor() as cur:
        return json_safe([revisar(cur, p)[1].model_dump() for p in filas])


@router.post("/importar")
def importar(datos: Importacion, user: Administrador):
    comprobar_codigos(datos.filas)
    altas = 0
    with db.sql_cursor(commit=True) as cur:
        for p in sorted(datos.filas, key=lambda fila: fila.codigo.casefold()):
            categoria, actual = revisar(cur, p)
            if actual != p:
                raise HTTPException(409, f"{p.codigo} · Cambió el catálogo. Revisa el archivo otra vez.")
            if p.id:
                cur.execute(
                    "UPDATE dbo.producto SET precio_compra=?,precio_venta=?,actualizado_por=?,"
                    "actualizado_en=SYSDATETIME() WHERE id_producto=?", p.costo, p.precio, user["id_empleado"], p.id,
                )
            else:
                cur.execute(
                    "INSERT dbo.producto(codigo_barras,nombre,id_categoria,unidad_medida,precio_compra,"
                    "precio_venta,costo_promedio,stock,stock_minimo,creado_por) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    p.codigo, p.nombre, categoria, p.unidad, p.costo, p.precio, p.costo, p.stock, p.minimo, user["id_empleado"],
                )
                altas += 1
    return {"altas": altas, "actualizados": len(datos.filas)-altas}


class Etiquetas(BaseModel):
    formato: Literal["normal", "grande"] = "normal"
    productos: list[int] = Field(min_length=1, max_length=300)
    copias: int = Field(default=1, ge=1, le=30, strict=True)


@router.post("/etiquetas")
def etiquetas(datos: Etiquetas, _user: Administrador):
    if len(set(datos.productos)) != len(datos.productos) or len(datos.productos)*datos.copias > 300:
        raise HTTPException(422, "Elige productos distintos y hasta 300 etiquetas en total.")
    marcadores = ",".join("?" for _ in datos.productos)
    _, filas = db.fetchall(
        f"SELECT nombre,codigo_barras,precio_venta,unidad_medida FROM dbo.producto "
        f"WHERE id_producto IN ({marcadores}) AND activo=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre",
        tuple(datos.productos),
    )
    if len(filas) != len(datos.productos):
        raise HTTPException(409, "Actualiza la selección. Hay productos que ya no están disponibles.")
    salida = BytesIO()
    pdf = Canvas(salida, pagesize=letter)
    pdf.setTitle("Etiquetas de productos")
    grande = datos.formato == "grande"
    por_hoja, alto, fuente = (10, 144, 24) if grande else (14, 102, 16)
    indice = 0
    for nombre, codigo, precio, unidad in filas:
        if not codigo or not codigo.isascii() or not codigo.isprintable():
            raise HTTPException(422, f"Revisa el código de barras de {nombre}.")
        barras = Code128(codigo, barWidth=0.76, barHeight=50 if grande else 34, quiet=True)
        if barras.width > 267:
            raise HTTPException(422, f"El código de {nombre} excede el ancho de la etiqueta.")
        for _ in range(datos.copias):
            if indice and indice % por_hoja == 0:
                pdf.showPage()
            x, y = 24 + (indice%2)*282, 772 - alto - ((indice % por_hoja)//2)*(alto+4)
            pdf.setStrokeColorRGB(.78,.8,.85)
            pdf.roundRect(x,y,278,alto,5,stroke=1,fill=0)
            pdf.setFont("Helvetica-Bold", 11)
            titulo = nombre
            while pdf.stringWidth(titulo, "Helvetica-Bold", 11) > 254:
                titulo = titulo[:-1]
            pdf.drawCentredString(x+139,y+alto-17,titulo if titulo==nombre else titulo.rstrip()+"...")
            texto = f"${precio:,.2f}" + (" / kg" if unidad=="granel" else "")
            tamano = min(fuente, 254 / pdf.stringWidth(texto, "Helvetica-Bold", 1))
            pdf.setFont("Helvetica-Bold", tamano)
            pdf.drawCentredString(x+139,y+(90 if grande else 64),texto)
            barras.drawOn(pdf,x+(278-barras.width)/2,y+23)
            pdf.setFont("Helvetica", 10)
            pdf.drawCentredString(x+139,y+9,codigo)
            indice += 1
    pdf.save()
    return Response(salida.getvalue(), media_type="application/pdf")
