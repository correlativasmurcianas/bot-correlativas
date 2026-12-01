import os
import re
import io
import sys
import json
import time
import base64
import hashlib
import tempfile
import subprocess
import unicodedata
import requests
import numpy as np
import cv2
from bs4 import BeautifulSoup
from urllib.parse import quote, urljoin, parse_qs, urlparse
from datetime import datetime
from PIL import Image
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

try:
    import pymupdf
except Exception:
    pymupdf = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
MODO_EJECUCION = os.environ.get("MODO_EJECUCION", "reprocesar_y_nuevos").strip() or "reprocesar_y_nuevos"

GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

TAB_CALLEJERO = "Salzillo_Callejero"
TAB_PLANOS = "Salzillo_Planos_Originales"
TAB_INDICE = "Salzillo_Indice"
TAB_DOCS = "Salzillo_Documentos"
TAB_PROPS = "Salzillo_Propiedades"
TAB_OBRAS = "Salzillo_Obras_Contratos"
TAB_CURSOR = "Salzillo_Cursor"
TAB_MEMORIA = "Salzillo_Memoria"

ANIO_MIN_SALZILLO = 1698
ANIO_MAX_SALZILLO = 1835
MAX_DOCS_TURNO = 4
MAX_FOLIOS_PDF = 30
MAX_SEGUNDOS_TURNO = 850
MODELOS_GEMINI = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
MODELO_KRAKEN_HTR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models_htr", "McCATMuS_nfd_nofix_V1.mlmodel")
MARCA_V4_TXT = "[Transcripción completa (.txt):"
MARCA_V42_TXT = "[v4.2|"
MARCA_V4_SIN_IMAGEN = "[v4: SOLO_CATALOGO_SIN_FACSIMIL_CARM]"

GLOSARIO_NOTARIAL_XVIII = """GLOSARIO NOTARIAL MURCIANO S. XVIII (NO expandir ni inventar si no se lee claro):
- Moneda: Rs vn = reales de vellón; mrs = maravedíes (34 mrs = 1 real); ducados (11 reales y 1 maravedí); doblones; pesos sencillos.
- Agrimensura huerta Murcia: tahúlla (1.118 m² aprox.), ochava (1/8 tahúlla), braza, cuarta; riego por arroba/hila/tanda de acequia mayor (Aljufía / Alquibla).
- Seda y morerales: moreral / moreras, hoja de morera (venta/arrendamiento de hoja), onza de simiente de seda, arroba/libra de seda en capullo o hilada.
- Jurídico: censo al quitar / redimible (rédito anual, normalmente al 3% tras 1705), carta de pago, dote y arras, obligación, poder, testamento nuncupativo, codicilo, linderos (levante/saliente, poniente, mediodía, norte/tramontana), colación/parroquia, partido de huerta.
- Fórmulas: dho = d[ic]ho; fha = f[ec]ha; esno = es[criba]no; vzo = v[ecin]o; Franco = Fran[cis]co; Nicasio/Nicolás; Juª = Jua[n]a; Mª = Mar[í]a; Ygª = Ig[lesi]a; Inqon = Inq[uisici]ón."""

CONSULTAS_SALZILLO = [
    ("Salzillo", "Salzillo"),
    ("Zarzillo", "Zarzillo"),
    ("Sarcillo", "Sarcillo"),
    ("Zarcillo", "Zarcillo"),
    ("Salcillo", "Salcillo"),
    ("Saltillo", "Saltillo"),
    ("Salsillo", "Salsillo"),
    ("Nicolas Salzillo", "Nicolás Salzillo"),
    ("Juana Vallejo", "Juana Vallejo"),
]

SERIES_MODERNAS_EXCLUIDAS = ("IAX,", "EDUCACION_", "DIP,", "GOB,", "JEF,", "AISS,")

CALLEJERO_BASE_XVIII = [
    ["Calle de San Nicolás", "CALLE", "San Nicolás", "Calle San Nicolás", "37.9844", "-1.1353", "Planero CARM / Ensenada 1756", "Parroquia de San Nicolás"],
    ["Calle de la Acequia (San Miguel)", "CALLE", "San Miguel", "Calle San Miguel / Acequia", "37.9868", "-1.1342", "Ensenada 1756 / Casa Salzillo", "Entorno parroquia de San Miguel y taller Salzillo"],
    ["Plaza de San Agustín / San Andrés", "PLAZA", "San Andrés", "Plaza de San Agustín", "37.9862", "-1.1369", "Ensenada 1756", "Junto a Iglesia de Jesús (Moraos)"],
    ["Calle de la Trapería", "CALLE", "Santa María / San Bartolomé", "Calle Trapería", "37.9852", "-1.1292", "Planero CARM 185/4/1", "Eje comercial histórico s. XVIII"],
    ["Calle de la Platería", "CALLE", "San Bartolomé / Santa Catalina", "Calle Platería", "37.9857", "-1.1310", "Planero CARM 185/4/1", "Gremios y talleres"],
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
    ["Calle de las Cadenas / Jabonerías", "CALLE", "Santa Catalina / San Nicolás", "Calle Jabonerías", "37.9863", "-1.1328", "Planero CARM", "Intramuros"],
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
    ["Partido de Santiago y Zaraiche", "PARTIDO_HUERTA", "Huerta Norte", "Santiago y Zaraíche", "38.0020", "-1.1260", "Ensenada 1756", "Huerta norte de Murcia"],
    ["Partido de Puente Tocinos", "PARTIDO_HUERTA", "Huerta Este", "Puente Tocinos", "37.9889", "-1.1045", "Ensenada 1756", "Huerta y morerales"],
    ["Partido de La Alberca", "PARTIDO_HUERTA", "Huerta Sur", "La Alberca", "37.9389", "-1.1398", "Ensenada 1756", "Huerta sur de Murcia"],
    ["Partido de Era Alta", "PARTIDO_HUERTA", "Huerta Oeste", "Era Alta", "37.9718", "-1.1652", "Ensenada 1756", "Huerta oeste de Murcia"],
    ["Colación de Santa María", "PARROQUIA", "Santa María (Catedral)", "Entorno Catedral / Belluga", "37.9839", "-1.1286", "Ensenada 1756", "Centro urbano histórico"],
    ["Colación de San Bartolomé", "PARROQUIA", "San Bartolomé", "Plaza San Bartolomé", "37.9854", "-1.1299", "Ensenada 1756", "Centro histórico intramuros"],
    ["Colación de San Miguel", "PARROQUIA", "San Miguel", "Plaza San Miguel", "37.9870", "-1.1346", "Ensenada 1756", "Parroquia de Francisco Salzillo"],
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


def _coord_valida_murcia(lat_s: str, lon_s: str) -> bool:
    try:
        lat, lon = float(lat_s), float(lon_s)
        return 37.70 <= lat <= 38.25 and -1.40 <= lon <= -0.85
    except Exception:
        return False


def _extraer_anio_real_carm(texto_fila: str) -> int:
    if any(pref in texto_fila.upper() for pref in SERIES_MODERNAS_EXCLUIDAS):
        return 0
    limpio = re.sub(r"\b(?:NOT|CAJ|LEG|IAX|PLANERO|DOC|EXP)[,_/ -]*\d+[^\s|;]*", " ", texto_fila, flags=re.I)
    m_f = re.search(r"\b\d{1,2}[/-]\d{1,2}[/-](169\d|17\d{2}|18[0-3]\d)\b", limpio)
    if m_f:
        return int(m_f.group(1))
    m_y = re.search(r"\b(169[89]|17\d{2}|18[0-3]\d)\b", limpio)
    return int(m_y.group(1)) if m_y else 0


def asegurar_hojas_salzillo() -> dict:
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    sheet_ids = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}
    definiciones = {
        TAB_CALLEJERO: ["Toponimo_XVIII", "Tipo", "Parroquia_Partido", "Equivalente_Actual", "Latitud", "Longitud", "Fuente_Historica", "Notas"],
        TAB_PLANOS: ["Signatura", "Titulo_Plano", "Anio", "URL_Fuente", "URL_Drive", "Toponimos_Extraidos", "Fecha_Registro"],
        TAB_INDICE: ["Clave_Doc", "Anio", "Signatura", "Grafia_Origen", "Titulo_Catalogo", "URL_Fuente", "Img_Portada", "Estado"],
        TAB_DOCS: ["Clave_Doc", "Anio", "Fecha_Exacta", "Signatura_Archivo", "Escribano_Notario", "Protagonista", "Categoria", "Titulo_Catalogo", "Transcripcion_Fiel", "Citas_Literales", "URL_Fuente", "URL_Drive", "Grado_Verificacion", "Fecha_Registro"],
        TAB_PROPS: ["Anio", "Fecha", "Signatura", "Comprador_Vendedor", "Tipo_Bien", "Ubicacion_Literal_XVIII", "Parroquia_Partido", "Callejero_Match", "Latitud", "Longitud", "Extension_Tahullas", "Importe_Literal", "Importe_Reales_Vellon", "Observaciones_Verificadas", "URL_Drive", "Precision_Geo"],
        TAB_OBRAS: ["Anio", "Fecha", "Signatura", "Autor", "Obra_Escultura_Retablo", "Comitente_Cofradia_Templo", "Lugar", "Importe_Literal", "Importe_Reales_Vellon", "Plazos_Condiciones", "Estado_Doc", "URL_Drive"],
        TAB_CURSOR: ["Clave", "Valor_1", "Valor_2", "Valor_3", "Actualizado"],
        TAB_MEMORIA: ["Clave_Doc", "Anio", "Signatura", "Estado", "Fecha_Registro"],
    }
    for nombre, cols in definiciones.items():
        if nombre not in sheet_ids:
            resp = sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]}).execute()
            sheet_ids[nombre] = resp["replies"][0]["addSheet"]["properties"]["sheetId"]
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1", valueInputOption="USER_ENTERED", body={"values": [cols]}).execute()
        elif nombre == TAB_PROPS:
            try:
                sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPS}'!P1", valueInputOption="USER_ENTERED", body={"values": [["Precision_Geo"]]}).execute()
            except Exception:
                pass

    vals_cal = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A2:A").execute().get("values", [])
    existentes_cal = {_limpiar(r[0]) for r in vals_cal if r and r[0]}
    faltan_cal = [fila for fila in CALLEJERO_BASE_XVIII if _limpiar(fila[0]) not in existentes_cal]
    if faltan_cal:
        sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A:H", valueInputOption="USER_ENTERED", body={"values": faltan_cal}).execute()
    return sheet_ids


def _borrar_filas_sheet(sheet_id: int, indices_cero_based: list[int]):
    if not indices_cero_based:
        return
    reqs = [
        {"deleteDimension": {"range": {"sheetId": sheet_id, "dimension": "ROWS", "startIndex": idx, "endIndex": idx + 1}}}
        for idx in sorted(set(indices_cero_based), reverse=True)
        if idx >= 1
    ]
    if reqs:
        sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": reqs}).execute()


def eliminar_registros_previos_doc(sheet_ids: dict, clave_doc: str, signatura: str, anio: int):
    rows_d = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_DOCS}'!A2:A").execute().get("values", [])
    idx_d = [i + 1 for i, r in enumerate(rows_d) if r and str(r[0]).strip() == str(clave_doc).strip()]
    if idx_d:
        _borrar_filas_sheet(sheet_ids[TAB_DOCS], idx_d)

    rows_p = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPS}'!A2:C").execute().get("values", [])
    idx_p = [i + 1 for i, r in enumerate(rows_p) if len(r) >= 3 and str(r[0]).strip() == str(anio) and str(r[2]).strip() == str(signatura).strip()]
    if idx_p:
        _borrar_filas_sheet(sheet_ids[TAB_PROPS], idx_p)

    rows_o = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_OBRAS}'!A2:C").execute().get("values", [])
    idx_o = [i + 1 for i, r in enumerate(rows_o) if len(r) >= 3 and str(r[0]).strip() == str(anio) and str(r[2]).strip() == str(signatura).strip()]
    if idx_o:
        _borrar_filas_sheet(sheet_ids[TAB_OBRAS], idx_o)

    if idx_d or idx_p or idx_o:
        print(f"   -> Limpiados registros previos (Docs:{len(idx_d)}, Props:{len(idx_p)}, Obras:{len(idx_o)})")


def leer_cursor_kv(clave: str, default_v1: str = "") -> tuple[int | None, str, str, str]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CURSOR}'!A2:E").execute().get("values", [])
    for idx, r in enumerate(rows):
        if r and r[0] == clave:
            return idx + 2, (r[1] if len(r) > 1 else default_v1), (r[2] if len(r) > 2 else ""), (r[3] if len(r) > 3 else "")
    return None, default_v1, "", ""


def guardar_cursor_kv(clave: str, fila: int | None, v1: str, v2: str = "", v3: str = ""):
    vals = [[clave, v1, v2, v3, datetime.now().strftime("%Y-%m-%d %H:%M")]]
    if fila:
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_CURSOR}'!A{fila}:E{fila}", valueInputOption="USER_ENTERED", body={"values": vals}).execute()
    else:
        sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_CURSOR}'!A:E", valueInputOption="USER_ENTERED", body={"values": vals}).execute()


def cargar_callejero_mapa() -> list[dict]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A2:H").execute().get("values", [])
    return [{"toponimo": r[0], "tipo": r[1] if len(r) > 1 else "", "parroquia": r[2] if len(r) > 2 else "", "actual": r[3] if len(r) > 3 else "", "lat": r[4] if len(r) > 4 else "", "lon": r[5] if len(r) > 5 else ""} for r in rows if r and r[0]]


def _geocodificar_cartociudad_ign(consulta: str) -> tuple[str, str]:
    try:
        r = requests.get(
            "https://www.cartociudad.es/geocoder/api/geocoder/candidates",
            params={"q": consulta, "poblacion_filter": "Murcia", "limit": 3},
            timeout=10,
        )
        if r.status_code == 200:
            cands = r.json()
            if isinstance(cands, list):
                for c in cands:
                    lat = str(c.get("lat") or "")
                    lon = str(c.get("lng") or c.get("lon") or "")
                    if _coord_valida_murcia(lat, lon):
                        return lat, lon
                    id_cand = c.get("id")
                    t_cand = c.get("type")
                    if id_cand and t_cand:
                        rf = requests.get(
                            "https://www.cartociudad.es/geocoder/api/geocoder/find",
                            params={"q": c.get("address") or consulta, "id": id_cand, "type": t_cand},
                            timeout=10,
                        )
                        if rf.status_code == 200:
                            fd = rf.json()
                            lat2 = str(fd.get("lat") or "")
                            lon2 = str(fd.get("lng") or fd.get("lon") or "")
                            if _coord_valida_murcia(lat2, lon2):
                                return lat2, lon2
    except Exception:
        pass
    return "", ""


def emparejar_con_callejero(ubicacion_txt: str, parroquia_txt: str, callejero: list[dict]) -> tuple[str, str, str, str]:
    """Devuelve (match_callejero, lat, lon, precision_geo)."""
    ub_clean = _limpiar(ubicacion_txt)
    par_clean = _limpiar(parroquia_txt)
    if not ub_clean and not par_clean:
        return "", "", "", "SIN_UBICAR"

    for item in callejero:
        palabras_top = [w for w in re.findall(r"[a-z]{4,}", _limpiar(item["toponimo"])) if w not in {"calle", "plaza", "partido", "barrio", "villa", "colacion"}]
        if ub_clean and any(w in ub_clean for w in palabras_top):
            prec = "CALLEJERO_VERIFICADO" if item.get("tipo") in ("CALLE", "PLAZA", "PARTIDO_HUERTA") else "APROXIMADA"
            return item["toponimo"], item["lat"], item["lon"], prec

    if ubicacion_txt and len(ubicacion_txt) >= 4 and "[ilegible]" not in ub_clean:
        lat_cc, lon_cc = _geocodificar_cartociudad_ign(ubicacion_txt)
        if lat_cc and lon_cc:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A:H", valueInputOption="USER_ENTERED",
                body={"values": [[ubicacion_txt, "CALLE", parroquia_txt, ubicacion_txt, lat_cc, lon_cc, "Protocolo + IGN CartoCiudad", "Verificado Murcia capital"]]},
            ).execute()
            callejero.append({"toponimo": ubicacion_txt, "tipo": "CALLE", "parroquia": parroquia_txt, "lat": lat_cc, "lon": lon_cc})
            return ubicacion_txt, lat_cc, lon_cc, "EXACTA"

        try:
            r = requests.get("https://nominatim.openstreetmap.org/search", params={"q": f"{ubicacion_txt}, Murcia, España", "format": "json", "limit": 1}, headers={"User-Agent": "CorrelativasSalzilloBot/1.0"}, timeout=10)
            if r.status_code == 200 and r.json():
                hit = r.json()[0]
                lat, lon = str(hit.get("lat", "")), str(hit.get("lon", ""))
                if _coord_valida_murcia(lat, lon):
                    sheets_svc.spreadsheets().values().append(
                        spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A:H", valueInputOption="USER_ENTERED",
                        body={"values": [[ubicacion_txt, "DETECTADO_PROTOCOLO", parroquia_txt, ubicacion_txt, lat, lon, "Protocolo + OSM", "Verificado en Murcia"]]},
                    ).execute()
                    callejero.append({"toponimo": ubicacion_txt, "tipo": "DETECTADO_PROTOCOLO", "parroquia": parroquia_txt, "lat": lat, "lon": lon})
                    return ubicacion_txt, lat, lon, "EXACTA"
        except Exception:
            pass

    busq = f"{ub_clean} {par_clean}"
    for item in callejero:
        palabras_par = [w for w in re.findall(r"[a-z]{4,}", _limpiar(item["parroquia"])) if w not in {"huerta", "murcia"}]
        if any(w in busq for w in palabras_par):
            return item["toponimo"], item["lat"], item["lon"], "APROXIMADA"

    return "", "", "", "SIN_UBICAR"


def subir_a_drive(contenido_bytes: bytes, nombre_archivo: str, mime_type: str) -> str:
    if not DRIVE_UPLOAD_URL or not contenido_bytes:
        return ""
    try:
        r = requests.post(
            DRIVE_UPLOAD_URL,
            json={
                "folderId": DRIVE_FOLDER_ID or "INVESTIGACION_SALZILLO",
                "fileName": nombre_archivo,
                "mimeType": mime_type,
                "fileBase64": base64.b64encode(contenido_bytes).decode("utf-8"),
            },
            timeout=(15, 110),
        )
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            return d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else "")
    except Exception:
        pass
    return ""


def descargar_pdf_desde_drive_url(url_drive: str) -> bytes:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", url_drive or "") or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", url_drive or "")
    if not m:
        return b""
    fid = m.group(1)
    try:
        r = cffi_requests.Session(impersonate="chrome").get(
            f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
            timeout=35,
        )
        if r.status_code == 200 and len(r.content) > 2500 and "text/html" not in (r.headers.get("content-type") or "").lower():
            return r.content
    except Exception:
        pass
    return b""


def _unir_imagenes_en_pdf(imgs_bytes: list[bytes], calidad: int = 82) -> bytes:
    if pymupdf is None or not imgs_bytes:
        return imgs_bytes[0] if imgs_bytes else b""
    doc = pymupdf.open()
    max_lado = 1750 if len(imgs_bytes) > 8 else 2100
    for b in imgs_bytes:
        try:
            im = Image.open(io.BytesIO(b)).convert("RGB")
            w, h = im.size
            if max(w, h) > max_lado:
                im.thumbnail((max_lado, max_lado))
                w, h = im.size
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=calidad)
            page = doc.new_page(width=w, height=h)
            page.insert_image(pymupdf.Rect(0, 0, w, h), stream=buf.getvalue())
        except Exception:
            pass
    return doc.tobytes() if len(doc) > 0 else imgs_bytes[0]


def _renderizar_pdf_a_imagenes(pdf_bytes: bytes) -> list[bytes]:
    if pymupdf is None or not pdf_bytes:
        return []
    imgs = []
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        print(f"   -> PDF con {len(doc)} página(s). Extrayendo folios...")
        for i in range(min(len(doc), MAX_FOLIOS_PDF)):
            pix = doc[i].get_pixmap(dpi=210, alpha=False)
            imgs.append(pix.tobytes("jpeg"))
    except Exception as e:
        print(f"   ⚠️ Error renderizando PDF con PyMuPDF: {e}")
    return imgs


def _url_valida_recurso(s, u: str) -> bytes | None:
    try:
        r = s.get(u, timeout=22)
        if r.status_code == 200 and len(r.content) > 2500:
            ct = (r.headers.get("content-type") or "").lower()
            if "html" not in ct or r.content.startswith(b"%PDF-"):
                return r.content
    except Exception:
        pass
    return None


def _extraer_recursos_de_html(html_text: str, base_url: str) -> tuple[list[str], list[str]]:
    pdfs, imgs = [], []

    def _add_url(raw_u: str):
        u = raw_u.replace("\\/", "/").strip().strip("\"'")
        if not u or u.startswith("data:") or u.startswith("javascript:"):
            return
        full = urljoin(base_url, u)
        if "fichero=" in full:
            try:
                qs = parse_qs(urlparse(full).query)
                for f_val in qs.get("fichero", []):
                    _add_url(f_val)
            except Exception:
                pass
        low = full.lower().split("?")[0]
        if low.endswith(".pdf"):
            if full not in pdfs:
                pdfs.append(full)
        elif low.endswith((".jpg", ".jpeg", ".png", ".tif", ".tiff")):
            if "logo" not in low and "banner" not in low and "icono" not in low and full not in imgs:
                imgs.append(full)

    for pat in (
        r'(https?://[^\s"\'<>\\]+\.(?:pdf|jpe?g|png|tiff?)(?:\?[^\s"\'<>\\]*)?)',
        r'(?:href|src|fichero|url|file|archivo)\s*[:=]\s*["\']?([^\s"\'<>]+\.(?:pdf|jpe?g|png|tiff?))',
        r'(https?://[^\s"\'<>]+mostrar_visor[^\s"\'<>]+)',
    ):
        for m in re.findall(pat, html_text, re.I):
            _add_url(m)

    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup.find_all(["a", "iframe", "frame", "embed", "object", "img"]):
        for attr in ("href", "src", "data"):
            val = tag.get(attr)
            if val:
                _add_url(val)

    return pdfs, imgs


def _sondear_folios_correlativos_carm(s, url_base: str, imgs_encontradas: list[str], vistas_hashes: set):
    limpia = url_base.split("?")[0]
    m = re.match(r"^(.*?)(\d{1,5})(\.jpe?g)$", limpia, re.I)
    if not m:
        return
    pref, num_s, ext = m.groups()
    ancho = len(num_s)
    num_ini = int(num_s)

    for delta in range(1, MAX_FOLIOS_PDF):
        sig_num = str(num_ini + delta).zfill(ancho)
        cand = f"{pref}{sig_num}{ext}"
        if cand in imgs_encontradas:
            continue
        ok = False
        try:
            rh = s.head(cand, timeout=6)
            if rh.status_code == 200 and int(rh.headers.get("content-length", "9999")) > 2500:
                ok = True
            elif rh.status_code in (403, 405, 501):
                rg = s.get(cand, timeout=10)
                if rg.status_code == 200 and len(rg.content) > 2500:
                    h = hashlib.md5(rg.content).hexdigest()
                    if h not in vistas_hashes:
                        vistas_hashes.add(h)
                        imgs_encontradas.append(cand)
                        ok = True
                        continue
        except Exception:
            pass
        if ok:
            imgs_encontradas.append(cand)
        else:
            break


def _extraer_enlace_detalle_tr(tr) -> str:
    for a in tr.find_all("a", href=True):
        h = a["href"].strip()
        if h and not h.lower().startswith("javascript:") and h != "#":
            return urljoin("https://archivo.carm.es/ArchivoGeneral/", h)
        oc = (a.get("onclick") or "")
        m_oc = re.search(r"['\"]((?:https?://|/)?[^'\"]*(?:Ver|Detalle|Archidoc|Visor|mostrar_visor|\.pdf)[^'\"]*)['\"]", oc, re.I)
        if m_oc:
            return urljoin("https://archivo.carm.es/ArchivoGeneral/", m_oc.group(1))
    return ""


def _localizar_fila_especifica_carm(s, doc: dict) -> tuple[str, str]:
    url_f = doc.get("url_fuente") or ""
    img_p = doc.get("img_url") or ""
    if url_f and "BuscarArchidocWebArchivo" not in url_f:
        return url_f, img_p

    for query in (doc.get("signatura") or "", f"{doc.get('grafia', 'Salzillo')} {doc.get('anio', '')}"):
        query = query.strip()
        if not query:
            continue
        try:
            r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params={"campo_busqueda": query, "filtro_radio": "todos", "idses": "0", "pagina": "1", "num_docs_pagina": "50"}, timeout=15)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            sig_clean = _limpiar(doc.get("signatura") or "")
            for tr in soup.find_all("tr"):
                txt_tr = _limpiar(tr.get_text(" ", strip=True))
                if sig_clean and sig_clean in txt_tr:
                    det = _extraer_enlace_detalle_tr(tr)
                    img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpe?g", re.I))
                    new_img = img["src"].strip() if img else img_p
                    if det and "BuscarArchidocWebArchivo" not in det:
                        return det, new_img
                    if new_img:
                        img_p = new_img
        except Exception:
            pass
    return "", img_p


def descargar_documento_completo_carm(s, doc: dict) -> tuple[bytes | None, str, str, list[bytes], str, str]:
    doc_url, img_portada = _localizar_fila_especifica_carm(s, doc)
    pdf_urls, img_urls = [], []

    for u_in in (doc_url, img_portada):
        if u_in and "fichero=" in u_in:
            qs = parse_qs(urlparse(u_in).query)
            for fv in qs.get("fichero", []):
                if fv.lower().endswith(".pdf") and fv not in pdf_urls:
                    pdf_urls.append(fv)
                elif fv.lower().endswith((".jpg", ".jpeg", ".png")) and fv not in img_urls:
                    img_urls.append(fv)

    if doc_url and not doc_url.lower().startswith("javascript:") and "BuscarArchidocWebArchivo" not in doc_url:
        try:
            r = s.get(doc_url, timeout=18)
            if r.status_code == 200:
                ct = (r.headers.get("content-type") or "").lower()
                if "pdf" in ct or r.content.startswith(b"%PDF-"):
                    imgs = _renderizar_pdf_a_imagenes(r.content)
                    return r.content, "pdf", "application/pdf", imgs, doc_url, img_portada
                p1, i1 = _extraer_recursos_de_html(r.text, doc_url)
                for u in p1:
                    if u not in pdf_urls: pdf_urls.append(u)
                for u in i1:
                    if u not in img_urls: img_urls.append(u)

                soup = BeautifulSoup(r.text, "html.parser")
                sub_links = [urljoin(doc_url, fr["src"]) for fr in soup.find_all(["iframe", "frame"]) if fr.get("src")]
                for a in soup.find_all("a", href=True):
                    if any(k in a["href"].lower() for k in ("visor", "pdf", "archidoc", "imagen", "fichero")):
                        sub_links.append(urljoin(doc_url, a["href"]))
                for u_sub in sub_links[:6]:
                    try:
                        rs = s.get(u_sub, timeout=12)
                        if rs.status_code == 200:
                            if "pdf" in (rs.headers.get("content-type") or "").lower() or rs.content.startswith(b"%PDF-"):
                                imgs = _renderizar_pdf_a_imagenes(rs.content)
                                return rs.content, "pdf", "application/pdf", imgs, doc_url, img_portada
                            p2, i2 = _extraer_recursos_de_html(rs.text, u_sub)
                            for u in p2:
                                if u not in pdf_urls: pdf_urls.append(u)
                            for u in i2:
                                if u not in img_urls: img_urls.append(u)
                    except Exception:
                        pass
        except Exception:
            pass

    for u_pdf in pdf_urls:
        pdf_bytes = _url_valida_recurso(s, u_pdf)
        if pdf_bytes and pdf_bytes.startswith(b"%PDF-"):
            imgs = _renderizar_pdf_a_imagenes(pdf_bytes)
            if imgs:
                return pdf_bytes, "pdf", "application/pdf", imgs, doc_url or doc.get("url_fuente", ""), img_portada

    if img_portada and img_portada not in img_urls:
        img_urls.insert(0, img_portada)

    paginas_bytes, vistas_hashes = [], set()
    if img_urls:
        primer_contenido = _url_valida_recurso(s, img_urls[0])
        if primer_contenido:
            vistas_hashes.add(hashlib.md5(primer_contenido).hexdigest())
            paginas_bytes.append(primer_contenido)
        if len(img_urls) == 1:
            _sondear_folios_correlativos_carm(s, img_urls[0], img_urls, vistas_hashes)

    for u in img_urls[1:MAX_FOLIOS_PDF]:
        b = _url_valida_recurso(s, u)
        if b:
            h = hashlib.md5(b).hexdigest()
            if h not in vistas_hashes:
                vistas_hashes.add(h)
                paginas_bytes.append(b)

    final_url = doc_url or doc.get("url_fuente", "")
    if not paginas_bytes:
        return None, "", "", [], final_url, img_portada
    if len(paginas_bytes) == 1 or pymupdf is None:
        return paginas_bytes[0], "jpg", "image/jpeg", paginas_bytes, final_url, img_portada
    return _unir_imagenes_en_pdf(paginas_bytes), "pdf", "application/pdf", paginas_bytes, final_url, img_portada


def _parsear_filas_carm(html_text: str, grafia: str, filtro_anio: int = 0) -> list[dict]:
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    for tr in soup.find_all("tr"):
        celdas = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all("td") if td.get_text(strip=True)]
        if not celdas:
            continue
        txt = " | ".join(celdas)[:600]
        anio = _extraer_anio_real_carm(txt)
        if anio == 0 or anio < ANIO_MIN_SALZILLO or anio > ANIO_MAX_SALZILLO:
            continue
        if filtro_anio and anio != filtro_anio:
            continue
        m_sig = re.search(r"\b(NOT,\d+[^\s|;]*|CAJ,\d+[^\s|;]*|LEG,\d+[^\s|;]*|PLANERO,[^\s|;]+|[A-Z]{2,8},\d+[^\s|;]*)", txt)
        sig = m_sig.group(1) if m_sig else re.sub(r"\W+", "_", txt[:38])
        img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpe?g", re.I))
        det_url = _extraer_enlace_detalle_tr(tr)
        out.append({
            "clave_doc": f"CARM:{sig}:{anio}",
            "anio": anio,
            "signatura": sig,
            "grafia": grafia,
            "titulo_catalogo": txt,
            "url_fuente": det_url or f"https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo?campo_busqueda={quote(grafia)}",
            "img_url": img["src"].strip() if img else "",
        })
    return out


# ==============================================================================
# 2) PALEOGRAFÍA AVANZADA: DOBLE FOLIO + OPENCV CLAHE + KRAKEN HTR + GLOSARIO XVIII
# ==============================================================================

def dividir_si_doble_folio(img_bytes: bytes) -> list[tuple[str, bytes]]:
    """Si la fotografía es un pliego doble apaisado (recto+verso), lo parte en 2 mitades con 4% de solape."""
    try:
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return [("folio único", img_bytes)]
        h, w = img.shape[:2]
        if w > int(h * 1.18):
            corte_izq = int(w * 0.52)
            corte_der = int(w * 0.48)
            ok1, e1 = cv2.imencode(".jpg", img[:, :corte_izq], [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            ok2, e2 = cv2.imencode(".jpg", img[:, corte_der:], [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            if ok1 and ok2:
                return [("mitad izquierda", e1.tobytes()), ("mitad derecha", e2.tobytes())]
    except Exception:
        pass
    return [("folio único", img_bytes)]


def mejorar_imagen_paleografica(img_bytes: bytes) -> bytes:
    try:
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return img_bytes
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (35, 35))
        fondo = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
        norm = cv2.divide(gray, fondo, scale=255)
        clahe = cv2.createCLAHE(clipLimit=2.3, tileGridSize=(8, 8))
        mejorada = clahe.apply(norm)
        ok, enc = cv2.imencode(".jpg", mejorada, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        return enc.tobytes() if ok else img_bytes
    except Exception:
        return img_bytes


def ejecutar_kraken_htr(img_mejorada_bytes: bytes) -> str:
    if not os.path.exists(MODELO_KRAKEN_HTR):
        return ""
    tmp_dir = tempfile.mkdtemp(prefix="htr_")
    in_path = os.path.join(tmp_dir, "page.jpg")
    out_path = os.path.join(tmp_dir, "page.txt")
    try:
        with open(in_path, "wb") as f:
            f.write(img_mejorada_bytes)
        for cmd in (
            ["kraken", "-d", "cpu", "-i", in_path, out_path, "segment", "-bl", "ocr", "-m", MODELO_KRAKEN_HTR],
            ["kraken", "-i", in_path, out_path, "segment", "-bl", "ocr", "-m", MODELO_KRAKEN_HTR],
        ):
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=110)
                if res.returncode == 0 and os.path.exists(out_path):
                    with open(out_path, "r", encoding="utf-8", errors="ignore") as fout:
                        txt = fout.read().strip()
                        if txt:
                            return txt[:4500]
            except Exception:
                continue
    finally:
        for p in (in_path, out_path):
            try:
                if os.path.exists(p): os.remove(p)
            except Exception: pass
        try: os.rmdir(tmp_dir)
        except Exception: pass
    return ""


def _llamar_ia_texto_o_vision(prompt: str, partes_binarias: list[bytes], json_mode: bool = False, preferir_groq: bool = False) -> str:
    def _post_openrouter() -> str:
        if not OPENROUTER_API_KEY:
            return ""
        modelos_or = (
            ["qwen/qwen2.5-vl-72b-instruct:free", "nvidia/nemotron-3.5-super-vl:free", "openrouter/free"]
            if partes_binarias else ["openrouter/free"]
        )
        for mod_or in modelos_or:
            try:
                content = [{"type": "text", "text": prompt}]
                for b in partes_binarias[:3]:
                    content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode("utf-8")}})
                r = cffi_requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"},
                    json={"model": mod_or, "messages": [{"role": "user", "content": content}], "temperature": 0.0, "max_tokens": 2500},
                    timeout=35,
                )
                if r.status_code == 200:
                    txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                    if txt:
                        return txt
            except Exception:
                continue
        return ""

    def _post_groq() -> str:
        if not GROQ_API_KEY:
            return ""
        try:
            content = [{"type": "text", "text": prompt}]
            model_g = "openai/gpt-oss-120b"
            if partes_binarias:
                for b in partes_binarias[:2]:
                    content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode("utf-8")}})
                model_g = "qwen/qwen3.8-27b"
            payload = {"model": model_g, "messages": [{"role": "user", "content": content}], "temperature": 0.0, "max_tokens": 2400}
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json=payload,
                timeout=35,
            )
            if r.status_code == 200:
                return (r.json()["choices"][0]["message"].get("content") or "").strip()
        except Exception:
            pass
        return ""

    if preferir_groq:
        out = _post_groq()
        if out:
            return out

    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=35_000))
        for mod in MODELOS_GEMINI:
            try:
                parts = [types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in partes_binarias[:4]] + [prompt]
                cfg = types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0) if json_mode else types.GenerateContentConfig(temperature=0.0)
                r = client.models.generate_content(model=mod, contents=parts, config=cfg)
                if r.text and r.text.strip():
                    return r.text.strip()
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break

    if not preferir_groq:
        out = _post_groq()
        if out:
            return out

    return _post_openrouter()


def _llamar_ia_json(prompt: str, partes_binarias: list, preferir_groq: bool = False) -> dict | None:
    txt = _llamar_ia_texto_o_vision(prompt, partes_binarias, json_mode=True, preferir_groq=preferir_groq)
    return _extraer_json(txt)


def descifrar_todas_las_paginas(doc: dict, imgs_raw: list[bytes]) -> tuple[str, list[bytes]]:
    if not imgs_raw:
        return "", []

    transcripciones_paginas = []
    imgs_mejoradas_muestra = []

    for idx, img_pagina in enumerate(imgs_raw, start=1):
        sub_folios = dividir_si_doble_folio(img_pagina)
        for etq_sub, img_orig in sub_folios:
            img_limpia = mejorar_imagen_paleografica(img_orig)
            if len(imgs_mejoradas_muestra) < 4:
                imgs_mejoradas_muestra.append(img_orig)
                imgs_mejoradas_muestra.append(img_limpia)

            htr_kraken = ejecutar_kraken_htr(img_limpia)
            prompt_folio = f"""Eres paleógrafo experto en escritura notarial castellana del siglo XVIII (Murcia).
Descifra íntegramente este FOLIO {idx}/{len(imgs_raw)} ({etq_sub}) — Signatura: {doc['signatura']}, Año: {doc['anio']}.
Se adjuntan: (1) fotografía original y (2) versión contrastada CLAHE sin transparencia del reverso.
{GLOSARIO_NOTARIAL_XVIII}
{f'Lectura automática de líneas (Kraken HTR, úsala como apoyo de estructura y corrige errores):{chr(10)}{htr_kraken}' if htr_kraken else ''}

INSTRUCCIONES ESTRICTAS:
- Lee línea por línea de arriba abajo, incluyendo encabezados (Sello Quarto, año, folio), notas marginales y columnas contables (reales de vellón / maravedíes).
- PROHIBIDO inventar palabras, calles o cantidades. Si una palabra es dudosa o borrosa escribe literalmente [ilegible].
Devuelve primero la TRANSCRIPCIÓN PALEOGÁFICA FIEL y al final un breve RESUMEN DE DATOS CLAVE DEL FOLIO."""

            lectura = _llamar_ia_texto_o_vision(prompt_folio, [img_orig, img_limpia], json_mode=False, preferir_groq=False)
            if not lectura and htr_kraken:
                lectura = f"[Solo HTR Kraken]:\n{htr_kraken}"
            transcripciones_paginas.append(f"================ FOLIO {idx}/{len(imgs_raw)} ({etq_sub}) ================\n{lectura or '[Sin lectura]'}")
            print(f"   -> Folio {idx}/{len(imgs_raw)} ({etq_sub}) descifrado ({len(lectura)} chars | Kraken: {'sí' if htr_kraken else 'no'}).")

    return "\n\n".join(transcripciones_paginas), imgs_mejoradas_muestra


def buscar_planos_historicos_murcia(s):
    if sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_PLANOS}'!A2:A").execute().get("values", []):
        return
    print("-> [FASE 0] Buscando planos históricos originales de Murcia en CARM...")
    vistos, guardados = set(), 0
    for q in ("PLANERO Murcia plano", "plano ciudad Murcia", "plano Murcia callejero"):
        if guardados >= 4:
            break
        try:
            r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params={"campo_busqueda": q, "filtro_radio": "con_imagenes", "idses": "0", "pagina": "1", "num_docs_pagina": "12"}, timeout=15)
            if r.status_code != 200:
                continue
            for tr in BeautifulSoup(r.text, "html.parser").find_all("tr"):
                if guardados >= 4:
                    break
                celdas = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all("td") if td.get_text(strip=True)]
                if not celdas:
                    continue
                txt = " | ".join(celdas)[:400]
                if "murcia" not in txt.lower() or not any(k in txt.lower() for k in ("plano", "planero", "calle", "huerta")):
                    continue
                m_sig = re.search(r"\b(PLANERO,[^\s|;]+|[A-Z]{2,8},\d+[^\s|;]*)", txt)
                sig = m_sig.group(1) if m_sig else txt[:30]
                if sig in vistos:
                    continue
                vistos.add(sig)
                img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpe?g", re.I))
                doc_pl = {"signatura": sig, "grafia": "PLANERO", "anio": "", "url_fuente": _extraer_enlace_detalle_tr(tr), "img_url": img["src"].strip() if img else ""}
                contenido, ext, mime, _, _, _ = descargar_documento_completo_carm(s, doc_pl)
                drive_url = subir_a_drive(contenido, f"PLANO_MURCIA_{re.sub(r'[^A-Za-z0-9_-]', '_', sig)}.{ext}", mime) if contenido else ""
                m_y = re.search(r"\b(17\d{2}|18\d{2})\b", txt)
                sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_PLANOS}'!A:G", valueInputOption="USER_ENTERED", body={"values": [[sig, txt[:220], m_y.group(1) if m_y else "s. XVIII-XIX", "", drive_url, "Plano archivado", datetime.now().strftime("%Y-%m-%d %H:%M")]]}).execute()
                guardados += 1
        except Exception:
            pass


def _leer_indice_dict() -> tuple[list[dict], set]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!A2:H").execute().get("values", [])
    lista, claves = [], set()
    for idx, r in enumerate(rows):
        if not r or not r[0]:
            continue
        claves.add(str(r[0]).strip())
        lista.append({
            "fila": idx + 2, "clave_doc": r[0],
            "anio": int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else 9999,
            "signatura": r[2] if len(r) > 2 else "", "grafia": r[3] if len(r) > 3 else "",
            "titulo_catalogo": r[4] if len(r) > 4 else "", "url_fuente": r[5] if len(r) > 5 else "",
            "img_url": r[6] if len(r) > 6 else "", "estado": r[7] if len(r) > 7 else "PENDIENTE",
        })
    return lista, claves


def _leer_docs_completitud_map() -> dict:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_DOCS}'!A2:N").execute().get("values", [])
    mapa = {}
    for r in rows:
        if not r or not r[0]:
            continue
        clave = str(r[0]).strip()
        trans = str(r[8] if len(r) > 8 else "")
        drive_u = str(r[11] if len(r) > 11 else "").strip()
        es_v42 = (MARCA_V42_TXT in trans) or (MARCA_V4_SIN_IMAGEN in trans)
        mapa[clave] = {"completo_v42": es_v42, "drive_url": drive_u}
    return mapa


def ampliar_indice_exhaustivo(s, inicio: float):
    _, claves_ya = _leer_indice_dict()
    nuevos = []

    # Pasada rápida prioritaria SOLO con imágenes digitalizadas (evita atascarse en 0 pág(s))
    f_ci, idx_ci_s, _, done_ci = leer_cursor_kv("INDICE_CON_IMAGENES", "0")
    if done_ci != "COMPLETADO":
        idx_ci = int(idx_ci_s) if str(idx_ci_s).isdigit() else 0
        while idx_ci < len(CONSULTAS_SALZILLO) and (time.time() - inicio) < 95:
            grafia, _ = CONSULTAS_SALZILLO[idx_ci]
            for pag in range(1, 15):
                try:
                    r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params={"campo_busqueda": grafia, "filtro_radio": "con_imagenes", "idses": "0", "pagina": str(pag), "num_docs_pagina": "50"}, timeout=15)
                    if r.status_code != 200:
                        break
                    filas_tr = BeautifulSoup(r.text, "html.parser").find_all("tr")
                    lote = _parsear_filas_carm(r.text, grafia)
                    for d in lote:
                        if d["clave_doc"] not in claves_ya:
                            claves_ya.add(d["clave_doc"])
                            nuevos.append(d)
                    if len(filas_tr) < 10:
                        break
                except Exception:
                    break
            idx_ci += 1
        guardar_cursor_kv("INDICE_CON_IMAGENES", f_ci, str(idx_ci), "", "COMPLETADO" if idx_ci >= len(CONSULTAS_SALZILLO) else "EN_CURSO")

    f_cg, idx_g_s, pag_s, done_g = leer_cursor_kv("INDICE_GRAFIAS", "0")
    if done_g != "COMPLETADO":
        idx_g = int(idx_g_s) if str(idx_g_s).isdigit() else 0
        pag = int(pag_s) if str(pag_s).isdigit() else 1
        while idx_g < len(CONSULTAS_SALZILLO) and (time.time() - inicio) < 120:
            grafia, _ = CONSULTAS_SALZILLO[idx_g]
            while pag <= 45 and (time.time() - inicio) < 120:
                try:
                    r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params={"campo_busqueda": grafia, "filtro_radio": "todos", "idses": "0", "pagina": str(pag), "num_docs_pagina": "50"}, timeout=15)
                    if r.status_code != 200:
                        break
                    filas_tr = BeautifulSoup(r.text, "html.parser").find_all("tr")
                    lote = _parsear_filas_carm(r.text, grafia)
                    for d in lote:
                        if d["clave_doc"] not in claves_ya:
                            claves_ya.add(d["clave_doc"])
                            nuevos.append(d)
                    if len(filas_tr) < 10:
                        break
                    pag += 1
                except Exception:
                    break
            else:
                guardar_cursor_kv("INDICE_GRAFIAS", f_cg, str(idx_g), str(pag), "EN_CURSO")
                break
            idx_g += 1
            pag = 1
        guardar_cursor_kv("INDICE_GRAFIAS", f_cg, str(idx_g), str(pag), "COMPLETADO" if idx_g >= len(CONSULTAS_SALZILLO) else "EN_CURSO")

    f_ca, anio_s, _, done_a = leer_cursor_kv("BARRIDO_ANUAL", str(ANIO_MIN_SALZILLO))
    if done_a != "COMPLETADO" and (time.time() - inicio) < 150:
        anio_c = int(anio_s) if str(anio_s).isdigit() else ANIO_MIN_SALZILLO
        anios_este_turno = 0
        while anio_c <= ANIO_MAX_SALZILLO and anios_este_turno < 12 and (time.time() - inicio) < 150:
            for grafia in ("Salzillo", "Zarzillo", "Sarcillo", "Juana Vallejo"):
                try:
                    r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params={"campo_busqueda": f"{grafia} {anio_c}", "filtro_radio": "con_imagenes", "idses": "0", "pagina": "1", "num_docs_pagina": "50"}, timeout=12)
                    if r.status_code == 200:
                        for d in _parsear_filas_carm(r.text, grafia, filtro_anio=anio_c):
                            if d["clave_doc"] not in claves_ya:
                                claves_ya.add(d["clave_doc"])
                                nuevos.append(d)
                except Exception:
                    pass
            anio_c += 1
            anios_este_turno += 1
        guardar_cursor_kv("BARRIDO_ANUAL", f_ca, str(anio_c), "", "COMPLETADO" if anio_c > ANIO_MAX_SALZILLO else "EN_CURSO")

    if nuevos:
        nuevos.sort(key=lambda x: (0 if x["img_url"] else 1, x["anio"], x["signatura"]))
        vals = [[d["clave_doc"], d["anio"], d["signatura"], d["grafia"], d["titulo_catalogo"], d["url_fuente"], d["img_url"], "PENDIENTE"] for d in nuevos]
        for i in range(0, len(vals), 50):
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!A:H", valueInputOption="USER_ENTERED", body={"values": vals[i:i+50]}).execute()
        print(f"   ✓ Añadidos {len(nuevos)} nuevos documentos históricos (1698-1835) al índice.")


def analizar_y_verificar_documento(doc: dict, transcripcion_completa: str, imgs_muestra: list[bytes], total_paginas: int, corr_academica: str) -> dict | None:
    prompt_p1 = f"""Eres paleógrafo e historiador del s. XVIII de Murcia. Extrae datos estructurados con RIGOR DE MUSEO (cero invención):
Signatura: {doc['signatura']} | Año: {doc['anio']} | Páginas leídas: {total_paginas}
Ficha catálogo CARM: {doc['titulo_catalogo']}
{f'Referencias académicas (DIGITUM UM / Revistas UM / Dialnet):{chr(10)}{corr_academica}' if corr_academica else ''}
{GLOSARIO_NOTARIAL_XVIII}

TRANSCRIPCIÓN PALEOGÁFICA COMPLETA DE TODOS LOS FOLIOS:
{transcripcion_completa[:28000] if transcripcion_completa else '[Sin facsímil, solo ficha de catálogo]'}

REGLAS: PROHIBIDO inventar cifras, calles o nombres que no aparezcan en los folios transcritos o en la ficha CARM. Si un dato no se lee claro, escribe literalmente [ilegible].
Si el documento no pertenece a la familia de Nicolás/Francisco Salzillo o Juana Vallejo, pon "es_familia_salzillo": false.
Devuelve SOLO JSON:
{{
  "es_familia_salzillo": true,
  "fecha_exacta": "DD/MM/AAAA o AAAA",
  "escribano_notario": "...",
  "protagonista": "Nicolás Salzillo | Francisco Salzillo | Juana Vallejo | Herederos | Otro",
  "categoria": "COMPRAVENTA_CASA | COMPRAVENTA_HUERTO_MORERALES | ARRENDAMIENTO | CENSO | TESTAMENTO | PARTICION_HERENCIA | CONTRATO_ESCULTURA | SUMINISTRO_SEDA | DEUDA_PODER | OTRO",
  "grado_verificacion": "VERIFICADO_CATALOGO_Y_FACSIMIL | PALEOGRAFIA_PARCIAL_REVISAR | SOLO_CATALOGO_SIN_IMAGEN",
  "transcripcion_fiel": "Síntesis fiel y completa del contenido de todos los folios...",
  "citas_literales": "«...»",
  "propiedades": [{{"comprador_vendedor":"","tipo_bien":"CASA|HUERTO_MORERALES|SEDA_GUSANOS|CENSO|HERENCIA","ubicacion_literal":"","parroquia_partido":"","extension_tahullas":"-","importe_literal":"[ilegible]","importe_reales_num":0,"observaciones":""}}],
  "obras_escultoricas": [{{"autor":"Francisco Salzillo|Nicolás Salzillo","obra":"","comitente":"","lugar":"Murcia","importe_literal":"[ilegible]","importe_reales_num":0,"plazos_condiciones":""}}]
}}"""

    d1 = _llamar_ia_json(prompt_p1, imgs_muestra[:4], preferir_groq=False)
    if not d1 or not d1.get("es_familia_salzillo"):
        return d1

    prompt_v2 = f"""Eres el Verificador Supremo Anti-Invención. Coteja este JSON contra la transcripción paleográfica y los metadatos CARM:
FICHA CARM: {doc['titulo_catalogo']} | Año: {doc['anio']} | Folios analizados: {total_paginas}
TRANSCRIPCIÓN: {transcripcion_completa[:12000]}
JSON: {json.dumps(d1, ensure_ascii=False)[:4000]}
Si NO hubo folios ni evidencia textual para una cifra o calle, pon [ilegible] y 0 en importe_reales_num. Devuelve el JSON validado."""

    d2 = _llamar_ia_json(prompt_v2, [], preferir_groq=True)
    return d2 if (d2 and "es_familia_salzillo" in d2) else d1


def buscar_corroboracion_academica(s, anio: int) -> str:
    hallazgos = []
    try:
        r = s.get("https://digitum.um.es/digitum_server/api/discover/search/objects", params={"query": f"Salzillo {anio}", "size": "3"}, headers={"Accept": "application/json"}, timeout=10)
        if r.status_code == 200 and "json" in r.headers.get("content-type", "").lower():
            for obj in r.json().get("_embedded", {}).get("searchResult", {}).get("_embedded", {}).get("objects", []):
                nom = obj.get("_embedded", {}).get("indexableObject", {}).get("name", "")
                if nom:
                    hallazgos.append(f"DIGITUM: {nom}")
    except Exception:
        pass
    try:
        r2 = s.get("https://revistas.um.es/imafronte/search/search", params={"query": f"Salzillo {anio}"}, timeout=8)
        if r2.status_code == 200:
            for a in BeautifulSoup(r2.text, "html.parser").find_all("a", href=re.compile(r"/article/view/\d+", re.I))[:2]:
                t = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
                if t:
                    hallazgos.append(f"Imafronte UM: {t}")
    except Exception:
        pass
    return "\n".join(hallazgos)[:600]


def main():
    inicio = time.time()
    print("==========================================================")
    print("  BOT INVESTIGADOR SALZILLO v4.2 (DOBLE FOLIO + CARTOCIUDAD + DRIVE)")
    print(f"  Modo: {MODO_EJECUCION} | Kraken HTR: {os.path.exists(MODELO_KRAKEN_HTR)}")
    print("==========================================================")
    sheet_ids = asegurar_hojas_salzillo()
    callejero = cargar_callejero_mapa()
    s = cffi_requests.Session(impersonate="chrome")

    if MODO_EJECUCION not in ("solo_reprocesar_incompletos", "reanalizar_drive"):
        buscar_planos_historicos_murcia(s)
        ampliar_indice_exhaustivo(s, inicio)

    indice, _ = _leer_indice_dict()
    docs_map = _leer_docs_completitud_map()

    incompletos_previos = []
    for d in indice:
        if not (ANIO_MIN_SALZILLO <= d["anio"] <= ANIO_MAX_SALZILLO):
            continue
        if d["estado"] == "GUARDADO":
            info_d = docs_map.get(d["clave_doc"])
            if MODO_EJECUCION in ("forzar_todos_guardados", "reanalizar_drive") or not info_d or not info_d["completo_v42"]:
                d["_es_reproceso"] = True
                d["_drive_url_prev"] = (info_d or {}).get("drive_url", "")
                incompletos_previos.append(d)

    nuevos_pendientes = [
        dict(d, _es_reproceso=False, _drive_url_prev="")
        for d in indice
        if d["estado"] in ("PENDIENTE", "ERROR_IA_REINTENTAR") and ANIO_MIN_SALZILLO <= d["anio"] <= ANIO_MAX_SALZILLO
    ]

    # Priorizar SIEMPRE los que tienen imagen digitalizada en CARM (img_url != "") antes que los de 0 pág(s)
    incompletos_previos.sort(key=lambda x: (0 if (x.get("_drive_url_prev") or x["img_url"]) else 1, x["anio"], x["signatura"]))
    nuevos_pendientes.sort(key=lambda x: (0 if x["img_url"] else 1, x["anio"], x["signatura"]))

    if MODO_EJECUCION in ("solo_reprocesar_incompletos", "forzar_todos_guardados", "reanalizar_drive"):
        cola = incompletos_previos
    elif MODO_EJECUCION == "solo_nuevos":
        cola = nuevos_pendientes
    else:
        cola = incompletos_previos + nuevos_pendientes

    print(f"-> Reproceso/Drive pendientes: {len(incompletos_previos)} | Nuevos pendientes: {len(nuevos_pendientes)} | Total índice: {len(indice)}")

    guardados = 0
    for doc in cola:
        if guardados >= MAX_DOCS_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break

        etiqueta = "REANALIZANDO DRIVE" if (doc.get("_es_reproceso") and doc.get("_drive_url_prev")) else ("REPROCESANDO" if doc.get("_es_reproceso") else "PROCESANDO NUEVO")
        print(f"\n-> [{etiqueta}] [{doc['anio']}] {doc['signatura']} ({doc['grafia']})...")

        contenido, ext, mime, imgs_raw, url_resuelta, img_resuelta = None, "", "", [], "", ""
        drive_url = doc.get("_drive_url_prev") or ""

        if drive_url and MODO_EJECUCION in ("reanalizar_drive", "reprocesar_y_nuevos", "solo_reprocesar_incompletos"):
            b_dr = descargar_pdf_desde_drive_url(drive_url)
            if b_dr:
                if b_dr.startswith(b"%PDF-"):
                    contenido, ext, mime = b_dr, "pdf", "application/pdf"
                    imgs_raw = _renderizar_pdf_a_imagenes(b_dr)
                else:
                    contenido, ext, mime = b_dr, "jpg", "image/jpeg"
                    imgs_raw = [b_dr]
                print(f"   ✓ Releído directamente desde Drive ({len(imgs_raw)} pág/s)")

        if not imgs_raw:
            contenido, ext, mime, imgs_raw, url_resuelta, img_resuelta = descargar_documento_completo_carm(s, doc)
            if url_resuelta and url_resuelta != doc["url_fuente"]:
                sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!F{doc['fila']}:G{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [[url_resuelta, img_resuelta or doc["img_url"]]]}).execute()
                doc["url_fuente"] = url_resuelta

        # Si tras revisar CARM no tiene imagen alguna y es nuevo sin facsímil, marcar rápido sin gastar visión
        if not imgs_raw and not doc.get("_es_reproceso"):
            print("   -> 0 páginas digitalizadas en CARM; marcado SOLO_CATALOGO_SIN_IMAGEN.")
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [["SOLO_CATALOGO_SIN_IMAGEN"]]}).execute()
            continue

        sig_limpia = re.sub(r'[^A-Za-z0-9_-]', '_', doc['signatura'])
        if contenido and not drive_url:
            nom_f = f"SALZILLO_{doc['anio']}_{sig_limpia}.{ext}"
            drive_url = subir_a_drive(contenido, nom_f, mime)
            if not drive_url and ext == "pdf" and imgs_raw:
                pdf_comp = _unir_imagenes_en_pdf(imgs_raw, calidad=72)
                drive_url = subir_a_drive(pdf_comp, nom_f, "application/pdf")
            print(f"   ✓ Archivo subido a Drive ({ext.upper()}, {len(imgs_raw)} pág(s)): {drive_url}")

        transcripcion_completa, imgs_muestra = descifrar_todas_las_paginas(doc, imgs_raw)
        txt_url = ""
        if transcripcion_completa:
            txt_url = subir_a_drive(transcripcion_completa.encode("utf-8"), f"SALZILLO_{doc['anio']}_{sig_limpia}_TRANSCRIPCION_v42.txt", "text/plain")

        corr = buscar_corroboracion_academica(s, doc["anio"])
        analisis = analizar_y_verificar_documento(doc, transcripcion_completa, imgs_muestra, len(imgs_raw), corr)
        if not analisis:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [["ERROR_IA_REINTENTAR"]]}).execute()
            continue

        estado_fin = "GUARDADO" if analisis.get("es_familia_salzillo") else "DESCARTADO_AJENO"
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [[estado_fin]]}).execute()

        eliminar_registros_previos_doc(sheet_ids, doc["clave_doc"], doc["signatura"], doc["anio"])
        if estado_fin != "GUARDADO":
            continue

        fecha_ex = analisis.get("fecha_exacta") or str(doc["anio"])
        grado = analisis.get("grado_verificacion") or ("VERIFICADO_CATALOGO_Y_FACSIMIL" if imgs_raw else "SOLO_CATALOGO_SIN_IMAGEN")

        if imgs_raw:
            cabecera_v42 = f"{MARCA_V42_TXT} {MARCA_V4_TXT} {txt_url or 'sin_enlace'} | Páginas: {len(imgs_raw)}]\n\n"
            texto_sheet = cabecera_v42 + (transcripcion_completa or analisis.get("transcripcion_fiel", ""))[:44000]
        else:
            texto_sheet = f"{MARCA_V4_SIN_IMAGEN}\n" + str(analisis.get("transcripcion_fiel", ""))[:44000]

        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID, range=f"'{TAB_DOCS}'!A:N", valueInputOption="USER_ENTERED",
            body={"values": [[doc["clave_doc"], doc["anio"], fecha_ex, doc["signatura"], analisis.get("escribano_notario", "[ilegible]"), analisis.get("protagonista", "Francisco Salzillo"), analisis.get("categoria", "OTRO"), doc["titulo_catalogo"][:450], texto_sheet, analisis.get("citas_literales", ""), doc["url_fuente"], drive_url, grado, datetime.now().strftime("%Y-%m-%d %H:%M")]]},
        ).execute()

        filas_p = []
        for p in (analisis.get("propiedades") or []):
            ub, par = str(p.get("ubicacion_literal") or "").strip(), str(p.get("parroquia_partido") or "").strip()
            match_cal, lat, lon, prec_geo = emparejar_con_callejero(ub, par, callejero)
            filas_p.append([doc["anio"], fecha_ex, doc["signatura"], p.get("comprador_vendedor", ""), p.get("tipo_bien", ""), ub, par, match_cal, lat, lon, p.get("extension_tahullas", "-"), p.get("importe_literal", "[ilegible]"), p.get("importe_reales_num", 0), p.get("observaciones", ""), drive_url, prec_geo])
        if filas_p:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPS}'!A:P", valueInputOption="USER_ENTERED", body={"values": filas_p}).execute()

        filas_o = []
        for o in (analisis.get("obras_escultoricas") or []):
            filas_o.append([doc["anio"], fecha_ex, doc["signatura"], o.get("autor", "Francisco Salzillo"), o.get("obra", ""), o.get("comitente", ""), o.get("lugar", "Murcia"), o.get("importe_literal", "[ilegible]"), o.get("importe_reales_num", 0), o.get("plazos_condiciones", ""), grado, drive_url])
        if filas_o:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_OBRAS}'!A:L", valueInputOption="USER_ENTERED", body={"values": filas_o}).execute()

        guardados += 1
        print(f"   ✓ [GUARDADO #{guardados}] {doc['anio']} | {doc['signatura']} | {len(imgs_raw)} pág(s) | {analisis.get('categoria')}")

    restantes_reproc = max(0, len(incompletos_previos) - guardados) if MODO_EJECUCION != "solo_nuevos" else len(incompletos_previos)
    print(f"\n[FIN TURNO SALZILLO v4.2] Procesados: {guardados} | Pendientes reproceso: {restantes_reproc}")


if __name__ == "__main__":
    main()
