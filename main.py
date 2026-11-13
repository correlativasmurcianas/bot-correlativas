import os
import re
import io
import sys
import html
import json
import time
import base64
import requests
from urllib.parse import urlparse, parse_qs, urljoin, quote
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

GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()

GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
indice_clave = 0
carm_bloqueado = False

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
MAX_DESCARGAS_TURNO = 3
MAX_CONSULTAS_IA_TURNO = 8
MAX_SEGUNDOS_TURNO = 150

MODELOS_GEMINI = ["gemini-3.6-flash", "gemini-3.8-flash", "gemini-2.5-flash"]
STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con", "un", "una"}

ACENTOS_HISTORICOS = {
    "oraciion": "oración",
    "oracion": "oración",
    "caida": "caída",
    "sabado": "sábado",
    "miercoles": "miércoles",
    "resurrecion": "resurrección",
    "resurreccion": "resurrección",
    "perdon": "perdón",
    "nicolas": "nicolás",
    "lopez": "lópez",
    "gonzalez": "gonzález",
    "jesus": "jesús",
    "maria": "maría",
    "pasion": "pasión",
    "procesion": "procesión",
    "cofradia": "cofradía",
    "inundacion": "inundación",
    "tradicion": "tradición",
    "anton": "antón",
    "andres": "andrés",
    "agustin": "agustín",
    "tranvia": "tranvía",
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
    "azotes", "yacente", "caramelos", "oración", "huerto", "cena",
}

# --- 2. AUTENTICACIÓN GOOGLE ---
SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def get_ai_client():
    global indice_clave
    k = GEMINI_KEYS[indice_clave] if GEMINI_KEYS else ""
    return genai.Client(api_key=k)


ai_client = get_ai_client()

ias_activas = []
if GEMINI_KEYS:
    ias_activas.append("Gemini Flash")
if GROQ_API_KEY:
    ias_activas.append("Groq (Llama 4 Scout Vision + Llama 3.3 70B)")
if GITHUB_TOKEN:
    ias_activas.append("GitHub Models (GPT-4o / GPT-4o-mini)")
if OPENROUTER_API_KEY:
    ias_activas.append("OpenRouter Free")

print("==================================================")
print("  CORRELATIVAS MURCIANAS - SISTEMA MULTI-AGENTE")
print("==================================================")
print(f"-> Conectado como: {creds.service_account_email}")
print(f"-> Google Sheet: {SHEET_ID}")
print(f"-> Comité IA activo: {' | '.join(ias_activas)}")
print("==================================================")

PROMPT_ANALISTA_MURCIANO = """
Actúa como archivero experto e historiador de la Semana Santa y tradiciones de Murcia para 'Correlativas Murcianas'.

Término buscado: "{termino}"
Pista del catálogo del archivo (si aparece): "{pista_archivo}"

REGLA ESTRICTA DE FILTRADO (MUY IMPORTANTE):
1. Evalúa primero si esta página contiene REALMENTE información sobre Semana Santa, cofradías, procesiones, imaginería religiosa (Salzillo, Bussi, Roque López, González Moreno, etc.) o tradiciones históricas de Murcia relacionadas con el término.
2. Si NO trata sobre Semana Santa / historia cofrade / tradiciones de Murcia (por ejemplo: anuncios comerciales, sucesos comunes, política sin relación, actas ajenas o texto completamente ilegible), responde OBLIGATORIAMENTE:
   "es_relevante": false
   y explica en "motivo_descarte" qué contiene realmente la página.
3. Si SÍ es relevante y legible, pon "es_relevante": true, extrae la cabecera real (ej. 'El Diario de Murcia', 'Línea', 'La Verdad', 'El Liberal', 'La Paz', 'Hoja del Lunes') y la fecha exacta DD/MM/AAAA (apoyándote en la imagen y en la pista del catálogo si la página interior no lleva fecha impresa).

Devuelve ESTRICTAMENTE este JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "Nombre Diario",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de Cofradía o 'General'",
      "resumen": "Resumen riguroso del contenido histórico encontrado en la página",
      "anecdota": "Curiosidad histórica, detalle artístico o costumbrista",
      "valoracion": 8
    }
  ]
}
"""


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
    if not texto:
        return False
    t = texto.lower()
    return any(p in t for p in CONTEXTO_NAZARENO)


# --- AGENTE 1: LEXICÓGRAFO HISTORIADOR (Groq / GitHub Models / OpenRouter) ---
def agente_lexicografo_ia(termino: str):
    prompt = (
        f"Eres historiador de prensa murciana (1850-1980) y Semana Santa de Murcia. "
        f"El término de entrada (puede tener erratas ortográficas) es: '{termino}'. "
        f"Dame 3 frases cortas (2 o 3 palabras cada una, bien escritas con tildes en español) "
        f"que aparecieran literalmente en crónicas de cofradías de Murcia. "
        f"Devuelve SOLO un JSON: {{\"consultas\": [\"frase 1\", \"frase 2\", \"frase 3\"]}}"
    )
    proveedores = []
    if GROQ_API_KEY:
        proveedores.append(("Groq Lexicógrafo", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, "llama-3.3-70b-versatile"))
    if GITHUB_TOKEN:
        proveedores.append(("GitHub GPT-4o-mini Lexicógrafo", "https://models.github.ai/inference/chat/completions", GITHUB_TOKEN, "openai/gpt-4o-mini"))
    if OPENROUTER_API_KEY:
        proveedores.append(("OpenRouter Lexicógrafo", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, "openrouter/free"))

    for nombre, url, token, modelo in proveedores:
        try:
            r = requests.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"model": modelo, "messages": [{"role": "user", "content": prompt}], "temperature": 0.2},
                timeout=10,
            )
            if r.status_code == 200:
                txt = r.json()["choices"][0]["message"]["content"]
                data = _extraer_json_texto(txt)
                if data and isinstance(data.get("consultas"), list):
                    limpias = [str(c).strip() for c in data["consultas"] if str(c).strip()]
                    if limpias:
                        print(f"   [AGENTE LEXICÓGRAFO - {nombre}] Sugerencias: {limpias}")
                        return limpias[:3]
                print(f"   [{nombre} AVISO] No devolvió JSON válido: {txt[:100]}")
            else:
                print(f"   [{nombre} HTTP {r.status_code}] {r.text[:120]}")
        except Exception as e:
            print(f"   [{nombre} ERROR] {type(e).__name__}: {e}")
    return []


def construir_consultas_pandora(termino: str):
    t_orig = termino.strip()
    t_norm = normalizar_acentos_consulta(t_orig)
    t_low = t_orig.lower()
    t_norm_low = t_norm.lower()

    bases_texto = [t_norm]
    if t_norm_low != t_low:
        bases_texto.append(t_orig)

    en_tesauro = False
    for clave, sinonimos in TESAURO_MURCIANO.items():
        if clave in t_low or clave in t_norm_low:
            en_tesauro = True
            for s in sinonimos:
                if s.lower() not in [b.lower() for b in bases_texto]:
                    bases_texto.append(s)

    if not en_tesauro:
        for sug in agente_lexicografo_ia(t_norm):
            if sug.lower() not in [b.lower() for b in bases_texto]:
                bases_texto.append(sug)

    consultas = []
    vistas = set()

    def _add(q_str, desc):
        if q_str not in vistas:
            vistas.add(q_str)
            consultas.append((q_str, desc))

    for b in bases_texto:
        if " " in b:
            _add(f'"{b}"', f'frase "{b}"')
        else:
            _add(b, f"término '{b}'")

    for b in bases_texto[:3]:
        palabras = [p for p in b.split() if p.lower() not in STOP_WORDS and len(p) > 2]
        if len(palabras) >= 2:
            combo = " ".join(palabras)
            _add(combo, f"AND '{combo}'")

    return consultas[:6]


# --- AGENTE 4: COMITÉ VISUAL MULTI-IA CON ROTACIÓN ACTIVA ---
def _llamar_gemini_vision(prompt, contenido_bytes, mime_type):
    global ai_client, indice_clave
    if not GEMINI_KEYS:
        return None
    part = types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type)
    for _ in range(len(GEMINI_KEYS)):
        cambio_clave = False
        for mod in MODELOS_GEMINI:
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


def _llamar_openai_vision(nombre, url, token, modelo, prompt, contenido_bytes, mime_type, usar_json_mode=True):
    if mime_type == "application/pdf":
        return None
    b64 = base64.b64encode(contenido_bytes).decode("utf-8")
    payload = {
        "model": modelo,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
                ],
            }
        ],
        "temperature": 0.2,
    }
    if usar_json_mode:
        payload["response_format"] = {"type": "json_object"}

    try:
        print(f"   -> Analizando con {nombre} ({modelo})...")
        r = requests.post(
            url,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=30,
        )
        if r.status_code == 200:
            txt = r.json()["choices"][0]["message"]["content"]
            return _extraer_json_texto(txt)
        print(f"   [{nombre} HTTP {r.status_code}] {r.text[:140]}")
    except Exception as e:
        print(f"   [{nombre} ERROR] {type(e).__name__}: {e}")
    return None


def analizar_con_comite_ia(contenido_bytes, mime_type, termino, pista_archivo="", turno_proveedor=0):
    prompt = PROMPT_ANALISTA_MURCIANO.replace("{termino}", termino).replace(
        "{pista_archivo}", pista_archivo or "Sin metadatos previos"
    )

    proveedores = []
    if GEMINI_KEYS:
        proveedores.append(("Gemini", lambda: _llamar_gemini_vision(prompt, contenido_bytes, mime_type)))
    if GROQ_API_KEY:
        proveedores.append((
            "Groq Vision",
            lambda: _llamar_openai_vision(
                "Groq Vision",
                "https://api.groq.com/openai/v1/chat/completions",
                GROQ_API_KEY,
                "meta-llama/llama-4-scout-17b-16e-instruct",
                prompt,
                contenido_bytes,
                mime_type,
                True,
            ),
        ))
    if GITHUB_TOKEN:
        proveedores.append((
            "GitHub Models",
            lambda: _llamar_openai_vision(
                "GitHub Models",
                "https://models.github.ai/inference/chat/completions",
                GITHUB_TOKEN,
                "openai/gpt-4o-mini",
                prompt,
                contenido_bytes,
                mime_type,
                True,
            ),
        ))
    if OPENROUTER_API_KEY:
        proveedores.append((
            "OpenRouter Free",
            lambda: _llamar_openai_vision(
                "OpenRouter Free",
                "https://openrouter.ai/api/v1/chat/completions",
                OPENROUTER_API_KEY,
                "openrouter/free",
                prompt,
                contenido_bytes,
                mime_type,
                False,
            ),
        ))

    if not proveedores:
        return None

    inicio_idx = turno_proveedor % len(proveedores)
    orden = proveedores[inicio_idx:] + proveedores[:inicio_idx]
    for _, fn in orden:
        datos = fn()
        if datos:
            return datos
    return None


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
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=25)
        if r.status_code == 200:
            try:
                return r.json()
            except Exception:
                print(f"   [AVISO DRIVE] Respuesta no JSON: {r.text[:120]}")
        else:
            print(f"   [AVISO DRIVE] HTTP {r.status_code}: {r.text[:120]}")
    except Exception as e:
        print(f"   [ERROR DRIVE] {type(e).__name__}: {e}")
    return {}


def leer_archivos_existentes():
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:A"
        ).execute()
        return set(f[0].strip() for f in res.get("values", []) if f)
    except Exception:
        return set()


def leer_cola_carrusel():
    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:D"
    ).execute()
    filas = res.get("values", [])
    cola = []
    for idx, f in enumerate(filas):
        termino = f[0].strip() if len(f) > 0 and f[0] else ""
        if not termino:
            continue
        pag = int(f[1]) if len(f) > 1 and str(f[1]).isdigit() else 1
        ult = f[2].strip() if len(f) > 2 else ""
        estado = f[3].strip().upper() if len(f) > 3 else "ACTIVO"
        if estado != "PAUSADO":
            cola.append({"fila": idx + 2, "termino": termino, "pagina": pag, "fecha": ult})

    cola.sort(key=lambda x: x["fecha"] if x["fecha"] else "0000-00-00 00:00")
    return cola


def actualizar_termino(fila, pag):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID,
        range=f"'{PESTANA_CONTROL}'!B{fila}:C{fila}",
        valueInputOption="USER_ENTERED",
        body={"values": [[pag, ahora]]},
    ).execute()


def calcular_nombre(fecha_str, ext, existentes, pista=""):
    # Si la IA devolvió Desconocida pero la pista de Pandora trae fecha DD/MM/AAAA, rescatarla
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


def _crear_sesion_cffi():
    s = cffi_requests.Session(impersonate="chrome")
    s.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9",
    })
    return s


def _extraer_pista_html(html_text: str, pos_inicio_bloque: int, pos_fin_bloque: int) -> str:
    trozo = re.sub(r"<[^>]+>", " ", html_text[pos_inicio_bloque:pos_fin_bloque])
    trozo = html.unescape(re.sub(r"\s+", " ", trozo)).strip()
    # Buscar primero cabecera+fecha típica de Pandora ("Diario de Murcia, El > 16/1/1880 > página 4")
    m_cat = re.search(r"([A-ZÁÉÍÓÚÑ][^>]{3,60}>\s*\d{1,2}/\d{1,2}/\d{4}[^>]{0,40})", trozo)
    if m_cat:
        return m_cat.group(1).strip()
    return trozo[:300]


def _extraer_docs_archivo_murcia(html_text: str, base_am: str, q_usada: str):
    matches = list(re.finditer(r'href=["\']([^"\']*viewer\.vm[^"\']*)["\']', html_text, re.I))
    interiores, portadas, vistos = [], [], set()
    for i, m in enumerate(matches):
        h = m.group(1).replace("&amp;", "&")
        qs = parse_qs(urlparse(urljoin(base_am + "/", h)).query)
        did = (qs.get("id") or [None])[0]
        pag = (qs.get("page") or ["1"])[0]
        if did and did.isdigit() and f"{did}_{pag}" not in vistos:
            vistos.add(f"{did}_{pag}")
            lim_izq = matches[i - 1].end() if i > 0 else max(0, m.start() - 120)
            lim_der = matches[i + 1].start() if i + 1 < len(matches) else min(len(html_text), m.end() + 650)
            pista = _extraer_pista_html(html_text, lim_izq, lim_der)
            item = {
                "fuente": "Archivo Municipal de Murcia",
                "id": did,
                "pagina": pag,
                # En archivo.murcia.es high.raw devuelve 0 bytes; medium.raw entrega el JPG completo legible
                "url_high": f"{base_am}/medium.raw?id={did}&page={pag}",
                "url_img": f"{base_am}/medium.raw?id={did}&page={pag}",
                "pista": pista,
                "termino_exitoso": q_usada,
            }
            (portadas if pag == "1" else interiores).append(item)
    return interiores + portadas


def buscar_paginas_con_sinonimos_murcianos(termino, pagina, inicio):
    global carm_bloqueado
    offset = (pagina - 1) * 10
    consultas = construir_consultas_pandora(termino)
    print(f"-> Consultas de precisión a probar: {[c[0] for c in consultas]}")

    s = _crear_sesion_cffi()
    hubo_error_red = False

    # 1) ARCHIVO MUNICIPAL DE MURCIA
    base_am = "https://archivo.murcia.es/fondos"
    try:
        s.get(f"{base_am}/index.vm?view=hemeroteca&lang=es", timeout=10)
        for q, desc in consultas:
            if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                return [], hubo_error_red
            url = (
                f"{base_am}/results.vm?o=AND&w={quote(q)}&f=text&l=15"
                f"&t=%2Bcreation&g=pages&s={offset}&c=1&lang=es&view=hemeroteca"
            )
            r = s.get(url, timeout=12)
            docs = _extraer_docs_archivo_murcia(r.text, base_am, q) if r.status_code == 200 else []
            print(f"   [Archivo Murcia] ({desc}) -> HTTP {r.status_code} | {len(docs)} páginas")
            if docs:
                return docs, False
    except Exception as e:
        hubo_error_red = True
        print(f"   [Archivo Murcia ERROR] {type(e).__name__}: {e}")

    # 2) HEMEROTECA REGIONAL DE MURCIA
    base_reg = "http://hemeroteca.regmurcia.com"
    try:
        s.get(f"{base_reg}/index.vm?lang=es", timeout=10)
        for q, desc in consultas:
            if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                return [], hubo_error_red
            url = f"{base_reg}/results.vm?o=AND&w={quote(q)}&f=text&g=pages&view=hemeroteca&l=15&s={offset}&lang=es"
            r = s.get(url, timeout=12)
            print(f"   [RegMurcia] ({desc}) -> HTTP {r.status_code} ({len(r.text)} bytes)")
            if r.status_code == 200:
                resultados, vistos = [], set()
                matches = list(re.finditer(r'href=["\']([^"\']*(?:page|issue)\.vm[^"\']*)["\']', r.text, re.I))
                for idx, m in enumerate(matches[:8]):
                    if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                        break
                    full = urljoin(base_reg + "/", m.group(1).replace("&amp;", "&"))
                    parsed = urlparse(full)
                    qs = parse_qs(parsed.query)
                    did = (qs.get("id") or [None])[0]
                    if not did or not did.isdigit() or did in vistos:
                        continue
                    vistos.add(did)
                    lim_izq = matches[idx - 1].end() if idx > 0 else max(0, m.start() - 120)
                    lim_der = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(r.text), m.end() + 500)
                    pista = _extraer_pista_html(r.text, lim_izq, lim_der)

                    if "page.vm" in parsed.path:
                        try:
                            rp = s.get(full, timeout=8)
                            if not tiene_contexto_nazareno(rp.text):
                                continue
                        except Exception:
                            pass
                        resultados.append({
                            "fuente": "Hemeroteca RegMurcia",
                            "id": did,
                            "pagina": "OCR",
                            "url_high": f"{base_reg}/high.raw?id={did}",
                            "url_img": f"{base_reg}/medium.raw?id={did}",
                            "pista": pista,
                            "termino_exitoso": q,
                        })
                    else:
                        pag = (qs.get("page") or ["2"])[0]
                        resultados.append({
                            "fuente": "Hemeroteca RegMurcia",
                            "id": did,
                            "pagina": pag,
                            "url_high": f"{base_reg}/high.raw?id={did}&page={pag}",
                            "url_img": f"{base_reg}/medium.raw?id={did}&page={pag}",
                            "pista": pista,
                            "termino_exitoso": q,
                        })
                if resultados:
                    return resultados, False
    except Exception as e:
        hubo_error_red = True
        print(f"   [RegMurcia ERROR] {type(e).__name__}: {e}")

    # 3) HISPANA SRU
    for q, desc in consultas[:2]:
        if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            return [], hubo_error_red
        try:
            q_sru = q if q.startswith('"') else f'"{q}"'
            r = s.get(
                "https://hispana.mcu.es/es/sru/sru.do",
                params={
                    "version": "1.1",
                    "operation": "searchRetrieve",
                    "query": f"Murcia AND {q_sru}",
                    "startRecord": offset + 1,
                    "maximumRecords": 10,
                },
                timeout=12,
            )
            print(f"   [Hispana SRU] ({desc}) -> HTTP {r.status_code}")
            if r.status_code == 200:
                urls_raw = re.findall(
                    r'https?://archivo\.murcia\.es/fondos/(?:medium\.raw|viewer\.vm)\?id=([0-9]+)',
                    r.text,
                )
                resultados = [
                    {
                        "fuente": "Hispana -> Archivo Murcia",
                        "id": did,
                        "pagina": "1",
                        "url_high": f"https://archivo.murcia.es/fondos/medium.raw?id={did}",
                        "url_img": f"https://archivo.murcia.es/fondos/medium.raw?id={did}",
                        "pista": f"Registro Hispana para {q}",
                        "termino_exitoso": q,
                    }
                    for did in dict.fromkeys(urls_raw)
                ]
                if resultados:
                    return resultados, False
        except Exception as e:
            hubo_error_red = True
            print(f"   [Hispana ERROR] {type(e).__name__}: {e}")

    # 4) ARCHIVO GENERAL REGIÓN DE MURCIA
    if not carm_bloqueado and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        try:
            r = s.get(
                "https://archivogeneral.carm.es/archivoGeneral/arg.busqueda_avanzada",
                params={"texto": f"{normalizar_acentos_consulta(termino)} semana santa"},
                timeout=5,
            )
            if r.status_code == 200:
                imgs = re.findall(
                    r'https?://archivogeneral\.carm\.es/imagenes/[^"\'\s<>]+\.(?:jpg|jpeg|png)',
                    r.text,
                    re.I,
                )
                resultados = [
                    {
                        "fuente": "Archivo General Región de Murcia",
                        "id": img.split("/")[-1],
                        "pagina": "1",
                        "url_high": img,
                        "url_img": img,
                        "pista": f"Fotografía AGRM para {termino}",
                        "termino_exitoso": termino,
                    }
                    for img in dict.fromkeys(imgs)
                ]
                if resultados:
                    return resultados, False
        except Exception:
            carm_bloqueado = True
            print("   [AGRM CARM] WAF activo desde este runner; omitido el resto del turno.")

    return [], hubo_error_red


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


def descargar_facsimil(doc):
    s = _crear_sesion_cffi()
    s.headers.update({"Accept": "image/*,application/pdf"})
    urls = [doc["url_high"]] if doc["url_high"] == doc["url_img"] else [doc["url_high"], doc["url_img"]]
    for url in urls:
        try:
            r = s.get(url, timeout=14)
            tam = len(r.content)
            if r.status_code == 200 and 3000 < tam < 15_000_000:
                if r.content.startswith(b"\xff\xd8\xff"):
                    print(f"   -> Facsímil JPG descargado ({tam // 1024} KB)")
                    return _optimizar_imagen_para_ia(r.content), "jpg", "image/jpeg"
                if r.content.startswith(b"%PDF"):
                    print(f"   -> Facsímil PDF descargado ({tam // 1024} KB)")
                    return r.content, "pdf", "application/pdf"
            print(f"   [DESC DEBUG] HTTP {r.status_code}, {tam} bytes")
        except Exception as e:
            print(f"   [DESC ERROR] {type(e).__name__}: {e}")
    return None, None, None


def _parse_valoracion(val):
    try:
        m = re.search(r"\d+", str(val))
        return max(1, min(10, int(m.group()))) if m else 5
    except Exception:
        return 5


def _es_relevante(datos_ia: dict) -> bool:
    val = datos_ia.get("es_relevante", True)
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in {"true", "1", "si", "sí"}


def main():
    inicio = time.time()
    existentes = leer_archivos_existentes()

    cola = leer_cola_carrusel()
    if not cola:
        print("[INFO] No hay términos activos en Control_Bot.")
        return

    print("==================================================")
    print(f"CARRUSEL ACTIVO: {len(cola)} términos | Límite tiempo: {MAX_SEGUNDOS_TURNO}s")
    print("==================================================")

    guardados = 0
    consultas_ia = 0

    for tarea in cola:
        if guardados >= MAX_DESCARGAS_TURNO or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break

        termino = tarea["termino"]
        pagina = tarea["pagina"]
        fila = tarea["fila"]

        print(f"\n[PROBANDO TURNO] '{termino}' | Página: {pagina}")
        documentos, hubo_error_red = buscar_paginas_con_sinonimos_murcianos(termino, pagina, inicio)

        if not documentos:
            if hubo_error_red:
                print(f"-> Fallo de red consultando '{termino}'. Se mantiene en página {pagina}.")
                actualizar_termino(fila, pagina)
            else:
                print(f"-> Sin resultados históricos exactos para '{termino}'. Pasando al siguiente...")
                actualizar_termino(fila, pagina + 1)
            continue

        termino_usado = documentos[0].get("termino_exitoso", termino)
        print(f"-> [CANDIDATOS: {len(documentos)}] Encontrados con: '{termino_usado}'")

        for doc in documentos[:6]:
            if guardados >= MAX_DESCARGAS_TURNO or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break

            print(f"\nDescargando ({doc['fuente']}) id={doc['id']} pág={doc['pagina']}...")
            if doc.get("pista"):
                print(f"   [PISTA CATÁLOGO] {doc['pista'][:180]}")

            contenido, ext, mime = descargar_facsimil(doc)
            if not contenido:
                continue

            datos_ia = analizar_con_comite_ia(
                contenido, mime, termino, doc.get("pista", ""), turno_proveedor=consultas_ia
            )
            consultas_ia += 1
            if not datos_ia:
                print("   [AVISO] Ninguna IA del comité pudo analizar este archivo.")
                continue

            if not _es_relevante(datos_ia):
                print(f"   [DESCARTADO POR IA] No es Semana Santa/Murcia: {datos_ia.get('motivo_descarte', 'sin detalle')}")
                continue

            fecha_doc = datos_ia.get("fecha_publicacion", "01/01/1900")
            periodico = datos_ia.get("periodico", doc["fuente"])
            nombre_def = calcular_nombre(fecha_doc, ext, existentes, doc.get("pista", ""))

            print(f"   -> [RELEVANTE] Subiendo a Drive personal: {nombre_def} ({periodico} - {fecha_doc})...")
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
                    f"BOT ({fecha_hoy})",
                ])

            if filas:
                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{PESTANA_DATOS}'!A:I",
                    valueInputOption="USER_ENTERED",
                    body={"values": filas},
                ).execute()

            existentes.add(nombre_def)
            guardados += 1
            print(f"   -> [GUARDADO {guardados}/{MAX_DESCARGAS_TURNO}] Registrado en Sheet y Drive: {nombre_def}")

        actualizar_termino(fila, pagina + 1)

    duracion = int(time.time() - inicio)
    print("\n==================================================")
    print(f"[FIN] Turno completado en {duracion} segundos.")
    print(f"Archivos reales válidos guardados hoy: {guardados}")
    print("==================================================")


if __name__ == "__main__":
    main()
