import os
import re
import io
import sys
import html
import json
import time
import base64
import unicodedata
import requests
import pymupdf
from bs4 import BeautifulSoup
from urllib.parse import urlparse, parse_qs, urljoin, quote
from datetime import datetime
from PIL import Image
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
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
carm_bloqueado = False
gemini_fallos_consecutivos = 0
gemini_caido = False

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
PESTANA_MEMORIA = "Memoria_Bots"
PESTANA_CURSORES = "Cursor_Anos_Bots"

ANIO_INICIO_HISTORICO = 1850
MAX_DESCARGAS_TURNO = 3
MAX_CONSULTAS_IA_TURNO = 8
MAX_SEGUNDOS_TURNO = 160
MAX_PAGINAS_AVANCE = 4
MAX_TERMINOS_TURNO = 12

MODELOS_GEMINI = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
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
    "mayordomo": ["mayordomo cofradia murcia", "mayordomo semana santa murcia"],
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
    "fe": ["Cofradía de la Fe Murcia", "Cristo de la Fe Capuchinos", "Santísimo Cristo de la Fe", "Cofradía de la Fe"],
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
    "estante", "estantes", "cabo de varas", "trono",
    "salzillo", "bussi", "roque lopez", "roque lópez", "gonzalez moreno",
    "cristo", "virgen", "dolorosa", "soledad", "viernes santo",
    "jueves santo", "miercoles santo", "miércoles santo", "martes santo",
    "lunes santo", "domingo de ramos", "resucitado", "santo entierro",
    "sepulcro", "penitente", "túnica", "tunica", "capirote", "capuz",
    "auroros", "coloraos", "sangre", "perdon", "perdón", "caridad",
    "esperanza", "misericordia", "servitas", "despojado", "caída", "caida",
    "azotes", "yacente", "caramelos", "oración", "huerto", "cena", "verónica",
}

CONTEXTO_COFRADE_ESTRICTO = {
    "semana santa", "cofradia", "cofradía", "archicofradia", "archicofradía",
    "hermandad", "procesion", "procesión", "procesiones", "nazareno", "nazarenos",
    "salzillo", "bussi", "roque lopez", "roque lópez", "gonzalez moreno",
    "capirote", "capuz", "estante", "cabo de varas", "cabo de andas",
    "viernes santo", "jueves santo", "miercoles santo", "miércoles santo",
    "martes santo", "lunes santo", "domingo de ramos", "santo entierro",
    "cabildo superior", "desfile procesional", "trono", "coloraos", "servitas",
}

TERMINOS_INEQUIVOCOS = {
    "cofradia", "cofradía", "hermandad", "salzillo", "nazareno", "nazarenos",
    "semana santa", "procesion", "procesión", "dolorosa", "veronica", "verónica",
    "oracion", "oración", "caida", "caída", "sepulcro", "servitas", "coloraos",
    "resucitado", "perdon", "perdón", "caridad", "esperanza", "misericordia",
    "estante", "estantes", "cabo de varas", "capirote", "bussi", "roque lopez",
    "roque lópez", "san juan", "la cena", "cristo", "virgen", "auroros",
    "tunica", "túnica", "bando de la huerta", "riada",
}

FALSOS_POSITIVOS_ADMIN = {
    "trafico", "tráfico", "licencias de conduccion", "licencias de conducción",
    "permisos de conduccion", "permisos de conducción", "permiso de conducir",
    "carnet de conducir", "jefatura provincial de trafico", "vehiculo", "vehículo",
    "automovil", "automóvil", "matricula", "matrícula", "quintas", "reemplazo",
    "servicio militar", "cedula personal", "cédula personal", "padron", "padrón",
    "pasaporte", "expediente academico", "expediente académico", "oposiciones",
    "catastro", "contribucion rustica", "contribución rústica", "licencia de apertura",
    "licencia de obras", "subasta de obras", "multa", "denuncia",
    "boletin oficial de la provincia", "boletín oficial de la provincia",
    "profugos", "prófugos", "requisitorias", "pozos artesianos", "boletin de minas",
    "illustrated london news", "maniobras", "simulacro", "rescate naval", "naufragio",
}

FALSOS_POSITIVOS_PISTA = {
    "hoguera", "hogueras", "verbena", "noche de san juan",
    "paso doble", "pasodoble", "monárquicos", "republicanos",
    "partido de fútbol", "liga de fútbol",
}

OTROS_MUNICIPIOS = {
    "voz de fortuna", "fortuna", "cartagena", "lorca", "cieza", "jumilla",
    "yecla", "totana", "caravaca", "cehegin", "cehegín", "abaran", "abarán",
    "mula", "bullas", "alhama de murcia", "alcantarilla", "molina de segura",
    "aguilas", "águilas", "mazarron", "mazarrón", "san javier", "san pedro del pinatar",
    "torre pacheco", "la union", "la unión", "archena", "calasparra", "moratalla",
    "pliego", "librilla", "blanca", "ricote", "ulea", "ojos", "ojós",
    "paso azul", "paso blanco", "marrajos", "californios", "resucitado de cartagena",
}

MARCADORES_MURCIA_CAPITAL = {
    "ciudad de murcia", "capital del segura", "murcia capital",
    "cabildo superior de cofradias de murcia", "cabildo superior de cofradias",
    "san nicolas", "san antolin", "san andres", "san bartolome", "san esteban",
    "san lorenzo", "santa eulalia", "el carmen", "san juan de dios", "capuchinos",
    "iglesia de jesus", "museo salzillo", "los coloraos", "los salzillos",
    "semana santa de murcia", "semana santa murciana", "procesiones de murcia",
}

# --- 2. AUTENTICACIÓN GOOGLE ---
SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def _sheets_exec_seguro(request_obj):
    for intento in range(3):
        try:
            return request_obj.execute()
        except HttpError as e:
            status = getattr(e.resp, "status", None)
            if status in (429, 500, 503) and intento < 2:
                espera = 25 * (intento + 1)
                print(f"   [SHEETS CUOTA HTTP {status}] Esperando {espera}s antes de reintentar...")
                time.sleep(espera)
                continue
            raise


def get_ai_client():
    global indice_clave
    k = GEMINI_KEYS[indice_clave] if GEMINI_KEYS else ""
    return genai.Client(api_key=k, http_options=types.HttpOptions(timeout=18_000))


ai_client = get_ai_client()

ias_activas = []
if GEMINI_KEYS:
    ias_activas.append("Gemini Flash (Visión)")
if GROQ_API_KEY:
    ias_activas.append("Groq (Lexicógrafo + Visión)")
if OPENROUTER_API_KEY:
    ias_activas.append("OpenRouter Free (Respaldo)")

print("==================================================")
print("  CORRELATIVAS MURCIANAS - BOT 1 (ARCHIVOS REGIONALES)")
print("==================================================")
print(f"-> Conectado como: {creds.service_account_email}")
print(f"-> Google Sheet: {SHEET_ID}")
print(f"-> Comité IA activo: {' | '.join(ias_activas)}")
print("==================================================")

PROMPT_ANALISTA_MURCIANO = """
Actúa como archivero experto e historiador de la Semana Santa y tradiciones de la CIUDAD DE MURCIA (Murcia capital) para 'Correlativas Murcianas'.

Término buscado: "{termino}"
Pista del catálogo del archivo (si aparece): "{pista_archivo}"

REGLAS ESTRICTAS DE CERO INVENCIÓN Y FILTRADO (MUY IMPORTANTE):
1. PROHIBIDO USAR TU MEMORIA EXTERNA O CONOCIMIENTO PREVIO: Resume EXCLUSIVAMENTE los hechos, nombres, imagineros y detalles que aparezcan LITERALMENTE impresos y legibles dentro de la página adjunta. Nunca completes ni añadas datos que no estén escritos en este documento.
2. ÁMBITO GEOGRÁFICO ESTRICTO — SOLO MURCIA CAPITAL: Aunque coincida el nombre de la cofradía (ej. 'Perdón', 'Sepulcro', 'Sangre', 'Servitas', 'Jesús') o sea prensa de la Región, si trata sobre OTRO municipio (Fortuna, Cartagena, Lorca, Cieza, Jumilla, Yecla, Mula, Totana, Caravaca, Alcantarilla, etc.), responde OBLIGATORIAMENTE "es_relevante": false y explica en "motivo_descarte" a qué municipio pertenece.
3. Si la página adjunta es SOLO una portada/sumario con apenas un titular breve o llamada a página interior sin el artículo desarrollado en la propia página, O si es un expediente administrativo ajeno (tráfico, permisos de conducir, quintas, padrones, maniobras navales), O si no trata sobre Semana Santa / historia cofrade / tradiciones de Murcia capital, responde OBLIGATORIAMENTE "es_relevante": false.
4. Si SÍ contiene un artículo o información legible y desarrollada sobre Murcia capital, pon "es_relevante": true, extrae la cabecera real (ej. 'El Diario de Murcia', 'Las Provincias de Levante', 'El Eco de Cartagena', 'El Noticiero', 'Línea', 'La Verdad', 'El Liberal', 'La Paz', 'El Tiempo') y la fecha exacta DD/MM/AAAA (si la página interior no tiene fecha impresa, usa la pista del catálogo).
{regla_cofradia_objetivo}
Devuelve ESTRICTAMENTE este JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "Nombre Diario",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de Cofradía o 'General'",
      "resumen": "Resumen riguroso basado SOLO en el texto impreso en el archivo",
      "anecdota": "Curiosidad histórica o detalle literal presente en el documento",
      "valoracion": 8
    }
  ]
}
"""


def _limpiar_str(texto: str) -> str:
    nfkd = unicodedata.normalize("NFD", str(texto or ""))
    return "".join(c for c in nfkd if unicodedata.category(c) != "Mn").lower().strip()


def _slug_cursor(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _limpiar_str(texto)).strip("_")[:32]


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


def _normalizar_fecha_str(fecha_str: str) -> str:
    s = str(fecha_str or "").strip()
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12 and 1800 <= y <= 2100:
            return f"{d:02d}/{mo:02d}/{y:04d}"
    m_iso = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)-(\d{2})-(\d{2})\b", s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            return f"{d:02d}/{mo:02d}/{y:04d}"
    return ""


def _tupla_fecha(fecha_str: str) -> tuple:
    norm = _normalizar_fecha_str(fecha_str)
    if norm:
        d, mo, y = norm.split("/")
        return (int(y), int(mo), int(d))
    m_y = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", str(fecha_str or ""))
    if m_y:
        return (int(m_y.group(1)), 12, 31)
    return (9999, 12, 31)


def _anio_de_fecha(fecha_str: str) -> int:
    t = _tupla_fecha(fecha_str)
    return t[0] if t[0] < 9999 else 0


def construir_tareas_cofradia_objetivo(cola_base, objetivo: str):
    clave = _clave_cofradia(objetivo)
    consultas = list(TERMINOS_POR_COFRADIA.get(clave, [objetivo]))
    if objetivo.strip() and objetivo.strip() not in consultas:
        consultas.append(objetivo.strip())

    coinciden = []
    vistas = set()
    for item in cola_base:
        t_low = _limpiar_str(item["termino"])
        if clave in t_low or (clave == "fe" and re.search(r"\bfe\b", t_low)):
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


def tiene_contexto_cofrade_estricto(texto: str) -> bool:
    t = _limpiar_str(texto)
    return bool(t) and any(p in t for p in CONTEXTO_COFRADE_ESTRICTO)


def es_expediente_admin_ajeno(texto: str) -> bool:
    t = _limpiar_str(texto)
    if not t:
        return False
    if any(adm in t for adm in FALSOS_POSITIVOS_ADMIN):
        return not tiene_contexto_cofrade_estricto(t)
    return False


def es_de_otro_municipio(texto: str) -> bool:
    t = _limpiar_str(texto)
    if not t:
        return False
    t_eval = re.sub(r"diocesis de cartagena|archivo municipal de cartagena", " ", t)
    tiene_otro = any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS)
    if not tiene_otro:
        return False
    if "voz de fortuna" in t_eval:
        return True
    return not any(cap in t_eval for cap in MARCADORES_MURCIA_CAPITAL)


def es_falso_positivo_obvio(pista: str) -> bool:
    if not pista:
        return False
    if es_expediente_admin_ajeno(pista) or es_de_otro_municipio(pista):
        return True
    p = pista.lower()
    return any(fp in p for fp in FALSOS_POSITIVOS_PISTA) and not tiene_contexto_cofrade_estricto(p)


# --- AGENTE 1: LEXICÓGRAFO HISTORIADOR (Groq GPT-OSS 120B -> OpenRouter) ---
def agente_lexicografo_ia(termino: str):
    prompt = (
        f"Eres historiador de prensa murciana (1850-1980) y Semana Santa de Murcia. "
        f"El término de entrada (puede tener erratas ortográficas) es: '{termino}'. "
        f"Dame 3 frases cortas (2 o 3 palabras cada una, bien escritas con tildes en español) "
        f"que aparecieran literalmente en crónicas de cofradías de Murcia. "
        f"Prohibido usar frases poéticas o genéricas como 'Gran devoción' o 'Lágrimas de fe'; "
        f"usa únicamente advocaciones, parroquias, imagineros o sinónimos cofrades exactos de ese término en Murcia. "
        f"Devuelve SOLO un JSON: {{\"consultas\": [\"frase 1\", \"frase 2\", \"frase 3\"]}}"
    )
    proveedores = []
    if GROQ_API_KEY:
        proveedores.append(("Groq GPT-OSS-120B", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, "openai/gpt-oss-120b"))
    if OPENROUTER_API_KEY:
        proveedores.append(("OpenRouter Lexicógrafo", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, "openrouter/free"))

    for nombre, url, token, modelo in proveedores:
        try:
            r = cffi_requests.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"model": modelo, "messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "max_tokens": 900},
                timeout=12,
            )
            if r.status_code == 200:
                txt = r.json()["choices"][0]["message"].get("content") or ""
                data = _extraer_json_texto(txt)
                if data and isinstance(data.get("consultas"), list):
                    limpias = [str(c).strip() for c in data["consultas"] if str(c).strip()]
                    if limpias:
                        print(f"   [AGENTE LEXICÓGRAFO - {nombre}] Sugerencias: {limpias}")
                        return limpias[:3]
        except Exception as e:
            print(f"   [{nombre} ERROR] {type(e).__name__}: {e}")
    return []


def construir_consultas_pandora(termino: str):
    t_orig = re.sub(r"\s+", " ", re.sub(r"[()\[\]]", " ", termino)).strip()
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

    consultas, vistas = [], set()

    def _add(q_str, desc):
        if q_str not in vistas:
            vistas.add(q_str)
            consultas.append((q_str, desc))

    es_inequivoco = any(ti in t_norm_low for ti in TERMINOS_INEQUIVOCOS)
    if not es_inequivoco:
        _add(f'"{t_norm}" procesión', f'ancla "{t_norm}" + procesión')
        _add(f'"{t_norm}" cofradía', f'ancla "{t_norm}" + cofradía')
        _add(f'{t_norm} "Semana Santa"', f'ancla {t_norm} + Semana Santa')
        _add(f'{t_norm} cofradía', f'ancla {t_norm} + cofradía')

    for b in bases_texto:
        if " " in b:
            _add(f'"{b}"', f'frase "{b}"')
        else:
            _add(b, f"término '{b}'")

    for b in bases_texto[:2]:
        palabras = [p for p in b.split() if p.lower() not in STOP_WORDS and len(p) > 2]
        if len(palabras) >= 2:
            combo = " ".join(palabras)
            _add(combo, f"AND '{combo}'")

    return consultas[:7]


# --- AGENTE 4: COMITÉ VISUAL MULTI-IA CON CORTAFUEGOS ---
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


def _pdf_a_jpg(pdf_bytes: bytes) -> bytes | None:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        if len(doc) == 0:
            return None
        return doc[0].get_pixmap(dpi=150).tobytes("jpeg", jpg_quality=85)
    except Exception:
        return None


def _llamar_gemini_vision(prompt, contenido_bytes, mime_type, inicio):
    global ai_client, indice_clave, gemini_fallos_consecutivos, gemini_caido
    if not GEMINI_KEYS or gemini_caido:
        return None
    part = types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type)
    hubo_error_503 = False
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
                    gemini_fallos_consecutivos = 0
                    return datos
            except Exception as e:
                err = str(e)
                print(f"   [Gemini {mod}] {err[:130]}")
                if any(c in err for c in ("503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED")):
                    hubo_error_503 = True
                if "429" in err or "RESOURCE_EXHAUSTED" in err:
                    if indice_clave + 1 < len(GEMINI_KEYS):
                        indice_clave += 1
                        ai_client = get_ai_client()
                        cambio_clave = True
                        break
                    break
        if not cambio_clave:
            break
    if hubo_error_503:
        gemini_fallos_consecutivos += 1
        if gemini_fallos_consecutivos >= 2:
            gemini_caido = True
            print("   [CORTAFUEGOS IA] Gemini saturado (503/504); usando Groq/OpenRouter el resto del turno.")
    return None


def _llamar_respaldo_vision(prompt, contenido_bytes, mime_type):
    img_bytes = contenido_bytes
    img_mime = mime_type
    if mime_type == "application/pdf":
        img_bytes = _pdf_a_jpg(contenido_bytes)
        if not img_bytes:
            return None
        img_mime = "image/jpeg"
    b64 = base64.b64encode(_optimizar_imagen_para_ia(img_bytes)).decode("utf-8")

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
                    "max_tokens": 900,
                },
                timeout=22,
            )
            if r.status_code == 200:
                txt = r.json()["choices"][0]["message"].get("content") or ""
                datos = _extraer_json_texto(txt)
                if datos:
                    return datos
        except Exception as e:
            print(f"   [{nombre} ERROR] {type(e).__name__}: {e}")
    return None


def analizar_con_comite_ia(contenido_bytes, mime_type, termino, pista_archivo="", inicio=0.0):
    regla_obj = ""
    if COFRADIA_OBJETIVO:
        regla_obj = (
            f"5. FILTRO ESTRICTO DE COFRADÍA OBJETIVO: El usuario busca específicamente sobre '{COFRADIA_OBJETIVO}'. "
            "Si el documento trata únicamente de otra cofradía o hermandad distinta (sin mencionar la buscada), "
            'responde OBLIGATORIAMENTE "es_relevante": false.\n'
        )
    prompt = (
        PROMPT_ANALISTA_MURCIANO
        .replace("{termino}", termino)
        .replace("{pista_archivo}", pista_archivo or "Sin metadatos previos")
        .replace("{regla_cofradia_objetivo}", regla_obj)
    )

    if GEMINI_KEYS and not gemini_caido and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        datos = _llamar_gemini_vision(prompt, contenido_bytes, mime_type, inicio)
        if datos:
            return datos

    if (GROQ_API_KEY or OPENROUTER_API_KEY) and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        return _llamar_respaldo_vision(prompt, contenido_bytes, mime_type)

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
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=(8, 22))
        if r.status_code == 200:
            return r.json()
        print(f"   [AVISO DRIVE] HTTP {r.status_code}: {r.text[:120]}")
    except Exception as e:
        print(f"   [ERROR DRIVE] {type(e).__name__}: {e}")
    return {}


# --- MEMORIA PERSISTENTE EN SHEETS (CON BATCHING ANTI-429) ---
def asegurar_pestana_sheet(nombre_pestana: str, cabeceras: list):
    try:
        meta = _sheets_exec_seguro(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
        titulos = [s["properties"]["title"] for s in meta.get("sheets", [])]
        if nombre_pestana not in titulos:
            _sheets_exec_seguro(sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"requests": [{"addSheet": {"properties": {"title": nombre_pestana}}}]},
            ))
            _sheets_exec_seguro(sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{nombre_pestana}'!A1",
                valueInputOption="USER_ENTERED",
                body={"values": [cabeceras]},
            ))
    except Exception as e:
        print(f"   [AVISO SHEET {nombre_pestana}] {e}")


def leer_estado_hemeroteca():
    existentes, fechas_cofradia, fechas_fuente = set(), set(), set()
    try:
        res = _sheets_exec_seguro(sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:D"
        ))
        for f in res.get("values", []):
            if not f:
                continue
            arch = str(f[0]).strip() if len(f) > 0 else ""
            fecha = _normalizar_fecha_str(f[1]) if len(f) > 1 else ""
            fuente = _limpiar_str(f[2]) if len(f) > 2 else ""
            cof = _clave_cofradia(f[3]) if len(f) > 3 else ""
            if arch:
                existentes.add(arch)
            if fecha and cof:
                fechas_cofradia.add((fecha, cof))
            if fecha and fuente:
                fechas_fuente.add((fecha, fuente))
    except Exception:
        pass
    return existentes, fechas_cofradia, fechas_fuente


def leer_memoria_bots():
    asegurar_pestana_sheet(PESTANA_MEMORIA, ["Clave_Doc", "Bot", "Fecha_Doc", "Estado", "Fecha_Registro"])
    vistos = set()
    try:
        res = _sheets_exec_seguro(sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A2:A"
        ))
        for f in res.get("values", []):
            if f and f[0]:
                vistos.add(str(f[0]).strip())
    except Exception:
        pass
    return vistos


def leer_todos_cursores() -> dict:
    asegurar_pestana_sheet(
        PESTANA_CURSORES,
        ["Clave_Cursor", "Anio_Actual", "Pagina_Actual", "Ultima_Fecha", "Estado", "Actualizado"],
    )
    anio_hoy = datetime.now().year
    cache = {}
    try:
        res = _sheets_exec_seguro(sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A2:F"
        ))
        for idx, f in enumerate(res.get("values", [])):
            if not f or not str(f[0]).strip():
                continue
            clave = str(f[0]).strip()
            anio_raw = int(f[1]) if len(f) > 1 and str(f[1]).strip().isdigit() else ANIO_INICIO_HISTORICO
            anio = ANIO_INICIO_HISTORICO if (anio_raw < ANIO_INICIO_HISTORICO or anio_raw > anio_hoy) else anio_raw
            pag = int(f[2]) if len(f) > 2 and str(f[2]).strip().isdigit() else 1
            if anio != anio_raw:
                pag = 1
            ult = str(f[3]).strip() if len(f) > 3 else ""
            if clave not in cache:
                cache[clave] = {"fila": idx + 2, "anio": anio, "pagina": max(1, pag), "ultima_fecha": ult}
    except Exception:
        pass
    return cache


def obtener_cursor_cache(cache: dict, clave_cursor: str, anio_defecto: int) -> dict:
    if clave_cursor in cache:
        return cache[clave_cursor]
    return {"fila": None, "anio": anio_defecto, "pagina": 1, "ultima_fecha": ""}


def volcar_pendientes_sheets(memoria_buffer: list, updates_batch: list, nuevos_cursores: list):
    try:
        if updates_batch:
            _sheets_exec_seguro(sheets_svc.spreadsheets().values().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"valueInputOption": "USER_ENTERED", "data": updates_batch},
            ))
        if nuevos_cursores:
            _sheets_exec_seguro(sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_CURSORES}'!A:F",
                valueInputOption="USER_ENTERED",
                body={"values": nuevos_cursores},
            ))
        if memoria_buffer:
            _sheets_exec_seguro(sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_MEMORIA}'!A:E",
                valueInputOption="USER_ENTERED",
                body={"values": memoria_buffer},
            ))
    except Exception as e:
        print(f"   [AVISO VOLCADO SHEETS] {e}")


def leer_cola_carrusel():
    res = _sheets_exec_seguro(sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:D"
    ))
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


def _crear_sesion_cffi():
    s = cffi_requests.Session(impersonate="chrome")
    s.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9",
    })
    return s


def _extraer_pista_html(html_text: str, pos_inicio: int, pos_fin: int) -> str:
    crudo = html_text[pos_inicio:pos_fin]
    crudo = re.sub(r"^[^<]*>", " ", crudo)
    crudo = re.sub(r"<[^>]*$", " ", crudo)
    trozo = re.sub(r"<[^>]+>", " ", crudo)
    trozo = html.unescape(re.sub(r"\s+", " ", trozo)).strip()
    return trozo[:320]


def _priorizar_candidatos(docs: list[dict]) -> list[dict]:
    def _peso(doc):
        pista = doc.get("pista", "").lower()
        fecha_ord = _tupla_fecha(doc.get("fecha_pista") or pista)
        falso = 1 if es_falso_positivo_obvio(pista) else 0
        tiene_cofrade = 0 if tiene_contexto_cofrade_estricto(pista) else 1
        es_portada = 1 if str(doc.get("pagina")) == "1" else 0
        return (falso, fecha_ord, tiene_cofrade, es_portada)
    return sorted(docs, key=_peso)


def _extraer_docs_pandora_generico(html_text: str, base_url: str, fuente: str, prefijo_clave: str, q_usada: str):
    docs, vistos = [], set()
    matches = list(re.finditer(r'href=["\']([^"\']*viewer\.vm[^"\']*)["\']', html_text, re.I))
    for i, m in enumerate(matches):
        h = m.group(1).replace("&amp;", "&")
        qs = parse_qs(urlparse(urljoin(base_url + "/", h)).query)
        did = (qs.get("id") or [None])[0]
        pag = (qs.get("page") or ["1"])[0]
        if did and did.isdigit() and f"{did}_{pag}" not in vistos:
            vistos.add(f"{did}_{pag}")
            lim_izq = m.end()
            lim_der = matches[i + 1].start() if i + 1 < len(matches) else min(len(html_text), m.end() + 700)
            pista = _extraer_pista_html(html_text, lim_izq, lim_der)
            m_f = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
            fecha_pista = _normalizar_fecha_str(m_f.group(1)) if m_f else ""
            docs.append({
                "clave_doc": f"{prefijo_clave}:{did}_{pag}",
                "fuente": fuente,
                "id": did,
                "pagina": pag,
                "url_high": f"{base_url}/medium.raw?id={did}&page={pag}",
                "url_img": f"{base_url}/medium.raw?id={did}&page={pag}",
                "fecha_pista": fecha_pista,
                "pista": pista,
                "termino_exitoso": q_usada,
            })

    matches_pdf = list(re.finditer(r'href=["\']([^"\']*pages/[^"\']+\.pdf[^"\']*)["\']', html_text, re.I))
    for i, m in enumerate(matches_pdf):
        h = m.group(1).split("#")[0].replace("&amp;", "&")
        abs_pdf = urljoin(base_url + "/", h)
        if abs_pdf in vistos:
            continue
        vistos.add(abs_pdf)
        fname = abs_pdf.split("/")[-1]
        m_ymd = re.search(r"(\d{4})(\d{2})(\d{2})-(\d{1,4})\.pdf", fname, re.I)
        fecha_pista = _normalizar_fecha_str(f"{m_ymd.group(3)}/{m_ymd.group(2)}/{m_ymd.group(1)}") if m_ymd else ""
        pag = str(int(m_ymd.group(4))) if m_ymd else "2"
        lim_izq = m.end()
        lim_der = matches_pdf[i + 1].start() if i + 1 < len(matches_pdf) else min(len(html_text), m.end() + 600)
        pista = _extraer_pista_html(html_text, lim_izq, lim_der) or fname
        docs.append({
            "clave_doc": f"{prefijo_clave}:{fname}",
            "fuente": fuente,
            "id": fname,
            "pagina": pag,
            "url_high": abs_pdf,
            "url_img": abs_pdf,
            "fecha_pista": fecha_pista,
            "pista": pista,
            "termino_exitoso": q_usada,
        })
    return docs


def buscar_paginas_con_sinonimos_murcianos(termino, pagina, inicio, anio_min=0):
    global carm_bloqueado
    offset = (pagina - 1) * 10
    consultas = construir_consultas_pandora(termino)
    print(f"-> Consultas de precisión a probar: {[c[0] for c in consultas]}")

    s = _crear_sesion_cffi()
    hubo_error_red = False
    todos_docs = []

    # 1) ARCHIVO MUNICIPAL DE MURCIA (t=%2Bcreation -> de más antiguo a más nuevo)
    base_am = "https://archivo.murcia.es/fondos"
    try:
        s.get(f"{base_am}/index.vm?view=hemeroteca&lang=es", timeout=10)
        for q, desc in consultas[:4]:
            if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            url = (
                f"{base_am}/results.vm?o=AND&w={quote(q)}&f=text&l=15"
                f"&t=%2Bcreation&g=pages&s={offset}&c=1&lang=es&view=hemeroteca"
            )
            r = s.get(url, timeout=12)
            docs = _extraer_docs_pandora_generico(r.text, base_am, "Archivo Municipal de Murcia", "AM", q) if r.status_code == 200 else []
            print(f"   [Archivo Murcia] ({desc}) -> HTTP {r.status_code} | {len(docs)} páginas")
            if docs:
                todos_docs.extend(docs)
                break
    except Exception as e:
        hubo_error_red = True
        print(f"   [Archivo Murcia ERROR] {type(e).__name__}: {e}")

    # 2) ARCHIVO MUNICIPAL DE CARTAGENA - PANDORA (t=%2Bcreation -> de más antiguo a más nuevo)
    base_ct = "https://archivo.cartagena.es/pandora"
    try:
        s.get(f"{base_ct}/index.html", timeout=10)
        for q, desc in consultas[:3]:
            if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            url = (
                f"{base_ct}/results.vm?o=AND&w={quote(q)}&f=text&l=15"
                f"&t=%2Bcreation&g=pages&s={offset}&lang=es"
            )
            r = s.get(url, timeout=12)
            docs = _extraer_docs_pandora_generico(r.text, base_ct, "Archivo Municipal de Cartagena", "CT", q) if r.status_code == 200 else []
            print(f"   [Archivo Cartagena] ({desc}) -> HTTP {r.status_code} | {len(docs)} páginas")
            if docs:
                todos_docs.extend(docs)
                break
    except Exception as e:
        hubo_error_red = True
        print(f"   [Archivo Cartagena ERROR] {type(e).__name__}: {e}")

    # 3) HEMEROTECA REGIONAL DE MURCIA (t=%2Bcreation -> de más antiguo a más nuevo)
    base_reg = "http://hemeroteca.regmurcia.com"
    try:
        s.get(f"{base_reg}/index.vm?lang=es", timeout=10)
        for q, desc in consultas[:4]:
            if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            url = f"{base_reg}/results.vm?o=AND&w={quote(q)}&f=text&t=%2Bcreation&g=pages&view=hemeroteca&l=15&s={offset}&lang=es"
            r = s.get(url, timeout=12)
            print(f"   [RegMurcia] ({desc}) -> HTTP {r.status_code} ({len(r.text)} bytes)")
            if r.status_code == 200:
                resultados, vistos = [], set()
                matches = list(re.finditer(r'href=["\']([^"\']*(?:page|issue)\.vm[^"\']*)["\']', r.text, re.I))
                for idx, m in enumerate(matches[:10]):
                    if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                        break
                    full = urljoin(base_reg + "/", m.group(1).replace("&amp;", "&"))
                    parsed = urlparse(full)
                    qs = parse_qs(parsed.query)
                    did = (qs.get("id") or [None])[0]
                    if not did or not did.isdigit() or did in vistos:
                        continue
                    vistos.add(did)
                    lim_izq = m.end()
                    lim_der = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(r.text), m.end() + 500)
                    pista = _extraer_pista_html(r.text, lim_izq, lim_der)
                    m_f = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
                    fecha_pista = _normalizar_fecha_str(m_f.group(1)) if m_f else ""

                    if "page.vm" in parsed.path:
                        try:
                            rp = s.get(full, timeout=8)
                            if not tiene_contexto_cofrade_estricto(rp.text) or es_de_otro_municipio(rp.text) or es_expediente_admin_ajeno(rp.text):
                                continue
                        except Exception:
                            pass
                        resultados.append({
                            "clave_doc": f"RM:{did}_OCR",
                            "fuente": "Hemeroteca RegMurcia",
                            "id": did,
                            "pagina": "OCR",
                            "url_high": f"{base_reg}/high.raw?id={did}",
                            "url_img": f"{base_reg}/medium.raw?id={did}",
                            "fecha_pista": fecha_pista,
                            "pista": pista,
                            "termino_exitoso": q,
                        })
                    else:
                        pag = (qs.get("page") or ["2"])[0]
                        resultados.append({
                            "clave_doc": f"RM:{did}_{pag}",
                            "fuente": "Hemeroteca RegMurcia",
                            "id": did,
                            "pagina": pag,
                            "url_high": f"{base_reg}/high.raw?id={did}&page={pag}",
                            "url_img": f"{base_reg}/medium.raw?id={did}&page={pag}",
                            "fecha_pista": fecha_pista,
                            "pista": pista,
                            "termino_exitoso": q,
                        })
                if resultados:
                    todos_docs.extend(resultados)
                    break
    except Exception as e:
        hubo_error_red = True
        print(f"   [RegMurcia ERROR] {type(e).__name__}: {e}")

    # 4) HISPANA SRU AMPLIADO
    for q, desc in consultas[:2]:
        if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break
        try:
            q_sru = q if q.startswith('"') else f'"{q}"'
            query_cql = f"Murcia AND {q_sru}" + (f" AND date >= {anio_min}" if anio_min > ANIO_INICIO_HISTORICO else "")
            r = s.get(
                "https://hispana.mcu.es/es/sru/sru.do",
                params={
                    "version": "1.1",
                    "operation": "searchRetrieve",
                    "query": query_cql,
                    "startRecord": offset + 1,
                    "maximumRecords": 10,
                },
                timeout=12,
            )
            print(f"   [Hispana SRU] ({desc}) -> HTTP {r.status_code}")
            if r.status_code == 200 and "<" in r.text:
                soup_xml = BeautifulSoup(r.text, "xml")
                hisp_count = 0
                for rec in soup_xml.find_all(re.compile(r"record$", re.I)):
                    txt_rec = rec.get_text(" ", strip=True)
                    titulo_tag = rec.find(re.compile(r"title$", re.I))
                    fecha_tag = rec.find(re.compile(r"date$", re.I))
                    titulo_r = titulo_tag.get_text(" ", strip=True) if titulo_tag else f"Registro Hispana {q}"
                    if es_de_otro_municipio(f"{titulo_r} {txt_rec}") or es_expediente_admin_ajeno(f"{titulo_r} {txt_rec}"):
                        continue
                    fecha_r = _normalizar_fecha_str((fecha_tag.get_text(" ", strip=True) if fecha_tag else "") + " " + txt_rec)

                    m_am = re.search(r"https?://archivo\.murcia\.es/fondos/(?:medium\.raw|viewer\.vm)\?id=([0-9]+)", txt_rec)
                    if m_am:
                        did = m_am.group(1)
                        todos_docs.append({
                            "clave_doc": f"HISP_AM:{did}",
                            "fuente": "Hispana -> Archivo Murcia",
                            "id": did,
                            "pagina": "1",
                            "url_high": f"https://archivo.murcia.es/fondos/medium.raw?id={did}",
                            "url_img": f"https://archivo.murcia.es/fondos/medium.raw?id={did}",
                            "fecha_pista": fecha_r,
                            "pista": titulo_r[:250],
                            "termino_exitoso": q,
                        })
                        hisp_count += 1
                        continue

                    m_bvph = re.search(r"https?://prensahistorica\.mcu\.es/es/consulta/registro\.do\?id=([0-9]+)", txt_rec)
                    if m_bvph:
                        did = m_bvph.group(1)
                        todos_docs.append({
                            "clave_doc": f"HISP_BVPH:{did}",
                            "fuente": "Prensa Histórica (Hispana)",
                            "id": did,
                            "pagina": "2",
                            "url_bvph": m_bvph.group(0),
                            "url_high": m_bvph.group(0),
                            "url_img": m_bvph.group(0),
                            "fecha_pista": fecha_r,
                            "pista": titulo_r[:250],
                            "termino_exitoso": q,
                        })
                        hisp_count += 1
                if hisp_count:
                    break
        except Exception as e:
            hubo_error_red = True
            print(f"   [Hispana ERROR] {type(e).__name__}: {e}")

    # 5) ARCHIVO GENERAL REGIÓN DE MURCIA (si no está bloqueado)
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
                for img in dict.fromkeys(imgs):
                    todos_docs.append({
                        "clave_doc": f"AGRM:{img.split('/')[-1]}",
                        "fuente": "Archivo General Región de Murcia",
                        "id": img.split("/")[-1],
                        "pagina": "1",
                        "url_high": img,
                        "url_img": img,
                        "fecha_pista": "",
                        "pista": f"Fotografía AGRM para {termino}",
                        "termino_exitoso": termino,
                    })
        except Exception:
            carm_bloqueado = True
            print("   [AGRM CARM] WAF activo desde este runner; omitido el resto del turno.")

    return _priorizar_candidatos(todos_docs), hubo_error_red


def _recortar_pdf_relevante(pdf_bytes: bytes, termino: str, max_pags: int = 3) -> tuple[bytes | None, str]:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        if len(doc) == 0:
            return None, "VACIO"
        texto_total = " ".join(p.get_text("text") or "" for p in doc).strip()
        if len(texto_total) > 150 and not tiene_contexto_cofrade_estricto(texto_total):
            doc.close()
            return None, "DESCARTADO_OCR"
        if len(texto_total) > 150 and (es_de_otro_municipio(texto_total) or es_expediente_admin_ajeno(texto_total)):
            doc.close()
            return None, "DESCARTADO_MUNICIPIO"
        if len(doc) <= max_pags:
            doc.close()
            return pdf_bytes, "OK"

        palabras = [w for w in _limpiar_str(termino).split() if w not in STOP_WORDS and len(w) > 2]
        pags_elegidas = []
        for idx in range(len(doc)):
            txt_p = _limpiar_str(doc[idx].get_text("text") or "")
            if any(w in txt_p for w in palabras) and not es_de_otro_municipio(txt_p) and not es_expediente_admin_ajeno(txt_p):
                pags_elegidas.append(idx)
            if len(pags_elegidas) >= max_pags:
                break
        if not pags_elegidas:
            pags_elegidas = list(range(min(max_pags, len(doc))))

        nuevo = pymupdf.open()
        for p in pags_elegidas:
            nuevo.insert_pdf(doc, from_page=p, to_page=p)
        out = nuevo.tobytes(deflate=True)
        nuevo.close()
        doc.close()
        return out, "OK"
    except Exception:
        return pdf_bytes, "OK"


def descargar_facsimil(doc, termino: str):
    s = _crear_sesion_cffi()

    if doc.get("url_bvph"):
        try:
            r_reg = s.get(doc["url_bvph"], timeout=12)
            if r_reg.status_code == 200:
                m_pdf = re.search(r'href=["\']([^"\']*descarga_pdf\.do[^"\']*|[^"\']*\.pdf[^"\']*)["\']', r_reg.text, re.I)
                if m_pdf:
                    u_pdf = urljoin(doc["url_bvph"], m_pdf.group(1).replace("&amp;", "&"))
                    r_p = s.get(u_pdf, timeout=22)
                    if r_p.status_code == 200 and r_p.content.startswith(b"%PDF") and len(r_p.content) < 35_000_000:
                        pdf_rec, estado = _recortar_pdf_relevante(r_p.content, termino)
                        if estado in ("DESCARTADO_OCR", "DESCARTADO_MUNICIPIO"):
                            return None, None, estado
                        if pdf_rec:
                            print(f"   -> PDF BVPH recortado ({len(pdf_rec) // 1024} KB)")
                            return pdf_rec, "pdf", "application/pdf"
        except Exception as e:
            print(f"   [DESC BVPH ERROR] {type(e).__name__}: {e}")
        return None, None, None

    s.headers.update({"Accept": "image/*,application/pdf"})
    urls = [doc["url_high"]] if doc["url_high"] == doc["url_img"] else [doc["url_high"], doc["url_img"]]
    for url in urls:
        try:
            r = s.get(url, timeout=15)
            tam = len(r.content)
            if r.status_code == 200 and 3000 < tam < 25_000_000:
                if r.content.startswith(b"\xff\xd8\xff"):
                    print(f"   -> Facsímil JPG descargado ({tam // 1024} KB)")
                    return _optimizar_imagen_para_ia(r.content), "jpg", "image/jpeg"
                if r.content.startswith(b"%PDF"):
                    pdf_rec, estado = _recortar_pdf_relevante(r.content, termino)
                    if estado in ("DESCARTADO_OCR", "DESCARTADO_MUNICIPIO"):
                        return None, None, estado
                    if pdf_rec:
                        print(f"   -> Facsímil PDF descargado ({len(pdf_rec) // 1024} KB)")
                        return pdf_rec, "pdf", "application/pdf"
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
    return val if isinstance(val, bool) else str(val).strip().lower() in {"true", "1", "si", "sí"}


def main():
    inicio = time.time()
    existentes, fechas_cofradia, fechas_fuente = leer_estado_hemeroteca()
    memoria_vistos = leer_memoria_bots()
    cursores_cache = leer_todos_cursores()
    cola = leer_cola_carrusel()

    modo_demanda = bool(COFRADIA_OBJETIVO)
    cof_key = _clave_cofradia(COFRADIA_OBJETIVO) if modo_demanda else "AUTO"
    cursor_base = obtener_cursor_cache(cursores_cache, f"MAIN|{cof_key}", ANIO_INICIO_HISTORICO)

    if modo_demanda:
        cola = construir_tareas_cofradia_objetivo(cola, COFRADIA_OBJETIVO)
        print(f"[MODO BAJO DEMANDA CRONOLÓGICO] '{COFRADIA_OBJETIVO}' ({cof_key}) | Año base: {cursor_base['anio']}")
    else:
        print(f"[MODO AUTOMÁTICO CRONOLÓGICO] Orden estricto de más antiguo ({ANIO_INICIO_HISTORICO}) a más nuevo")

    if not cola:
        print("[INFO] No hay términos activos en Control_Bot.")
        return

    print("==================================================")
    print(f"CARRUSEL ACTIVO: {len(cola)} términos | Límite tiempo: {MAX_SEGUNDOS_TURNO}s")
    print("==================================================")

    guardados = 0
    consultas_ia = 0
    saltados_memoria = 0
    terminos_procesados = 0
    anio_actual_hoy = datetime.now().year

    memoria_buffer = []
    updates_batch = []
    nuevos_cursores = {}

    def _cola_memoria(clave_doc: str, fecha_doc: str, estado: str):
        if clave_doc:
            memoria_buffer.append([clave_doc, "MAIN", fecha_doc, estado, datetime.now().strftime("%Y-%m-%d %H:%M")])

    def _cola_cursor_y_control(cursor_key, cursor_info, anio_c, pag_s, ult_f, estado_c, fila_ctrl):
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
        anio_limpio = max(ANIO_INICIO_HISTORICO, min(anio_actual_hoy, int(anio_c or ANIO_INICIO_HISTORICO)))
        pag_limpia = max(1, int(pag_s or 1))
        vals = [cursor_key, anio_limpio, pag_limpia, ult_f or cursor_info.get("ultima_fecha", ""), estado_c, ahora]
        if cursor_info.get("fila"):
            updates_batch.append({"range": f"'{PESTANA_CURSORES}'!A{cursor_info['fila']}:F{cursor_info['fila']}", "values": [vals]})
        else:
            nuevos_cursores[cursor_key] = vals
        if not modo_demanda and fila_ctrl:
            updates_batch.append({"range": f"'{PESTANA_CONTROL}'!B{fila_ctrl}:C{fila_ctrl}", "values": [[pag_limpia, ahora]]})

    try:
        for tarea in cola:
            if guardados >= MAX_DESCARGAS_TURNO or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            if terminos_procesados >= MAX_TERMINOS_TURNO:
                break

            termino = tarea["termino"]
            fila = tarea["fila"]
            terminos_procesados += 1

            cursor_key = f"MAIN|{cof_key}|{_slug_cursor(termino)}"
            cursor_info = obtener_cursor_cache(cursores_cache, cursor_key, cursor_base["anio"])
            anio_cursor = cursor_info["anio"]
            pagina = cursor_info["pagina"]
            ultima_fecha_procesada = cursor_info["ultima_fecha"]

            paginas_avanzadas = 0
            while True:
                if guardados >= MAX_DESCARGAS_TURNO or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                    break

                print(f"\n[PROBANDO TURNO] '{termino}' | Año cursor: {anio_cursor} | Página: {pagina}")
                documentos, hubo_error_red = buscar_paginas_con_sinonimos_murcianos(
                    termino, pagina, inicio, anio_min=anio_cursor
                )

                if not documentos:
                    if hubo_error_red:
                        print(f"-> Fallo de red consultando '{termino}'. Se mantiene en página {pagina}.")
                        _cola_cursor_y_control(cursor_key, cursor_info, anio_cursor, pagina, ultima_fecha_procesada, "ERROR_RED", fila)
                    else:
                        print(f"-> Sin resultados históricos exactos para '{termino}'. Pasando al siguiente...")
                        _cola_cursor_y_control(cursor_key, cursor_info, anio_cursor, 1, ultima_fecha_procesada, "SIN_RESULTADOS", fila)
                    break

                elegibles = []
                for doc in documentos:
                    clave_doc = doc.get("clave_doc", "")
                    fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
                    anio_doc = _anio_de_fecha(fecha_pista or doc.get("pista", ""))

                    if clave_doc and clave_doc in memoria_vistos:
                        saltados_memoria += 1
                        continue
                    if modo_demanda and fecha_pista and (fecha_pista, cof_key) in fechas_cofradia:
                        saltados_memoria += 1
                        if clave_doc:
                            memoria_vistos.add(clave_doc)
                        continue
                    if not modo_demanda and fecha_pista and (fecha_pista, _limpiar_str(doc["fuente"])) in fechas_fuente:
                        saltados_memoria += 1
                        continue
                    if anio_doc and anio_doc < anio_cursor:
                        saltados_memoria += 1
                        continue
                    elegibles.append(doc)

                print(f"-> [CANDIDATOS TOTALES: {len(documentos)} | NUEVOS ELEGIBLES: {len(elegibles)}]")

                for doc in elegibles[:10]:
                    if guardados >= MAX_DESCARGAS_TURNO or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                        break

                    clave_doc = doc.get("clave_doc", "")
                    fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
                    pista = doc.get("pista", "")

                    if es_falso_positivo_obvio(pista):
                        print(f"\n[OMITIDO PRE-FILTRO] Admin/otro municipio id={doc['id']}: {pista[:120]}")
                        if clave_doc:
                            memoria_vistos.add(clave_doc)
                            _cola_memoria(clave_doc, fecha_pista, "DESCARTADO_PISTA")
                        continue

                    print(f"\nDescargando ({doc['fuente']}) id={doc['id']} pág={doc['pagina']}...")
                    if pista:
                        print(f"   [PISTA CATÁLOGO] {pista[:180]}")

                    contenido, ext, mime = descargar_facsimil(doc, termino)
                    if mime in ("DESCARTADO_OCR", "DESCARTADO_MUNICIPIO"):
                        if clave_doc:
                            memoria_vistos.add(clave_doc)
                            _cola_memoria(clave_doc, fecha_pista, mime)
                        continue
                    if not contenido:
                        continue

                    datos_ia = analizar_con_comite_ia(contenido, mime, termino, pista, inicio=inicio)
                    consultas_ia += 1
                    if not datos_ia:
                        print("   [AVISO] Ninguna IA del comité pudo analizar este archivo.")
                        continue

                    if not _es_relevante(datos_ia):
                        print(f"   [DESCARTADO POR IA] {datos_ia.get('motivo_descarte', 'sin detalle')}")
                        if clave_doc:
                            memoria_vistos.add(clave_doc)
                            _cola_memoria(clave_doc, fecha_pista, "DESCARTADO_IA")
                        continue

                    fecha_doc = datos_ia.get("fecha_publicacion", "01/01/1900")
                    fecha_norm = _normalizar_fecha_str(fecha_doc) or fecha_pista
                    periodico = datos_ia.get("periodico", doc["fuente"])
                    nombre_def = calcular_nombre(fecha_doc, ext, existentes, pista)

                    print(f"   -> [RELEVANTE] Subiendo a Drive personal: {nombre_def} ({periodico} - {fecha_doc})...")
                    subir_a_drive(contenido, nombre_def, mime)

                    fecha_hoy = datetime.now().strftime("%d/%m/%Y")
                    filas = []
                    for it in datos_ia.get("analisis", []):
                        cof_res = it.get("cofradia", "General")
                        filas.append([
                            nombre_def,
                            fecha_doc,
                            periodico,
                            cof_res,
                            it.get("resumen", ""),
                            it.get("anecdota", ""),
                            _parse_valoracion(it.get("valoracion", 5)),
                            "SIN USAR",
                            f"BOT ({fecha_hoy})",
                        ])
                        if fecha_norm:
                            fechas_cofradia.add((fecha_norm, _clave_cofradia(cof_res)))

                    if filas:
                        _sheets_exec_seguro(sheets_svc.spreadsheets().values().append(
                            spreadsheetId=SHEET_ID,
                            range=f"'{PESTANA_DATOS}'!A:I",
                            valueInputOption="USER_ENTERED",
                            body={"values": filas},
                        ))

                    existentes.add(nombre_def)
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        _cola_memoria(clave_doc, fecha_norm, "GUARDADO")
                    if fecha_norm:
                        ultima_fecha_procesada = fecha_norm
                        anio_e = _anio_de_fecha(fecha_norm)
                        if anio_e > anio_cursor and anio_e <= anio_actual_hoy:
                            anio_cursor = anio_e

                    guardados += 1
                    print(f"   -> [GUARDADO {guardados}/{MAX_DESCARGAS_TURNO}] Registrado en Sheet y Drive: {nombre_def}")

                _cola_cursor_y_control(cursor_key, cursor_info, anio_cursor, pagina + 1, ultima_fecha_procesada, "ACTIVO", fila)

                if not elegibles and paginas_avanzadas < MAX_PAGINAS_AVANCE and (time.time() - inicio) < (MAX_SEGUNDOS_TURNO - 25):
                    pagina += 1
                    paginas_avanzadas += 1
                    continue
                break
    finally:
        volcar_pendientes_sheets(memoria_buffer, updates_batch, list(nuevos_cursores.values()))

    duracion = int(time.time() - inicio)
    print("\n==================================================")
    print(f"[FIN] Turno completado en {duracion} segundos.")
    print(f"Archivos reales válidos guardados hoy: {guardados} | Saltados memoria/duplicados: {saltados_memoria}")
    print("==================================================")


if __name__ == "__main__":
    main()
