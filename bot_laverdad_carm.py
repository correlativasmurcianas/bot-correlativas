import os
import re
import io
import sys
import json
import time
import base64
import unicodedata
import requests
import pymupdf
from bs4 import BeautifulSoup
from urllib.parse import quote
from datetime import datetime
from PIL import Image
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

# --- 1. CONFIGURACIÓN E IDENTIFICADORES ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
COFRADIA_OBJETIVO = os.environ.get("COFRADIA_OBJETIVO", "").strip()

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()

GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
indice_clave = 0

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"

MAX_DESCARGAS_LV = 2
MAX_DESCARGAS_CARM = 2
MAX_DESCARGAS_TOTAL = 3
MAX_CONSULTAS_IA_TURNO = 8
MAX_SEGUNDOS_TURNO = 180

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con", "un", "una"}

ACENTOS_HISTORICOS = {
    "oraciion": "oración", "oracion": "oración", "veronica": "verónica",
    "caida": "caída", "sabado": "sábado", "miercoles": "miércoles",
    "resurrecion": "resurrección", "resurreccion": "resurrección", "perdon": "perdón",
    "nicolas": "nicolás", "lopez": "lópez", "gonzalez": "gonzález",
    "jesus": "jesús", "maria": "maría", "pasion": "pasión",
    "procesion": "procesión", "cofradia": "cofradía", "inundacion": "inundación",
    "tradicion": "tradición", "anton": "antón", "andres": "andrés",
    "agustin": "agustín", "tranvia": "tranvía",
}

TESAURO_MURCIANO = {
    "cabo de andas": ["cabo de varas", "mayordomo de paso", "estantes"],
    "capataz": ["cabo de varas", "mayordomo de paso"],
    "costalero": ["estante", "nazareno estante", "estantes"],
    "costaleros": ["estantes", "nazarenos estantes"],
    "portador": ["estante", "nazareno estante"],
    "portadores": ["estantes"],
    "paso de la caida": ["la caída salzillo", "jesús de la caída", "paso de la caída"],
    "caida": ["la caída salzillo", "paso de la caída"],
    "oracion en el huerto": ["oración en el huerto", "oración del huerto salzillo"],
    "coloraos": ["archicofradía de la sangre", "los coloraos", "cristo de la sangre"],
    "los colorados": ["archicofradía de la sangre", "los coloraos"],
    "salzillos": ["cofradía de jesús", "los salzillos", "nuestro padre jesús"],
    "los morados": ["cofradía de jesús", "nuestro padre jesús nazareno"],
    "la burrica": ["entrada de jesús en jerusalén", "procesión de las palmas"],
    "borriquita": ["entrada de jesús en jerusalén", "procesión de las palmas"],
    "sepulcro": ["santo sepulcro", "santo entierro"],
    "servitas": ["virgen de las angustias", "cofradía de servitas"],
    "resucitado": ["cofradía del resucitado", "procesión del resucitado"],
    "el perdon": ["cofradía del perdón", "cristo del perdón"],
    "la caridad": ["cofradía de la caridad", "cristo de la caridad"],
    "la esperanza": ["cofradía de la esperanza", "procesión de la esperanza"],
    "la misericordia": ["cofradía de la misericordia", "cristo de la misericordia"],
    "caramelos": ["reparto de caramelos nazarenos", "nazarenos caramelos"],
    "monas": ["mona de pascua"],
    "bando de la huerta": ["bando de la huerta", "fiestas de primavera murcia"],
    "riada": ["riada de santa teresa", "inundación del segura", "crecida del segura"],
    "inundacion": ["riada de santa teresa", "crecida del segura"],
    "serenos": ["cuerpo de serenos murcia"],
    "tranvia": ["tranvía de murcia"],
}

TERMINOS_POR_COFRADIA = {
    "amparo": ["Cristo del Amparo Murcia", "San Nicolás Amparo Semana Santa", "Cofradía del Amparo"],
    "fe": ["Cofradía de la Fe Murcia", "Cristo de la Fe Capuchinos", "Santísimo Cristo de la Fe Murcia"],
    "caridad": ["Cristo de la Caridad Murcia", "Cofradía de la Caridad Murcia"],
    "esperanza": ["Cristo de la Esperanza San Pedro", "Cofradía de la Esperanza Murcia"],
    "perdon": ["Cofradía del Perdón Murcia", "Cristo del Perdón San Antolín"],
    "salud": ["Cristo de la Salud Murcia", "Cofradía de la Salud Murcia"],
    "rescate": ["Cristo del Rescate San Juan", "Esclavitud del Rescate Murcia"],
    "sangre": ["Archicofradía de la Sangre Murcia", "Los Coloraos Murcia"],
    "refugio": ["Cristo del Refugio Murcia", "Procesión del Silencio Murcia"],
    "jesus": ["Cofradía de Jesús Salzillo", "Nuestro Padre Jesús Nazareno Murcia"],
    "misericordia": ["Cofradía de la Misericordia San Esteban", "Cristo de la Misericordia Murcia"],
    "servitas": ["Cofradía de Servitas Murcia", "Virgen de las Angustias Murcia"],
    "sepulcro": ["Santo Sepulcro Murcia", "Santo Entierro Murcia"],
    "yacente": ["Cristo Yacente San Juan de Dios", "Virgen de la Soledad Murcia"],
    "resucitado": ["Archicofradía del Resucitado Murcia", "Procesión del Resucitado Murcia"],
    "otros": ["Cabildo Superior de Cofradías Murcia", "Pregón Semana Santa Murcia", "Semana Santa Murcia"],
}

CONTEXTO_NAZARENO = {
    "semana santa", "nazareno", "nazarenos", "cofradia", "cofradía",
    "hermandad", "procesion", "procesión", "procesiones", "paso", "pasos",
    "estante", "estantes", "cabo de varas", "mayordomo", "trono",
    "salzillo", "bussi", "roque lopez", "roque lópez", "gonzalez moreno",
    "cristo", "virgen", "dolorosa", "soledad", "viernes santo",
    "jueves santo", "miercoles santo", "miércoles santo", "martes santo",
    "lunes santo", "domingo de ramos", "resucitado", "santo entierro",
    "sepulcro", "penitente", "túnica", "tunica", "capirote", "capuz",
    "auroros", "coloraos", "sangre", "perdon", "perdón", "caridad",
    "esperanza", "misericordia", "servitas", "despojado", "caída", "caida",
    "azotes", "yacente", "caramelos", "oración", "huerto", "cena", "verónica",
}

FALSOS_POSITIVOS_PISTA = {
    "hoguera", "hogueras", "verbena", "noche de san juan",
    "boletín de minas", "paso doble", "pasodoble", "monárquicos",
    "republicanos", "pozos artesianos", "prófugos", "requisitorias",
    "boletín oficial de la provincia", "esquela", "necrológica",
    "partido de fútbol", "liga de fútbol", "resultados deportivos",
}

PROMPT_ANALISTA_MURCIANO = """
Actúa como archivero experto e historiador de la Semana Santa y tradiciones de Murcia para 'Correlativas Murcianas'.

Término buscado: "{termino}"
Pista del catálogo del archivo (si aparece): "{pista_archivo}"

REGLA ESTRICTA DE FILTRADO (MUY IMPORTANTE):
1. Evalúa primero si este documento contiene REALMENTE información valiosa sobre Semana Santa, cofradías, procesiones, imaginería religiosa (Salzillo, Bussi, Roque López, González Moreno, etc.) o tradiciones históricas de Murcia relacionadas con el término.
2. Si NO trata sobre Semana Santa / historia cofrade / tradiciones de Murcia (por ejemplo: anuncios comerciales, sucesos comunes, fútbol, política actual, esquelas sin interés cofrade o texto ilegible), responde OBLIGATORIAMENTE:
   "es_relevante": false
   y explica en "motivo_descarte" qué contiene realmente el documento.
3. Si SÍ es relevante y legible, pon "es_relevante": true, extrae la cabecera/fondo real (ej. 'La Verdad' o 'Archivo General Región de Murcia') y la fecha exacta DD/MM/AAAA (si el documento no tiene fecha impresa visible, usa la pista del catálogo).

Devuelve ESTRICTAMENTE este JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "La Verdad o Archivo General Región de Murcia",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de Cofradía o 'General'",
      "resumen": "Resumen riguroso del contenido histórico encontrado en el documento",
      "anecdota": "Curiosidad histórica, detalle artístico o costumbrista",
      "valoracion": 8
    }
  ]
}
"""

# --- 2. AUTENTICACIÓN GOOGLE ---
SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def get_ai_client():
    global indice_clave
    k = GEMINI_KEYS[indice_clave] if GEMINI_KEYS else ""
    return genai.Client(api_key=k, http_options=types.HttpOptions(timeout=22_000))


ai_client = get_ai_client()


def _limpiar_str(texto: str) -> str:
    nfkd = unicodedata.normalize("NFD", str(texto or ""))
    return "".join(c for c in nfkd if unicodedata.category(c) != "Mn").lower().strip()


def _clave_cofradia(objetivo: str) -> str:
    t = _limpiar_str(objetivo)
    if "amparo" in t or "nicolas" in t: return "amparo"
    if "capuchino" in t or re.search(r"\bfe\b", t): return "fe"
    if "caridad" in t: return "caridad"
    if "esperanza" in t or "san pedro" in t: return "esperanza"
    if "perdon" in t or "antolin" in t: return "perdon"
    if "salud" in t: return "salud"
    if "yacente" in t or "soledad" in t or "san juan de dios" in t: return "yacente"
    if "rescate" in t or "san juan" in t: return "rescate"
    if "sangre" in t or "colorao" in t: return "sangre"
    if "refugio" in t or "silencio" in t: return "refugio"
    if "jesus" in t or "salzillo" in t or "nazareno" in t: return "jesus"
    if "misericordia" in t or "san esteban" in t: return "misericordia"
    if "servitas" in t or "angustias" in t: return "servitas"
    if "sepulcro" in t or "entierro" in t: return "sepulcro"
    if "resucitado" in t or "resurreccion" in t: return "resucitado"
    return "otros"


def construir_tareas_cofradia_objetivo(cola_base, objetivo: str):
    clave = _clave_cofradia(objetivo)
    consultas = list(TERMINOS_POR_COFRADIA.get(clave, [objetivo]))
    if objetivo.strip() and objetivo.strip() not in consultas:
        consultas.append(objetivo.strip())

    coinciden = []
    vistas = set()
    claves_busq = [clave]
    for item in cola_base:
        t_low = _limpiar_str(item["termino"])
        if any(k in t_low for k in claves_busq):
            coinciden.append(item)
            vistas.add(t_low)

    for q in consultas:
        q_low = _limpiar_str(q)
        if q_low not in vistas:
            coinciden.append({"fila": None, "termino": q, "pagina": 1, "fecha": ""})
            vistas.add(q_low)
    return coinciden


def _extraer_json_texto(texto: str):
    texto = (texto or "").strip()
    try:
        data = json.loads(texto)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", texto)
        if not m:
            return None
        try:
            data = json.loads(m.group())
        except Exception:
            return None
    if isinstance(data, list) and data:
        data = data[0]
    return data if isinstance(data, dict) else None


def normalizar_acentos_consulta(texto: str) -> str:
    return " ".join(ACENTOS_HISTORICOS.get(p.lower(), p) for p in texto.strip().split())


def tiene_contexto_nazareno(texto: str) -> bool:
    return bool(texto) and any(p in texto.lower() for p in CONTEXTO_NAZARENO)


def es_falso_positivo_obvio(pista: str) -> bool:
    if not pista:
        return False
    p = pista.lower()
    return any(fp in p for fp in FALSOS_POSITIVOS_PISTA) and not tiene_contexto_nazareno(p)


def generar_variantes_termino(termino: str):
    t_orig = termino.strip()
    t_norm = normalizar_acentos_consulta(t_orig)
    t_low = t_orig.lower()
    t_norm_low = t_norm.lower()

    variantes = [t_norm]
    if t_norm_low != t_low:
        variantes.append(t_orig)

    for clave, sinonimos in TESAURO_MURCIANO.items():
        if clave in t_low or clave in t_norm_low:
            for s in sinonimos:
                if s.lower() not in [v.lower() for v in variantes]:
                    variantes.append(s)
    return variantes[:4]


# --- 3. LECTURA / ESCRITURA EN SHEETS Y DRIVE ---
def asegurar_cabeceras_control():
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!E1:F1"
        ).execute()
        vals = res.get("values", [[]])[0] if res.get("values") else []
        if len(vals) < 2 or not vals[0] or not vals[1]:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_CONTROL}'!E1:F1",
                valueInputOption="USER_ENTERED",
                body={"values": [["Pagina_LV_CARM", "Ultima_LV_CARM"]]},
            ).execute()
    except Exception:
        pass


def leer_cola_carrusel():
    asegurar_cabeceras_control()
    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:F"
    ).execute()
    filas = res.get("values", [])
    cola = []
    for idx, f in enumerate(filas):
        termino = f[0].strip() if len(f) > 0 and f[0] else ""
        if not termino:
            continue
        estado = f[3].strip().upper() if len(f) > 3 and f[3] else "ACTIVO"
        if estado == "PAUSADO":
            continue
        pag = int(f[4]) if len(f) > 4 and str(f[4]).strip().isdigit() else 1
        ult = f[5].strip() if len(f) > 5 else ""
        cola.append({"fila": idx + 2, "termino": termino, "pagina": pag, "fecha": ult})

    cola.sort(key=lambda x: x["fecha"] if x["fecha"] else "0000-00-00 00:00")
    return cola


def actualizar_termino_lv_carm(fila, pag):
    if not fila:
        return
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID,
        range=f"'{PESTANA_CONTROL}'!E{fila}:F{fila}",
        valueInputOption="USER_ENTERED",
        body={"values": [[pag, ahora]]},
    ).execute()


def leer_archivos_existentes():
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:A"
        ).execute()
        return set(f[0].strip() for f in res.get("values", []) if f)
    except Exception:
        return set()


def calcular_nombre(fecha_str, ext, existentes, pista=""):
    if (not fecha_str or "desconocid" in fecha_str.lower() or "1900" in fecha_str) and pista:
        m_fecha = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
        if m_fecha:
            fecha_str = m_fecha.group(1)
    try:
        partes = fecha_str.split("/")
        d = str(int(partes[0])) if int(partes[0]) > 0 else "1"
        m = str(int(partes[1])) if int(partes[1]) > 0 else "1"
        y = partes[2] if int(partes[2]) > 1000 else "1900"
        base = f"{d}-{m}-{y}.{ext}"
    except Exception:
        base = f"doc_{int(time.time())}.{ext}"
    if base not in existentes:
        return base
    orden = 1
    while f"{orden}-{base}" in existentes:
        orden += 1
    return f"{orden}-{base}"


def subir_a_drive(contenido_bytes, nombre_archivo, mime_type):
    if not DRIVE_UPLOAD_URL:
        return {}
    b64 = base64.b64encode(contenido_bytes).decode("utf-8")
    payload = {
        "folderId": DRIVE_FOLDER_ID,
        "fileName": nombre_archivo,
        "mimeType": mime_type,
        "fileBase64": b64,
    }
    try:
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=(10, 25))
        if r.status_code == 200:
            return r.json()
        print(f"   [AVISO DRIVE] HTTP {r.status_code}: {r.text[:120]}")
    except Exception as e:
        print(f"   [ERROR DRIVE] {type(e).__name__}: {e}")
    return {}


# --- 4. PRE-FILTRO PDF + ANÁLISIS IA (GEMINI + GROQ + OPENROUTER) ---
def _extraer_texto_pdf(pdf_bytes: bytes) -> str:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        return " ".join(p.get_text("text") or "" for p in doc).strip()
    except Exception:
        return ""


def _pdf_primera_pagina_a_jpg(pdf_bytes: bytes) -> bytes | None:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        if len(doc) == 0:
            return None
        pix = doc[0].get_pixmap(dpi=150)
        return pix.tobytes("jpeg", jpg_quality=85)
    except Exception:
        return None


def _optimizar_imagen_para_ia(contenido: bytes) -> bytes:
    if len(contenido) <= 2_200_000:
        return contenido
    try:
        img = Image.open(io.BytesIO(contenido)).convert("RGB")
        img.thumbnail((2200, 2200))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85, optimize=True)
        return buf.getvalue()
    except Exception:
        return contenido


def _llamar_gemini_vision(prompt, contenido_bytes, mime_type, inicio):
    global ai_client, indice_clave
    if not GEMINI_KEYS:
        return None
    part = types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type)
    for _ in range(len(GEMINI_KEYS)):
        cambio_clave = False
        for mod in MODELOS_GEMINI:
            if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                return None
            try:
                print(f"   -> Analizando con Gemini ({mod}, clave {indice_clave + 1})...")
                resp = ai_client.models.generate_content(
                    model=mod,
                    contents=[part, prompt],
                    config=types.GenerateContentConfig(response_mime_type="application/json"),
                )
                datos = _extraer_json_texto(resp.text)
                if datos:
                    return datos
            except Exception as e:
                err = str(e)
                print(f"   [Gemini {mod}] {err[:130]}")
                if "429" in err or "RESOURCE_EXHAUSTED" in err:
                    if indice_clave + 1 < len(GEMINI_KEYS):
                        indice_clave += 1
                        ai_client = get_ai_client()
                        cambio_clave = True
                        break
                    break
        if not cambio_clave:
            break
    return None


def _llamar_respaldo_vision(prompt, contenido_bytes, mime_type):
    img_bytes = contenido_bytes
    img_mime = mime_type
    if mime_type == "application/pdf":
        img_bytes = _pdf_primera_pagina_a_jpg(contenido_bytes)
        if not img_bytes:
            return None
        img_mime = "image/jpeg"

    img_bytes = _optimizar_imagen_para_ia(img_bytes)
    b64 = base64.b64encode(img_bytes).decode("utf-8")

    proveedores = []
    if GROQ_API_KEY:
        proveedores.append(("Groq Vision", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, "qwen/qwen3.8-27b"))
    if OPENROUTER_API_KEY:
        proveedores.append(("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, "nvidia/nemotron-3.5-super-vl:free"))
        proveedores.append(("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, "openrouter/free"))

    for nombre, url, token, modelo in proveedores:
        try:
            print(f"   -> Analizando con {nombre} ({modelo})...")
            r = cffi_requests.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={
                    "model": modelo,
                    "messages": [{
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:{img_mime};base64,{b64}"}},
                        ],
                    }],
                    "temperature": 0.2,
                    "max_tokens": 1000,
                },
                timeout=25,
            )
            if r.status_code == 200:
                txt = r.json()["choices"][0]["message"].get("content") or ""
                datos = _extraer_json_texto(txt)
                if datos:
                    return datos
            else:
                print(f"   [{nombre} {modelo} HTTP {r.status_code}] {r.text[:120]}")
        except Exception as e:
            print(f"   [{nombre} ERROR] {type(e).__name__}: {e}")
    return None


def analizar_con_comite_ia(contenido_bytes, mime_type, termino, pista_archivo="", inicio=0.0):
    prompt = PROMPT_ANALISTA_MURCIANO.replace("{termino}", termino).replace(
        "{pista_archivo}", pista_archivo or "Sin metadatos previos"
    )
    if GEMINI_KEYS and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        datos = _llamar_gemini_vision(prompt, contenido_bytes, mime_type, inicio)
        if datos:
            return datos
    if (GROQ_API_KEY or OPENROUTER_API_KEY) and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        return _llamar_respaldo_vision(prompt, contenido_bytes, mime_type)
    return None


# --- 5. SCRAPERS DIRECTOS: LA VERDAD Y ARCHIVO GENERAL CARM ---
def _sesion():
    s = cffi_requests.Session(impersonate="chrome")
    s.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9",
    })
    return s


def _formatear_query_exacta_lv(q: str) -> str:
    palabras = q.strip().split()
    if len(palabras) >= 2 and "murcia" in [p.lower() for p in palabras]:
        sin_murcia = " ".join(p for p in palabras if p.lower() != "murcia")
        return f'"{sin_murcia}" Murcia' if " " in sin_murcia else q
    return f'"{q}"' if " " in q else q


def buscar_en_la_verdad(s, termino: str, pagina: int):
    candidatos = []
    vistos = set()
    for q in generar_variantes_termino(termino):
        q_exacta = _formatear_query_exacta_lv(q)
        url_busq = f"https://hemeroteca.laverdad.es/buscador?query={quote(q_exacta)}&edition=MUR&page={pagina}"
        try:
            r = s.get(url_busq, timeout=15)
            print(f"   [La Verdad] q='{q_exacta}' pág={pagina} -> HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                h = a["href"].strip()
                m = re.match(r"^/?(\d{2})/(\d{2})/(\d{4})/(\d+)/[a-f0-9]+\.html\?subedition=MUR", h)
                if not m or h in vistos:
                    continue
                vistos.add(h)
                dd, mm, yyyy, pag_num = m.groups()
                fecha_pista = f"{dd}/{mm}/{yyyy}"
                contenedor = a.find_parent(["article", "div", "li"]) or a
                pista_txt = re.sub(r"\s+", " ", contenedor.get_text(" ", strip=True))[:260]
                candidatos.append({
                    "origen": "LV",
                    "fuente": "La Verdad",
                    "url_pagina": "https://hemeroteca.laverdad.es" + ("" if h.startswith("/") else "/") + h,
                    "fecha_pista": fecha_pista,
                    "pista": f"La Verdad Murcia {fecha_pista} Pág {pag_num} | {pista_txt}",
                })
            if candidatos:
                break
        except Exception as e:
            print(f"   [La Verdad ERROR] {type(e).__name__}: {e}")
    return candidatos


def descargar_la_verdad(s, doc: dict):
    url_pg = doc["url_pagina"]
    try:
        r_pg = s.get(url_pg, timeout=15)
        if r_pg.status_code != 200:
            return None, None, None

        m_pdf = re.search(r'href=["\'](https://hemeroteca\.laverdad\.es/files/download/[^"\']+\.pdf)["\']', r_pg.text)
        if m_pdf:
            r_pdf = s.get(m_pdf.group(1), headers={"Referer": url_pg}, timeout=22)
            if r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF") and len(r_pdf.content) > 5000:
                txt_pdf = _extraer_texto_pdf(r_pdf.content)
                if len(txt_pdf) > 120 and not tiene_contexto_nazareno(txt_pdf):
                    print(f"   [PRE-FILTRO PDF LV] Sin contexto cofrade/Murcia en texto OCR ({doc['fecha_pista']}); omitido sin gastar IA.")
                    return None, None, None
                print(f"   -> PDF La Verdad descargado ({len(r_pdf.content) // 1024} KB)")
                return r_pdf.content, "pdf", "application/pdf"

        m_img = re.search(r'(?:src|href)=["\']((?:https?:)?//static\.laverdad\.es/hpdf/img/[^"\']+\.jpg)["\']', r_pg.text)
        if m_img:
            u_img = m_img.group(1)
            if u_img.startswith("//"):
                u_img = "https:" + u_img
            r_img = s.get(u_img, headers={"Referer": url_pg}, timeout=15)
            if r_img.status_code == 200 and r_img.content.startswith(b"\xff\xd8\xff") and len(r_img.content) > 5000:
                print(f"   -> JPG La Verdad descargado ({len(r_img.content) // 1024} KB)")
                return _optimizar_imagen_para_ia(r_img.content), "jpg", "image/jpeg"
    except Exception as e:
        print(f"   [Descarga LV ERROR] {type(e).__name__}: {e}")
    return None, None, None


def buscar_en_carm(s, termino: str, pagina: int):
    candidatos = []
    vistos = set()
    for q in generar_variantes_termino(termino):
        try:
            r = s.get(
                "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
                params={
                    "campo_busqueda": q,
                    "filtro_radio": "con_imagenes",
                    "idses": "0",
                    "pagina": str(pagina),
                    "num_docs_pagina": "10",
                },
                timeout=15,
            )
            print(f"   [Archivo CARM] q='{q}' pág={pagina} -> HTTP {r.status_code}")
            if r.status_code != 200:
                continue

            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.find_all("tr"):
                img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpg", re.I))
                if not img:
                    continue
                img_url = img["src"].strip()
                if img_url in vistos:
                    continue
                vistos.add(img_url)

                celdas = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all("td")]
                texto_fila = " | ".join(c for c in celdas if c)[:280]
                m_f = re.search(r"(\d{2}/\d{2}/\d{4})", texto_fila)
                fecha_pista = m_f.group(1) if m_f else ""

                candidatos.append({
                    "origen": "CARM",
                    "fuente": "Archivo General Región de Murcia",
                    "url_img": img_url,
                    "fecha_pista": fecha_pista,
                    "pista": texto_fila,
                })
            if candidatos:
                break
        except Exception as e:
            print(f"   [Archivo CARM ERROR] {type(e).__name__}: {e}")
    return candidatos


def descargar_carm(s, doc: dict):
    try:
        r = s.get(doc["url_img"], timeout=18)
        if r.status_code == 200 and r.content.startswith(b"\xff\xd8\xff") and len(r.content) > 4000:
            print(f"   -> JPG CARM descargado ({len(r.content) // 1024} KB)")
            return _optimizar_imagen_para_ia(r.content), "jpg", "image/jpeg"
    except Exception as e:
        print(f"   [Descarga CARM ERROR] {type(e).__name__}: {e}")
    return None, None, None


def _parse_valoracion(val):
    try:
        m = re.search(r"\d+", str(val))
        return max(1, min(10, int(m.group()))) if m else 5
    except Exception:
        return 5


def _es_relevante(datos_ia: dict) -> bool:
    val = datos_ia.get("es_relevante", True)
    return val if isinstance(val, bool) else str(val).strip().lower() in {"true", "1", "si", "sí"}


def main():
    inicio = time.time()
    existentes = leer_archivos_existentes()
    cola = leer_cola_carrusel()
    if COFRADIA_OBJETIVO:
        cola = construir_tareas_cofradia_objetivo(cola, COFRADIA_OBJETIVO)
        print(f"[MODO BAJO DEMANDA] Búsqueda dirigida para: '{COFRADIA_OBJETIVO}' ({len(cola)} consultas)")
    if not cola:
        print("[INFO] No hay términos activos en Control_Bot.")
        return

    print("==================================================")
    print(f"BOT LA VERDAD + ARCHIVO GENERAL CARM | Términos: {len(cola)}")
    print("==================================================")

    s = _sesion()
    guardados_total = 0
    guardados_lv = 0
    guardados_carm = 0
    consultas_ia = 0

    for tarea in cola:
        if guardados_total >= MAX_DESCARGAS_TOTAL or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break

        termino = tarea["termino"]
        pagina = tarea["pagina"]
        fila = tarea["fila"]

        print(f"\n[TURNO LV+CARM] '{termino}' | Página: {pagina}")

        cands_lv = buscar_en_la_verdad(s, termino, pagina) if guardados_lv < MAX_DESCARGAS_LV else []
        cands_carm = buscar_en_carm(s, termino, pagina) if guardados_carm < MAX_DESCARGAS_CARM else []

        combinados = []
        for idx in range(max(len(cands_lv), len(cands_carm))):
            if idx < len(cands_lv):
                combinados.append(cands_lv[idx])
            if idx < len(cands_carm):
                combinados.append(cands_carm[idx])

        if not combinados:
            print(f"-> Sin resultados en LV ni CARM para '{termino}' pág {pagina}.")
            actualizar_termino_lv_carm(fila, pagina + 1)
            continue

        for doc in combinados[:10]:
            if guardados_total >= MAX_DESCARGAS_TOTAL or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            if doc["origen"] == "LV" and guardados_lv >= MAX_DESCARGAS_LV:
                continue
            if doc["origen"] == "CARM" and guardados_carm >= MAX_DESCARGAS_CARM:
                continue

            pista = doc.get("pista", "")
            if es_falso_positivo_obvio(pista):
                print(f"   [PRE-FILTRO] Descartado: {pista[:100]}")
                continue

            contenido, ext, mime = descargar_la_verdad(s, doc) if doc["origen"] == "LV" else descargar_carm(s, doc)
            if not contenido:
                continue

            datos_ia = analizar_con_comite_ia(contenido, mime, termino, pista, inicio=inicio)
            consultas_ia += 1
            if not datos_ia:
                print("   [AVISO] Comité IA no pudo analizar este archivo.")
                continue

            if not _es_relevante(datos_ia):
                print(f"   [DESCARTADO POR IA] {datos_ia.get('motivo_descarte', 'no cofrade')}")
                continue

            fecha_doc = datos_ia.get("fecha_publicacion") or doc.get("fecha_pista") or "01/01/1900"
            periodico = datos_ia.get("periodico") or doc["fuente"]
            nombre_def = calcular_nombre(fecha_doc, ext, existentes, pista)

            print(f"   -> [RELEVANTE] Subiendo a Drive personal: {nombre_def} ({periodico} - {fecha_doc})")
            subir_a_drive(contenido, nombre_def, mime)

            fecha_hoy = datetime.now().strftime("%d/%m/%Y")
            filas = []
            for it in datos_ia.get("analisis", []):
                filas.append([
                    nombre_def,
                    fecha_doc,
                    periodico,
                    it.get("cofradia", "General"),
                    it.get("resumen", ""),
                    it.get("anecdota", ""),
                    _parse_valoracion(it.get("valoracion", 5)),
                    "SIN USAR",
                    f"BOT-LV-CARM ({fecha_hoy})",
                ])

            if filas:
                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{PESTANA_DATOS}'!A:I",
                    valueInputOption="USER_ENTERED",
                    body={"values": filas},
                ).execute()

            existentes.add(nombre_def)
            guardados_total += 1
            if doc["origen"] == "LV":
                guardados_lv += 1
            else:
                guardados_carm += 1
            print(f"   -> [GUARDADO {guardados_total}/{MAX_DESCARGAS_TOTAL}] {nombre_def}")

        actualizar_termino_lv_carm(fila, pagina + 1)

    print(f"\n[FIN] Turno completado en {int(time.time() - inicio)}s | Guardados: {guardados_total} (LV: {guardados_lv}, CARM: {guardados_carm})")


if __name__ == "__main__":
    main()
