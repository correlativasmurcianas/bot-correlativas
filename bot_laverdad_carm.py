import os
import re
import io
import sys
import json
import time
import base64
import html
import textwrap
import unicodedata
import requests
import pymupdf
from bs4 import BeautifulSoup
from urllib.parse import quote, urljoin, urlparse
from datetime import datetime
from PIL import Image
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from google import genai
from google.genai import types

try:
    import trafilatura
except ImportError:
    trafilatura = None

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
gemini_fallos_consecutivos = 0
gemini_caido = False

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
PESTANA_MEMORIA = "Memoria_Bots"
PESTANA_CURSORES = "Cursor_Anos_Bots"

ANIO_INICIO_HISTORICO = 1903
ACTIVAR_LA_OPINION = True
ANIO_MIN_LA_OPINION = 2015

MAX_DESCARGAS_LV = 2
MAX_DESCARGAS_CARM = 2
MAX_DESCARGAS_LOM = 2
MAX_DESCARGAS_TOTAL = 6
MAX_CONSULTAS_IA_TURNO = 10
MAX_SEGUNDOS_TURNO = 220
MAX_ANIOS_SONDEO_TURNO = 25
MAX_TERMINOS_TURNO = 12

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
    "esquela", "necrológica", "partido de fútbol", "liga de fútbol", "resultados deportivos",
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

CALIFICADORES_SUELTOS = {
    "murcia", "capuchinos", "san nicolás", "san nicolas", "san pedro",
    "san antolín", "san antolin", "san juan", "san esteban", "san juan de dios",
    "salzillo",
}

TERMINOS_AMBIGUOS_CARM = {"mayordomo", "paso", "estante", "estantes", "tunica", "túnica", "capuz", "capirote", "trono"}

PROMPT_ANALISTA_MURCIANO = """
Actúa como archivero experto e historiador de la Semana Santa y tradiciones de la CIUDAD DE MURCIA (Murcia capital) para 'Correlativas Murcianas'.

Término buscado: "{termino}"
Pista del catálogo del archivo (si aparece): "{pista_archivo}"

REGLAS ESTRICTAS DE CERO INVENCIÓN Y FILTRADO (MUY IMPORTANTE):
1. PROHIBIDO USAR TU MEMORIA EXTERNA O CONOCIMIENTO PREVIO: Resume EXCLUSIVAMENTE los hechos, nombres, imagineros y detalles que aparezcan LITERALMENTE impresos y legibles dentro del archivo adjunto. Nunca completes ni añadas datos que no estén escritos en este documento.
2. ÁMBITO GEOGRÁFICO ESTRICTO — SOLO MURCIA CAPITAL: Aunque coincida el nombre de la cofradía (ej. 'Perdón', 'Sepulcro', 'Sangre', 'Servitas', 'Jesús') o sea de la Región de Murcia, si el artículo trata sobre OTRO municipio (Fortuna, Cartagena, Lorca, Cieza, Jumilla, Yecla, Mula, Totana, Caravaca, Alcantarilla, Molina, etc.), responde OBLIGATORIAMENTE "es_relevante": false y explica en "motivo_descarte" a qué municipio pertenece.
3. Si el archivo adjunto es SOLO una portada/sumario con apenas un titular breve o llamada a página interior sin el artículo desarrollado en la propia página, O si es un expediente administrativo ajeno (tráfico, permisos de conducir, quintas, padrones, maniobras navales), O si no trata sobre Semana Santa / historia cofrade / tradiciones de Murcia capital, responde OBLIGATORIAMENTE "es_relevante": false.
4. Si SÍ contiene un artículo desarrollado sobre Murcia capital, pon "es_relevante": true, extrae la cabecera/fondo real (ej. 'La Verdad', 'La Opinión de Murcia' o 'Archivo General Región de Murcia') y la fecha exacta DD/MM/AAAA.
{regla_cofradia_objetivo}
Devuelve ESTRICTAMENTE este JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "La Verdad o La Opinión de Murcia o Archivo General Región de Murcia",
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
    if not m:
        return ""
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= d <= 31 and 1 <= mo <= 12 and 1800 <= y <= 2100):
        return ""
    return f"{d:02d}/{mo:02d}/{y:04d}"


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


def _clave_orden_doc(doc: dict) -> tuple:
    es_portada = 1 if str(doc.get("pagina", "")) == "1" else 0
    return (_tupla_fecha(doc.get("fecha_pista") or doc.get("pista", "")), es_portada)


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


def generar_variantes_termino(termino: str):
    t_limpio = re.sub(r"[()\[\]]", " ", termino)
    t_limpio = re.sub(r"\s+", " ", t_limpio).strip()
    t_norm = normalizar_acentos_consulta(t_limpio)
    t_low = t_limpio.lower()
    t_norm_low = t_norm.lower()

    variantes = [t_norm]
    if t_norm_low != t_low:
        variantes.append(t_limpio)

    palabras = t_norm.split()
    if len(palabras) >= 3 and _limpiar_str(palabras[-1]) in CALIFICADORES_SUELTOS:
        sin_ultimo = " ".join(palabras[:-1])
        if sin_ultimo.lower() not in [v.lower() for v in variantes]:
            variantes.append(sin_ultimo)

    for clave, sinonimos in TESAURO_MURCIANO.items():
        if clave in t_low or clave in t_norm_low:
            for s in sinonimos:
                if s.lower() not in [v.lower() for v in variantes]:
                    variantes.append(s)
    return variantes[:4]


# --- 3. MEMORIA PERSISTENTE (SHEETS CON BATCHING PARA RESPETAR CUOTA 60/MIN) ---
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
    """Envía todas las escrituras administrativas del turno en máximo 3 llamadas HTTP."""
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


def asegurar_cabeceras_control():
    try:
        res = _sheets_exec_seguro(sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!E1:F1"
        ))
        vals = res.get("values", [[]])[0] if res.get("values") else []
        if len(vals) < 2 or not vals[0] or not vals[1]:
            _sheets_exec_seguro(sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_CONTROL}'!E1:F1",
                valueInputOption="USER_ENTERED",
                body={"values": [["Pagina_LV_CARM", "Ultima_LV_CARM"]]},
            ))
    except Exception:
        pass


def leer_cola_carrusel():
    asegurar_cabeceras_control()
    res = _sheets_exec_seguro(sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:F"
    ))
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


# --- 4. PRE-FILTRO PDF + ANÁLISIS IA CON CORTAFUEGOS ---
def _info_pdf(pdf_bytes: bytes) -> tuple[str, int]:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        num_pags = len(doc)
        texto = " ".join(p.get_text("text") or "" for p in doc).strip()
        return texto, num_pags
    except Exception:
        return "", 0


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


# --- 5. SCRAPERS DIRECTOS: LA VERDAD, ARCHIVO GENERAL CARM Y LA OPINIÓN DE MURCIA ---
def _sesion():
    s = cffi_requests.Session(impersonate="chrome")
    s.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9",
    })
    return s


def descubrir_parametros_buscador_lv(s):
    info = {"desde_key": None, "hasta_key": None, "anio_key": None, "sort_key": None, "sort_asc_val": None, "formato_fecha": "dmy"}
    try:
        r = s.get("https://hemeroteca.laverdad.es/buscador", timeout=12)
        if r.status_code != 200:
            return info
        soup = BeautifulSoup(r.text, "html.parser")
        for inp in soup.find_all(["input", "select"]):
            name = (inp.get("name") or "").strip()
            if not name:
                continue
            nl = name.lower()
            ph = (inp.get("placeholder") or "").lower()
            if inp.name == "select" and any(k in nl for k in ("sort", "order", "orden")):
                info["sort_key"] = name
                for opt in inp.find_all("option"):
                    ot = opt.get_text(" ", strip=True).lower()
                    ov = (opt.get("value") or "").strip()
                    if any(w in ot or w in ov.lower() for w in ("antiguo", "asc", "older", "primero")):
                        info["sort_asc_val"] = ov
                        break
            elif any(k in nl for k in ("from", "desde", "start", "inicio", "min_date", "fecha_ini")):
                info["desde_key"] = name
                if "yyyy" in ph or inp.get("type") == "date":
                    info["formato_fecha"] = "ymd"
            elif any(k in nl for k in ("to", "hasta", "end", "fin", "max_date", "fecha_fin")):
                info["hasta_key"] = name
            elif nl in ("year", "anio", "ano"):
                info["anio_key"] = name
    except Exception:
        pass
    return info


def _formatear_query_exacta_lv(q: str) -> str:
    palabras = [p for p in re.sub(r"[()\[\]]", " ", q).split() if p]
    if not palabras:
        return q
    sueltos, nucleo = [], []
    for p in palabras:
        if _limpiar_str(p) in CALIFICADORES_SUELTOS:
            sueltos.append(p)
        else:
            nucleo.append(p)
    if not nucleo:
        nucleo, sueltos = palabras, []
    nucleo_str = " ".join(nucleo)
    base = f'"{nucleo_str}"' if len(nucleo) >= 2 else nucleo_str
    return f"{base} {' '.join(sueltos)}".strip() if sueltos else base


def buscar_en_la_verdad(s, termino: str, pagina: int, anio_filtro: int = 0, lv_form: dict = None):
    candidatos = []
    vistos = set()
    for q in generar_variantes_termino(termino):
        q_exacta = _formatear_query_exacta_lv(q)
        url_busq = f"https://hemeroteca.laverdad.es/buscador?query={quote(q_exacta)}&edition=MUR&page={pagina}"
        if lv_form:
            if lv_form.get("sort_key") and lv_form.get("sort_asc_val"):
                url_busq += f"&{quote(lv_form['sort_key'])}={quote(lv_form['sort_asc_val'])}"
            if anio_filtro and lv_form.get("anio_key"):
                url_busq += f"&{quote(lv_form['anio_key'])}={anio_filtro}"
            elif anio_filtro and lv_form.get("desde_key") and lv_form.get("hasta_key"):
                d1 = f"{anio_filtro}-01-01" if lv_form.get("formato_fecha") == "ymd" else f"01/01/{anio_filtro}"
                d2 = f"{anio_filtro}-12-31" if lv_form.get("formato_fecha") == "ymd" else f"31/12/{anio_filtro}"
                url_busq += f"&{quote(lv_form['desde_key'])}={quote(d1)}&{quote(lv_form['hasta_key'])}={quote(d2)}"
        try:
            r = s.get(url_busq, timeout=15)
            print(f"   [La Verdad] q='{q_exacta}' pág={pagina}" + (f" año={anio_filtro}" if anio_filtro else "") + f" -> HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                h = a["href"].strip()
                m = re.match(r"^/?(\d{2})/(\d{2})/(\d{4})/(\d+)/([a-f0-9]+)\.html\?subedition=MUR", h)
                if not m or h in vistos:
                    continue
                vistos.add(h)
                dd, mm, yyyy, pag_num, hash_pag = m.groups()
                fecha_pista = f"{dd}/{mm}/{yyyy}"
                contenedor = a.find_parent(["article", "div", "li"]) or a
                pista_txt = re.sub(r"\s+", " ", contenedor.get_text(" ", strip=True))[:260]
                clave_doc = f"LV:{fecha_pista}:p{pag_num}:{hash_pag}"
                candidatos.append({
                    "clave_doc": clave_doc,
                    "origen": "LV",
                    "fuente": "La Verdad",
                    "pagina": pag_num,
                    "hash_pagina": hash_pag,
                    "url_pagina": "https://hemeroteca.laverdad.es" + ("" if h.startswith("/") else "/") + h,
                    "fecha_pista": fecha_pista,
                    "pista": f"La Verdad Murcia {fecha_pista} Pág {pag_num} | {pista_txt}",
                })
            if candidatos:
                break
        except Exception as e:
            print(f"   [La Verdad ERROR] {type(e).__name__}: {e}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def _nombre_archivo_url(url: str) -> str:
    path = urlparse(url).path or ""
    return path.rstrip("/").split("/")[-1].lower()


def _elegir_url_por_pagina(items: list[dict], pag_num: str, hash_pag: str = "") -> list[str]:
    if not items:
        return []
    vistos = {}
    for it in items:
        u = it["url"]
        if u not in vistos:
            vistos[u] = it.get("label", "").lower()

    pag_str = str(pag_num or "").strip()
    if not pag_str.isdigit():
        return list(vistos.keys())

    p_int = int(pag_str)
    patrones_pag = [
        rf"(?:^|[._-]){p_int:04d}(?:[._-]|$)",
        rf"(?:^|[._-]){p_int:03d}(?:[._-]|$)",
        rf"(?:^|[._-]){p_int:02d}(?:[._-]|$)",
        rf"(?:^|[._-]){p_int}(?:[._-]|$)",
    ]

    def _puntuar(par):
        u, label = par
        fname = _nombre_archivo_url(u)
        score = 0
        if hash_pag and hash_pag.lower() in u.lower():
            score += 100
        if any(re.search(pat, fname) for pat in patrones_pag):
            score += 60
        if re.search(rf"\bp(?:a|á)g(?:ina)?\.?\s*0*{p_int}\b", label):
            score += 50
        if p_int > 1:
            if "portada" in label or "portada" in fname or re.search(r"(?:^|[._-])0{1,3}1(?:[._-]|$)", fname):
                score -= 80
            if any(w in fname for w in ("thumb", "_s.", "_p.", "mini", "small")):
                score -= 30
        return -score

    return [u for u, _ in sorted(vistos.items(), key=_puntuar)]


def descargar_la_verdad(s, doc: dict):
    url_pg = doc["url_pagina"]
    pag_num = str(doc.get("pagina", "")).strip()
    hash_pag = str(doc.get("hash_pagina", "")).strip()
    es_interior = pag_num.isdigit() and int(pag_num) > 1

    try:
        r_pg = s.get(url_pg, timeout=15)
        if r_pg.status_code != 200:
            return None, None, None

        soup = BeautifulSoup(r_pg.text, "html.parser")
        pdf_items, img_items = [], []

        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            abs_u = urljoin(url_pg, href)
            label = re.sub(r"\s+", " ", f"{a.get_text(' ', strip=True)} {a.get('title', '')}").strip()
            if re.search(r"/files/download/[^\"']+\.pdf", abs_u, re.I) or abs_u.lower().split("?")[0].endswith(".pdf"):
                pdf_items.append({"url": abs_u, "label": label})
            elif re.search(r"static\.laverdad\.es/hpdf/img/[^\"']+\.jpg", abs_u, re.I):
                img_items.append({"url": abs_u, "label": label})

        for tag in soup.find_all("img", src=True):
            src = urljoin(url_pg, tag["src"].strip())
            if re.search(r"static\.laverdad\.es/hpdf/img/[^\"']+\.jpg", src, re.I):
                img_items.append({"url": src, "label": tag.get("alt", "")})

        for m_u in re.findall(r'["\']((?:https?://hemeroteca\.laverdad\.es)?/files/download/[^"\']+\.pdf)["\']', r_pg.text, re.I):
            pdf_items.append({"url": urljoin(url_pg, m_u), "label": ""})
        for m_u in re.findall(r'["\']((?:https?:)?//static\.laverdad\.es/hpdf/img/[^"\']+\.jpg)["\']', r_pg.text, re.I):
            img_items.append({"url": urljoin(url_pg, m_u), "label": ""})

        pdfs_ord = _elegir_url_por_pagina(pdf_items, pag_num, hash_pag)
        imgs_ord = _elegir_url_por_pagina(img_items, pag_num, hash_pag)

        for u_pdf in pdfs_ord:
            fname_pdf = _nombre_archivo_url(u_pdf)
            r_pdf = s.get(u_pdf, headers={"Referer": url_pg}, timeout=22)
            if r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF") and len(r_pdf.content) > 5000:
                txt_pdf, num_pags = _info_pdf(r_pdf.content)
                if len(txt_pdf) > 120 and not tiene_contexto_nazareno(txt_pdf):
                    print(f"   [PRE-FILTRO PDF LV] Sin contexto cofrade/Murcia en OCR ({doc['fecha_pista']} pág {pag_num}); omitido.")
                    return None, None, "DESCARTADO_OCR"
                if es_de_otro_municipio(txt_pdf):
                    print(f"   [PRE-FILTRO MUNICIPIO LV] Documento de otro municipio; omitido.")
                    return None, None, "DESCARTADO_MUNICIPIO"

                es_portada_real = (
                    es_interior and num_pags == 1 and
                    (
                        re.search(r"(?:^|[._-])0{1,3}1(?:[._-]|$)|portada", fname_pdf) or
                        ("pág" in txt_pdf[:400].lower() and not re.search(rf"\b{re.escape(pag_num)}\b", txt_pdf[:220]))
                    )
                )
                if es_portada_real:
                    continue

                print(f"   -> PDF La Verdad pág {pag_num} ({num_pags} pág(s), {len(r_pdf.content) // 1024} KB): {fname_pdf}")
                return r_pdf.content, "pdf", "application/pdf"

        mejor_jpg = None
        for u_img in imgs_ord:
            r_img = s.get(u_img, headers={"Referer": url_pg}, timeout=15)
            if r_img.status_code == 200 and r_img.content.startswith(b"\xff\xd8\xff") and len(r_img.content) > 15000:
                fname_img = _nombre_archivo_url(u_img)
                if es_interior and re.search(r"(?:^|[._-])0{1,3}1(?:[._-]|$)|portada", fname_img):
                    continue
                if mejor_jpg is None or len(r_img.content) > len(mejor_jpg[0]):
                    mejor_jpg = (r_img.content, fname_img)
                if len(r_img.content) > 120_000 and (
                    (hash_pag and hash_pag.lower() in u_img.lower()) or
                    re.search(rf"(?:^|[._-])0*{re.escape(pag_num)}(?:[._-]|$)", fname_img)
                ):
                    break

        if mejor_jpg:
            print(f"   -> JPG La Verdad pág {pag_num} descargado ({len(mejor_jpg[0]) // 1024} KB): {mejor_jpg[1]}")
            return _optimizar_imagen_para_ia(mejor_jpg[0]), "jpg", "image/jpeg"

        if es_interior:
            return None, None, "SOLO_PORTADA"
    except Exception as e:
        print(f"   [Descarga LV ERROR] {type(e).__name__}: {e}")
    return None, None, None


def buscar_en_carm(s, termino: str, pagina: int):
    candidatos = []
    vistos = set()
    t_clean = _limpiar_str(termino)
    variantes = generar_variantes_termino(termino)
    if t_clean in TERMINOS_AMBIGUOS_CARM:
        variantes = [f"{v} semana santa" if "semana santa" not in v.lower() and "cofrad" not in v.lower() else v for v in variantes]

    for q in variantes:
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
                if es_expediente_admin_ajeno(texto_fila) or es_de_otro_municipio(texto_fila):
                    continue
                if t_clean in TERMINOS_AMBIGUOS_CARM and not tiene_contexto_cofrade_estricto(texto_fila):
                    continue

                m_f = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", texto_fila)
                fecha_pista = _normalizar_fecha_str(m_f.group(1)) if m_f else ""
                if not fecha_pista:
                    m_y = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", texto_fila)
                    if m_y:
                        fecha_pista = f"01/01/{m_y.group(1)}"

                clave_doc = f"CARM:{img_url.split('/')[-1]}"
                candidatos.append({
                    "clave_doc": clave_doc,
                    "origen": "CARM",
                    "fuente": "Archivo General Región de Murcia",
                    "pagina": "2",
                    "url_img": img_url,
                    "fecha_pista": fecha_pista,
                    "pista": texto_fila,
                })
            if candidatos:
                break
        except Exception as e:
            print(f"   [Archivo CARM ERROR] {type(e).__name__}: {e}")
    candidatos.sort(key=_clave_orden_doc)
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


# --- 5B. LA OPINIÓN DE MURCIA (SOLO CUANDO CURSOR >= ANIO_MIN_LA_OPINION) ---
def _fecha_de_url_lom(url: str) -> str:
    m = re.search(r"/(20\d{2}|19\d{2})/(\d{2})/(\d{2})/", url)
    if not m:
        return ""
    y, mo, d = m.groups()
    return _normalizar_fecha_str(f"{d}/{mo}/{y}")


def _es_url_lom_valida(url: str) -> bool:
    ul = url.lower()
    if "laopiniondemurcia.es/" not in ul or not ul.endswith(".html"):
        return False
    if any(seg in ul for seg in ("/tags/", "/cartagena/", "/lorca/", "/comarcas/", "/municipios/", "/mar-menor/", "/fotos/", "/multimedia/", "/videos/", "/en-directo/")):
        return False
    return bool(re.search(r"/\d{4}/\d{2}/\d{2}/", ul))


def cargar_indice_la_opinion(s) -> list[dict]:
    if not ACTIVAR_LA_OPINION:
        return []
    urls_indice = [
        "https://www.laopiniondemurcia.es/semana-santa/",
        "https://www.laopiniondemurcia.es/tags/semana-santa-murcia.html",
        "https://www.laopiniondemurcia.es/tags/cofradias.html",
        "https://www.laopiniondemurcia.es/tags/procesiones.html",
    ]
    articulos, vistos = [], set()
    for u_sec in urls_indice:
        try:
            r = s.get(u_sec, timeout=12)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                u = urljoin("https://www.laopiniondemurcia.es", a["href"].strip()).split("#")[0]
                if not _es_url_lom_valida(u) or u in vistos:
                    continue
                titulo = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
                if len(titulo) < 18 or es_de_otro_municipio(f"{titulo} {u}"):
                    continue
                vistos.add(u)
                fecha_pista = _fecha_de_url_lom(u)
                slug_id = urlparse(u).path.rstrip("/").split("/")[-1]
                articulos.append({
                    "clave_doc": f"LOM:{fecha_pista or 'sf'}:{slug_id[:60]}",
                    "origen": "LOM",
                    "fuente": "La Opinión de Murcia",
                    "pagina": "2",
                    "url_articulo": u,
                    "fecha_pista": fecha_pista,
                    "titulo_clean": _limpiar_str(f"{titulo} {slug_id}"),
                    "pista": f"La Opinión de Murcia {fecha_pista} | {titulo[:180]}",
                })
        except Exception:
            pass
    articulos.sort(key=_clave_orden_doc)
    print(f"[La Opinión] Índice abierto preparado: {len(articulos)} artículos (se usará en cursores >= {ANIO_MIN_LA_OPINION})")
    return articulos


def buscar_en_la_opinion_indice(indice_lom: list[dict], termino: str) -> list[dict]:
    if not indice_lom:
        return []
    candidatos, vistos = [], set()
    for q in generar_variantes_termino(termino):
        palabras = [w for w in _limpiar_str(q).split() if w not in STOP_WORDS and len(w) > 2 and w != "murcia"]
        if not palabras:
            continue
        for art in indice_lom:
            if art["url_articulo"] in vistos:
                continue
            txt = art["titulo_clean"]
            if all(w in txt for w in palabras):
                vistos.add(art["url_articulo"])
                candidatos.append(art)
    return candidatos


def _generar_pdf_articulo(titular: str, subtitulo: str, fecha: str, autor: str, url: str, parrafos: list[str]) -> bytes:
    doc = pymupdf.open()
    rect = pymupdf.Rect(45, 45, 550, 795)
    bloques = [
        "LA OPINIÓN DE MURCIA — HEMEROTECA DIGITAL",
        f"Fecha de publicación: {fecha or 'No indicada'}",
        f"Autor/Redacción: {autor or 'La Opinión de Murcia'}",
        f"Fuente: {url}",
        "-" * 68,
        "",
        titular,
        "",
    ]
    if subtitulo:
        bloques.extend([subtitulo, ""])
    for p in parrafos:
        bloques.extend([p, ""])

    lineas_envueltas = []
    for b in bloques:
        if not b.strip():
            lineas_envueltas.append("")
        else:
            lineas_envueltas.extend(textwrap.wrap(b, width=82, break_long_words=True, break_on_hyphens=False))

    for i in range(0, len(lineas_envueltas), 44):
        if len(doc) >= 8:
            break
        page = doc.new_page(width=595, height=842)
        page.insert_textbox(rect, "\n".join(lineas_envueltas[i:i + 44]), fontsize=10.5, fontname="helv", align=0)

    pdf_bytes = doc.tobytes(deflate=True)
    doc.close()
    return pdf_bytes


def descargar_la_opinion(s, doc: dict):
    url = doc["url_articulo"]
    try:
        r = s.get(url, timeout=15)
        if r.status_code != 200:
            return None, None, None
        soup = BeautifulSoup(r.text, "html.parser")

        titular, subtitulo = "", ""
        fecha = doc.get("fecha_pista") or ""
        autor = "La Opinión de Murcia"
        parrafos = []
        es_pago = False

        for sc in soup.find_all("script", type="application/ld+json"):
            try:
                raw_ld = json.loads(sc.string or "{}")
                items_ld = raw_ld if isinstance(raw_ld, list) else [raw_ld]
                for ld in items_ld:
                    if not isinstance(ld, dict):
                        continue
                    if str(ld.get("isAccessibleForFree", "")).lower() == "false":
                        es_pago = True
                    titular = titular or str(ld.get("headline", "")).strip()
                    subtitulo = subtitulo or str(ld.get("description", "")).strip()
                    if not fecha and ld.get("datePublished"):
                        m_iso = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(ld["datePublished"]))
                        if m_iso:
                            fecha = f"{m_iso.group(3)}/{m_iso.group(2)}/{m_iso.group(1)}"
                    body_ld = str(ld.get("articleBody", "")).strip()
                    if len(body_ld) > 400:
                        parrafos = [html.unescape(body_ld)]
            except Exception:
                pass

        if not titular and soup.find("h1"):
            titular = soup.find("h1").get_text(" ", strip=True)

        if not parrafos:
            cont = soup.find("article") or soup.find("div", class_=re.compile(r"article-body|ft-org-article|cuerpo", re.I))
            if cont:
                for p in cont.find_all("p"):
                    txt = re.sub(r"\s+", " ", p.get_text(" ", strip=True))
                    tl = txt.lower()
                    if len(txt) < 60:
                        continue
                    if any(w in tl for w in ("suscríbete", "que no te lo cuenten", "cancela cuando quieras", "derechos reservados", "edición impresa digital", "ada colau", "elecciones generales")):
                        continue
                    parrafos.append(txt)

        if not parrafos and trafilatura is not None:
            ext_txt = trafilatura.extract(r.text, include_comments=False, include_tables=False, include_links=False) or ""
            parrafos = [p.strip() for p in ext_txt.split("\n") if len(p.strip()) >= 60]

        texto_total = " ".join(parrafos)
        if es_pago and len(texto_total) < 700:
            return None, None, "DESCARTADO_PAYWALL"
        if len(texto_total) < 700:
            return None, None, "DESCARTADO_VACIO"
        if es_de_otro_municipio(f"{titular} {texto_total[:800]}"):
            return None, None, "DESCARTADO_MUNICIPIO"
        if not tiene_contexto_cofrade_estricto(f"{titular} {texto_total}"):
            return None, None, "DESCARTADO_OCR"

        pdf_bytes = _generar_pdf_articulo(titular, subtitulo, fecha, autor, url, parrafos)
        print(f"   -> PDF generado de La Opinión ({len(pdf_bytes) // 1024} KB): {titular[:65]}")
        return pdf_bytes, "pdf", "application/pdf"
    except Exception as e:
        print(f"   [Descarga LOM ERROR] {type(e).__name__}: {e}")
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
    cursor_base = obtener_cursor_cache(cursores_cache, f"LV_CARM|{cof_key}", ANIO_INICIO_HISTORICO)

    if modo_demanda:
        cola = construir_tareas_cofradia_objetivo(cola, COFRADIA_OBJETIVO)
        print(f"[MODO BAJO DEMANDA CRONOLÓGICO] '{COFRADIA_OBJETIVO}' ({cof_key}) | Año base: {cursor_base['anio']}")
    else:
        print(f"[MODO AUTOMÁTICO CRONOLÓGICO] Orden estricto de más antiguo ({ANIO_INICIO_HISTORICO}) a más nuevo")

    if not cola:
        print("[INFO] No hay términos activos en Control_Bot.")
        return

    print("==================================================")
    print(f"BOT 2: LA VERDAD + CARM + LA OPINIÓN | Términos: {len(cola)}")
    print("==================================================")

    s = _sesion()
    lv_form = descubrir_parametros_buscador_lv(s)
    tiene_filtro_lv = bool(lv_form.get("anio_key") or (lv_form.get("desde_key") and lv_form.get("hasta_key")))
    indice_lom = cargar_indice_la_opinion(s)

    guardados_total = 0
    guardados_lv = 0
    guardados_carm = 0
    guardados_lom = 0
    consultas_ia = 0
    saltados_memoria = 0
    terminos_procesados = 0
    anio_actual_hoy = datetime.now().year

    memoria_buffer = []
    updates_batch = []
    nuevos_cursores = {}

    def _cola_memoria(clave_doc: str, fecha_doc: str, estado: str):
        if clave_doc:
            memoria_buffer.append([clave_doc, "LV_CARM", fecha_doc, estado, datetime.now().strftime("%Y-%m-%d %H:%M")])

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
            updates_batch.append({"range": f"'{PESTANA_CONTROL}'!E{fila_ctrl}:F{fila_ctrl}", "values": [[pag_limpia, ahora]]})

    try:
        for tarea in cola:
            if guardados_total >= MAX_DESCARGAS_TOTAL or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            if terminos_procesados >= MAX_TERMINOS_TURNO:
                break
            if guardados_lv >= MAX_DESCARGAS_LV and guardados_carm >= MAX_DESCARGAS_CARM and guardados_lom >= MAX_DESCARGAS_LOM:
                break

            termino = tarea["termino"]
            fila = tarea["fila"]
            terminos_procesados += 1

            cursor_key = f"LV_CARM|{cof_key}|{_slug_cursor(termino)}"
            cursor_info = obtener_cursor_cache(cursores_cache, cursor_key, cursor_base["anio"])
            anio_cursor = cursor_info["anio"]
            pagina = cursor_info["pagina"]
            ultima_fecha_procesada = cursor_info["ultima_fecha"]

            # Si LV y CARM ya están llenos y este término aún está antes de 2015, no gastar turnos en vacío
            if guardados_lv >= MAX_DESCARGAS_LV and guardados_carm >= MAX_DESCARGAS_CARM and anio_cursor < ANIO_MIN_LA_OPINION:
                continue

            print(f"\n[TURNO] '{termino}' | Año cursor: {anio_cursor} | Pág: {pagina}")

            cands_lv = []
            if guardados_lv < MAX_DESCARGAS_LV:
                if tiene_filtro_lv:
                    sonda_lv = buscar_en_la_verdad(s, termino, 1, anio_filtro=0, lv_form=lv_form)
                    if sonda_lv:
                        anios_sondeados = 0
                        while anio_cursor <= anio_actual_hoy and anios_sondeados < MAX_ANIOS_SONDEO_TURNO and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
                            cands_lv = buscar_en_la_verdad(s, termino, pagina, anio_filtro=anio_cursor, lv_form=lv_form)
                            if cands_lv:
                                break
                            anio_cursor += 1
                            pagina = 1
                            anios_sondeados += 1
                    else:
                        print(f"   [La Verdad] '{termino}' sin coincidencias globales; omitiendo sondeo anual.")
                else:
                    cands_lv = buscar_en_la_verdad(s, termino, pagina, lv_form=lv_form)

            cands_carm = buscar_en_carm(s, termino, pagina) if guardados_carm < MAX_DESCARGAS_CARM else []

            cands_lom = []
            if ACTIVAR_LA_OPINION and guardados_lom < MAX_DESCARGAS_LOM and anio_cursor >= ANIO_MIN_LA_OPINION:
                cands_lom = buscar_en_la_opinion_indice(indice_lom, termino)

            def _filtrar_validos(lista):
                validos = []
                nonlocal saltados_memoria
                for doc in lista:
                    clave_doc = doc.get("clave_doc", "")
                    fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
                    anio_doc = _anio_de_fecha(fecha_pista)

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
                    if tiene_filtro_lv and doc["origen"] == "LV" and anio_doc and anio_doc < anio_cursor:
                        continue
                    validos.append(doc)
                return validos

            lv_val = _filtrar_validos(cands_lv)[:10]
            carm_val = _filtrar_validos(cands_carm)[:4]
            lom_val = _filtrar_validos(cands_lom)[:4]
            combinados = sorted(lv_val + carm_val + lom_val, key=_clave_orden_doc)

            if not combinados:
                print(f"-> Sin candidatos nuevos para '{termino}' (año {anio_cursor}, pág {pagina}).")
                if tiene_filtro_lv and anio_cursor < anio_actual_hoy and len(cands_lv) < 8:
                    anio_cursor += 1
                    pagina_sig = 1
                else:
                    pagina_sig = pagina + 1
                _cola_cursor_y_control(cursor_key, cursor_info, anio_cursor, pagina_sig, ultima_fecha_procesada, "SIN_NUEVOS", fila)
                continue

            for doc in combinados:
                if guardados_total >= MAX_DESCARGAS_TOTAL or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                    break
                if doc["origen"] == "LV" and guardados_lv >= MAX_DESCARGAS_LV:
                    continue
                if doc["origen"] == "CARM" and guardados_carm >= MAX_DESCARGAS_CARM:
                    continue
                if doc["origen"] == "LOM" and guardados_lom >= MAX_DESCARGAS_LOM:
                    continue

                clave_doc = doc.get("clave_doc", "")
                fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
                pista = doc.get("pista", "")

                if es_falso_positivo_obvio(pista):
                    print(f"   [PRE-FILTRO] Descartado (admin/otro municipio): {pista[:100]}")
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        _cola_memoria(clave_doc, fecha_pista, "DESCARTADO_PISTA")
                    continue

                if doc["origen"] == "LV":
                    contenido, ext, mime = descargar_la_verdad(s, doc)
                elif doc["origen"] == "CARM":
                    contenido, ext, mime = descargar_carm(s, doc)
                else:
                    contenido, ext, mime = descargar_la_opinion(s, doc)

                if mime in ("DESCARTADO_OCR", "SOLO_PORTADA", "DESCARTADO_PAYWALL", "DESCARTADO_VACIO", "DESCARTADO_MUNICIPIO"):
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        _cola_memoria(clave_doc, fecha_pista, mime)
                    continue
                if not contenido:
                    continue

                datos_ia = analizar_con_comite_ia(contenido, mime, termino, pista, inicio=inicio)
                consultas_ia += 1
                if not datos_ia:
                    print("   [AVISO] Comité IA no pudo analizar este archivo.")
                    continue

                if not _es_relevante(datos_ia):
                    print(f"   [DESCARTADO POR IA] {datos_ia.get('motivo_descarte', 'no cofrade')}")
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        _cola_memoria(clave_doc, fecha_pista, "DESCARTADO_IA")
                    continue

                fecha_doc = datos_ia.get("fecha_publicacion") or doc.get("fecha_pista") or "01/01/1900"
                fecha_norm = _normalizar_fecha_str(fecha_doc) or fecha_pista
                periodico = datos_ia.get("periodico") or doc["fuente"]
                nombre_def = calcular_nombre(fecha_doc, ext, existentes, pista)

                print(f"   -> [RELEVANTE] Subiendo a Drive personal: {nombre_def} ({periodico} - {fecha_doc})")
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
                        f"BOT-LV-CARM ({fecha_hoy})",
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
                    if doc["origen"] == "LV" and anio_e > anio_cursor and anio_e <= anio_actual_hoy:
                        anio_cursor = anio_e

                guardados_total += 1
                if doc["origen"] == "LV":
                    guardados_lv += 1
                elif doc["origen"] == "CARM":
                    guardados_carm += 1
                else:
                    guardados_lom += 1
                print(f"   -> [GUARDADO {guardados_total}/{MAX_DESCARGAS_TOTAL}] {nombre_def}")

            pagina_sig = pagina + 1
            if tiene_filtro_lv and len(cands_lv) < 8 and anio_cursor < anio_actual_hoy:
                anio_cursor += 1
                pagina_sig = 1
            _cola_cursor_y_control(cursor_key, cursor_info, anio_cursor, pagina_sig, ultima_fecha_procesada, "ACTIVO", fila)
    finally:
        volcar_pendientes_sheets(memoria_buffer, updates_batch, list(nuevos_cursores.values()))

    print(
        f"\n[FIN] Turno completado en {int(time.time() - inicio)}s | "
        f"Guardados: {guardados_total} (LV: {guardados_lv}, CARM: {guardados_carm}, LOM: {guardados_lom}) | "
        f"Saltados memoria/duplicados: {saltados_memoria}"
    )


if __name__ == "__main__":
    main()
