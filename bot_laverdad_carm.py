import os
import re
import io
import sys
import json
import time
import html as html_lib
import base64
import unicodedata
import requests
import pymupdf
from bs4 import BeautifulSoup
from urllib.parse import quote, urlparse, parse_qs, urljoin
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
ASUNTO_OBJETIVO = os.environ.get("ASUNTO_OBJETIVO", "").strip()

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()

GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
indice_clave = 0

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
PESTANA_MEMORIA = "Memoria_Bots"
PESTANA_CURSORES = "Cursor_Anos_Bots"

ANIO_INICIO_HISTORICO = 1903
MAX_DESCARGAS_LV = 2
MAX_DESCARGAS_CARM = 2
MAX_DESCARGAS_OPINION = 2
MAX_DESCARGAS_TOTAL = 3
MAX_CONSULTAS_IA_TURNO = 8
MAX_SEGUNDOS_TURNO = 195
MAX_PAGINAS_SALTO_LV = 5

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con", "un", "una"}
STOP_WORDS_ASUNTO = STOP_WORDS | {
    "sobre", "nuevo", "nueva", "nuevos", "nuevas", "presentacion", "asunto", "tema",
    "paso", "cofradia", "hermandad", "acto", "historia", "noticia", "archivo", "buscar",
}

ACENTOS_HISTORICOS = {
    "oraciion": "oración", "oracion": "oración", "veronica": "verónica",
    "caida": "caída", "sabado": "sábado", "miercoles": "miércoles",
    "resurrecion": "resurrección", "resurreccion": "resurrección", "perdon": "perdón",
    "nicolas": "nicolás", "lopez": "lópez", "gonzalez": "gonzález",
    "jesus": "jesús", "maria": "maría", "pasion": "pasión",
    "procesion": "procesión", "cofradia": "cofradía", "inundacion": "inundación",
    "tradicion": "tradición", "anton": "antón", "andres": "andrés",
    "agustin": "agustín", "tranvia": "tranvía", "flagelacion": "flagelación",
    "coronacion": "coronación",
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
    "coronacion": ["coronación de espinas", "coronación en el huerto"],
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
    "hernandez navarro", "hernández navarro", "sanchez lozano", "sánchez lozano",
    "cristo", "virgen", "dolorosa", "soledad", "viernes santo",
    "jueves santo", "miercoles santo", "miércoles santo", "martes santo",
    "lunes santo", "domingo de ramos", "viernes de dolores", "sabado de pasion",
    "sábado de pasión", "resucitado", "santo entierro", "sepulcro",
    "penitente", "túnica", "tunica", "capirote", "capuz",
    "auroros", "coloraos", "sangre", "perdon", "perdón", "caridad",
    "esperanza", "misericordia", "servitas", "despojado", "caída", "caida",
    "azotes", "yacente", "caramelos", "oración", "huerto", "cena", "verónica",
    "flagelación", "flagelacion", "amparo",
}

RAICES_RELIGIOSAS_OCR = (
    "cofrad", "cristo", "virgen", "seman", "proces", "nazaren", "salzillo",
    "igles", "parroq", "capill", "templo", "culto", "noven", "paso", "trono",
    "amparo", "caridad", "sangre", "perdon", "esperanz", "rescat", "misericord",
    "sepulcr", "servit", "yacent", "resucit", "doloros", "hermand", "santo", "flagel",
)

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
{bloque_acotacion}

REGLAS ESTRICTAS DE CERO INVENCIÓN Y FILTRADO (MUY IMPORTANTE):
1. PROHIBIDO USAR TU MEMORIA EXTERNA O CONOCIMIENTO PREVIO: Resume EXCLUSIVAMENTE los hechos, nombres, imagineros y detalles que aparezcan LITERALMENTE impresos y legibles dentro del archivo adjunto. Nunca completes ni añadas datos que no estén escritos en este documento.
2. Si el archivo adjunto es SOLO una portada/sumario con apenas un titular breve o llamada a página interior sin el artículo desarrollado en la propia página, O si no trata sobre Semana Santa / historia cofrade / tradiciones de Murcia, responde OBLIGATORIAMENTE:
   "es_relevante": false
   y explica en "motivo_descarte" qué contiene realmente el documento.
3. Si se ha especificado un ASUNTO Y COFRADÍA CONCRETOS en la acotación de arriba:
   - Si el documento pertenece a OTRA cofradía distinta, a un hecho histórico ajeno (ej. guerra, elecciones, otro paso de otro siglo antes de la creación del paso buscado) o NO aporta información real sobre ese asunto dentro de esa cofradía, pon OBLIGATORIAMENTE "es_relevante": false.
4. Si SÍ contiene un artículo o información legible y desarrollada sobre el tema, pon "es_relevante": true, extrae la cabecera real (ej. 'La Verdad', 'La Opinión de Murcia' o 'Archivo General Región de Murcia') y la fecha exacta DD/MM/AAAA (si el documento no tiene fecha impresa visible, usa la pista del catálogo).

Devuelve ESTRICTAMENTE este JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "Nombre del periódico o fondo",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de Cofradía o 'General'",
      "resumen": "Resumen riguroso y completo basado SOLO en el texto impreso en el archivo",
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


def get_ai_client():
    global indice_clave
    k = GEMINI_KEYS[indice_clave] if GEMINI_KEYS else ""
    return genai.Client(api_key=k, http_options=types.HttpOptions(timeout=18_000))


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


def _normalizar_fecha_str(fecha_str: str) -> str:
    s = str(fecha_str or "").strip()
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", s)
    if not m:
        return ""
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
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
    return any(p in t for p in CONTEXTO_NAZARENO) or any(r in t for r in RAICES_RELIGIOSAS_OCR)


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


# --- AGENTE INVESTIGADOR PREVIO: ACOTACIÓN CRONOLÓGICA REAL CON GOOGLE SEARCH ---
def investigar_acotacion_asunto_ia(cofradia: str, asunto: str) -> dict:
    """Antes de buscar en hemerotecas, averigua con Google Search año de creación/presentación, escultor, si hubo paso previo en esa cofradía y año desde el que buscar (creación - 3)."""
    res_defecto = {
        "anio_creacion_paso": 0,
        "anio_fundacion_cofradia": 0,
        "hubo_paso_anterior": False,
        "anio_inicio_busqueda": ANIO_INICIO_HISTORICO,
        "escultor": "",
        "resumen_acotacion": "",
        "consultas_busqueda": [],
    }
    if not cofradia or not asunto:
        return res_defecto

    prompt = (
        f"Eres un historiador experto de la Semana Santa de Murcia capital.\n"
        f"Cofradía solicitada: '{cofradia}'\n"
        f"Paso o asunto solicitado dentro de esa cofradía: '{asunto}'\n\n"
        f"Investiga con rigor histórico (sin confundir con pasos homónimos de otras cofradías de Murcia):\n"
        f"1) ¿En qué año se creó, presentó o salió por primera vez '{asunto}' DENTRO DE LA COFRADÍA '{cofradia}'?\n"
        f"2) ¿Quién fue el escultor o autor (y tallista del trono si consta)?\n"
        f"3) ¿En qué año se fundó la cofradía '{cofradia}'? ¿Hubo algún paso anterior con ese nombre en ESA misma cofradía?\n"
        f"4) Calcula 'anio_inicio_busqueda': debe ser 2 o 3 años ANTES de la creación/presentación del paso (ej: si se presentó en 1994 -> 1991; nunca anterior a la fundación de la cofradía salvo si la cofradía se fundó entonces).\n"
        f"5) Dame 4 consultas cortas de búsqueda de hemeroteca (2-4 palabras con tildes) específicas para ese paso y esa cofradía (incluyendo una con el apellido del escultor).\n\n"
        f"Devuelve SOLO este JSON:\n"
        f"{{\"anio_creacion_paso\": 1994, \"anio_fundacion_cofradia\": 1985, \"hubo_paso_anterior\": false, "
        f"\"anio_inicio_busqueda\": 1991, \"escultor\": \"José Antonio Hernández Navarro\", "
        f"\"resumen_acotacion\": \"Paso realizado en 1994 por José Hernández Navarro para la Cofradía del Amparo (fundada en 1985).\", "
        f"\"consultas_busqueda\": [\"Sagrada Flagelación Amparo\", \"Flagelación Hernández Navarro Murcia\", \"Sagrada Flagelación San Nicolás\", \"Flagelación Cofradía Amparo\"]}}"
    )

    data = None
    for k in GEMINI_KEYS[:2]:
        try:
            cl = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000))
            for mod in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
                try:
                    resp = cl.models.generate_content(
                        model=mod,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            tools=[types.Tool(google_search=types.GoogleSearch())],
                            temperature=0.0,
                        ),
                    )
                    parsed = _extraer_json_texto(resp.text or "")
                    if parsed and (parsed.get("anio_inicio_busqueda") or parsed.get("anio_creacion_paso")):
                        data = parsed
                        break
                except Exception as e_m:
                    print(f"   [Investigador previo {mod}] {str(e_m)[:120]}")
            if data:
                break
        except Exception:
            pass

    if not data and GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": prompt}], "temperature": 0.0, "max_tokens": 500, "response_format": {"type": "json_object"}},
                timeout=16,
            )
            if r.status_code == 200:
                data = _extraer_json_texto(r.json()["choices"][0]["message"].get("content") or "")
        except Exception:
            pass

    if not data:
        return res_defecto

    anio_hoy = datetime.now().year
    try:
        anio_crea = int(data.get("anio_creacion_paso") or 0)
    except Exception:
        anio_crea = 0
    try:
        anio_fund = int(data.get("anio_fundacion_cofradia") or 0)
    except Exception:
        anio_fund = 0
    try:
        anio_ini = int(data.get("anio_inicio_busqueda") or 0)
    except Exception:
        anio_ini = 0

    if not anio_ini and 1800 <= anio_crea <= anio_hoy:
        anio_ini = anio_crea - 3
    if anio_fund and 1800 <= anio_fund <= anio_hoy and anio_ini and anio_ini < anio_fund - 1 and not data.get("hubo_paso_anterior"):
        anio_ini = max(anio_ini, anio_fund - 1)
    if anio_ini < 1850 or anio_ini > anio_hoy:
        anio_ini = ANIO_INICIO_HISTORICO

    consultas = [str(x).strip() for x in (data.get("consultas_busqueda") or []) if str(x).strip()]
    out = {
        "anio_creacion_paso": anio_crea,
        "anio_fundacion_cofradia": anio_fund,
        "hubo_paso_anterior": bool(data.get("hubo_paso_anterior", False)),
        "anio_inicio_busqueda": anio_ini,
        "escultor": str(data.get("escultor") or "").strip(),
        "resumen_acotacion": str(data.get("resumen_acotacion") or "").strip(),
        "consultas_busqueda": consultas[:4],
    }
    print(
        f"   [ACOTACIÓN HISTÓRICA IA] Paso '{asunto}' en '{cofradia}': "
        f"creación={out['anio_creacion_paso'] or '?'} | fundación={out['anio_fundacion_cofradia'] or '?'} | "
        f"escultor='{out['escultor']}' | buscar desde={out['anio_inicio_busqueda']}"
    )
    if out["resumen_acotacion"]:
        print(f"   -> {out['resumen_acotacion']}")
    return out


def _extraer_consultas_asunto(asunto: str, cofradia_clave: str, acotacion: dict = None) -> tuple[list, str]:
    palabras_orig = [p for p in re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ]+", asunto) if len(p) >= 3]
    palabras_clave = [p for p in palabras_orig if _limpiar_str(p) not in STOP_WORDS_ASUNTO]
    if not palabras_clave:
        palabras_clave = [p for p in palabras_orig if _limpiar_str(p) not in STOP_WORDS]

    slug = "_".join(_limpiar_str(p) for p in palabras_clave[:3])[:32] or "asunto"
    tag_cof = "" if cofradia_clave == "otros" else cofradia_clave
    consultas = []

    if acotacion and acotacion.get("consultas_busqueda"):
        for q_ia in acotacion["consultas_busqueda"]:
            consultas.append(normalizar_acentos_consulta(q_ia))

    if palabras_clave:
        if tag_cof:
            consultas.append(normalizar_acentos_consulta(" ".join(palabras_clave[:3] + [tag_cof])))
        consultas.append(normalizar_acentos_consulta(" ".join(palabras_clave[:3] + ["Murcia"])))
        if len(palabras_clave) >= 2 and tag_cof:
            consultas.append(normalizar_acentos_consulta(" ".join(palabras_clave[:2] + [tag_cof])))
    if len(asunto.split()) <= 5:
        consultas.append(normalizar_acentos_consulta(f"{asunto} Murcia"))

    unicas = []
    for c in consultas:
        c_s = c.strip()
        if c_s and _limpiar_str(c_s) not in [_limpiar_str(x) for x in unicas]:
            unicas.append(c_s)
    return unicas[:5], slug


def construir_tareas_cofradia_objetivo(cola_base, objetivo: str, asunto: str = "", acotacion: dict = None):
    clave = _clave_cofradia(objetivo)
    consultas = []
    if asunto:
        c_asunto, _ = _extraer_consultas_asunto(asunto, clave, acotacion=acotacion)
        consultas.extend(c_asunto)
    else:
        for q_cof in TERMINOS_POR_COFRADIA.get(clave, [objetivo]):
            if _limpiar_str(q_cof) not in [_limpiar_str(x) for x in consultas]:
                consultas.append(q_cof)
        if objetivo.strip() and _limpiar_str(objetivo) not in [_limpiar_str(x) for x in consultas]:
            consultas.append(objetivo.strip())

    coinciden = []
    vistas = set()

    if not asunto:
        for item in cola_base:
            t_low = _limpiar_str(item["termino"])
            if clave in t_low:
                coinciden.append(item)
                vistas.add(t_low)

    for q in consultas:
        q_low = _limpiar_str(q)
        if q_low not in vistas:
            coinciden.append({"fila": None, "termino": q, "pagina": 1, "fecha": ""})
            vistas.add(q_low)
    return coinciden


# --- 3. MEMORIA PERSISTENTE (SHEETS): EXISTENTES, VISTOS Y CURSOR CRONOLÓGICO ---
def asegurar_pestana_sheet(nombre_pestana: str, cabeceras: list):
    try:
        meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
        titulos = [s["properties"]["title"] for s in meta.get("sheets", [])]
        if nombre_pestana not in titulos:
            sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"requests": [{"addSheet": {"properties": {"title": nombre_pestana}}}]},
            ).execute()
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{nombre_pestana}'!A1",
                valueInputOption="USER_ENTERED",
                body={"values": [cabeceras]},
            ).execute()
    except Exception as e:
        print(f"   [AVISO SHEET {nombre_pestana}] {e}")


def leer_estado_hemeroteca():
    existentes = set()
    fechas_cofradia = set()
    fechas_fuente = set()
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:D"
        ).execute()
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
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A2:A"
        ).execute()
        for f in res.get("values", []):
            if f and f[0]:
                vistos.add(str(f[0]).strip())
    except Exception:
        pass
    return vistos


def registrar_en_memoria_bots(clave_doc: str, bot_tag: str, fecha_doc: str, estado: str):
    if not clave_doc:
        return
    try:
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_MEMORIA}'!A:E",
            valueInputOption="USER_ENTERED",
            body={"values": [[clave_doc, bot_tag, fecha_doc, estado, datetime.now().strftime("%Y-%m-%d %H:%M")]]},
        ).execute()
    except Exception:
        pass


def leer_cursor_anio(clave_cursor: str, anio_defecto: int):
    asegurar_pestana_sheet(
        PESTANA_CURSORES,
        ["Clave_Cursor", "Anio_Actual", "Pagina_Actual", "Ultima_Fecha", "Estado", "Actualizado"],
    )
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A2:F"
        ).execute()
        for idx, f in enumerate(res.get("values", [])):
            if f and str(f[0]).strip() == clave_cursor:
                anio = int(f[1]) if len(f) > 1 and str(f[1]).strip().isdigit() else anio_defecto
                pag = int(f[2]) if len(f) > 2 and str(f[2]).strip().isdigit() else 1
                ult = str(f[3]).strip() if len(f) > 3 else ""
                return {"fila": idx + 2, "anio": anio, "pagina": pag, "ultima_fecha": ult}
    except Exception:
        pass
    return {"fila": None, "anio": anio_defecto, "pagina": 1, "ultima_fecha": ""}


def guardar_cursor_anio(clave_cursor: str, cursor_info: dict, anio: int, pagina: int, ultima_fecha: str, estado: str):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    fila_vals = [clave_cursor, anio, pagina, ultima_fecha or cursor_info.get("ultima_fecha", ""), estado, ahora]
    try:
        if cursor_info.get("fila"):
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_CURSORES}'!A{cursor_info['fila']}:F{cursor_info['fila']}",
                valueInputOption="USER_ENTERED",
                body={"values": [fila_vals]},
            ).execute()
        else:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_CURSORES}'!A:F",
                valueInputOption="USER_ENTERED",
                body={"values": [fila_vals]},
            ).execute()
    except Exception as e:
        print(f"   [AVISO CURSOR AÑO] {e}")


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
        proveedores.append(("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, "google/gemma-4-31b-it:free"))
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


def analizar_con_comite_ia(contenido_bytes, mime_type, termino, pista_archivo="", inicio=0.0, acotacion=None):
    bloque_acot = ""
    if ASUNTO_OBJETIVO:
        bloque_acot = (
            f"ASUNTO ESPECÍFICO EXIGIDO: '{ASUNTO_OBJETIVO}' dentro de la cofradía '{COFRADIA_OBJETIVO}'.\n"
            + (f"Contexto histórico acotado: {acotacion.get('resumen_acotacion', '')}\n" if acotacion and acotacion.get("resumen_acotacion") else "")
            + (f"Año mínimo válido aproximado: {acotacion.get('anio_inicio_busqueda', '')}" if acotacion and acotacion.get("anio_inicio_busqueda") else "")
        )
    prompt = (
        PROMPT_ANALISTA_MURCIANO
        .replace("{termino}", termino)
        .replace("{pista_archivo}", pista_archivo or "Sin metadatos previos")
        .replace("{bloque_acotacion}", bloque_acot)
    )
    if GEMINI_KEYS and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        datos = _llamar_gemini_vision(prompt, contenido_bytes, mime_type, inicio)
        if datos:
            return datos
    if (GROQ_API_KEY or OPENROUTER_API_KEY) and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        return _llamar_respaldo_vision(prompt, contenido_bytes, mime_type)
    return None


# --- 5. SCRAPERS: LA VERDAD + LA OPINIÓN DE MURCIA + CARM + REGMURCIA ---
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


def _formatear_queries_lv(q: str) -> list[str]:
    palabras = q.strip().split()
    out = []
    if len(palabras) >= 2 and "murcia" in [p.lower() for p in palabras]:
        sin_murcia = " ".join(p for p in palabras if p.lower() != "murcia")
        if " " in sin_murcia:
            out.append(f'"{sin_murcia}" Murcia')
    elif " " in q:
        out.append(f'"{q}"')
    if q not in out:
        out.append(q)
    return out


def buscar_en_la_verdad(s, termino: str, pagina: int, anio_filtro: int = 0, lv_form: dict = None, memoria_vistos: set = None, anio_min_acotado: int = 0):
    candidatos = []
    vistos = set()
    mem = memoria_vistos or set()

    queries_a_probar = []
    for var in generar_variantes_termino(termino):
        for qf in _formatear_queries_lv(var):
            if qf not in queries_a_probar:
                queries_a_probar.append(qf)

    for con_edicion in (True, False):
        if len(candidatos) >= 6:
            break
        for q_try in queries_a_probar[:4]:
            if len(candidatos) >= 12:
                break
            for pag_lv in range(pagina, pagina + (MAX_PAGINAS_SALTO_LV if anio_min_acotado > 1903 else 1)):
                url_busq = f"https://hemeroteca.laverdad.es/buscador?query={quote(q_try)}&page={pag_lv}"
                if con_edicion:
                    url_busq += "&edition=MUR"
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
                    print(f"   [La Verdad] q='{q_try}' pág={pag_lv}" + (f" año={anio_filtro}" if anio_filtro else "") + ("" if con_edicion else " [todas ed.]") + f" -> HTTP {r.status_code}")
                    if r.status_code != 200:
                        break
                    soup = BeautifulSoup(r.text, "html.parser")
                    hallados_en_pag = 0
                    for a in soup.find_all("a", href=True):
                        h = a["href"].strip()
                        m = re.match(r"^/?(\d{2})/(\d{2})/(\d{4})/(\d+)/[a-f0-9]+\.html(?:\?subedition=[A-Z]+)?", h)
                        if not m or h in vistos:
                            continue
                        vistos.add(h)
                        hallados_en_pag += 1
                        dd, mm, yyyy, pag_num = m.groups()
                        anio_int = int(yyyy)
                        if anio_min_acotado and anio_int < anio_min_acotado:
                            continue
                        fecha_pista = f"{dd}/{mm}/{yyyy}"
                        clave_doc = f"LV:{fecha_pista}:p{pag_num}:{h.split('?')[0].split('/')[-1]}"
                        if clave_doc in mem:
                            continue
                        contenedor = a.find_parent(["article", "div", "li"]) or a
                        pista_txt = re.sub(r"\s+", " ", contenedor.get_text(" ", strip=True))[:260]
                        candidatos.append({
                            "clave_doc": clave_doc,
                            "origen": "LV",
                            "fuente": "La Verdad",
                            "pagina": pag_num,
                            "url_pagina": "https://hemeroteca.laverdad.es" + ("" if h.startswith("/") else "/") + h,
                            "fecha_pista": fecha_pista,
                            "pista": f"La Verdad Murcia {fecha_pista} Pág {pag_num} | {pista_txt}",
                        })
                    if hallados_en_pag == 0 or len(candidatos) >= 6:
                        break
                except Exception as e:
                    print(f"   [La Verdad ERROR] {type(e).__name__}: {e}")
                    break
    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def _elegir_url_por_pagina(urls: list[str], pag_num: str) -> list[str]:
    if not urls:
        return []
    urls_limpias = list(dict.fromkeys(urls))
    pag_str = str(pag_num or "").strip()
    if not pag_str.isdigit():
        return urls_limpias

    p_int = int(pag_str)
    patrones_exactos = [
        rf"(?:^|[/_-]){p_int:04d}(?:[._-]|$)",
        rf"(?:^|[/_-]){p_int:03d}(?:[._-]|$)",
        rf"(?:^|[/_-]){p_int:02d}(?:[._-]|$)",
        rf"(?:^|[/_-]){p_int}(?:[._-]|$)",
    ]
    coinciden = []
    otros = []
    for u in urls_limpias:
        base = u.split("?")[0].lower()
        if any(re.search(pat, base) for pat in patrones_exactos):
            coinciden.append(u)
        else:
            otros.append(u)

    if p_int > 1:
        otros_no_portada = [
            u for u in otros
            if not re.search(r"(?:^|[/_-])0{0,3}1(?:[._-]|$)|portada", u.split("?")[0].lower())
        ]
        otros_portada = [u for u in otros if u not in otros_no_portada]
        return coinciden + otros_no_portada + otros_portada
    return coinciden + otros


def descargar_la_verdad(s, doc: dict):
    url_pg = doc["url_pagina"]
    pag_num = str(doc.get("pagina", "")).strip()
    try:
        r_pg = s.get(url_pg, timeout=15)
        if r_pg.status_code != 200:
            return None, None, None

        pdfs_raw = re.findall(r'href=["\'](https://hemeroteca\.laverdad\.es/files/download/[^"\']+\.pdf)["\']', r_pg.text, re.I)
        imgs_raw = re.findall(r'(?:src|href)=["\']((?:https?:)?//static\.laverdad\.es/hpdf/img/[^"\']+\.jpg)["\']', r_pg.text, re.I)
        imgs_norm = [("https:" + u if u.startswith("//") else u) for u in imgs_raw]

        pdfs_ord = _elegir_url_por_pagina(pdfs_raw, pag_num)
        imgs_ord = _elegir_url_por_pagina(imgs_norm, pag_num)

        pdf_sospechoso_portada = None
        for u_pdf in pdfs_ord:
            r_pdf = s.get(u_pdf, headers={"Referer": url_pg}, timeout=22)
            if r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF") and len(r_pdf.content) > 5000:
                txt_pdf, num_pags = _info_pdf(r_pdf.content)
                if len(txt_pdf) > 700 and not tiene_contexto_nazareno(txt_pdf):
                    print(f"   [PRE-FILTRO PDF LV] Sin raíces cofrades en OCR amplio ({doc['fecha_pista']} pág {pag_num}); omitido.")
                    return None, None, "DESCARTADO_OCR"

                es_portada_en_interior = (
                    pag_num.isdigit() and int(pag_num) > 1 and num_pags == 1 and
                    (
                        re.search(r"(?:^|[/_-])0{0,3}1(?:[._-]|$)", u_pdf.split("?")[0].lower()) or
                        ("pág" in txt_pdf.lower() and not re.search(rf"\b{re.escape(pag_num)}\b", txt_pdf[:180]))
                    )
                )
                if es_portada_en_interior and imgs_ord:
                    print(f"   [AVISO LV] El PDF apunta a portada ({u_pdf.split('/')[-1]}) pero la noticia es pág {pag_num}; probando JPG de pág {pag_num}...")
                    pdf_sospechoso_portada = r_pdf.content
                    continue

                print(f"   -> PDF La Verdad pág {pag_num} ({num_pags} pág(s), {len(r_pdf.content) // 1024} KB): {u_pdf.split('/')[-1]}")
                return r_pdf.content, "pdf", "application/pdf"

        for u_img in imgs_ord:
            r_img = s.get(u_img, headers={"Referer": url_pg}, timeout=15)
            if r_img.status_code == 200 and r_img.content.startswith(b"\xff\xd8\xff") and len(r_img.content) > 5000:
                print(f"   -> JPG La Verdad pág {pag_num} descargado ({len(r_img.content) // 1024} KB): {u_img.split('/')[-1]}")
                return _optimizar_imagen_para_ia(r_img.content), "jpg", "image/jpeg"

        if pdf_sospechoso_portada:
            print(f"   -> PDF La Verdad (respaldo) descargado ({len(pdf_sospechoso_portada) // 1024} KB)")
            return pdf_sospechoso_portada, "pdf", "application/pdf"
    except Exception as e:
        print(f"   [Descarga LV ERROR] {type(e).__name__}: {e}")
    return None, None, None


# --- NUEVO: BUSCADOR DE LA OPINIÓN DE MURCIA + LA VERDAD DIGITAL (1988-HOY) ---
def _resolver_url_real(s, uri: str) -> str:
    if not uri:
        return ""
    if "vertexaisearch.cloud.google.com" in uri:
        try:
            r = s.get(uri, timeout=10, allow_redirects=True)
            return str(getattr(r, "url", "") or uri)
        except Exception:
            return ""
    return uri


def buscar_en_la_opinion_y_digital(s, termino: str, cofradia: str, asunto: str, anio_min: int, memoria_vistos: set):
    candidatos = []
    urls_vistas = set()
    mem = memoria_vistos or set()
    foco_q = f"{asunto} {cofradia}".strip() if asunto else termino

    # 1) Google Search Grounding (indexa laopiniondemurcia.es y laverdad.es al completo)
    for k in GEMINI_KEYS[:1]:
        try:
            cl = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=18_000))
            prompt_busq = (
                f"Busca artículos periodísticos reales en laopiniondemurcia.es y laverdad.es sobre: "
                f"'{foco_q}' Murcia (Semana Santa), publicados desde {max(1988, anio_min)} hasta hoy. "
                f"Prioriza noticias antiguas cercanas a {max(1988, anio_min)}-{max(1998, anio_min + 6)} y crónicas completas."
            )
            resp = cl.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt_busq,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.0,
                ),
            )
            cands = getattr(resp, "candidates", None) or []
            if cands:
                gm = getattr(cands[0], "grounding_metadata", None)
                for ch in (getattr(gm, "grounding_chunks", None) or []):
                    w_obj = getattr(ch, "web", None)
                    raw_uri = getattr(w_obj, "uri", "") if w_obj else ""
                    tit = getattr(w_obj, "title", "") if w_obj else ""
                    url_real = _resolver_url_real(s, raw_uri)
                    if not url_real or url_real in urls_vistas:
                        continue
                    low_u = url_real.lower()
                    if not any(dom in low_u for dom in ("laopiniondemurcia.es", "laverdad.es", "regmurcia.com")):
                        continue
                    if "/tags/" in low_u or "/videos/" in low_u or "/fotos/" in low_u:
                        continue
                    urls_vistas.add(url_real)
                    fuente = "La Opinión de Murcia" if "laopiniondemurcia.es" in low_u else ("La Verdad" if "laverdad.es" in low_u else "Región de Murcia Digital")
                    slug_id = re.sub(r"[^a-zA-Z0-9_-]", "", urlparse(url_real).path)[-45:]
                    clave_doc = f"WEB:{fuente[:3].upper()}:{slug_id}"
                    if clave_doc in mem:
                        continue
                    m_f_url = re.search(r"/(20\d{2}|19\d{2})/(\d{2})/(\d{2})/", url_real)
                    fecha_pista = f"{m_f_url.group(3)}/{m_f_url.group(2)}/{m_f_url.group(1)}" if m_f_url else ""
                    if fecha_pista and anio_min and int(m_f_url.group(1)) < anio_min:
                        continue
                    candidatos.append({
                        "clave_doc": clave_doc,
                        "origen": "WEB_PRENSA",
                        "fuente": fuente,
                        "pagina": "2",
                        "url_web": url_real,
                        "fecha_pista": fecha_pista,
                        "pista": f"{fuente} | {tit} | {url_real}",
                    })
        except Exception as e:
            print(f"   [Prensa Digital Grounding aviso] {str(e)[:120]}")

    # 2) Búsqueda directa en Bing Web sobre site:laopiniondemurcia.es
    try:
        q_bing = f'site:laopiniondemurcia.es {foco_q} Murcia'
        rb = s.get(f"https://www.bing.com/search?q={quote(q_bing)}&count=12", timeout=12)
        if rb.status_code == 200:
            soup_b = BeautifulSoup(rb.text, "html.parser")
            for a in soup_b.select("li.b_algo h2 a"):
                href = (a.get("href") or "").strip()
                if "laopiniondemurcia.es/" not in href.lower() or "/tags/" in href.lower() or href in urls_vistas:
                    continue
                urls_vistas.add(href)
                slug_id = re.sub(r"[^a-zA-Z0-9_-]", "", urlparse(href).path)[-45:]
                clave_doc = f"WEB:LAO:{slug_id}"
                if clave_doc in mem:
                    continue
                m_f_url = re.search(r"/(20\d{2}|19\d{2})/(\d{2})/(\d{2})/", href)
                fecha_pista = f"{m_f_url.group(3)}/{m_f_url.group(2)}/{m_f_url.group(1)}" if m_f_url else ""
                if fecha_pista and anio_min and int(m_f_url.group(1)) < anio_min:
                    continue
                candidatos.append({
                    "clave_doc": clave_doc,
                    "origen": "WEB_PRENSA",
                    "fuente": "La Opinión de Murcia",
                    "pagina": "2",
                    "url_web": href,
                    "fecha_pista": fecha_pista,
                    "pista": f"La Opinión de Murcia | {a.get_text(' ', strip=True)} | {href}",
                })
    except Exception as e:
        print(f"   [Bing La Opinión aviso] {e}")

    print(f"   [Prensa Digital (La Opinión / La Verdad web)] Encontrados: {len(candidatos)}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def _extraer_articulo_web_a_pdf(s, doc: dict, anio_min: int = 0):
    url = doc.get("url_web", "")
    if not url:
        return None, None, None
    try:
        r = s.get(url, timeout=15)
        if r.status_code != 200 or "text/html" not in (r.headers.get("content-type") or "").lower():
            return None, None, None
        soup = BeautifulSoup(r.text, "html.parser")

        titulo = ""
        subtitulo = ""
        fecha_iso = ""
        autor = ""
        img_url = ""
        cuerpo_parrafos = []

        # Extraer JSON-LD NewsArticle (estándar Prensa Ibérica / Vocento)
        for sc in soup.find_all("script", type="application/ld+json"):
            try:
                jd = json.loads(sc.string or "{}")
                items = jd if isinstance(jd, list) else ([jd] if isinstance(jd, dict) else [])
                for obj in items:
                    if not isinstance(obj, dict):
                        continue
                    tp = str(obj.get("@type") or "")
                    if "Article" in tp or "NewsArticle" in tp:
                        titulo = titulo or str(obj.get("headline") or "").strip()
                        subtitulo = subtitulo or str(obj.get("description") or "").strip()
                        fecha_iso = fecha_iso or str(obj.get("datePublished") or "").strip()
                        aut = obj.get("author")
                        if isinstance(aut, dict):
                            autor = autor or str(aut.get("name") or "").strip()
                        elif isinstance(aut, list) and aut and isinstance(aut[0], dict):
                            autor = autor or str(aut[0].get("name") or "").strip()
                        im_j = obj.get("image")
                        if isinstance(im_j, dict):
                            img_url = img_url or str(im_j.get("url") or "").strip()
                        elif isinstance(im_j, list) and im_j:
                            img_url = img_url or (str(im_j[0].get("url") or "") if isinstance(im_j[0], dict) else str(im_j[0]))
            except Exception:
                pass

        if not titulo:
            h1 = soup.find("h1")
            titulo = h1.get_text(" ", strip=True) if h1 else (soup.title.get_text(" ", strip=True) if soup.title else "")
        if not fecha_iso:
            mt = soup.find("meta", property="article:published_time")
            if mt and mt.get("content"):
                fecha_iso = mt["content"].strip()
        if not img_url:
            og = soup.find("meta", property="og:image")
            if og and og.get("content"):
                img_url = og["content"].strip()

        fecha_es = doc.get("fecha_pista", "")
        m_iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", fecha_iso)
        if m_iso:
            fecha_es = f"{m_iso.group(3)}/{m_iso.group(2)}/{m_iso.group(1)}"
        anio_art = _anio_de_fecha(fecha_es)
        if anio_min and anio_art and anio_art < anio_min:
            print(f"   [FILTRO FECHA WEB] {fecha_es} < {anio_min}; omitido.")
            return None, None, "DESCARTADO_FECHA"

        art = soup.find("article") or soup
        for p in art.find_all("p"):
            txt_p = re.sub(r"\s+", " ", p.get_text(" ", strip=True))
            if len(txt_p) < 35:
                continue
            low_p = txt_p.lower()
            if any(ruido in low_p for ruido in ("suscripción", "club del suscriptor", "cookies", "política de privacidad", "síguenos", "márcanos como medio")):
                continue
            if txt_p not in cuerpo_parrafos:
                cuerpo_parrafos.append(txt_p)

        texto_completo = "\n\n".join(cuerpo_parrafos)
        if len(texto_completo) < 220:
            print(f"   [PRE-FILTRO WEB] Texto insuficiente o de pago ({len(texto_completo)} chars): {url[:80]}")
            return None, None, None

        doc["fecha_pista"] = fecha_es
        doc["pista"] = f"{doc['fuente']} {fecha_es} | {titulo} | {texto_completo[:200]}"

        # Maquetar PDF limpio y legible del artículo real
        pdf = pymupdf.open()
        page = pdf.new_page(width=595, height=842)
        cuerpo_html = "".join(f"<p>{html_lib.escape(p)}</p>" for p in cuerpo_parrafos[:14])
        foto_html = ""
        if img_url and img_url.startswith("http"):
            try:
                r_im = s.get(img_url, timeout=10)
                if r_im.status_code == 200 and len(r_im.content) > 5000:
                    im_pil = Image.open(io.BytesIO(r_im.content)).convert("RGB")
                    im_pil.thumbnail((900, 520))
                    b_im = io.BytesIO()
                    im_pil.save(b_im, format="JPEG", quality=85)
                    b64_im = base64.b64encode(b_im.getvalue()).decode("ascii")
                    foto_html = f'<div style="text-align:center;margin:10px 0;"><img src="data:image/jpeg;base64,{b64_im}" style="max-width:460px;max-height:210px;"/></div>'
            except Exception:
                pass

        html_doc = f"""
        <div style="font-family:serif;color:#1a1a1a;">
          <div style="border-bottom:2px solid #6A1B1A;padding-bottom:6px;margin-bottom:10px;font-size:11px;color:#555;">
            <b>{html_lib.escape(doc['fuente'].upper())}</b> &bull; {html_lib.escape(fecha_es or 'Sin fecha')} {('&bull; ' + html_lib.escape(autor)) if autor else ''}
          </div>
          <h2 style="margin:0 0 6px 0;color:#6A1B1A;font-size:18px;line-height:1.25;">{html_lib.escape(titulo)}</h2>
          {f'<div style="font-style:italic;color:#444;font-size:12px;margin-bottom:8px;">{html_lib.escape(subtitulo)}</div>' if subtitulo else ''}
          {foto_html}
          <div style="font-size:11px;line-height:1.45;text-align:justify;">{cuerpo_html}</div>
          <div style="margin-top:12px;border-top:1px solid #ccc;padding-top:4px;font-size:8.5px;color:#666;">Fuente original: {html_lib.escape(url)}</div>
        </div>
        """
        page.insert_htmlbox(pymupdf.Rect(42, 38, 553, 804), html_doc)
        pdf_bytes = pdf.tobytes(garbage=3, deflate=True)
        print(f"   -> PDF artículo web generado ({doc['fuente']} - {fecha_es}, {len(pdf_bytes)//1024} KB)")
        return pdf_bytes, "pdf", "application/pdf"
    except Exception as e:
        print(f"   [Descarga WEB ERROR] {type(e).__name__}: {e}")
    return None, None, None


def buscar_en_carm(s, termino: str, pagina: int, memoria_vistos: set = None, anio_min_acotado: int = 0):
    candidatos = []
    vistos = set()
    mem = memoria_vistos or set()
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
                clave_doc = f"CARM:{img_url.split('/')[-1]}"
                if clave_doc in mem:
                    continue

                celdas = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all("td")]
                texto_fila = " | ".join(c for c in celdas if c)[:280]
                m_f = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", texto_fila)
                fecha_pista = _normalizar_fecha_str(m_f.group(1)) if m_f else ""
                if not fecha_pista:
                    m_y = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", texto_fila)
                    if m_y:
                        fecha_pista = f"01/01/{m_y.group(1)}"

                anio_carm = _anio_de_fecha(fecha_pista)
                if anio_min_acotado and anio_carm and anio_carm < anio_min_acotado:
                    continue

                candidatos.append({
                    "clave_doc": clave_doc,
                    "origen": "CARM",
                    "fuente": "Archivo General Región de Murcia",
                    "pagina": "2",
                    "url_img": img_url,
                    "fecha_pista": fecha_pista,
                    "pista": texto_fila,
                })
            if len(candidatos) >= 6:
                break
        except Exception as e:
            print(f"   [Archivo CARM ERROR] {type(e).__name__}: {e}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def buscar_en_regmurcia_extra(s, termino: str, pagina: int, memoria_vistos: set = None, anio_min_acotado: int = 0):
    candidatos = []
    vistos = set()
    mem = memoria_vistos or set()
    base_reg = "http://hemeroteca.regmurcia.com"
    offset = (pagina - 1) * 10
    try:
        s.get(f"{base_reg}/index.vm?lang=es", timeout=8)
        for q in generar_variantes_termino(termino)[:2]:
            url = f"{base_reg}/results.vm?o=AND&w={quote(q)}&f=text&t=%2Bcreation&g=pages&view=hemeroteca&l=15&s={offset}&lang=es"
            r = s.get(url, timeout=12)
            print(f"   [RegMurcia Respaldo] q='{q}' pág={pagina} -> HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            matches = list(re.finditer(r'href=["\']([^"\']*(?:page|issue)\.vm[^"\']*)["\']', r.text, re.I))
            for idx, m in enumerate(matches[:10]):
                full = urljoin(base_reg + "/", m.group(1).replace("&amp;", "&"))
                parsed = urlparse(full)
                qs = parse_qs(parsed.query)
                did = (qs.get("id") or [None])[0]
                if not did or not did.isdigit() or did in vistos:
                    continue
                vistos.add(did)
                pag = (qs.get("page") or ["2"])[0]
                clave_doc = f"RM:{did}_{'OCR' if 'page.vm' in parsed.path else pag}"
                if clave_doc in mem:
                    continue
                lim_izq = m.end()
                lim_der = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(r.text), m.end() + 500)
                pista = re.sub(r"<[^>]+>", " ", r.text[lim_izq:lim_der])
                pista = re.sub(r"\s+", " ", pista).strip()[:280]
                m_f = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
                fecha_pista = _normalizar_fecha_str(m_f.group(1)) if m_f else ""
                anio_rm = _anio_de_fecha(fecha_pista or pista)
                if anio_min_acotado and anio_rm and anio_rm < anio_min_acotado:
                    continue
                u_img = f"{base_reg}/high.raw?id={did}" if "page.vm" in parsed.path else f"{base_reg}/high.raw?id={did}&page={pag}"
                candidatos.append({
                    "clave_doc": clave_doc,
                    "origen": "REGMURCIA",
                    "fuente": "Hemeroteca RegMurcia",
                    "pagina": pag,
                    "url_img": u_img,
                    "fecha_pista": fecha_pista,
                    "pista": pista,
                })
            if candidatos:
                break
    except Exception as e:
        print(f"   [RegMurcia Respaldo ERROR] {type(e).__name__}: {e}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def descargar_carm(s, doc: dict):
    try:
        r = s.get(doc["url_img"], timeout=18)
        if r.status_code == 200 and r.content.startswith(b"\xff\xd8\xff") and len(r.content) > 4000:
            print(f"   -> JPG descargado ({len(r.content) // 1024} KB)")
            return _optimizar_imagen_para_ia(r.content), "jpg", "image/jpeg"
        if r.status_code == 200 and r.content.startswith(b"%PDF") and len(r.content) > 4000:
            print(f"   -> PDF descargado ({len(r.content) // 1024} KB)")
            return r.content, "pdf", "application/pdf"
    except Exception as e:
        print(f"   [Descarga Imagen ERROR] {type(e).__name__}: {e}")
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
    cola = leer_cola_carrusel()

    modo_demanda = bool(COFRADIA_OBJETIVO)
    cof_key = _clave_cofradia(COFRADIA_OBJETIVO) if modo_demanda else ""
    acotacion = investigar_acotacion_asunto_ia(COFRADIA_OBJETIVO, ASUNTO_OBJETIVO) if (modo_demanda and ASUNTO_OBJETIVO) else None
    anio_min_acotado = acotacion["anio_inicio_busqueda"] if acotacion else 0

    _, slug_asunto = _extraer_consultas_asunto(ASUNTO_OBJETIVO, cof_key, acotacion=acotacion) if ASUNTO_OBJETIVO else ([], "")
    cursor_key = f"LV_CARM|{cof_key}|{slug_asunto}" if slug_asunto else f"LV_CARM|{cof_key}"
    anio_defecto_cursor = max(ANIO_INICIO_HISTORICO, anio_min_acotado) if anio_min_acotado else ANIO_INICIO_HISTORICO
    cursor_info = leer_cursor_anio(cursor_key, anio_defecto_cursor) if modo_demanda else None
    if modo_demanda and cursor_info and anio_min_acotado and cursor_info["anio"] < anio_min_acotado:
        cursor_info["anio"] = anio_min_acotado
        cursor_info["pagina"] = 1

    if modo_demanda:
        cola = construir_tareas_cofradia_objetivo(cola, COFRADIA_OBJETIVO, ASUNTO_OBJETIVO, acotacion=acotacion)
        print(
            f"[MODO BAJO DEMANDA CRONOLÓGICO] '{COFRADIA_OBJETIVO}'"
            + (f" | Asunto: '{ASUNTO_OBJETIVO}'" if ASUNTO_OBJETIVO else "")
            + (f" | Acotado desde: {anio_min_acotado}" if anio_min_acotado else "")
            + f" | Cursor: año {cursor_info['anio']}, pág {cursor_info['pagina']}"
        )

    if not cola:
        print("[INFO] No hay términos activos en Control_Bot.")
        return

    print("==================================================")
    print(f"BOT LA VERDAD + LA OPINIÓN + CARM + REGMURCIA | Términos: {len(cola)}")
    print("==================================================")

    s = _sesion()
    lv_form = descubrir_parametros_buscador_lv(s)
    tiene_filtro_lv = bool(lv_form.get("anio_key") or (lv_form.get("desde_key") and lv_form.get("hasta_key")))

    guardados_total = 0
    guardados_lv = 0
    guardados_carm = 0
    guardados_opinion = 0
    consultas_ia = 0
    saltados_memoria = 0
    anio_actual_global = cursor_info["anio"] if cursor_info else 0
    pagina_actual_global = cursor_info["pagina"] if cursor_info else 1
    ultima_fecha_procesada = cursor_info["ultima_fecha"] if cursor_info else ""
    anio_actual_hoy = datetime.now().year

    cands_opinion_ya_buscados = False

    for tarea in cola:
        if guardados_total >= MAX_DESCARGAS_TOTAL or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break

        termino = tarea["termino"]
        pagina = pagina_actual_global if modo_demanda else tarea["pagina"]
        fila = tarea["fila"]

        print(f"\n[TURNO] '{termino}' | Página: {pagina}" + (f" | Desde año: {anio_actual_global}" if modo_demanda else ""))

        cands_lv = []
        if guardados_lv < MAX_DESCARGAS_LV:
            if modo_demanda and tiene_filtro_lv:
                while anio_actual_global <= anio_actual_hoy and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
                    cands_lv = buscar_en_la_verdad(
                        s, termino, pagina, anio_filtro=anio_actual_global, lv_form=lv_form,
                        memoria_vistos=memoria_vistos, anio_min_acotado=anio_min_acotado,
                    )
                    if cands_lv:
                        break
                    anio_actual_global += 1
                    pagina = 1
            else:
                cands_lv = buscar_en_la_verdad(
                    s, termino, pagina, lv_form=lv_form,
                    memoria_vistos=memoria_vistos, anio_min_acotado=anio_min_acotado,
                )

        cands_opinion = []
        if modo_demanda and not cands_opinion_ya_buscados and guardados_opinion < MAX_DESCARGAS_OPINION and (anio_actual_global >= 1985 or anio_min_acotado >= 1985 or ASUNTO_OBJETIVO):
            cands_opinion = buscar_en_la_opinion_y_digital(
                s, termino, COFRADIA_OBJETIVO, ASUNTO_OBJETIVO,
                anio_min=max(anio_min_acotado, anio_actual_global), memoria_vistos=memoria_vistos
            )
            cands_opinion_ya_buscados = True

        cands_carm = []
        if guardados_carm < MAX_DESCARGAS_CARM and (not anio_min_acotado or anio_min_acotado <= 1985):
            cands_carm = buscar_en_carm(s, termino, pagina, memoria_vistos=memoria_vistos, anio_min_acotado=anio_min_acotado)

        cands_reg = []
        if (len(cands_lv) + len(cands_carm) + len(cands_opinion) < 3) and (not anio_min_acotado or anio_min_acotado <= 1985):
            cands_reg = buscar_en_regmurcia_extra(s, termino, pagina, memoria_vistos=memoria_vistos, anio_min_acotado=anio_min_acotado)

        combinados = sorted(cands_lv + cands_opinion + cands_carm + cands_reg, key=_clave_orden_doc)

        if not combinados:
            print(f"-> Sin resultados nuevos >= {anio_min_acotado or ANIO_INICIO_HISTORICO} para '{termino}' pág {pagina}.")
            if modo_demanda:
                if tiene_filtro_lv and anio_actual_global > anio_actual_hoy:
                    anio_actual_global = max(ANIO_INICIO_HISTORICO, anio_min_acotado)
                pagina_actual_global = 1
                guardar_cursor_anio(cursor_key, cursor_info, anio_actual_global, pagina_actual_global, ultima_fecha_procesada, "SIN_RESULTADOS_SIGUIENTE")
            else:
                actualizar_termino_lv_carm(fila, pagina + 1)
            continue

        for doc in combinados[:14]:
            if guardados_total >= MAX_DESCARGAS_TOTAL or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            if doc["origen"] == "LV" and guardados_lv >= MAX_DESCARGAS_LV:
                continue
            if doc["origen"] == "CARM" and guardados_carm >= MAX_DESCARGAS_CARM:
                continue
            if doc["origen"] == "WEB_PRENSA" and guardados_opinion >= MAX_DESCARGAS_OPINION:
                continue

            clave_doc = doc.get("clave_doc", "")
            fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
            anio_doc = _anio_de_fecha(fecha_pista)

            if clave_doc and clave_doc in memoria_vistos:
                saltados_memoria += 1
                continue
            if anio_min_acotado and anio_doc and anio_doc < anio_min_acotado:
                saltados_memoria += 1
                continue
            if modo_demanda and not ASUNTO_OBJETIVO and fecha_pista and (fecha_pista, cof_key) in fechas_cofradia:
                saltados_memoria += 1
                print(f"   [YA EN HEMEROTECA] {fecha_pista} ({cof_key}) -> omitido sin gastar IA.")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                continue
            if not modo_demanda and fecha_pista and (fecha_pista, _limpiar_str(doc["fuente"])) in fechas_fuente:
                saltados_memoria += 1
                continue
            if modo_demanda and tiene_filtro_lv and doc["origen"] == "LV" and anio_doc and anio_doc < anio_actual_global:
                continue

            pista = doc.get("pista", "")
            if es_falso_positivo_obvio(pista):
                print(f"   [PRE-FILTRO] Descartado: {pista[:100]}")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "LV_CARM", fecha_pista, "DESCARTADO_PISTA")
                continue

            if doc["origen"] == "LV":
                contenido, ext, mime = descargar_la_verdad(s, doc)
            elif doc["origen"] == "WEB_PRENSA":
                contenido, ext, mime = _extraer_articulo_web_a_pdf(s, doc, anio_min=anio_min_acotado)
                pista = doc.get("pista", "")
                fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
            else:
                contenido, ext, mime = descargar_carm(s, doc)

            if mime in ("DESCARTADO_OCR", "DESCARTADO_FECHA"):
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "LV_CARM", fecha_pista, mime)
                continue
            if not contenido:
                continue

            datos_ia = analizar_con_comite_ia(contenido, mime, termino, pista, inicio=inicio, acotacion=acotacion)
            consultas_ia += 1
            if not datos_ia:
                print("   [AVISO] Comité IA no pudo analizar este archivo.")
                continue

            if not _es_relevante(datos_ia):
                print(f"   [DESCARTADO POR IA] {datos_ia.get('motivo_descarte', 'no corresponde al asunto')}")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "LV_CARM", fecha_pista, "DESCARTADO_IA")
                continue

            fecha_doc = datos_ia.get("fecha_publicacion") or doc.get("fecha_pista") or "01/01/1900"
            fecha_norm = _normalizar_fecha_str(fecha_doc) or fecha_pista
            anio_final = _anio_de_fecha(fecha_norm)
            if anio_min_acotado and anio_final and anio_final < anio_min_acotado:
                print(f"   [DESCARTADO POR FECHA ACOTADA] {fecha_norm} < {anio_min_acotado}")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "LV_CARM", fecha_norm, "DESCARTADO_FECHA")
                continue

            periodico = datos_ia.get("periodico") or doc["fuente"]
            nombre_def = calcular_nombre(fecha_doc, ext, existentes, pista)

            print(f"   -> [RELEVANTE] Subiendo a Drive personal: {nombre_def} ({periodico} - {fecha_doc})")
            up_res = subir_a_drive(contenido, nombre_def, mime) or {}
            drive_url = up_res.get("url") or (f"https://drive.google.com/file/d/{up_res['id']}/view" if up_res.get("id") else "")

            fecha_hora_hoy = datetime.now().strftime("%d/%m/%Y %H:%M")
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
                    f"BOT-LV-CARM ({fecha_hora_hoy})",
                    drive_url,
                ])
                if fecha_norm:
                    fechas_cofradia.add((fecha_norm, _clave_cofradia(cof_res)))

            if filas:
                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{PESTANA_DATOS}'!A:J",
                    valueInputOption="USER_ENTERED",
                    body={"values": filas},
                ).execute()

            existentes.add(nombre_def)
            if clave_doc:
                memoria_vistos.add(clave_doc)
                registrar_en_memoria_bots(clave_doc, "LV_CARM", fecha_norm, "GUARDADO")
            if fecha_norm:
                ultima_fecha_procesada = fecha_norm
                anio_e = _anio_de_fecha(fecha_norm)
                if modo_demanda and anio_e > anio_actual_global:
                    anio_actual_global = anio_e

            guardados_total += 1
            if doc["origen"] == "LV":
                guardados_lv += 1
            elif doc["origen"] == "CARM":
                guardados_carm += 1
            elif doc["origen"] == "WEB_PRENSA":
                guardados_opinion += 1
            print(f"   -> [GUARDADO {guardados_total}/{MAX_DESCARGAS_TOTAL}] {nombre_def}")

        if modo_demanda:
            pagina_actual_global = pagina + 1
            if tiene_filtro_lv and len(cands_lv) < 8:
                anio_actual_global += 1
                pagina_actual_global = 1
            guardar_cursor_anio(cursor_key, cursor_info, anio_actual_global, pagina_actual_global, ultima_fecha_procesada, "ACTIVO")
            cursor_info = leer_cursor_anio(cursor_key, anio_actual_global)
        else:
            actualizar_termino_lv_carm(fila, pagina + 1)

    print(f"\n[FIN] Turno completado en {int(time.time() - inicio)}s | Guardados: {guardados_total} (LV: {guardados_lv}, Opinión/Web: {guardados_opinion}, CARM: {guardados_carm}) | Saltados: {saltados_memoria}")


if __name__ == "__main__":
    main()
