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

MAX_DOCS_TURNO = 3
MAX_FOLIOS_PDF = 16
MAX_SEGUNDOS_TURNO = 210
MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]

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


def asegurar_hojas_salzillo():
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    definiciones = {
        TAB_CALLEJERO: ["Toponimo_XVIII", "Tipo", "Parroquia_Partido", "Equivalente_Actual", "Latitud", "Longitud", "Fuente_Historica", "Notas"],
        TAB_PLANOS: ["Signatura", "Titulo_Plano", "Anio", "URL_Fuente", "URL_Drive", "Toponimos_Extraidos", "Fecha_Registro"],
        TAB_INDICE: ["Clave_Doc", "Anio", "Signatura", "Grafia_Origen", "Titulo_Catalogo", "URL_Fuente", "Img_Portada", "Estado"],
        TAB_DOCS: ["Clave_Doc", "Anio", "Fecha_Exacta", "Signatura_Archivo", "Escribano_Notario", "Protagonista", "Categoria", "Titulo_Catalogo", "Transcripcion_Fiel", "Citas_Literales", "URL_Fuente", "URL_Drive", "Grado_Verificacion", "Fecha_Registro"],
        TAB_PROPS: ["Anio", "Fecha", "Signatura", "Comprador_Vendedor", "Tipo_Bien", "Ubicacion_Literal_XVIII", "Parroquia_Partido", "Callejero_Match", "Latitud", "Longitud", "Extension_Tahullas", "Importe_Literal", "Importe_Reales_Vellon", "Observaciones_Verificadas", "URL_Drive"],
        TAB_OBRAS: ["Anio", "Fecha", "Signatura", "Autor", "Obra_Escultura_Retablo", "Comitente_Cofradia_Templo", "Lugar", "Importe_Literal", "Importe_Reales_Vellon", "Plazos_Condiciones", "Estado_Doc", "URL_Drive"],
        TAB_CURSOR: ["Clave", "Fase_Actual", "Total_Indice", "Procesados", "Actualizado"],
        TAB_MEMORIA: ["Clave_Doc", "Anio", "Signatura", "Estado", "Fecha_Registro"],
    }
    for nombre, cols in definiciones.items():
        if nombre not in existentes:
            sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]}).execute()
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1", valueInputOption="USER_ENTERED", body={"values": [cols]}).execute()

    vals_cal = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A2:A").execute().get("values", [])
    if not vals_cal:
        sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A:H", valueInputOption="USER_ENTERED", body={"values": CALLEJERO_BASE_XVIII}).execute()
        print(f"-> Callejero base s. XVIII sembrado con {len(CALLEJERO_BASE_XVIII)} topónimos reales.")


def cargar_callejero_mapa() -> list[dict]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A2:H").execute().get("values", [])
    return [
        {"toponimo": r[0], "tipo": r[1] if len(r) > 1 else "", "parroquia": r[2] if len(r) > 2 else "", "actual": r[3] if len(r) > 3 else "", "lat": r[4] if len(r) > 4 else "", "lon": r[5] if len(r) > 5 else ""}
        for r in rows if r and r[0]
    ]


def emparejar_con_callejero(ubicacion_txt: str, parroquia_txt: str, callejero: list[dict]) -> tuple[str, str, str]:
    busq = _limpiar(f"{ubicacion_txt} {parroquia_txt}")
    if not busq:
        return "", "", ""
    for item in callejero:
        palabras_top = [w for w in re.findall(r"[a-z]{4,}", _limpiar(item["toponimo"])) if w not in {"calle", "plaza", "partido", "barrio", "villa"}]
        if any(w in busq for w in palabras_top):
            return item["toponimo"], item["lat"], item["lon"]
    for item in callejero:
        palabras_par = [w for w in re.findall(r"[a-z]{4,}", _limpiar(item["parroquia"])) if w not in {"huerta", "murcia"}]
        if any(w in busq for w in palabras_par):
            return item["toponimo"], item["lat"], item["lon"]

    # Verificador Geográfico del Callejero (OpenStreetMap dentro del bounding box de Murcia)
    if ubicacion_txt and len(ubicacion_txt) >= 4 and "[ilegible]" not in ubicacion_txt.lower():
        try:
            r = requests.get("https://nominatim.openstreetmap.org/search", params={"q": f"{ubicacion_txt}, Murcia, España", "format": "json", "limit": 1}, headers={"User-Agent": "CorrelativasSalzilloBot/1.0"}, timeout=10)
            if r.status_code == 200 and r.json():
                hit = r.json()[0]
                lat, lon = str(hit.get("lat", "")), str(hit.get("lon", ""))
                if _coord_valida_murcia(lat, lon):
                    sheets_svc.spreadsheets().values().append(
                        spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A:H", valueInputOption="USER_ENTERED",
                        body={"values": [[ubicacion_txt, "DETECTADO_PROTOCOLO", parroquia_txt, ubicacion_txt, lat, lon, "Protocolo + Verificador OSM", "Coordenadas verificadas dentro de Murcia"]]},
                    ).execute()
                    callejero.append({"toponimo": ubicacion_txt, "parroquia": parroquia_txt, "lat": lat, "lon": lon})
                    return ubicacion_txt, lat, lon
        except Exception:
            pass
    return "", "", ""


def subir_a_drive(contenido_bytes: bytes, nombre_archivo: str, mime_type: str) -> str:
    if not DRIVE_UPLOAD_URL:
        return ""
    try:
        r = requests.post(
            DRIVE_UPLOAD_URL,
            json={"folderId": DRIVE_FOLDER_ID or "INVESTIGACION_SALZILLO", "fileName": nombre_archivo, "mimeType": mime_type, "fileBase64": base64.b64encode(contenido_bytes).decode("utf-8")},
            timeout=(12, 60),
        )
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            return d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else "")
    except Exception:
        pass
    return ""


def _unir_imagenes_en_pdf(imgs_bytes: list[bytes]) -> bytes:
    if pymupdf is None or not imgs_bytes:
        return imgs_bytes[0] if imgs_bytes else b""
    doc = pymupdf.open()
    for b in imgs_bytes:
        try:
            im = Image.open(io.BytesIO(b)).convert("RGB")
            w, h = im.size
            if max(w, h) > 1800:
                im.thumbnail((1800, 1800))
                w, h = im.size
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=84)
            page = doc.new_page(width=w, height=h)
            page.insert_image(pymupdf.Rect(0, 0, w, h), stream=buf.getvalue())
        except Exception:
            pass
    return doc.tobytes() if len(doc) > 0 else imgs_bytes[0]


def descargar_documento_completo_carm(s, doc_url: str, img_portada: str) -> tuple[bytes | None, str, str, list[bytes]]:
    """Entra en la ficha de detalle de CARM, recopila TODAS las páginas digitalizadas y las une en 1 PDF completo."""
    img_urls = []
    if doc_url and "archivo.carm.es" in doc_url:
        try:
            r = s.get(doc_url, timeout=15)
            if r.status_code == 200:
                encontradas = re.findall(r'(https?://archivoconsulta\.carm\.es/[^"\'\s<>]+\.jpg)', r.text, re.I)
                for u in encontradas:
                    if u not in img_urls:
                        img_urls.append(u)
        except Exception:
            pass
    if img_portada and img_portada not in img_urls:
        img_urls.insert(0, img_portada)

    if not img_urls:
        return None, "", "", []

    paginas_bytes = []
    for u in img_urls[:MAX_FOLIOS_PDF]:
        try:
            ri = s.get(u, timeout=15)
            if ri.status_code == 200 and len(ri.content) > 4000:
                paginas_bytes.append(ri.content)
        except Exception:
            pass

    if not paginas_bytes:
        return None, "", "", []
    if len(paginas_bytes) == 1 or pymupdf is None:
        return paginas_bytes[0], "jpg", "image/jpeg", paginas_bytes
    pdf_bytes = _unir_imagenes_en_pdf(paginas_bytes)
    return pdf_bytes, "pdf", "application/pdf", paginas_bytes


# --- FASE 0: BUSCADOR DE PLANOS HISTÓRICOS DE MURCIA ---
def buscar_planos_historicos_murcia(s, callejero: list[dict]):
    planos_prev = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_PLANOS}'!A2:A").execute().get("values", [])
    if planos_prev:
        return
    print("-> [FASE 0] Buscando planos históricos originales de Murcia en CARM (PLANERO)...")
    vistos, guardados = set(), 0
    for q in ("PLANERO Murcia plano", "plano ciudad Murcia", "plano Murcia callejero"):
        if guardados >= 3:
            break
        try:
            r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params={"campo_busqueda": q, "filtro_radio": "con_imagenes", "idses": "0", "pagina": "1", "num_docs_pagina": "8"}, timeout=15)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.find_all("tr"):
                if guardados >= 3:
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
                img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpg", re.I))
                a_det = tr.find("a", href=True)
                det_url = urljoin("https://archivo.carm.es/ArchivoGeneral/", a_det["href"]) if a_det else ""
                img_u = img["src"].strip() if img else ""
                contenido, ext, mime, imgs_raw = descargar_documento_completo_carm(s, det_url, img_u)
                drive_url = subir_a_drive(contenido, f"PLANO_MURCIA_{re.sub(r'[^A-Za-z0-9_-]', '_', sig)}.{ext}", mime) if contenido else ""
                m_y = re.search(r"\b(17\d{2}|18\d{2})\b", txt)
                anio_p = m_y.group(1) if m_y else "s. XVIII-XIX"
                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID, range=f"'{TAB_PLANOS}'!A:G", valueInputOption="USER_ENTERED",
                    body={"values": [[sig, txt[:220], anio_p, det_url, drive_url, "Plano archivado", datetime.now().strftime("%Y-%m-%d %H:%M")]]},
                ).execute()
                guardados += 1
                print(f"   ✓ [PLANO GUARDADO] {sig} ({anio_p})")
        except Exception:
            pass


# --- FASE 1: ÍNDICE CRONOLÓGICO MAESTRO (TODAS LAS GRAFÍAS EN CARM, SIN PERDER AÑOS VACÍOS) ---
def construir_o_leer_indice_cronologico(s) -> list[dict]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!A2:H").execute().get("values", [])
    if rows:
        return [
            {
                "fila": idx + 2,
                "clave_doc": r[0],
                "anio": int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else 9999,
                "signatura": r[2] if len(r) > 2 else "",
                "grafia": r[3] if len(r) > 3 else "",
                "titulo_catalogo": r[4] if len(r) > 4 else "",
                "url_fuente": r[5] if len(r) > 5 else "",
                "img_url": r[6] if len(r) > 6 else "",
                "estado": r[7] if len(r) > 7 else "PENDIENTE",
            }
            for idx, r in enumerate(rows) if r and r[0]
        ]

    print("-> [FASE 1] Construyendo Índice Cronológico Maestro en CARM para todas las grafías de Salzillo...")
    encontrados = {}
    for grafia, etq in CONSULTAS_SALZILLO:
        for filtro in ("con_imagenes", "todos"):
            for pag in (1, 2, 3):
                try:
                    r = s.get(
                        "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
                        params={"campo_busqueda": grafia, "filtro_radio": filtro, "idses": "0", "pagina": str(pag), "num_docs_pagina": "25"},
                        timeout=15,
                    )
                    if r.status_code != 200:
                        break
                    soup = BeautifulSoup(r.text, "html.parser")
                    trs = soup.find_all("tr")
                    nuevos_pag = 0
                    for tr in trs:
                        celdas = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all("td") if td.get_text(strip=True)]
                        if not celdas:
                            continue
                        txt = " | ".join(celdas)[:550]
                        m_y = re.search(r"\b(169\d|17\d{2}|18[0-3]\d)\b", txt)
                        anio = int(m_y.group(1)) if m_y else 9999
                        if anio != 9999 and (anio < 1690 or anio > 1840):
                            continue
                        m_sig = re.search(r"\b(NOT,\d+[^\s|;]*|[A-Z]{2,8},\d+[^\s|;]*)", txt)
                        sig = m_sig.group(1) if m_sig else re.sub(r"\W+", "_", txt[:38])
                        clave = f"CARM:{sig}"
                        if clave in encontrados:
                            continue
                        img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpg", re.I))
                        a_det = tr.find("a", href=True)
                        det_url = urljoin("https://archivo.carm.es/ArchivoGeneral/", a_det["href"]) if a_det else ""
                        encontrados[clave] = {
                            "clave_doc": clave,
                            "anio": anio,
                            "signatura": sig,
                            "grafia": grafia,
                            "titulo_catalogo": txt,
                            "url_fuente": det_url or f"https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo?campo_busqueda={quote(grafia)}",
                            "img_url": img["src"].strip() if img else "",
                            "estado": "PENDIENTE",
                        }
                        nuevos_pag += 1
                    if nuevos_pag == 0:
                        break
                except Exception:
                    break

    lista_ord = sorted(encontrados.values(), key=lambda x: (x["anio"], x["signatura"]))
    if lista_ord:
        vals = [[d["clave_doc"], d["anio"], d["signatura"], d["grafia"], d["titulo_catalogo"], d["url_fuente"], d["img_url"], "PENDIENTE"] for d in lista_ord]
        for i in range(0, len(vals), 50):
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!A:H", valueInputOption="USER_ENTERED", body={"values": vals[i:i+50]}).execute()
    print(f"   ✓ Índice cronológico creado con {len(lista_ord)} documentos reales ordenados del más antiguo al más moderno.")
    return construir_o_leer_indice_cronologico(s)


def _llamar_ia_json(prompt: str, partes_binarias: list, preferir_groq: bool = False) -> dict | None:
    if preferir_groq and GROQ_API_KEY:
        try:
            content = [{"type": "text", "text": prompt}]
            model_g = "openai/gpt-oss-120b"
            if partes_binarias:
                content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(partes_binarias[0]).decode("utf-8")}})
                model_g = "qwen/qwen3.8-27b"
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": model_g, "messages": [{"role": "user", "content": content}], "temperature": 0.0, "max_tokens": 1800, "response_format": {"type": "json_object"}},
                timeout=26,
            )
            if r.status_code == 200:
                d = _extraer_json(r.json()["choices"][0]["message"].get("content") or "")
                if d:
                    return d
        except Exception:
            pass

    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=26_000))
        for mod in MODELOS_GEMINI:
            try:
                parts = [types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in partes_binarias[:4]] + [prompt]
                r = client.models.generate_content(model=mod, contents=parts, config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0))
                d = _extraer_json(r.text)
                if d:
                    return d
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break
    return None


def analizar_y_verificar_documento(doc: dict, imgs_raw: list[bytes], corr_academica: str) -> dict | None:
    """VERIFICADOR 1 (Paleógrafo) + VERIFICADOR 2 (Auditor Cruzado Independiente)."""
    prompt_p1 = f"""Eres paleógrafo e historiador del s. XVIII de Murcia. Extrae datos con RIGOR DE MUSEO (cero invención):
Signatura: {doc['signatura']} | Año: {doc['anio']} | Ficha catálogo CARM: {doc['titulo_catalogo']}
{f'Referencia académica DIGITUM UM: {corr_academica}' if corr_academica else ''}

REGLAS: PROHIBIDO inventar cifras, calles o nombres. Si un dato manuscrito no se lee claro, escribe literalmente [ilegible].
Devuelve SOLO JSON:
{{
  "es_familia_salzillo": true,
  "fecha_exacta": "DD/MM/AAAA o AAAA",
  "escribano_notario": "...",
  "protagonista": "Nicolás Salzillo | Francisco Salzillo | Juana Vallejo | Herederos | Otro",
  "categoria": "COMPRAVENTA_CASA | COMPRAVENTA_HUERTO_MORERALES | ARRENDAMIENTO | CENSO | TESTAMENTO | PARTICION_HERENCIA | CONTRATO_ESCULTURA | SUMINISTRO_SEDA | DEUDA_PODER | OTRO",
  "grado_verificacion": "VERIFICADO_CATALOGO_Y_FACSIMIL | PALEOGRAFIA_PARCIAL_REVISAR | SOLO_CATALOGO_SIN_IMAGEN",
  "transcripcion_fiel": "...",
  "citas_literales": "«...»",
  "propiedades": [{{"comprador_vendedor":"","tipo_bien":"CASA|HUERTO_MORERALES|SEDA_GUSANOS|CENSO|HERENCIA","ubicacion_literal":"","parroquia_partido":"","extension_tahullas":"-","importe_literal":"[ilegible]","importe_reales_num":0,"observaciones":""}}],
  "obras_escultoricas": [{{"autor":"Francisco Salzillo|Nicolás Salzillo","obra":"","comitente":"","lugar":"Murcia","importe_literal":"[ilegible]","importe_reales_num":0,"plazos_condiciones":""}}]
}}"""

    d1 = _llamar_ia_json(prompt_p1, imgs_raw, preferir_groq=False)
    if not d1 or not d1.get("es_familia_salzillo"):
        return d1

    # VERIFICADOR 2 INDEPENDIENTE (Groq GPT-OSS 120B / segundo modelo): audita que d1 no inventó nada
    prompt_v2 = f"""Eres el Verificador Supremo Anti-Invención. Coteja el JSON extraído contra los metadatos oficiales del archivo:
FICHA CARM: {doc['titulo_catalogo']} | Año: {doc['anio']}
JSON EXTRAÍDO: {json.dumps(d1, ensure_ascii=False)[:3500]}

Comprueba: 1) ¿Coincide el protagonista con la época real (Nicolás ~1698-1727, Francisco 1707-1783, Juana †c.1763, Herederos 1783-1835)?
2) Si NO hubo imágenes claras y el JSON puso cifras exactas en reales o calles que no figuran en la ficha CARM, sustitúyelas por [ilegible] y pon 0 en importe_reales_num.
Devuelve el JSON ya depurado (o idéntico si es 100% fiel)."""

    d2 = _llamar_ia_json(prompt_v2, [], preferir_groq=True)
    return d2 if (d2 and "es_familia_salzillo" in d2) else d1


def buscar_corroboracion_digitum_um(s, anio: int, grafia: str) -> str:
    try:
        r = s.get("https://digitum.um.es/digitum_server/api/discover/search/objects", params={"query": f"Salzillo {anio}", "size": "3"}, headers={"Accept": "application/json"}, timeout=10)
        if r.status_code == 200 and "json" in r.headers.get("content-type", "").lower():
            return "\n".join(obj.get("_embedded", {}).get("indexableObject", {}).get("name", "") for obj in r.json().get("_embedded", {}).get("searchResult", {}).get("_embedded", {}).get("objects", []))[:450]
    except Exception:
        pass
    return ""


def main():
    inicio = time.time()
    print("==================================================")
    print("  BOT INVESTIGADOR SALZILLO v2 (PLANOS + PDF + 2 VERIF)")
    print("==================================================")
    asegurar_hojas_salzillo()
    callejero = cargar_callejero_mapa()
    s = cffi_requests.Session(impersonate="chrome")

    # Fase 0: Planos reales de Murcia s. XVIII (solo si aún no se han buscado)
    buscar_planos_historicos_murcia(s, callejero)

    # Fase 1: Índice cronológico maestro ordenado por año ascendente
    indice = construir_o_leer_indice_cronologico(s)
    pendientes = [d for d in indice if d["estado"] == "PENDIENTE"]
    print(f"-> Documentos pendientes en el índice cronológico: {len(pendientes)}/{len(indice)}")

    guardados = 0
    for doc in pendientes:
        if guardados >= MAX_DOCS_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break

        print(f"\n-> Procesando [{doc['anio']}] {doc['signatura']} ({doc['grafia']})...")
        contenido, ext, mime, imgs_raw = descargar_documento_completo_carm(s, doc["url_fuente"], doc["img_url"])
        drive_url = ""
        if contenido:
            nom_f = f"SALZILLO_{doc['anio']}_{re.sub(r'[^A-Za-z0-9_-]', '_', doc['signatura'])}.{ext}"
            drive_url = subir_a_drive(contenido, nom_f, mime)

        corr = buscar_corroboracion_digitum_um(s, doc["anio"], doc["grafia"])
        analisis = analizar_y_verificar_documento(doc, imgs_raw, corr)
        if not analisis:
            continue

        estado_fin = "GUARDADO" if analisis.get("es_familia_salzillo") else "DESCARTADO_AJENO"
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [[estado_fin]]}
        ).execute()

        if estado_fin != "GUARDADO":
            continue

        fecha_ex = analisis.get("fecha_exacta") or str(doc["anio"])
        grado = analisis.get("grado_verificacion") or ("VERIFICADO_CATALOGO_Y_FACSIMIL" if imgs_raw else "SOLO_CATALOGO_SIN_IMAGEN")

        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID, range=f"'{TAB_DOCS}'!A:N", valueInputOption="USER_ENTERED",
            body={"values": [[
                doc["clave_doc"], doc["anio"], fecha_ex, doc["signatura"],
                analisis.get("escribano_notario", "[ilegible]"), analisis.get("protagonista", "Francisco Salzillo"),
                analisis.get("categoria", "OTRO"), doc["titulo_catalogo"][:450],
                analisis.get("transcripcion_fiel", ""), analisis.get("citas_literales", ""),
                doc["url_fuente"], drive_url, grado, datetime.now().strftime("%Y-%m-%d %H:%M"),
            ]]},
        ).execute()

        filas_p = []
        for p in (analisis.get("propiedades") or []):
            ub, par = str(p.get("ubicacion_literal") or "").strip(), str(p.get("parroquia_partido") or "").strip()
            match_cal, lat, lon = emparejar_con_callejero(ub, par, callejero)
            filas_p.append([
                doc["anio"], fecha_ex, doc["signatura"], p.get("comprador_vendedor", ""),
                p.get("tipo_bien", ""), ub, par, match_cal, lat, lon,
                p.get("extension_tahullas", "-"), p.get("importe_literal", "[ilegible]"),
                p.get("importe_reales_num", 0), p.get("observaciones", ""), drive_url,
            ])
        if filas_p:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPS}'!A:O", valueInputOption="USER_ENTERED", body={"values": filas_p}).execute()

        filas_o = []
        for o in (analisis.get("obras_escultoricas") or []):
            filas_o.append([
                doc["anio"], fecha_ex, doc["signatura"], o.get("autor", "Francisco Salzillo"),
                o.get("obra", ""), o.get("comitente", ""), o.get("lugar", "Murcia"),
                o.get("importe_literal", "[ilegible]"), o.get("importe_reales_num", 0),
                o.get("plazos_condiciones", ""), grado, drive_url,
            ])
        if filas_o:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_OBRAS}'!A:L", valueInputOption="USER_ENTERED", body={"values": filas_o}).execute()

        guardados += 1
        print(f"   ✓ [GUARDADO #{guardados}] {doc['anio']} | {doc['signatura']} | {len(imgs_raw)} pág(s) | {analisis.get('categoria')}")

    print(f"\n[FIN TURNO SALZILLO v2] Guardados en este turno: {guardados}")


if __name__ == "__main__":
    main()
