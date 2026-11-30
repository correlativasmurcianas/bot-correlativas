import os
import re
import io
import sys
import json
import time
import base64
import unicodedata
import requests
from bs4 import BeautifulSoup
from urllib.parse import quote, urljoin
from datetime import datetime
from PIL import Image
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

# --- 1. CONFIGURACIÓN ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()

GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

TAB_CALLEJERO = "Salzillo_Callejero"
TAB_DOCS = "Salzillo_Documentos"
TAB_PROPS = "Salzillo_Propiedades"
TAB_OBRAS = "Salzillo_Obras_Contratos"
TAB_CURSOR = "Salzillo_Cursor"
TAB_MEMORIA = "Salzillo_Memoria"

ANIO_INICIO = int(os.environ.get("SALZILLO_ANIO_INICIO", "1695") or "1695")
ANIO_FIN = 1835
MAX_DOCS_TURNO = 3
MAX_SEGUNDOS_TURNO = 200
MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]

# Grafías históricas reales del apellido + familia directa
CONSULTAS_SALZILLO = [
    ("Salzillo", "Francisco/Nicolás Salzillo"),
    ("Zarzillo", "Grafía Zarzillo"),
    ("Sarcillo", "Grafía Sarcillo"),
    ("Zarcillo", "Grafía Zarcillo"),
    ("Salcillo", "Grafía Salcillo"),
    ("Saltillo", "Grafía Saltillo"),
    ("Salsillo", "Grafía Salsillo"),
    ("Nicolas Salzillo", "Padre Nicolás Salzillo"),
    ("Juana Vallejo", "Esposa Juana Vallejo"),
    ("Salzillo Alcaraz", "Francisco Salzillo Alcaraz"),
]

# Callejero base histórico real de Murcia capital y Huerta en el siglo XVIII (Catastro de Ensenada / Planero CARM)
CALLEJERO_BASE_XVIII = [
    ["Calle de San Nicolás", "CALLE", "San Nicolás", "Calle San Nicolás", "37.9844", "-1.1353", "Planero CARM / Ensenada 1756", "Parroquia de San Nicolás"],
    ["Calle de la Acequia (San Miguel)", "CALLE", "San Miguel", "Calle San Miguel / Acequia", "37.9868", "-1.1342", "Ensenada 1756 / Casa Salzillo", "Entorno parroquia de San Miguel y taller Salzillo"],
    ["Plaza de San Agustín / San Andrés", "PLAZA", "San Andrés", "Plaza de San Agustín", "37.9862", "-1.1369", "Ensenada 1756", "Junto a Iglesia de Jesús (Moraos)"],
    ["Calle de la Trapería", "CALLE", "Santa María / San Bartolomé", "Calle Trapería", "37.9852", "-1.1292", "Planero CARM 185/4/1", "Eje comercial histórico del s. XVIII"],
    ["Calle de la Platería", "CALLE", "San Bartolomé / Santa Catalina", "Calle Platería", "37.9857", "-1.1310", "Planero CARM 185/4/1", "Gremios y talleres artísticos"],
    ["Plaza de Santa Catalina", "PLAZA", "Santa Catalina", "Plaza de Santa Catalina", "37.9847", "-1.1322", "Ensenada 1756", "Colación de Santa Catalina"],
    ["Calle de la Frenería", "CALLE", "Santa María", "Calle Frenería", "37.9838", "-1.1295", "Planero CARM", "Junto a la Catedral"],
    ["Calle de los Apóstoles", "CALLE", "Santa María", "Calle Apóstoles", "37.9835", "-1.1280", "Planero CARM", "Trasera Catedral"],
    ["Calle de San Antolín", "CALLE", "San Antolín", "Calle San Antolín", "37.9849", "-1.1384", "Ensenada 1756", "Colación de San Antolín"],
    ["Plaza de San Pedro", "PLAZA", "San Pedro", "Plaza de San Pedro", "37.9840", "-1.1329", "Ensenada 1756", "Colación de San Pedro"],
    ["Plaza de San Juan", "PLAZA", "San Juan Bautista", "Plaza de San Juan", "37.9829", "-1.1255", "Ensenada 1756", "Colación de San Juan"],
    ["Plaza de Santa Eulalia", "PLAZA", "Santa Eulalia", "Plaza de Santa Eulalia", "37.9856", "-1.1243", "Ensenada 1756", "Colación de Santa Eulalia"],
    ["Calle de San Lorenzo", "CALLE", "San Lorenzo", "Calle San Lorenzo", "37.9873", "-1.1277", "Ensenada 1756", "Colación de San Lorenzo"],
    ["Calle de San Esteban", "CALLE", "San Miguel / San Esteban", "Calle Acisclo Díaz / San Esteban", "37.9877", "-1.1318", "Ensenada 1756", "Compañía de Jesús / San Esteban"],
    ["Calle del Pilar", "CALLE", "San Antolín / San Miguel", "Calle del Pilar", "37.9862", "-1.1361", "Planero CARM", "Zona oeste intramuros"],
    ["Calle de la Vidriería", "CALLE", "San Bartolomé", "Calle Vidrieros", "37.9860", "-1.1303", "Planero CARM", "Junto a Santa Catalina"],
    ["Calle de la Cadenas / Jabonerías", "CALLE", "Santa Catalina / San Nicolás", "Calle Jabonerías", "37.9863", "-1.1328", "Planero CARM", "Intramuros"],
    ["Barrio de San Benito", "PARTIDO_HUERTA", "San Benito (El Carmen)", "Barrio del Carmen / San Benito", "37.9776", "-1.1292", "Ensenada 1756", "Huerta sur del Segura"],
    ["Partido de Churra", "PARTIDO_HUERTA", "Huerta Norte", "Churra", "38.0215", "-1.1338", "Ensenada 1756", "Acequia Mayor Churra la Nueva"],
    ["Partido de Espinardo", "PARTIDO_HUERTA", "Huerta Norte", "Espinardo", "38.0102", "-1.1508", "Ensenada 1756", "Huerta y morerales"],
    ["Partido de Aljucer", "PARTIDO_HUERTA", "Huerta Sur", "Aljucer", "37.9628", "-1.1489", "Ensenada 1756", "Huerta y regadío tradicional"],
    ["Partido de Nonduermas", "PARTIDO_HUERTA", "Huerta Oeste", "Nonduermas", "37.9690", "-1.1795", "Ensenada 1756", "Huerta y morerales"],
    ["Partido de La Ñora", "PARTIDO_HUERTA", "Huerta Oeste", "La Ñora / Los Jerónimos", "37.9885", "-1.1904", "Ensenada 1756", "Huerta tradicional"],
    ["Partido de Guadalupe", "PARTIDO_HUERTA", "Huerta Noroeste", "Guadalupe", "38.0056", "-1.1744", "Ensenada 1756", "Huerta y morerales"],
    ["Partido de Beniaján", "PARTIDO_HUERTA", "Huerta Este", "Beniaján", "37.9658", "-1.0762", "Ensenada 1756", "Cordillera Sur / Huerta"],
    ["Partido de Algezares", "PARTIDO_HUERTA", "Huerta Sur", "Algezares", "37.9472", "-1.1095", "Ensenada 1756", "Santuario y huerta"],
    ["Partido de El Palmar", "PARTIDO_HUERTA", "Campo / Huerta Sur", "El Palmar", "37.9390", "-1.1642", "Ensenada 1756", "Tierras al sur de Murcia"],
    ["Partido de Monteagudo", "PARTIDO_HUERTA", "Huerta Noreste", "Monteagudo", "38.0155", "-1.0974", "Ensenada 1756", "Huerta tradicional"],
    ["Partido de Patiño", "PARTIDO_HUERTA", "Huerta Sur", "Patiño", "37.9697", "-1.1271", "Ensenada 1756", "Huerta inmediata al sur"],
    ["Villa de Alcantarilla", "EXTERIOR_MURCIA", "Vega del Segura", "Alcantarilla", "37.9722", "-1.2134", "Ensenada 1756", "Fuera de término capital"],
]

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"])
sheets_svc = build("sheets", "v4", credentials=creds)


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _extraer_json(txt: str):
    txt = (txt or "").strip()
    try:
        d = json.loads(txt)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", txt)
        if not m:
            return None
        try:
            d = json.loads(m.group())
        except Exception:
            return None
    return d[0] if isinstance(d, list) and d else (d if isinstance(d, dict) else None)


def asegurar_hojas_salzillo():
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    definiciones = {
        TAB_CALLEJERO: ["Toponimo_XVIII", "Tipo", "Parroquia_Partido", "Equivalente_Actual", "Latitud", "Longitud", "Fuente_Historica", "Notas"],
        TAB_DOCS: ["Clave_Doc", "Anio", "Fecha_Exacta", "Signatura_Archivo", "Escribano_Notario", "Protagonista", "Categoria", "Titulo_Catalogo", "Transcripcion_Fiel", "Citas_Literales", "URL_Fuente", "URL_Drive", "Grado_Verificacion", "Fecha_Registro"],
        TAB_PROPS: ["Anio", "Fecha", "Signatura", "Comprador_Vendedor", "Tipo_Bien", "Ubicacion_Literal_XVIII", "Parroquia_Partido", "Callejero_Match", "Latitud", "Longitud", "Extension_Tahullas", "Importe_Literal", "Importe_Reales_Vellon", "Observaciones_Verificadas", "URL_Drive"],
        TAB_OBRAS: ["Anio", "Fecha", "Signatura", "Autor", "Obra_Escultura_Retablo", "Comitente_Cofradia_Templo", "Lugar", "Importe_Literal", "Importe_Reales_Vellon", "Plazos_Condiciones", "Estado_Doc", "URL_Drive"],
        TAB_CURSOR: ["Clave", "Anio_Actual", "Indice_Grafia", "Pagina_Actual", "Total_Guardados", "Actualizado"],
        TAB_MEMORIA: ["Clave_Doc", "Anio", "Signatura", "Estado", "Fecha_Registro"],
    }
    for nombre, cols in definiciones.items():
        if nombre not in existentes:
            sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]}).execute()
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1", valueInputOption="USER_ENTERED", body={"values": [cols]}).execute()

    # Sembrar Callejero Base s. XVIII si está vacío
    vals_cal = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A2:A").execute().get("values", [])
    if not vals_cal:
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A:H",
            valueInputOption="USER_ENTERED", body={"values": CALLEJERO_BASE_XVIII},
        ).execute()
        print(f"-> Callejero base s. XVIII sembrado con {len(CALLEJERO_BASE_XVIII)} topónimos reales.")


def cargar_callejero_mapa() -> list[dict]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A2:H").execute().get("values", [])
    return [
        {
            "toponimo": r[0] if len(r) > 0 else "",
            "tipo": r[1] if len(r) > 1 else "",
            "parroquia": r[2] if len(r) > 2 else "",
            "actual": r[3] if len(r) > 3 else "",
            "lat": r[4] if len(r) > 4 else "",
            "lon": r[5] if len(r) > 5 else "",
        }
        for r in rows if r and r[0]
    ]


def emparejar_con_callejero(ubicacion_txt: str, parroquia_txt: str, callejero: list[dict]) -> tuple[str, str, str]:
    busq = _limpiar(f"{ubicacion_txt} {parroquia_txt}")
    if not busq:
        return "", "", ""
    for item in callejero:
        top_l = _limpiar(item["toponimo"])
        par_l = _limpiar(item["parroquia"])
        palabras_top = [w for w in re.findall(r"[a-z]{4,}", top_l) if w not in {"calle", "plaza", "partido", "barrio", "villa"}]
        if any(w in busq for w in palabras_top):
            return item["toponimo"], item["lat"], item["lon"]
    for item in callejero:
        par_l = _limpiar(item["parroquia"])
        palabras_par = [w for w in re.findall(r"[a-z]{4,}", par_l) if w not in {"huerta", "murcia"}]
        if any(w in busq for w in palabras_par):
            return item["toponimo"], item["lat"], item["lon"]

    # Si es lugar nuevo verificable en OpenStreetMap Nominatim (Murcia)
    if ubicacion_txt and len(ubicacion_txt) >= 4 and "[ilegible]" not in ubicacion_txt.lower():
        try:
            r = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": f"{ubicacion_txt}, Murcia, España", "format": "json", "limit": 1},
                headers={"User-Agent": "CorrelativasSalzilloBot/1.0"},
                timeout=10,
            )
            if r.status_code == 200 and r.json():
                hit = r.json()[0]
                lat, lon = str(hit.get("lat", "")), str(hit.get("lon", ""))
                if lat and lon:
                    sheets_svc.spreadsheets().values().append(
                        spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A:H",
                        valueInputOption="USER_ENTERED",
                        body={"values": [[ubicacion_txt, "DETECTADO_PROTOCOLO", parroquia_txt, ubicacion_txt, lat, lon, "Protocolo CARM + OSM", "Añadido automáticamente"]]},
                    ).execute()
                    callejero.append({"toponimo": ubicacion_txt, "parroquia": parroquia_txt, "lat": lat, "lon": lon})
                    return ubicacion_txt, lat, lon
        except Exception:
            pass
    return "", "", ""


def leer_memoria_salzillo() -> set:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_MEMORIA}'!A2:A").execute().get("values", [])
    return {str(r[0]).strip() for r in rows if r and r[0]}


def guardar_memoria_salzillo(clave_doc: str, anio: int, signatura: str, estado: str):
    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID, range=f"'{TAB_MEMORIA}'!A:E",
        valueInputOption="USER_ENTERED",
        body={"values": [[clave_doc, anio, signatura, estado, datetime.now().strftime("%Y-%m-%d %H:%M")]]},
    ).execute()


def leer_cursor_salzillo() -> dict:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CURSOR}'!A2:F").execute().get("values", [])
    for idx, r in enumerate(rows):
        if r and r[0] == "SALZILLO_PRINCIPAL":
            return {
                "fila": idx + 2,
                "anio": int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else ANIO_INICIO,
                "idx_grafia": int(r[2]) if len(r) > 2 and str(r[2]).isdigit() else 0,
                "pagina": int(r[3]) if len(r) > 3 and str(r[3]).isdigit() else 1,
                "total": int(r[4]) if len(r) > 4 and str(r[4]).isdigit() else 0,
            }
    return {"fila": None, "anio": ANIO_INICIO, "idx_grafia": 0, "pagina": 1, "total": 0}


def guardar_cursor_salzillo(cur: dict):
    vals = [["SALZILLO_PRINCIPAL", cur["anio"], cur["idx_grafia"], cur["pagina"], cur["total"], datetime.now().strftime("%Y-%m-%d %H:%M")]]
    if cur.get("fila"):
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_CURSOR}'!A{cur['fila']}:F{cur['fila']}", valueInputOption="USER_ENTERED", body={"values": vals}).execute()
    else:
        sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_CURSOR}'!A:F", valueInputOption="USER_ENTERED", body={"values": vals}).execute()


def subir_a_drive(contenido_bytes: bytes, nombre_archivo: str, mime_type: str) -> str:
    if not DRIVE_UPLOAD_URL:
        return ""
    try:
        r = requests.post(
            DRIVE_UPLOAD_URL,
            json={"folderId": DRIVE_FOLDER_ID or "INVESTIGACION_SALZILLO", "fileName": nombre_archivo, "mimeType": mime_type, "fileBase64": base64.b64encode(contenido_bytes).decode("utf-8")},
            timeout=(10, 45),
        )
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            return d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else "")
    except Exception:
        pass
    return ""


def buscar_carm_salzillo(s, consulta: str, anio: int, pagina: int) -> list[dict]:
    """Busca protocolos notariales y documentos en archivo.carm.es para un año y grafía exactos."""
    out, vistos = [], set()
    q_busq = f"{consulta} {anio}"
    for filtro in ("con_imagenes", "todos"):
        try:
            r = s.get(
                "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
                params={"campo_busqueda": q_busq, "filtro_radio": filtro, "idses": "0", "pagina": str(pagina), "num_docs_pagina": "10"},
                timeout=15,
            )
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.find_all("tr"):
                celdas = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all("td") if td.get_text(strip=True)]
                if not celdas:
                    continue
                texto_fila = " | ".join(celdas)[:600]
                if str(anio) not in texto_fila:
                    continue
                m_sig = re.search(r"\b(NOT,\d+[^\s|;]*|PLANERO,[^\s|;]+|[A-Z]{2,8},\d+[^\s|;]*)", texto_fila)
                sig = m_sig.group(1) if m_sig else re.sub(r"\W+", "_", texto_fila[:40])
                clave = f"CARM:{sig}:{anio}"
                if clave in vistos:
                    continue
                vistos.add(clave)

                img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpg", re.I))
                img_url = img["src"].strip() if img else ""
                a_det = tr.find("a", href=True)
                det_url = urljoin("https://archivo.carm.es/ArchivoGeneral/", a_det["href"]) if a_det else ""

                out.append({
                    "clave_doc": clave,
                    "anio": anio,
                    "signatura": sig,
                    "titulo_catalogo": texto_fila,
                    "img_url": img_url,
                    "url_fuente": det_url or f"https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo?campo_busqueda={quote(q_busq)}",
                })
            if out:
                break
        except Exception:
            pass
    return out


def buscar_corroboracion_digitum_um(s, anio: int, consulta: str) -> str:
    """Busca transcripciones o estudios publicados en DIGITUM/Revistas UM para contrastar sin inventar."""
    snippets = []
    try:
        r = s.get(
            "https://digitum.um.es/digitum_server/api/discover/search/objects",
            params={"query": f"Salzillo {anio} {consulta}", "size": "3"},
            headers={"Accept": "application/json"},
            timeout=10,
        )
        if r.status_code == 200 and "json" in r.headers.get("content-type", "").lower():
            for obj in r.json().get("_embedded", {}).get("searchResult", {}).get("_embedded", {}).get("objects", []):
                it = obj.get("_embedded", {}).get("indexableObject", {})
                tit = it.get("name", "")
                if tit:
                    snippets.append(f"DIGITUM UM: {tit}")
    except Exception:
        pass
    return "\n".join(snippets[:3])


def analizar_documento_salzillo(doc: dict, img_bytes: bytes | None, corr_academica: str) -> dict | None:
    prompt = f"""Eres paleógrafo e historiador especialista en los protocolos notariales del siglo XVIII de Murcia (Archivo Histórico Provincial / CARM).
Analiza el documento adjunto con RIGOR HISTÓRICO ABSOLUTO PARA UN MUSEO O INSTITUCIÓN OFICIAL:

METADATOS DEL CATÁLOGO CARM:
- Año: {doc['anio']} | Signatura: {doc['signatura']}
- Ficha catálogo: {doc['titulo_catalogo']}
{f'- Referencia académica UM: {corr_academica}' if corr_academica else ''}

REGLAS INQUEBRANTABLES DE CERO INVENCIÓN:
1. PROHIBIDO INVENTAR cifras, calles, fechas, nombres ni extensiones que no consten claramente en la ficha del catálogo o en la escritura manuscrita adjunta.
2. En la escritura manuscrita del s. XVIII, si cualquier palabra, nombre de calle o cantidad en reales de vellón es dudosa o ilegible, escribe literalmente [ilegible] (NUNCA adivines!).
3. Clasifica en una de estas categorías:
   COMPRAVENTA_CASA | COMPRAVENTA_HUERTO_MORERALES | ARRENDAMIENTO | CENSO | TESTAMENTO | PARTICION_HERENCIA | CONTRATO_ESCULTURA | SUMINISTRO_SEDA | DEUDA_PODER | OTRO
4. Extrae si constan:
   - Propiedades (casas, huertos, morerales, cultivos/gusanos de seda, ubicación literal, parroquia/partido, tahúllas, importe pagado en reales de vellón).
   - Obras escultóricas / retablos encargados (obra, comitente/cofradía/templo, importe cobrado en reales de vellón, plazos).

Devuelve SOLO JSON válido:
{{
  "es_familia_salzillo": true,
  "motivo_descarte": "",
  "fecha_exacta": "DD/MM/AAAA o AAAA",
  "escribano_notario": "Nombre si consta o [ilegible]",
  "protagonista": "Nicolás Salzillo | Francisco Salzillo | Juana Vallejo | Herederos | Otro",
  "categoria": "COMPRAVENTA_CASA | ...",
  "grado_verificacion": "VERIFICADO_CATALOGO_Y_FACSIMIL | PALEOGRAFIA_PARCIAL_REVISAR | SOLO_CATALOGO_SIN_IMAGEN",
  "transcripcion_fiel": "Resumen fiel de lo legible sin inventar nada",
  "citas_literales": "Citas textuales entre « »",
  "propiedades": [
    {{
      "comprador_vendedor": "...",
      "tipo_bien": "CASA | HUERTO_MORERALES | SEDA_GUSANOS | CENSO | HERENCIA",
      "ubicacion_literal": "Nombre literal s. XVIII o [ilegible]",
      "parroquia_partido": "Parroquia o partido huertano si consta",
      "extension_tahullas": "Cifra literal o -",
      "importe_literal": "Cifra y moneda literal (ej. 1.500 reales de vellón) o [ilegible]",
      "importe_reales_num": 0,
      "observaciones": "..."
    }}
  ],
  "obras_escultoricas": [
    {{
      "autor": "Francisco Salzillo | Nicolás Salzillo",
      "obra": "Nombre de la imagen o retablo",
      "comitente": "Cofradía / Parroquia / Particular",
      "lugar": "Murcia / ...",
      "importe_literal": "Cifra literal o [ilegible]",
      "importe_reales_num": 0,
      "plazos_condiciones": "..."
    }}
  ]
}}"""

    parts = [prompt]
    if img_bytes:
        parts = [types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"), prompt]

    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=24_000))
        for mod in MODELOS_GEMINI:
            try:
                r = client.models.generate_content(
                    model=mod, contents=parts,
                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0),
                )
                d = _extraer_json(r.text)
                if d and "es_familia_salzillo" in d:
                    return d
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break

    if GROQ_API_KEY:
        try:
            content = [{"type": "text", "text": prompt}]
            model_g = "openai/gpt-oss-120b"
            if img_bytes:
                content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(img_bytes).decode("utf-8")}})
                model_g = "qwen/qwen3.8-27b"
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": model_g, "messages": [{"role": "user", "content": content}], "temperature": 0.0, "max_tokens": 1800, "response_format": {"type": "json_object"}},
                timeout=25,
            )
            if r.status_code == 200:
                d = _extraer_json(r.json()["choices"][0]["message"].get("content") or "")
                if d and "es_familia_salzillo" in d:
                    return d
        except Exception:
            pass
    return None


def main():
    inicio = time.time()
    print("==================================================")
    print("  BOT INVESTIGADOR SALZILLO (1695 -> 1835 CRONOLÓGICO)")
    print("==================================================")
    asegurar_hojas_salzillo()
    callejero = cargar_callejero_mapa()
    memoria = leer_memoria_salzillo()
    cur = leer_cursor_salzillo()
    s = cffi_requests.Session(impersonate="chrome")

    guardados_turno = 0
    while cur["anio"] <= ANIO_FIN and guardados_turno < MAX_DOCS_TURNO and (time.time() - inicio) < MAX_SEGUNDOS_TURNO:
        anio = cur["anio"]
        idx_g = cur["idx_grafia"]
        pag = cur["pagina"]

        if idx_g >= len(CONSULTAS_SALZILLO):
            cur["anio"] += 1
            cur["idx_grafia"] = 0
            cur["pagina"] = 1
            guardar_cursor_salzillo(cur)
            continue

        consulta, etiqueta = CONSULTAS_SALZILLO[idx_g]
        print(f"-> Año {anio} | Grafía [{idx_g+1}/{len(CONSULTAS_SALZILLO)}]: '{consulta}' ({etiqueta}) | Pág {pag}")
        docs = buscar_carm_salzillo(s, consulta, anio, pag)

        if not docs:
            cur["idx_grafia"] += 1
            cur["pagina"] = 1
            guardar_cursor_salzillo(cur)
            continue

        for doc in docs:
            if guardados_turno >= MAX_DOCS_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            if doc["clave_doc"] in memoria:
                continue

            img_bytes = None
            drive_url = ""
            if doc.get("img_url"):
                try:
                    ri = s.get(doc["img_url"], timeout=18)
                    if ri.status_code == 200 and len(ri.content) > 4000:
                        img_bytes = ri.content
                        nom_img = f"SALZILLO_{anio}_{re.sub(r'[^A-Za-z0-9_-]', '_', doc['signatura'])}.jpg"
                        drive_url = subir_a_drive(img_bytes, nom_img, "image/jpeg")
                except Exception:
                    pass

            corr = buscar_corroboracion_digitum_um(s, anio, consulta)
            analisis = analizar_documento_salzillo(doc, img_bytes, corr)
            if not analisis:
                continue

            if not analisis.get("es_familia_salzillo"):
                guardar_memoria_salzillo(doc["clave_doc"], anio, doc["signatura"], "DESCARTADO_AJENO")
                memoria.add(doc["clave_doc"])
                continue

            # Guardar en Salzillo_Documentos
            fecha_ex = analisis.get("fecha_exacta") or str(anio)
            grado = analisis.get("grado_verificacion") or ("VERIFICADO_CATALOGO_Y_FACSIMIL" if img_bytes else "SOLO_CATALOGO_SIN_IMAGEN")
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID, range=f"'{TAB_DOCS}'!A:N", valueInputOption="USER_ENTERED",
                body={"values": [[
                    doc["clave_doc"], anio, fecha_ex, doc["signatura"],
                    analisis.get("escribano_notario", "[ilegible]"),
                    analisis.get("protagonista", "Francisco Salzillo"),
                    analisis.get("categoria", "OTRO"),
                    doc["titulo_catalogo"][:450],
                    analisis.get("transcripcion_fiel", ""),
                    analisis.get("citas_literales", ""),
                    doc["url_fuente"], drive_url, grado,
                    datetime.now().strftime("%Y-%m-%d %H:%M"),
                ]]},
            ).execute()

            # Guardar propiedades en Salzillo_Propiedades cruzadas con Callejero
            filas_p = []
            for p in (analisis.get("propiedades") or []):
                ub = str(p.get("ubicacion_literal") or "").strip()
                par = str(p.get("parroquia_partido") or "").strip()
                match_cal, lat, lon = emparejar_con_callejero(ub, par, callejero)
                filas_p.append([
                    anio, fecha_ex, doc["signatura"], p.get("comprador_vendedor", ""),
                    p.get("tipo_bien", ""), ub, par, match_cal, lat, lon,
                    p.get("extension_tahullas", "-"), p.get("importe_literal", "[ilegible]"),
                    p.get("importe_reales_num", 0), p.get("observaciones", ""), drive_url,
                ])
            if filas_p:
                sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPS}'!A:O", valueInputOption="USER_ENTERED", body={"values": filas_p}).execute()

            # Guardar obras escultóricas en Salzillo_Obras_Contratos
            filas_o = []
            for o in (analisis.get("obras_escultoricas") or []):
                filas_o.append([
                    anio, fecha_ex, doc["signatura"], o.get("autor", "Francisco Salzillo"),
                    o.get("obra", ""), o.get("comitente", ""), o.get("lugar", "Murcia"),
                    o.get("importe_literal", "[ilegible]"), o.get("importe_reales_num", 0),
                    o.get("plazos_condiciones", ""), grado, drive_url,
                ])
            if filas_o:
                sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_OBRAS}'!A:L", valueInputOption="USER_ENTERED", body={"values": filas_o}).execute()

            guardar_memoria_salzillo(doc["clave_doc"], anio, doc["signatura"], "GUARDADO")
            memoria.add(doc["clave_doc"])
            guardados_turno += 1
            cur["total"] += 1
            print(f"   ✓ [GUARDADO #{cur['total']}] {anio} | {doc['signatura']} | {analisis.get('categoria')}")

        if len(docs) >= 10:
            cur["pagina"] += 1
        else:
            cur["idx_grafia"] += 1
            cur["pagina"] = 1
        guardar_cursor_salzillo(cur)

    print(f"\n[FIN TURNO SALZILLO] Documentos nuevos guardados hoy: {guardados_turno} | Cursor en año {cur['anio']}")


if __name__ == "__main__":
    main()
