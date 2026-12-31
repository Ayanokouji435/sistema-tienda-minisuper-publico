"""Lectura y conciliación de los XML de compras, ventas y timbrado."""

import re
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from uuid import UUID
from xml.etree.ElementTree import ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
from fastapi import HTTPException

from .utils import centavos

CFDI = "{http://www.sat.gob.mx/cfd/4}"
TIMBRE = "{http://www.sat.gob.mx/TimbreFiscalDigital}TimbreFiscalDigital"
RFC = re.compile(r"[A-ZÑ&]{3,4}[0-9]{6}[A-Z0-9]{3}")
MAX_BYTES = 2_000_000


def _unico(padre, etiqueta):
    nodos = padre.findall(etiqueta)
    if len(nodos) != 1:
        raise HTTPException(422, "Faltan datos del comprobante o hay secciones duplicadas.")
    return nodos[0]


def numero_xml(texto):
    if not re.fullmatch(r"[0-9]{1,18}(?:[.][0-9]{1,6})?", texto):
        raise HTTPException(422, "Revisa las cantidades e importes del CFDI.")
    return Decimal(texto)


def unidad_caja(unidad, cantidad):
    if unidad not in {"KGM", "GRM", "H87", "EA"}:
        raise HTTPException(422, "Las partidas del XML deben indicar piezas, gramos o kilogramos.")
    unidades = cantidad * (1000 if unidad == "KGM" else 1)
    if not 0 < unidades <= 2147483647 or unidades != unidades.to_integral_value():
        raise HTTPException(422, "La cantidad del XML debe representar piezas o gramos enteros.")
    return unidad in {"KGM", "GRM"}, int(unidades)


_IMPUESTOS = (
    ("Traslado", "Traslados", "TotalImpuestosTrasladados", 1),
    ("Retencion", "Retenciones", "TotalImpuestosRetenidos", -1),
)


def _impuestos(nodo):
    secciones = nodo.findall(CFDI + "Impuestos")
    if not secciones:
        return
    impuestos = _unico(nodo, CFDI + "Impuestos")
    for tipo, plural, _, signo in _IMPUESTOS:
        if impuestos.find(CFDI + plural) is not None:
            for linea in _unico(impuestos, CFDI + plural).findall(CFDI + tipo):
                yield tipo, linea, signo


def importe_con_impuestos(nodo):
    neto = numero_xml(nodo.get("Importe", "")) - numero_xml(nodo.get("Descuento", "0"))
    for _, impuesto, signo in _impuestos(nodo):
        neto += signo * numero_xml(impuesto.get("Importe", "0"))
    return neto


def conceptos(raiz):
    partidas = []
    for nodo in raiz.findall(CFDI + "Conceptos/" + CFDI + "Concepto"):
        cantidad = numero_xml(nodo.get("Cantidad", ""))
        unidad = nodo.get("ClaveUnidad", "")
        granel, unidades = unidad_caja(unidad, cantidad)
        partidas.append(dict(codigo=nodo.get("NoIdentificacion", ""), nombre=nodo.get("Descripcion", ""),
                             unidad=unidad, cantidad=cantidad, importe=centavos(importe_con_impuestos(nodo)),
                             granel=granel, unidades=unidades))
    return partidas


def partidas_caja(partidas):
    return sorted((p["granel"], p["unidades"], p["importe"]) for p in partidas)


def _impuesto(tipo, nodo, *, global_=False):
    codigo = nodo.get("Impuesto")
    if not codigo:
        raise HTTPException(422, "Falta la clave de impuesto del CFDI.")
    # El resumen de retenciones agrupa sólo por impuesto, sin base ni tasa.
    if global_ and tipo == "Retencion":
        return (tipo, codigo), Decimal(0), numero_xml(nodo.get("Importe", ""))
    base = numero_xml(nodo.get("Base", ""))
    factor = nodo.get("TipoFactor")
    if factor == "Exento" and tipo == "Traslado":
        if "TasaOCuota" in nodo.attrib or "Importe" in nodo.attrib:
            raise HTTPException(422, "Un traslado exento no puede indicar tasa ni importe.")
        return (tipo, codigo, factor), base, Decimal(0)
    if factor not in ("Tasa", "Cuota"):
        raise HTTPException(422, "Revisa el tipo de factor del impuesto.")
    tasa = numero_xml(nodo.get("TasaOCuota", ""))
    importe = numero_xml(nodo.get("Importe", ""))
    if not global_:
        if base <= 0 or abs(base * tasa - importe) > Decimal("0.005"):
            raise HTTPException(422, "El impuesto del concepto no coincide con su base y tasa o cuota.")
        if tipo == "Retencion":
            return (tipo, codigo), Decimal(0), importe
    return (tipo, codigo, factor, tasa), base, importe


def _impuestos_globales(raiz, grupos):
    esperados = {clave: (centavos(base), centavos(importe)) for clave, (base, importe) in grupos.items()}
    declarados = {}
    for tipo, nodo, _ in _impuestos(raiz):
        clave, base, importe = _impuesto(tipo, nodo, global_=True)
        if clave in declarados:
            raise HTTPException(422, "Hay impuestos globales duplicados.")
        declarados[clave] = (base, importe)
    if declarados != esperados:
        raise HTTPException(422, "El desglose global de impuestos no coincide con los conceptos del CFDI.")
    resumen = raiz.find(CFDI + "Impuestos")
    neto = Decimal(0)
    for tipo, _, campo, signo in _IMPUESTOS:
        declarado = numero_xml(resumen.get(campo, "0")) if resumen is not None else Decimal(0)
        if declarado != sum(v[1] for clave, v in esperados.items() if clave[0] == tipo):
            raise HTTPException(422, "Los impuestos globales no coinciden con los conceptos del CFDI.")
        neto += signo * declarado
    return neto


def _validar_importes(raiz, total):
    conceptos = _unico(raiz, CFDI + "Conceptos").findall(CFDI + "Concepto")
    if not conceptos:
        raise HTTPException(422, "El XML no contiene conceptos.")
    subtotal = descuentos = Decimal(0)
    grupos = {}
    for nodo in conceptos:
        cantidad = numero_xml(nodo.get("Cantidad", ""))
        precio = numero_xml(nodo.get("ValorUnitario", ""))
        importe = numero_xml(nodo.get("Importe", ""))
        descuento = numero_xml(nodo.get("Descuento", "0"))
        if cantidad <= 0 or descuento > importe:
            raise HTTPException(422, "Cantidad o descuento inválido en un concepto del CFDI.")
        # El valor unitario puede haberse redondeado a seis decimales al timbrar.
        if abs(precio * cantidad - importe) > Decimal("0.005") + cantidad * Decimal("0.0000005"):
            raise HTTPException(422, "La cantidad y el precio unitario no corresponden al importe del concepto.")
        subtotal += importe
        descuentos += descuento
        impuestos = [_impuesto(tipo, impuesto) for tipo, impuesto, _ in _impuestos(nodo)]
        # El IEPS trasladado puede formar parte de la base del IVA.
        base_maxima = importe - descuento + sum(
            monto for clave, _, monto in impuestos if clave[:2] == ("Traslado", "003")
        )
        for clave, base, monto in impuestos:
            if clave[:2] == ("Traslado", "002") and not 0 < base <= base_maxima:
                raise HTTPException(422, "La base de IVA no corresponde al importe neto del concepto.")
            base_previa, monto_previo = grupos.get(clave, (0, 0))
            grupos[clave] = (base_previa + base, monto_previo + monto)
    subtotal, descuentos = centavos(subtotal), centavos(descuentos)
    if subtotal != numero_xml(raiz.get("SubTotal", "")) or descuentos != numero_xml(raiz.get("Descuento", "0")):
        raise HTTPException(422, "El subtotal o el descuento del CFDI no coincide con sus conceptos.")
    neto = subtotal - descuentos + _impuestos_globales(raiz, grupos)
    for local in raiz.findall(CFDI + "Complemento/{http://www.sat.gob.mx/implocal}ImpuestosLocales"):
        neto += numero_xml(local.get("TotaldeTraslados", "0")) - numero_xml(local.get("TotaldeRetenciones", "0"))
    if centavos(neto) != total:
        raise HTTPException(422, "El total del CFDI no coincide con subtotal, descuentos e impuestos.")


def leer_comprobante(contenido: bytes):
    """Controles locales de coherencia. La verificación fiscal corresponde al SAT."""
    if len(contenido) > MAX_BYTES:
        raise HTTPException(413, "El XML supera 2 MB.")
    try:
        raiz = fromstring(contenido, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (ParseError, DefusedXmlException, ValueError, LookupError, OverflowError):
        raise HTTPException(422, "No se pudo leer el XML. Selecciona el archivo original del CFDI.") from None
    if (raiz.tag != CFDI + "Comprobante" or raiz.get("Version") != "4.0"
            or raiz.get("TipoDeComprobante") != "I" or raiz.get("Moneda") != "MXN"
            or raiz.find(CFDI + "InformacionGlobal") is not None):
        raise HTTPException(422, "Selecciona un CFDI 4.0 de ingreso en MXN para una sola venta.")
    importe = raiz.get("Total", "")
    if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", importe) or Decimal(importe) <= 0:
        raise HTTPException(422, "Revisa el total del CFDI.")
    emisor = _unico(raiz, CFDI + "Emisor")
    receptor = _unico(raiz, CFDI + "Receptor")
    for persona in (emisor, receptor):
        if not RFC.fullmatch(persona.get("Rfc", "")) or not persona.get("Nombre", "").strip():
            raise HTTPException(422, "Revisa el RFC y el nombre del emisor y del receptor.")
    _validar_importes(raiz, Decimal(importe))
    timbre = _unico(_unico(raiz, CFDI + "Complemento"), TIMBRE)
    folio = timbre.get("UUID", "")
    if (not re.fullmatch(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}", folio)
            or not UUID(folio).int or timbre.get("Version") != "1.1"
            or not timbre.get("SelloSAT", "").strip() or not raiz.get("Sello", "").strip()
            or timbre.get("SelloCFD") != raiz.get("Sello")):
        raise HTTPException(422, "El timbre está incompleto o no coincide con el comprobante.")
    fecha = timbre.get("FechaTimbrado", "")
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}", fecha):
            raise ValueError
        datetime.fromisoformat(fecha)
    except ValueError:
        raise HTTPException(422, "La fecha de timbrado del CFDI no es válida.") from None
    return raiz, dict(folio=folio.upper(), emisor=emisor.get("Rfc"), receptor=receptor.get("Rfc"),
                nombre_emisor=emisor.get("Nombre"), nombre_receptor=receptor.get("Nombre"),
                fecha=fecha, total=Decimal(importe), huella=sha256(contenido).hexdigest())
