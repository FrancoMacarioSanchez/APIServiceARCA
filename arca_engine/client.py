import base64
import uuid
import xml.etree.ElementTree as ET
from decimal import Decimal
import requests
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings
from django.utils import timezone
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs7

from .models import ArcaToken

AR = "{http://ar.gov.afip.dif.FEV1/}"
ZONA_ARGENTINA = ZoneInfo("America/Argentina/Buenos_Aires")


class ErrorIncierto(RuntimeError):
    """El pedido de CAE salió pero no se pudo leer la respuesta: ARCA pudo haber emitido la factura."""

# =========================================================
# CONSTANTES
# =========================================================
WSAA_URLS = {
    "HOMOLOGACION": "https://wsaahomo.afip.gov.ar/ws/services/LoginCms",
    "PRODUCCION": "https://wsaa.afip.gov.ar/ws/services/LoginCms",
}
WSFE_URLS = {
    "HOMOLOGACION": "https://wswhomo.afip.gov.ar/wsfev1/service.asmx",
    "PRODUCCION": "https://servicios1.afip.gov.ar/wsfev1/service.asmx",
}

# =========================================================
# LECTURA DE CERTIFICADOS
# =========================================================
def _obtener_certificado():
    path = settings.ARCA_CERT_PATH
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        raise RuntimeError(f"No existe el certificado ARCA en la ruta indicada: {path}")

def _obtener_clave():
    path = settings.ARCA_KEY_PATH
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        raise RuntimeError(f"No existe la clave privada ARCA en la ruta indicada: {path}")

# =========================================================
# WSAA: AUTENTICACIÓN
# =========================================================
def crear_login_ticket(servicio="wsfe"):
    ahora = datetime.now(dt_timezone.utc)
    generacion = ahora - timedelta(minutes=10)
    expiracion = ahora + timedelta(minutes=10)
    unique_id = int(uuid.uuid4().int % 2147483647)

    root = ET.Element("loginTicketRequest", {"version": "1.0"})
    header = ET.SubElement(root, "header")
    ET.SubElement(header, "uniqueId").text = str(unique_id)
    ET.SubElement(header, "generationTime").text = generacion.isoformat()
    ET.SubElement(header, "expirationTime").text = expiracion.isoformat()
    ET.SubElement(root, "service").text = servicio

    return ET.tostring(root, encoding="UTF-8", xml_declaration=True)

def firmar_login_ticket(xml):
    certificado = x509.load_pem_x509_certificate(_obtener_certificado())
    clave = serialization.load_pem_private_key(_obtener_clave(), password=None)

    builder = (
        pkcs7.PKCS7SignatureBuilder()
        .set_data(xml)
        .add_signer(certificado, clave, hashes.SHA256())
    )
    cms = builder.sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary])
    return base64.b64encode(cms).decode("ascii")

def solicitar_token_wsaa(cms_base64, ambiente="HOMOLOGACION"):
    url = WSAA_URLS[ambiente]
    soap_body = f"""<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wsaa="http://wsaa.view.sua.dvadac.desein.afip.gov">
    <soapenv:Header/>
    <soapenv:Body><wsaa:loginCms><wsaa:in0>{cms_base64}</wsaa:in0></wsaa:loginCms></soapenv:Body>
</soapenv:Envelope>"""

    headers = {"Content-Type": "text/xml; charset=UTF-8", "SOAPAction": '"loginCms"'}
    
    response = requests.post(url, data=soap_body.encode("utf-8"), headers=headers, timeout=30)
    if response.status_code != 200:
        raise RuntimeError(f"WSAA error HTTP {response.status_code}: {response.text[:500]}")
    return response.text

def parsear_token_wsaa(xml_text):
    root = ET.fromstring(xml_text)
    
    # Función auxiliar para ignorar los namespaces de SOAP (ej: {http://...}loginCmsReturn)
    def local_name(tag):
        return tag.split("}", 1)[1] if "}" in tag else tag

    login_cms_return = None
    for elem in root.iter():
        if local_name(elem.tag) == "loginCmsReturn":
            login_cms_return = elem
            break

    if login_cms_return is None or not login_cms_return.text:
        raise RuntimeError(f"WSAA no devolvió loginCmsReturn. Respuesta: {xml_text[:500]}")

    ticket_root = ET.fromstring(login_cms_return.text)
    
    token = sign = exp_text = None
    for elem in ticket_root.iter():
        nombre = local_name(elem.tag)
        if nombre == "token":
            token = elem.text
        elif nombre == "sign":
            sign = elem.text
        elif nombre == "expirationTime":
            exp_text = elem.text

    expiracion = datetime.fromisoformat(exp_text.replace("Z", "+00:00"))
    return token, sign, expiracion

def obtener_token_wsfe():
    ambiente = settings.ARCA_AMBIENTE
    token_db = ArcaToken.objects.filter(servicio="wsfe", ambiente=ambiente).order_by("-expiracion").first()
    
    if token_db and token_db.esta_vigente():
        return token_db

    xml_ticket = crear_login_ticket()
    cms_base64 = firmar_login_ticket(xml_ticket)
    respuesta_wsaa = solicitar_token_wsaa(cms_base64, ambiente)
    token, sign, expiracion = parsear_token_wsaa(respuesta_wsaa)

    return ArcaToken.objects.create(
        servicio="wsfe",
        ambiente=ambiente,
        token=token,
        sign=sign,
        expiracion=expiracion
    )

# =========================================================
# WSFE: FACTURACIÓN
# =========================================================
def solicitar_wsfe(soap_body, soap_action):
    ambiente = settings.ARCA_AMBIENTE
    url = WSFE_URLS[ambiente]
    headers = {
        "Content-Type": "text/xml; charset=UTF-8",
        "SOAPAction": f'"{soap_action}"',
    }
    response = requests.post(url, data=soap_body.encode("utf-8"), headers=headers, timeout=30)
    if response.status_code != 200:
        raise RuntimeError(f"WSFEv1 error HTTP {response.status_code}: {response.text[:500]}")
    return response.text

def _errores(root):
    """Lista de (código, mensaje) del nodo Errors de una respuesta de WSFE."""
    return [(err.findtext(f"{AR}Code", ""), err.findtext(f"{AR}Msg", "")) for err in root.iter(f"{AR}Err")]


def obtener_ultimo_comprobante(token, cuit_emisor, punto_venta, tipo_comprobante):
    soap_body = f"""<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:ar="http://ar.gov.afip.dif.FEV1/">
   <soapenv:Body>
      <ar:FECompUltimoAutorizado>
         <ar:Auth>
            <ar:Token>{token.token}</ar:Token>
            <ar:Sign>{token.sign}</ar:Sign>
            <ar:Cuit>{cuit_emisor}</ar:Cuit>
         </ar:Auth>
         <ar:PtoVta>{punto_venta}</ar:PtoVta>
         <ar:CbteTipo>{tipo_comprobante}</ar:CbteTipo>
      </ar:FECompUltimoAutorizado>
   </soapenv:Body>
</soapenv:Envelope>"""

    respuesta = solicitar_wsfe(soap_body, "http://ar.gov.afip.dif.FEV1/FECompUltimoAutorizado")
    root = ET.fromstring(respuesta)
    # Con un CUIT sin delegación o un punto de venta inválido, ARCA devuelve el error y CbteNro 0.
    if errores := _errores(root):
        raise RuntimeError("; ".join(f"Error {c}: {m}" for c, m in errores))
    cbte_nro = root.find(".//{http://ar.gov.afip.dif.FEV1/}CbteNro")
    
    if cbte_nro is None:
        raise RuntimeError(f"WSFEv1 no devolvió CbteNro: {respuesta[:500]}")
    return int(cbte_nro.text)

def consultar_comprobante(cuit_emisor, punto_venta, tipo_comprobante, numero):
    """Datos de un comprobante ya autorizado (FECompConsultar), o None si ARCA no lo tiene."""
    token = obtener_token_wsfe()
    soap_body = f"""<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:ar="http://ar.gov.afip.dif.FEV1/">
   <soapenv:Body>
      <ar:FECompConsultar>
         <ar:Auth>
            <ar:Token>{token.token}</ar:Token>
            <ar:Sign>{token.sign}</ar:Sign>
            <ar:Cuit>{cuit_emisor}</ar:Cuit>
         </ar:Auth>
         <ar:FeCompConsReq>
            <ar:CbteTipo>{tipo_comprobante}</ar:CbteTipo>
            <ar:CbteNro>{numero}</ar:CbteNro>
            <ar:PtoVta>{punto_venta}</ar:PtoVta>
         </ar:FeCompConsReq>
      </ar:FECompConsultar>
   </soapenv:Body>
</soapenv:Envelope>"""
    respuesta = solicitar_wsfe(soap_body, "http://ar.gov.afip.dif.FEV1/FECompConsultar")
    root = ET.fromstring(respuesta)
    datos = root.find(f".//{AR}ResultGet")
    if datos is not None and datos.findtext(f"{AR}CodAutorizacion"):
        return {
            "cae": datos.findtext(f"{AR}CodAutorizacion"),
            "cae_vencimiento": datos.findtext(f"{AR}FchVto", ""),
            "fecha_comprobante": datos.findtext(f"{AR}CbteFch", ""),
            "monto_total": Decimal(datos.findtext(f"{AR}ImpTotal", "0")),
            "doc_tipo": int(datos.findtext(f"{AR}DocTipo") or 0),
            "doc_nro": int(datos.findtext(f"{AR}DocNro") or 0),
        }
    errores = _errores(root)
    if any(codigo == "602" for codigo, _ in errores):  # 602: no existen datos para lo consultado
        return None
    raise RuntimeError(f"No se pudo consultar el comprobante {numero}: {errores or respuesta[:300]}")


def emitir_factura_arca(payload, cuit_emisor, punto_venta, antes_de_enviar=None):
    """
    Recibe los datos crudos del sistema origen y se comunica con WSFE.
    Retorna un diccionario estructurado con la respuesta.

    `antes_de_enviar(numero)` se llama justo antes de pedir el CAE, para dejar guardado qué número se intentó.
    """
    token = obtener_token_wsfe()
    tipo_arca = payload.get("tipo_comprobante", 11) # Por defecto FC (11)
    
    # 1. Obtener número de comprobante
    ultimo_nro = obtener_ultimo_comprobante(token, cuit_emisor, punto_venta, tipo_arca)
    numero_nuevo = ultimo_nro + 1

    # 2. Armar XML de FECAESolicitar
    def tag(parent, name, value):
        el = ET.SubElement(parent, f"ar:{name}")
        el.text = str(value)
        return el

    envelope = ET.Element("soapenv:Envelope", {
        "xmlns:soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
        "xmlns:ar": "http://ar.gov.afip.dif.FEV1/"
    })
    body = ET.SubElement(envelope, "soapenv:Body")
    solicitud = ET.SubElement(body, "ar:FECAESolicitar")
    
    auth = ET.SubElement(solicitud, "ar:Auth")
    tag(auth, "Token", token.token)
    tag(auth, "Sign", token.sign)
    tag(auth, "Cuit", cuit_emisor)

    req = ET.SubElement(solicitud, "ar:FeCAEReq")
    cabecera = ET.SubElement(req, "ar:FeCabReq")
    tag(cabecera, "CantReg", 1)
    tag(cabecera, "PtoVta", punto_venta)
    tag(cabecera, "CbteTipo", tipo_arca)

    detalles = ET.SubElement(req, "ar:FeDetReq")
    detalle = ET.SubElement(detalles, "ar:FECAEDetRequest")
    
    # Mapeo de datos del payload
    total = f"{Decimal(str(payload.get('monto_total', 0))):.2f}"
    alicuotas = payload.get("iva") or []    # vacío en comprobantes C: el total va como neto
    importe_iva = sum((a["importe"] for a in alicuotas), Decimal("0"))
    neto = sum((a["base"] for a in alicuotas), Decimal("0")) if alicuotas else Decimal(total)
    fecha = payload.get("fecha_comprobante") or datetime.now(ZONA_ARGENTINA).date()
    fecha_cbte = fecha.strftime("%Y%m%d")
    concepto = payload.get("concepto", 1)
    
    tag(detalle, "Concepto", concepto) # 1: Productos, 2: Servicios, 3: ambos
    tag(detalle, "DocTipo", payload.get("cliente_doc_tipo", 99)) # 99: Consumidor Final
    tag(detalle, "DocNro", payload.get("cliente_doc_nro", 0))
    tag(detalle, "CbteDesde", numero_nuevo)
    tag(detalle, "CbteHasta", numero_nuevo)
    tag(detalle, "CbteFch", fecha_cbte)
    tag(detalle, "ImpTotal", total)
    tag(detalle, "ImpTotConc", "0.00")
    tag(detalle, "ImpNeto", f"{neto:.2f}")
    tag(detalle, "ImpOpEx", "0.00")
    tag(detalle, "ImpTrib", "0.00")
    tag(detalle, "ImpIVA", f"{importe_iva:.2f}")
    if concepto in (2, 3):
        # Obligatorios para servicios. Sin dato, el período es el día del comprobante.
        for nombre, campo in (("FchServDesde", "servicio_desde"), ("FchServHasta", "servicio_hasta"),
                              ("FchVtoPago", "vencimiento_pago")):
            tag(detalle, nombre, (payload.get(campo) or fecha).strftime("%Y%m%d"))
    tag(detalle, "MonId", "PES")
    tag(detalle, "MonCotiz", "1.000000")
    
    # Nuevo tag obligatorio según RG 5616 (Ej: 5 es Consumidor Final)
    tag(detalle, "CondicionIVAReceptorId", payload.get("cliente_condicion_iva", 5))

    if asociado := payload.get("asociado"):
        cbte = ET.SubElement(ET.SubElement(detalle, "ar:CbtesAsoc"), "ar:CbteAsoc")
        tag(cbte, "Tipo", asociado["tipo"])
        tag(cbte, "PtoVta", asociado["punto_venta"])
        tag(cbte, "Nro", asociado["numero"])
        tag(cbte, "Cuit", cuit_emisor)
        if asociado.get("fecha"):
            tag(cbte, "CbteFch", asociado["fecha"].strftime("%Y%m%d"))
    if alicuotas:
        contenedor = ET.SubElement(detalle, "ar:Iva")
        for a in alicuotas:
            nodo = ET.SubElement(contenedor, "ar:AlicIva")
            tag(nodo, "Id", a["id"])
            tag(nodo, "BaseImp", f"{a['base']:.2f}")
            tag(nodo, "Importe", f"{a['importe']:.2f}")

    soap_body_str = ET.tostring(envelope, encoding="utf-8", xml_declaration=True).decode("utf-8")

    # 3. Enviar petición
    if antes_de_enviar:
        antes_de_enviar(numero_nuevo)
    try:
        respuesta_xml = solicitar_wsfe(soap_body_str, "http://ar.gov.afip.dif.FEV1/FECAESolicitar")
        root = ET.fromstring(respuesta_xml)
    except Exception as e:
        raise ErrorIncierto(f"ARCA no confirmó el comprobante {numero_nuevo}: {e}") from e

    # 4. Parsear respuesta
    def extract(name):
        nodo = root.find(f".//{{http://ar.gov.afip.dif.FEV1/}}{name}")
        return nodo.text if nodo is not None else ""

    resultado = extract("Resultado")
    cae = extract("CAE")
    if resultado not in ("A", "R") and any(c in ("500", "501", "502") for c, _ in _errores(root)):
        raise ErrorIncierto(f"Error interno de ARCA al emitir el comprobante {numero_nuevo}: {_errores(root)}")
    cae_vencimiento = extract("CAEFchVto")
    
    # Capturar Errores y Observaciones de AFIP de manera segura
    errores = []
    for err in root.findall(".//{http://ar.gov.afip.dif.FEV1/}Err"):
        code_node = err.find("{http://ar.gov.afip.dif.FEV1/}Code")
        msg_node = err.find("{http://ar.gov.afip.dif.FEV1/}Msg")
        if code_node is not None and msg_node is not None:
            errores.append(f"Error {code_node.text}: {msg_node.text}")

    for obs in root.findall(".//{http://ar.gov.afip.dif.FEV1/}Obs"):
        code_node = obs.find("{http://ar.gov.afip.dif.FEV1/}Code")
        msg_node = obs.find("{http://ar.gov.afip.dif.FEV1/}Msg")
        if code_node is not None and msg_node is not None:
            errores.append(f"Obs {code_node.text}: {msg_node.text}")

    return {
        "resultado": resultado,
        "cae": cae,
        "cae_vencimiento": cae_vencimiento,
        "numero_asignado": numero_nuevo if resultado == "A" else None,
        "fecha_comprobante": fecha_cbte,
        "errores": errores,
        "xml_crudo": respuesta_xml
    }
