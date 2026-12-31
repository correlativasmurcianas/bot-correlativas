import base64
import io
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime
from urllib.parse import quote

import ia_comite
import pymupdf
import requests
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from PIL import Image

try:
    from ddgs import DDGS
except Exception:
    try:
        from duckduckgo_search import DDGS
    except Exception:
        DDGS = None

try:
    import trafilatura
except Exception:
    trafilatura = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


def _sanear_env_input(val: str) -> str:
    s = (val or "").strip()
    sl = s.lower()
    if (
        not s
        or "os.environ" in sl
        or "${{" in sl
        or "github.event" in sl
        or sl in ("none", "null", "auto", "todas", "todos")
    ):
        return ""
    return s


RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
COFRADIA_OBJETIVO = _sanear_env_input(os.environ.get("COFRADIA_OBJETIVO", ""))
ASUNTO_OBJETIVO = _sanear_env_input(os.environ.get("ASUNTO_OBJETIVO", ""))
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
PESTANA_MEMORIA = "Memoria_Bots"
PESTANA_CURSORES = "Cursor_Anos_Bots"

ANIO_INICIO_HISTORICO = 1903
MAX_DESCARGAS_LV = 3
MAX_DESCARGAS_CARM = 3
MAX_DESCARGAS_TOTAL = 5
MAX_CONSULTAS_IA_TURNO = 10
MAX_SEGUNDOS_TURNO = 220
MAX_PAGINAS_DEMANDA = 40

try:
    MODELOS_GEMINI = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)
except Exception:
    MODELOS_GEMINI = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]

STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con", "un", "una"}
STOP_WORDS_ASUNTO = STOP_WORDS | {
    "sobre", "nuevo", "nueva", "nuevos", "nuevas", "presentacion", "asunto", "tema",
    "paso", "cofradia", "hermandad", "acto", "historia", "noticia", "archivo", "buscar",
}

ACENTOS_HISTORICOS = {
    "oraciion": "oración", "oracion": "oración", "veronica": "verónica", "caida": "caída",
    "sabado": "sábado", "miercoles": "miércoles", "resurrecion": "resurrección", "resurreccion": "resurrección",
    "perdon": "perdón", "nicolas": "nicolás", "lopez": "lópez", "gonzalez": "gonzález",
    "jesus": "jesús", "maria": "maría", "pasion": "pasión", "procesion": "procesión",
    "cofradia": "cofradía", "inundacion": "inundación", "tradicion": "tradición",
    "anton": "antón", "andres": "andrés", "agustin": "agustín", "tranvia": "tranvía", "flagelacion": "flagelación",
}

TESAURO_MURCIANO = {
    "cabo de andas": ["cabo de varas", "mayordomo de paso", "estantes"],
    "capataz": ["cabo de varas", "mayordomo de paso"],
    "costalero": ["estante", "nazareno estante", "estantes"],
    "costaleros": ["estantes", "nazarenos estantes"],
    "coloraos": ["archicofradía de la sangre", "los coloraos", "cristo de la sangre"],
    "salzillos": ["cofradía de jesús", "los salzillos", "nuestro padre jesús"],
    "sepulcro": ["santo sepulcro", "santo entierro"],
    "servitas": ["virgen de las angustias", "cofradía de servitas"],
    "resucitado": ["cofradía del resucitado", "procesión del resucitado"],
}

TERMINOS_POR_COFRADIA = {
    "amparo": ["Cristo del Amparo", "Cofradía del Amparo San Nicolás", "Virgen de los Dolores San Nicolás"],
    "fe": ["Cofradía de la Fe", "Cristo de la Fe Capuchinos", "Santísimo Cristo de la Fe"],
    "caridad": ["Cristo de la Caridad", "Cofradía de la Caridad Santa Catalina", "Cofradía de la Caridad"],
    "esperanza": ["Cristo de la Esperanza", "Procesión de la Esperanza San Pedro", "Cofradía de la Esperanza"],
    "perdon": ["Cofradía del Perdón", "Cristo del Perdón San Antolín", "Procesión del Perdón"],
    "salud": ["Cristo de la Salud", "Cofradía de la Salud San Juan de Dios"],
    "rescate": ["Cristo del Rescate", "Esclavitud del Rescate San Juan", "Jesús del Rescate"],
    "sangre": ["Archicofradía de la Sangre", "Cristo de la Sangre Coloraos", "Procesión de los Coloraos"],
    "refugio": ["Cristo del Refugio", "Procesión del Silencio San Lorenzo", "Cofradía del Refugio"],
    "jesus": ["Cofradía de Jesús Nazareno", "Procesión de los Salzillos", "Iglesia de Jesús Salzillo"],
    "misericordia": ["Cofradía de la Misericordia", "Cristo de la Misericordia San Esteban"],
    "servitas": ["Cofradía de Servitas", "Virgen de las Angustias San Bartolomé"],
    "sepulcro": ["Santo Sepulcro", "Procesión del Santo Entierro San Bartolomé"],
    "yacente": ["Cristo Yacente", "Virgen de la Soledad San Juan de Dios"],
    "resucitado": ["Archicofradía del Resucitado", "Procesión del Resucitado Santa Eulalia"],
    "otros": ["Cabildo Superior de Cofradías", "Pregón Semana Santa Murcia", "Semana Santa Murcia"],
}

CONTEXTO_NAZARENO = {
    "semana santa", "nazareno", "nazarenos", "cofradia", "cofradía", "hermandad",
    "procesion", "procesión", "procesiones", "paso", "pasos", "estante", "estantes",
    "cabo de andas", "cabo de varas", "mayordomo", "trono", "salzillo", "bussi",
    "roque lopez", "roque lópez", "cristo", "virgen", "dolorosa", "soledad",
    "viernes santo", "jueves santo", "miercoles santo", "miércoles santo",
    "martes santo", "lunes santo", "domingo de ramos", "resucitado", "santo entierro",
    "sepulcro", "penitente", "túnica", "tunica", "capirote", "capuz", "coloraos",
    "sangre", "perdon", "perdón", "caridad", "esperanza", "misericordia",
    "servitas", "yacente", "amparo", "rescate", "refugio",
}

OTROS_MUNICIPIOS = {
    "cartagena", "lorca", "villena", "alicante", "orihuela", "elche", "albacete", "hellin", "hellín",
    "cieza", "jumilla", "yecla", "totana", "caravaca", "cehegin", "cehegín", "abaran", "abarán",
    "mula", "bullas", "alhama de murcia", "alcantarilla", "molina de segura", "aguilas", "águilas",
    "mazarron", "mazarrón", "san javier", "san pedro del pinatar", "torre pacheco", "la union", "la unión",
    "archena", "calasparra", "moratalla", "pliego", "librilla", "blanca", "ricote", "ulea", "ojos", "ojós",
    "fortuna", "voz de fortuna", "elda", "novelda", "aspe", "crevillente", "torrevieja", "benidorm",
    "paso azul", "paso blanco", "marrajos", "californios", "resucitado de cartagena",
}

MARCADORES_MURCIA_CAPITAL = {
    "ciudad de murcia", "capital del segura", "murcia capital", "cabildo superior de cofradias de murcia",
    "san nicolas", "san antolin", "san andres", "san bartolome", "san esteban", "san lorenzo",
    "santa eulalia", "santa catalina", "el carmen", "san juan de dios", "capuchinos",
    "iglesia de jesus", "museo salzillo", "los coloraos", "los salzillos", "procesiones de murcia",
}

RAICES_RELIGIOSAS_OCR = (
    "cofrad", "cristo", "virgen", "seman", "proces", "nazaren", "salzillo",
    "igles", "parroq", "capill", "templo", "culto", "noven", "paso", "trono",
    "amparo", "caridad", "sangre", "perdon", "esperanz", "rescat", "misericord",
    "sepulcr", "servit", "yacent", "resucit", "doloros", "hermand", "santo",
)

_RX_CARM_FILE_NOISE = re.compile(r"^(?:FOT_NEG|FOT_POS|NEG[-_]|POS[-_]|FN[-_]|AFM\d)", re.I)

FALSOS_POSITIVOS_PISTA = {
    "hoguera", "hogueras", "verbena", "noche de san juan", "boletín de minas",
    "paso doble", "pasodoble", "monárquicos", "republicanos", "pozos artesianos",
    "prófugos", "requisitorias", "boletín oficial de la provincia", "esquela", "necrológica",
    "partido de fútbol", "liga de fútbol", "resultados deportivos",
}

PROMPT_ANALISTA_MURCIANO = """
Actúa como archivero experto e historiador de la Semana Santa de la CIUDAD DE MURCIA (Murcia capital) para 'Correlativas Murcianas'.

Término buscado: "{termino}"
Pista del catálogo del archivo (si aparece): "{pista_archivo}"
{bloque_filtro_asunto}

REGLAS ESTRICTAS DE CERO INVENCIÓN Y ÁMBITO GEOGRÁFICO (MUY IMPORTANTE):
1. PROHIBIDO USAR TU MEMORIA EXTERNA: Resume EXCLUSIVAMENTE hechos, nombres, imagineros y detalles que aparezcan LITERALMENTE impresos y legibles dentro del archivo adjunto.
2. ÁMBITO GEOGRÁFICO ESTRICTO — SOLO MURCIA CAPITAL: Si la noticia trata sobre Cartagena, Villena, Lorca, Cieza, Jumilla, Yecla, Orihuela, Elche, Alicante, Albacete, Mula, Totana, Caravaca, Alcantarilla, Fortuna o cualquier otro municipio que NO sea Murcia capital, responde OBLIGATORIAMENTE "es_relevante": false y di el municipio en "motivo_descarte".
3. Si el archivo es SOLO una portada/sumario sin artículo desarrollado, o no trata sobre Semana Santa / historia cofrade / tradiciones de Murcia capital, responde "es_relevante": false.
4. LÉXICO MURCIANO (fuera de citas literales « »): usa 'estante', 'cabo de andas', 'capuz', 'enaguas', 'sená', 'cíngulo' y 'trono'/'paso'.

Devuelve ESTRICTAMENTE este JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "La Verdad o La Opinión de Murcia o Archivo General Región de Murcia",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de Cofradía o 'General'",
      "resumen": "Resumen riguroso basado SOLO en el texto impreso",
      "anecdota": "Curiosidad literal presente en el documento",
      "valoracion": 8
    }
  ]
}
"""

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"])
sheets_svc = build("sheets", "v4", credentials=creds)


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                espera = 15 * (intento + 1)
                print(f"   ⏳ Cuota Sheets ({e.resp.status}), esperando {espera}s...")
                time.sleep(espera)
                continue
            raise


def _flush_memoria(mem_lote: list[list]):
    if not mem_lote:
        return
    for i in range(0, len(mem_lote), 200):
        _sheets_exec(
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_MEMORIA}'!A:E",
                valueInputOption="RAW",
                body={"values": mem_lote[i:i + 200]},
            )
        )
    mem_lote.clear()


def _limpiar_str(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(texto or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _slug_cursor(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _limpiar_str(texto)).strip("_")[:32]


def es_de_otro_municipio(texto: str) -> bool:
    t = _limpiar_str(texto)
    if not t:
        return False
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia|archivo municipal de cartagena", " ", t)
    if not any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS):
        return False
    if any(x in t_eval for x in ("edicion cartagena", "edicion lorca", "edicion alicante", "villena")):
        return True
    return not any(cap in t_eval for cap in MARCADORES_MURCIA_CAPITAL)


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
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", str(fecha_str or "").strip())
    return f"{int(m.group(1)):02d}/{int(m.group(2)):02d}/{int(m.group(3)):04d}" if m else ""


def _tupla_fecha(fecha_str: str) -> tuple:
    norm = _normalizar_fecha_str(fecha_str)
    if norm:
        d, mo, y = norm.split("/")
        return (int(y), int(mo), int(d))
    m_y = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", str(fecha_str or ""))
    return (int(m_y.group(1)), 12, 31) if m_y else (9999, 12, 31)


def _clave_orden_doc(doc: dict) -> tuple:
    return (_tupla_fecha(doc.get("fecha_pista") or doc.get("pista", "")), 1 if str(doc.get("pagina", "")) == "1" else 0)


def _extraer_json_texto(texto: str):
    return ia_comite._extraer_json(texto)


def normalizar_acentos_consulta(texto: str) -> str:
    return " ".join(ACENTOS_HISTORICOS.get(p.lower(), p) for p in texto.strip().split())


def tiene_contexto_nazareno(texto: str) -> bool:
    t = (texto or "").lower()
    return bool(t) and (any(p in t for p in CONTEXTO_NAZARENO) or any(r in t for r in RAICES_RELIGIOSAS_OCR))


def es_falso_positivo_obvio(pista: str) -> bool:
    if not pista:
        return False
    if es_de_otro_municipio(pista):
        return True
    p = pista.lower()
    return any(fp in p for fp in FALSOS_POSITIVOS_PISTA) and not tiene_contexto_nazareno(p)


def investigar_contexto_asunto_previo(cofradia: str, asunto: str) -> dict:
    info_def = {"anio_inicio": ANIO_INICIO_HISTORICO, "escultor": "", "terminos": [], "resumen_contexto": ""}
    if not asunto:
        return info_def
    snippets_web = ""
    if DDGS is not None:
        try:
            res = list(DDGS(timeout=10).text(f"{asunto} {cofradia} Murcia escultor año", region="es-es", max_results=5))
            snippets_web = "\n".join(f"- {r.get('title', '')}: {r.get('body', '')}" for r in res)[:1800]
        except Exception as e:
            print(f"   [bot_laverdad L330] {type(e).__name__}: {str(e)[:60]}")
    prompt = (
        f"Eres historiador de la Semana Santa de Murcia capital.\nCofradía: '{cofradia}'\nAsunto: '{asunto}'\n"
        + (f"Web:\n{snippets_web}\n\n" if snippets_web else "\n")
        + "Calcula anio_inicio_recomendado = año más antiguo de estreno/proyecto menos 3 años, y 3 búsquedas cortas.\n"
        + 'SOLO JSON: {"anio_estreno": 1994, "anio_inicio_recomendado": 1991, "escultor": "...", "terminos_busqueda": ["..."], "resumen_contexto": "..."}'
    )
    data = None
    for k in GEMINI_KEYS:
        for mod in MODELOS_GEMINI:
            try:
                resp = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=18_000)).models.generate_content(
                    model=mod, contents=prompt,
                    config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.0),
                )
                data = _extraer_json_texto(resp.text)
                if data and data.get("anio_inicio_recomendado"):
                    break
            except Exception as e:
                print(f"   [bot_laverdad L349] {type(e).__name__}: {str(e)[:60]}")
        if data and data.get("anio_inicio_recomendado"):
            break
    if not data:
        data = ia_comite.analizar_texto_multimotor(prompt, max_seg=60)
    if isinstance(data, dict):
        try:
            anio_rec = int(data.get("anio_inicio_recomendado") or 0)
            if 1850 <= anio_rec <= datetime.now().year:
                info_def["anio_inicio"] = max(ANIO_INICIO_HISTORICO, anio_rec)
            info_def["escultor"] = str(data.get("escultor") or "").strip()
            info_def["resumen_contexto"] = str(data.get("resumen_contexto") or "").strip()
            terms = data.get("terminos_busqueda") or []
            if isinstance(terms, list):
                info_def["terminos"] = [str(t).strip() for t in terms if str(t).strip()][:4]
        except Exception as e:
            print(f"   [bot_laverdad L365] {type(e).__name__}: {str(e)[:60]}")
    return info_def


def _extraer_consultas_asunto(asunto: str, cofradia_clave: str, inv_info: dict = None) -> tuple[list, str]:
    palabras_orig = [p for p in re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ]+", asunto) if len(p) >= 3]
    palabras_clave = [p for p in palabras_orig if _limpiar_str(p) not in STOP_WORDS_ASUNTO] or [p for p in palabras_orig if _limpiar_str(p) not in STOP_WORDS]
    slug = "_".join(_limpiar_str(p) for p in palabras_clave[:3])[:32] or "asunto"
    tag_cof = "" if cofradia_clave == "otros" else cofradia_clave
    consultas = list((inv_info or {}).get("terminos") or [])
    if palabras_clave:
        if tag_cof:
            consultas.append(" ".join(palabras_clave[:3] + [tag_cof]))
        consultas.append(" ".join(palabras_clave[:3]))
    unicas = []
    for c in consultas:
        c_s = c.strip()
        if c_s and _limpiar_str(c_s) not in [_limpiar_str(x) for x in unicas]:
            unicas.append(c_s)
    return unicas[:5], slug


def construir_tareas_cofradia_objetivo(cola_base, objetivo: str, asunto: str = "", inv_info: dict = None):
    clave = _clave_cofradia(objetivo)
    consultas = []
    if asunto:
        c_asunto, _ = _extraer_consultas_asunto(asunto, clave, inv_info)
        consultas.extend(c_asunto)
    else:
        for q_cof in TERMINOS_POR_COFRADIA.get(clave, [objetivo]):
            if _limpiar_str(q_cof) not in [_limpiar_str(x) for x in consultas]:
                consultas.append(q_cof)
    coinciden, vistas = [], set()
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


def generar_variantes_termino(termino: str):
    t_orig = termino.strip()
    t_norm = normalizar_acentos_consulta(t_orig)
    variantes = [t_norm]
    if t_norm.lower() != t_orig.lower():
        variantes.append(t_orig)
    for clave, sinonimos in TESAURO_MURCIANO.items():
        if clave in t_orig.lower() or clave in t_norm.lower():
            for s in sinonimos:
                if s.lower() not in [v.lower() for v in variantes]:
                    variantes.append(s)
    return variantes[:4]


def asegurar_pestana_sheet(nombre_pestana: str, cabeceras: list):
    try:
        meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
        if nombre_pestana not in [s["properties"]["title"] for s in meta.get("sheets", [])]:
            _sheets_exec(sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre_pestana}}}]}))
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{nombre_pestana}'!A1", valueInputOption="RAW", body={"values": [cabeceras]}))
    except Exception as e:
        print(f"   [bot_laverdad L433] {type(e).__name__}: {str(e)[:60]}")


def leer_estado_hemeroteca():
    existentes, bases_existentes, fechas_cofradia, fechas_fuente, utilizados, registrados = set(), set(), set(), set(), set(), set()
    try:
        for f in _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:H")).get("values", []):
            if not f:
                continue
            arch = str(f[0]).strip() if len(f) > 0 else ""
            fecha = _normalizar_fecha_str(f[1]) if len(f) > 1 else ""
            fuente = _limpiar_str(f[2]) if len(f) > 2 else ""
            cof = _clave_cofradia(f[3]) if len(f) > 3 else "general"
            estado = str(f[7]).strip().upper() if len(f) > 7 else ""
            if arch:
                existentes.add(arch)
                bases_existentes.add(re.sub(r"^\d+-", "", arch).lower())
            if fecha:
                fechas_fuente.add((fecha, fuente))
                fechas_cofradia.add((fecha, cof))
                registrados.add((fecha, fuente, cof))
                if any(x in estado for x in ("UTILIZADO", "USADO", "PUBLICADO", "PROGRAMADO")):
                    utilizados.add((fecha, fuente, cof))
                    utilizados.add((fecha, cof))
    except Exception as e:
        print(f"   [AVISO LECTURA HEMEROTECA] {e}")
    return existentes, bases_existentes, fechas_cofradia, fechas_fuente, utilizados, registrados


def leer_memoria_bots():
    asegurar_pestana_sheet(PESTANA_MEMORIA, ["Clave_Doc", "Bot", "Fecha_Doc", "Estado", "Fecha_Registro"])
    try:
        return {str(f[0]).strip() for f in _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A2:A")).get("values", []) if f and f[0]}
    except Exception:
        return set()


def leer_cursor_anio(clave_cursor: str, anio_defecto: int):
    asegurar_pestana_sheet(PESTANA_CURSORES, ["Clave_Cursor", "Anio_Actual", "Pagina_Actual", "Ultima_Fecha", "Estado", "Actualizado"])
    try:
        for idx, f in enumerate(_sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A2:F")).get("values", [])):
            if f and str(f[0]).strip() == clave_cursor:
                return {
                    "fila": idx + 2,
                    "anio": int(f[1]) if len(f) > 1 and str(f[1]).strip().isdigit() else anio_defecto,
                    "pagina": max(1, int(f[2])) if len(f) > 2 and str(f[2]).strip().isdigit() else 1,
                    "ultima_fecha": str(f[3]).strip() if len(f) > 3 else "",
                }
    except Exception as e:
        print(f"   [bot_laverdad L482] {type(e).__name__}: {str(e)[:60]}")
    return {"fila": None, "anio": anio_defecto, "pagina": 1, "ultima_fecha": ""}


def guardar_cursor_anio(clave_cursor: str, cursor_info: dict, anio: int, pagina: int, ultima_fecha: str, estado: str):
    fila_vals = [clave_cursor, anio, max(1, pagina), ultima_fecha or cursor_info.get("ultima_fecha", ""), estado, datetime.now().strftime("%Y-%m-%d %H:%M")]
    try:
        if cursor_info.get("fila"):
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A{cursor_info['fila']}:F{cursor_info['fila']}", valueInputOption="RAW", body={"values": [fila_vals]}))
        else:
            res = _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A:F", valueInputOption="RAW", body={"values": [fila_vals]}))
            m_row = re.search(r"!A(\d+):", ((res.get("updates") or {}).get("updatedRange") or ""))
            if m_row:
                cursor_info["fila"] = int(m_row.group(1))
    except Exception as e:
        print(f"   [bot_laverdad L497] {type(e).__name__}: {str(e)[:60]}")


def leer_cola_carrusel():
    cola = []
    for idx, f in enumerate(_sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:F")).get("values", [])):
        termino = f[0].strip() if len(f) > 0 and f[0] else ""
        if not termino or (len(f) > 3 and f[3].strip().upper() == "PAUSADO"):
            continue
        cola.append({"fila": idx + 2, "termino": termino, "pagina": max(1, int(f[4])) if len(f) > 4 and str(f[4]).strip().isdigit() else 1, "fecha": f[5].strip() if len(f) > 5 else ""})
    cola.sort(key=lambda x: x["fecha"] if x["fecha"] else "0000-00-00 00:00")
    return cola


def actualizar_termino_lv_carm(fila, pag):
    if fila:
        _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!E{fila}:F{fila}", valueInputOption="RAW", body={"values": [[max(1, pag), datetime.now().strftime("%Y-%m-%d %H:%M")]]}))


def calcular_nombre(fecha_str, ext, existentes, pista="", pag=""):
    if (not fecha_str or "desconocid" in fecha_str.lower() or "1900" in fecha_str) and pista:
        m = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
        if m:
            fecha_str = m.group(1)
    try:
        p = fecha_str.split("/")
        d, m_v, y = int(p[0]) or 1, int(p[1]) or 1, (p[2] if int(p[2]) > 1000 else "1900")
        suf = f"-pag{pag}" if (pag and str(pag).strip() not in ("1", "0", "")) else ""
        base = f"{d}-{m_v}-{y}{suf}.{ext}"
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
    try:
        payload = {"folderId": DRIVE_FOLDER_ID, "fileName": nombre_archivo, "mimeType": mime_type, "fileBase64": base64.b64encode(contenido_bytes).decode("utf-8")}
        if WEBAPP_SECRET:
            payload["secret"] = WEBAPP_SECRET
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=(10, 30))
        if r.status_code == 200 and r.text.strip().startswith("{"):
            return r.json()
    except Exception as e:
        print(f"   [bot_laverdad L547] {type(e).__name__}: {str(e)[:60]}")
    return {}


def _info_pdf(pdf_bytes: bytes) -> tuple[str, int]:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            txt = " ".join(re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", p.get_text("text") or "") for p in doc).strip()
            return txt, len(doc)
        finally:
            doc.close()
    except Exception:
        return "", 0


def _optimizar_imagen_para_ia(contenido: bytes) -> bytes:
    if len(contenido) <= 2_200_000:
        return contenido
    try:
        with Image.open(io.BytesIO(contenido)) as raw_im:
            img = raw_im.convert("RGB")
        try:
            img.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
            with io.BytesIO() as buf:
                img.save(buf, format="JPEG", quality=85, optimize=True)
                return buf.getvalue()
        finally:
            img.close()
    except Exception:
        return contenido


def analizar_con_comite_ia(contenido_bytes, mime_type, termino, pista_archivo="", inicio=0.0, inv_info=None):
    bloque_filtro = ""
    if ASUNTO_OBJETIVO:
        anio_min = (inv_info or {}).get("anio_inicio", 0)
        bloque_filtro = f"\nFILTRO ESTRICTO DE ASUNTO: Busca EXCLUSIVAMENTE '{ASUNTO_OBJETIVO}' en '{COFRADIA_OBJETIVO}'." + (f" Descarta si es anterior a {anio_min}." if anio_min else "")
    prompt = PROMPT_ANALISTA_MURCIANO.replace("{termino}", termino).replace("{pista_archivo}", pista_archivo or "").replace("{bloque_filtro_asunto}", bloque_filtro)
    return ia_comite.analizar_documento_multimotor(contenido_bytes, mime_type, prompt, inicio=inicio, max_seg=MAX_SEGUNDOS_TURNO)


def _sesion():
    s = cffi_requests.Session(impersonate="chrome")
    s.headers.update({"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Language": "es-ES,es;q=0.9"})
    return s


def descubrir_parametros_buscador_lv(s):
    info = {"desde_key": None, "hasta_key": None, "anio_key": None, "sort_key": None, "sort_asc_val": None}
    try:
        r = s.get("https://hemeroteca.laverdad.es/buscador", timeout=12)
        if r.status_code != 200:
            return info
        for inp in BeautifulSoup(r.text, "html.parser").find_all(["input", "select"]):
            name = (inp.get("name") or "").strip()
            nl = name.lower()
            if not name:
                continue
            if inp.name == "select" and any(k in nl for k in ("sort", "order", "orden")):
                info["sort_key"] = name
                for opt in inp.find_all("option"):
                    if any(w in opt.get_text(" ", strip=True).lower() for w in ("antiguo", "asc", "older")):
                        info["sort_asc_val"] = (opt.get("value") or "").strip()
                        break
            elif any(k in nl for k in ("from", "desde", "start")):
                info["desde_key"] = name
            elif any(k in nl for k in ("to", "hasta", "end")):
                info["hasta_key"] = name
            elif nl in ("year", "anio", "ano"):
                info["anio_key"] = name
    except Exception as e:
        print(f"   [bot_laverdad L619] {type(e).__name__}: {str(e)[:60]}")
    return info


def buscar_en_la_verdad(s, termino: str, pagina: int, anio_filtro: int = 0, lv_form: dict = None, memoria_vistos: set = None) -> tuple[list, int]:
    candidatos, vistos, mem, raw_hits = [], set(), (memoria_vistos or set()), 0
    for q_try in generar_variantes_termino(termino)[:4]:
        url_busq = f"https://hemeroteca.laverdad.es/buscador?query={quote(q_try)}&page={pagina}&edition=MUR"
        if lv_form and lv_form.get("sort_key") and lv_form.get("sort_asc_val"):
            url_busq += f"&{quote(lv_form['sort_key'])}={quote(lv_form['sort_asc_val'])}"
        if anio_filtro and lv_form and lv_form.get("anio_key"):
            url_busq += f"&{quote(lv_form['anio_key'])}={anio_filtro}"
        try:
            r = s.get(url_busq, timeout=14)
            if r.status_code != 200:
                continue
            enlaces_pag = 0
            for a in BeautifulSoup(r.text, "html.parser").find_all("a", href=True):
                h = a["href"].strip()
                m = re.match(r"^/?(\d{2})/(\d{2})/(\d{4})/(\d+)/[a-f0-9]+\.html(?:\?subedition=[A-Z]+)?", h)
                if not m or h in vistos or any(x in h for x in ("subedition=CT", "subedition=AL", "subedition=AB")):
                    continue
                vistos.add(h)
                enlaces_pag += 1
                raw_hits += 1
                dd, mm, yyyy, pag_num = m.groups()
                fecha_pista = f"{dd}/{mm}/{yyyy}"
                clave_doc = f"LV:{fecha_pista}:p{pag_num}:{h.split('?')[0].split('/')[-1]}"
                if clave_doc in mem:
                    continue
                pista_txt = re.sub(r"\s+", " ", (a.find_parent(["article", "div", "li"]) or a).get_text(" ", strip=True))[:260]
                if es_de_otro_municipio(pista_txt):
                    continue
                candidatos.append({"clave_doc": clave_doc, "origen": "LV", "fuente": "La Verdad", "pagina": pag_num, "url_pagina": "https://hemeroteca.laverdad.es" + ("" if h.startswith("/") else "/") + h, "fecha_pista": fecha_pista, "pista": f"La Verdad Murcia {fecha_pista} Pág {pag_num} | {pista_txt}"})
            if enlaces_pag > 0:
                break
        except Exception as e:
            print(f"   [bot_laverdad L656] {type(e).__name__}: {str(e)[:60]}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos, raw_hits


def _elegir_url_por_pagina(urls: list[str], pag_num: str) -> list[str]:
    if not urls:
        return []
    urls_limpias = list(dict.fromkeys(urls))
    pag_str = str(pag_num or "").strip()
    if not pag_str.isdigit():
        return urls_limpias
    p_int = int(pag_str)
    pats = [rf"(?:^|[/_-]){p_int:04d}(?:[._-]|$)", rf"(?:^|[/_-]){p_int:03d}(?:[._-]|$)", rf"(?:^|[/_-]){p_int:02d}(?:[._-]|$)", rf"(?:^|[/_-]){p_int}(?:[._-]|$)"]
    c = [u for u in urls_limpias if any(re.search(pat, u.split("?")[0].lower()) for pat in pats)]
    return c + [u for u in urls_limpias if u not in c]


def descargar_la_verdad(s, doc: dict):
    url_pg, pag_num = doc["url_pagina"], str(doc.get("pagina", "")).strip()
    try:
        r_pg = s.get(url_pg, timeout=15)
        if r_pg.status_code != 200:
            return None, None, None
        pdfs_ord = _elegir_url_por_pagina(re.findall(r'href=["\'](https://hemeroteca\.laverdad\.es/files/download/[^"\']+\.pdf)["\']', r_pg.text, re.I), pag_num)
        imgs_ord = _elegir_url_por_pagina([("https:" + u if u.startswith("//") else u) for u in re.findall(r'(?:src|href)=["\']((?:https?:)?//static\.laverdad\.es/hpdf/img/[^"\']+\.jpg)["\']', r_pg.text, re.I)], pag_num)
        for u_pdf in pdfs_ord:
            r_pdf = s.get(u_pdf, headers={"Referer": url_pg}, timeout=20)
            if r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF") and len(r_pdf.content) > 5000:
                txt_pdf, _ = _info_pdf(r_pdf.content)
                if len(txt_pdf) > 700 and (not tiene_contexto_nazareno(txt_pdf) or es_de_otro_municipio(txt_pdf)):
                    return None, None, "DESCARTADO_OCR"
                return r_pdf.content, "pdf", "application/pdf"
        for u_img in imgs_ord:
            r_img = s.get(u_img, headers={"Referer": url_pg}, timeout=15)
            if r_img.status_code == 200 and r_img.content.startswith(b"\xff\xd8\xff") and len(r_img.content) > 5000:
                return _optimizar_imagen_para_ia(r_img.content), "jpg", "image/jpeg"
    except Exception as e:
        print(f"   [bot_laverdad L694] {type(e).__name__}: {str(e)[:60]}")
    return None, None, None


def buscar_en_la_opinion_murcia(termino: str, memoria_vistos: set = None) -> tuple[list, int]:
    candidatos, urls_vistas, mem, raw_hits = [], set(), (memoria_vistos or set()), 0
    if DDGS is not None:
        try:
            for it in list(DDGS(timeout=12).text(f"site:laopiniondemurcia.es {termino} Murcia", region="es-es", max_results=8)):
                u = (it.get("href") or it.get("url") or "").split("?")[0].strip()
                titulo = it.get("title") or ""
                if not u or "laopiniondemurcia.es" not in u or u in urls_vistas or es_de_otro_municipio(f"{u} {titulo}") or any(x in u.lower() for x in ("/cartagena/", "/lorca/", "/municipios/")):
                    continue
                urls_vistas.add(u)
                raw_hits += 1
                clave_doc = f"LOM:{u.rstrip('/').split('/')[-1][:40]}"
                if clave_doc in mem:
                    continue
                m_f = re.search(r"/(\d{4})/(\d{2})/(\d{2})/", u)
                fecha_pista = f"{m_f.group(3)}/{m_f.group(2)}/{m_f.group(1)}" if m_f else ""
                candidatos.append({"clave_doc": clave_doc, "origen": "LOM", "fuente": "La Opinión de Murcia", "pagina": "2", "url_pagina": u, "fecha_pista": fecha_pista, "pista": f"La Opinión de Murcia {fecha_pista} | {titulo}"})
        except Exception as e:
            print(f"   [bot_laverdad L716] {type(e).__name__}: {str(e)[:60]}")
    return candidatos, raw_hits


def _crear_pdf_articulo_periodico(cabecera: str, fecha_str: str, url: str, titular: str, texto: str) -> bytes:
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=595, height=842)
        page.insert_textbox(pymupdf.Rect(42, 38, 553, 88), f"{cabecera.upper()}  •  {fecha_str or 'ARCHIVO DIGITAL'}\nFuente: {url}", fontsize=10, fontname="hebo", color=(0.42, 0.11, 0.10))
        page.draw_line((42, 86), (553, 86), color=(0.42, 0.11, 0.10), width=1.2)
        page.insert_textbox(pymupdf.Rect(42, 96, 553, 175), titular, fontsize=15, fontname="hebo", color=(0.12, 0.12, 0.12))
        page.insert_textbox(pymupdf.Rect(42, 182, 553, 800), texto[:4800], fontsize=10.5, fontname="helv", color=(0.15, 0.15, 0.15))
        return doc.tobytes()
    finally:
        doc.close()


def descargar_la_opinion_murcia(s, doc: dict):
    try:
        r = s.get(doc["url_pagina"], timeout=15)
        if r.status_code != 200 or len(r.text) < 500:
            return None, None, None
        soup = BeautifulSoup(r.text, "html.parser")
        tit = (soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else "") or doc.get("fuente", "")
        cuerpo = trafilatura.extract(r.text, include_comments=False, include_tables=False) if trafilatura else ""
        if not cuerpo or len(cuerpo) < 150:
            cuerpo = "\n\n".join(p.get_text(" ", strip=True) for p in (soup.find("article") or soup).find_all("p") if len(p.get_text(strip=True)) > 35)
        if len(cuerpo) < 180 or es_de_otro_municipio(f"{tit} {cuerpo[:500]}"):
            return None, None, "DESCARTADO_OCR"
        return _crear_pdf_articulo_periodico("La Opinión de Murcia", doc.get("fecha_pista", ""), doc["url_pagina"], tit, cuerpo), "pdf", "application/pdf"
    except Exception:
        return None, None, None


def buscar_en_carm(s, termino: str, pagina: int, memoria_vistos: set = None) -> tuple[list, int]:
    candidatos, vistos, mem, raw_hits = [], set(), (memoria_vistos or set()), 0
    for q in generar_variantes_termino(termino)[:2]:
        try:
            r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params={"campo_busqueda": f"{q} Murcia", "filtro_radio": "con_imagenes", "idses": "0", "pagina": str(pagina), "num_docs_pagina": "10"}, timeout=15)
            if r.status_code != 200:
                continue
            for tr in BeautifulSoup(r.text, "html.parser").find_all("tr"):
                img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpg", re.I))
                if not img:
                    continue
                img_url = img["src"].strip()
                fname = img_url.split("/")[-1]
                if img_url in vistos or _RX_CARM_FILE_NOISE.search(fname):
                    continue
                vistos.add(img_url)
                raw_hits += 1
                clave_doc = f"CARM:{fname}"
                if clave_doc in mem:
                    continue
                texto_fila = " | ".join(re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all("td") if td.get_text(strip=True))[:280]
                if es_de_otro_municipio(texto_fila) or not tiene_contexto_nazareno(texto_fila):
                    continue
                m_f = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", texto_fila)
                fecha_pista = _normalizar_fecha_str(m_f.group(1)) if m_f else ""
                if not fecha_pista:
                    m_y = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", texto_fila)
                    if m_y:
                        fecha_pista = f"01/01/{m_y.group(1)}"
                candidatos.append({"clave_doc": clave_doc, "origen": "CARM", "fuente": "Archivo General Región de Murcia", "pagina": "2", "url_img": img_url, "fecha_pista": fecha_pista, "pista": texto_fila})
            if len(candidatos) >= 6:
                break
        except Exception as e:
            print(f"   [bot_laverdad L783] {type(e).__name__}: {str(e)[:60]}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos, raw_hits


def descargar_carm(s, doc: dict):
    try:
        r = s.get(doc["url_img"], timeout=18)
        if r.status_code == 200 and r.content.startswith(b"\xff\xd8\xff") and len(r.content) > 4000:
            return _optimizar_imagen_para_ia(r.content), "jpg", "image/jpeg"
        if r.status_code == 200 and r.content.startswith(b"%PDF") and len(r.content) > 4000:
            return r.content, "pdf", "application/pdf"
    except Exception as e:
        print(f"   [bot_laverdad L796] {type(e).__name__}: {str(e)[:60]}")
    return None, None, None


def _parse_valoracion(val):
    m = re.search(r"\d+", str(val))
    return max(1, min(10, int(m.group()))) if m else 5


def _es_relevante(datos_ia: dict) -> bool:
    val = datos_ia.get("es_relevante", True)
    return val if isinstance(val, bool) else str(val).strip().lower() in {"true", "1", "si", "sí"}


def main():
    inicio = time.time()
    print("==========================================================")
    print("  BOT LA VERDAD + LOM + CARM v3 (ANTI-429 + MULTI-IA)")
    print(f"  Proveedores IA: {ia_comite.resumen_proveedores_activos()}")
    print("==========================================================")

    existentes, bases_existentes, _, _, utilizados, registrados = leer_estado_hemeroteca()
    memoria_vistos = leer_memoria_bots()
    cola = leer_cola_carrusel()

    modo_demanda = bool(COFRADIA_OBJETIVO) and (
        bool(ASUNTO_OBJETIVO) or _limpiar_str(COFRADIA_OBJETIVO) not in ("semana santa de murcia", "semana santa murcia", "general")
    )
    cof_key = _clave_cofradia(COFRADIA_OBJETIVO) if modo_demanda else ""
    inv_info = investigar_contexto_asunto_previo(COFRADIA_OBJETIVO, ASUNTO_OBJETIVO) if (modo_demanda and ASUNTO_OBJETIVO) else {"anio_inicio": ANIO_INICIO_HISTORICO, "escultor": "", "terminos": [], "resumen_contexto": ""}
    anio_inicio_acotado = inv_info["anio_inicio"] if (modo_demanda and ASUNTO_OBJETIVO) else ANIO_INICIO_HISTORICO
    _, slug_asunto = _extraer_consultas_asunto(ASUNTO_OBJETIVO, cof_key, inv_info) if ASUNTO_OBJETIVO else ([], "")
    cursor_prefix = f"LV_CARM|{cof_key}|{slug_asunto}" if slug_asunto else f"LV_CARM|{cof_key}"

    if modo_demanda:
        cola = construir_tareas_cofradia_objetivo(cola, COFRADIA_OBJETIVO, ASUNTO_OBJETIVO, inv_info)
    if not cola:
        return

    s = _sesion()
    mem_lote = []
    guardados_total, guardados_lv, guardados_carm, consultas_ia = 0, 0, 0, 0
    try:
        lv_form = descubrir_parametros_buscador_lv(s)
        for tarea in cola:
            if guardados_total >= MAX_DESCARGAS_TOTAL or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            termino, fila = tarea["termino"], tarea["fila"]
            cursor_key = f"{cursor_prefix}|{_slug_cursor(termino)}"
            cursor_info = leer_cursor_anio(cursor_key, anio_inicio_acotado) if modo_demanda else None
            pagina = cursor_info["pagina"] if cursor_info else tarea["pagina"]
            ultima_fecha_procesada = cursor_info["ultima_fecha"] if cursor_info else ""

            print(f"\n[TURNO LV+CARM] '{termino}' | Pág: {pagina} | Modo: {'DEMANDA' if modo_demanda else 'CARRUSEL_AUTO'}")
            cands_lv, raw_lv = buscar_en_la_verdad(s, termino, pagina, lv_form=lv_form, memoria_vistos=memoria_vistos) if guardados_lv < MAX_DESCARGAS_LV else ([], 0)
            cands_lom, raw_lom = buscar_en_la_opinion_murcia(termino, memoria_vistos=memoria_vistos) if (pagina == 1 or ASUNTO_OBJETIVO) else ([], 0)
            cands_carm, raw_carm = buscar_en_carm(s, termino, pagina, memoria_vistos=memoria_vistos) if guardados_carm < MAX_DESCARGAS_CARM else ([], 0)
            raw_total = raw_lv + raw_lom + raw_carm
            combinados = sorted(cands_lv + cands_lom + cands_carm, key=_clave_orden_doc)

            if not combinados:
                if modo_demanda:
                    pag_sig = (pagina + 1) if (raw_total > 0 and pagina < MAX_PAGINAS_DEMANDA) else 1
                    guardar_cursor_anio(cursor_key, cursor_info, ANIO_INICIO_HISTORICO, pag_sig, ultima_fecha_procesada, "AVANZANDO_VISTOS" if raw_total > 0 else "SIN_NUEVOS")
                else:
                    actualizar_termino_lv_carm(fila, (pagina + 1) if (raw_total > 0 and pagina < MAX_PAGINAS_DEMANDA) else 1)
                continue

            for doc in combinados[:14]:
                if guardados_total >= MAX_DESCARGAS_TOTAL or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                    break
                clave_doc = doc.get("clave_doc", "")
                fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
                fuente_doc_limpia = _limpiar_str(doc.get("fuente", ""))
                if clave_doc and clave_doc in memoria_vistos:
                    continue
                if modo_demanda and cof_key not in ("", "otros") and fecha_pista and (fecha_pista, fuente_doc_limpia, cof_key) in utilizados:
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                    continue

                pista = doc.get("pista", "")
                if es_falso_positivo_obvio(pista):
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        mem_lote.append([clave_doc, "LV_CARM", fecha_pista, "DESCARTADO_MUNICIPIO_PISTA", datetime.now().strftime("%Y-%m-%d %H:%M")])
                    continue

                if doc["origen"] == "LV":
                    contenido, ext, mime = descargar_la_verdad(s, doc)
                elif doc["origen"] == "LOM":
                    contenido, ext, mime = descargar_la_opinion_murcia(s, doc)
                else:
                    contenido, ext, mime = descargar_carm(s, doc)

                if mime == "DESCARTADO_OCR":
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        mem_lote.append([clave_doc, "LV_CARM", fecha_pista, "DESCARTADO_OCR", datetime.now().strftime("%Y-%m-%d %H:%M")])
                    continue
                if not contenido:
                    continue

                datos_ia = analizar_con_comite_ia(contenido, mime, termino, pista, inicio=inicio, inv_info=inv_info)
                prov_us = ia_comite.obtener_ultimo_proveedor() or "ninguno"
                consultas_ia += 1
                if not datos_ia:
                    continue
                if not _es_relevante(datos_ia):
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        mem_lote.append([clave_doc, "LV_CARM", fecha_pista, "DESCARTADO_IA", datetime.now().strftime("%Y-%m-%d %H:%M")])
                    continue

                fecha_doc = datos_ia.get("fecha_publicacion") or doc.get("fecha_pista") or "01/01/1900"
                fecha_norm = _normalizar_fecha_str(fecha_doc) or fecha_pista
                periodico = datos_ia.get("periodico") or doc["fuente"]
                per_limpio = _limpiar_str(periodico)

                filas_a_guardar = []
                for it in (datos_ia.get("analisis") or []):
                    cof_it = it.get("cofradia", "General")
                    cof_k = _clave_cofradia(cof_it)
                    if (fecha_norm, per_limpio, cof_k) in utilizados or (cof_k != "otros" and (fecha_norm, cof_k) in utilizados):
                        continue
                    if (fecha_norm, per_limpio, cof_k) in registrados:
                        continue
                    filas_a_guardar.append(it)

                if not filas_a_guardar:
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        mem_lote.append([clave_doc, "LV_CARM", fecha_norm, "DESCARTADO_YA_REGISTRADO", datetime.now().strftime("%Y-%m-%d %H:%M")])
                    continue

                nombre_def = calcular_nombre(fecha_doc, ext, existentes, pista, doc.get("pagina", ""))
                up_res = subir_a_drive(contenido, nombre_def, mime) or {}
                drive_url = up_res.get("url") or (f"https://drive.google.com/file/d/{up_res['id']}/view" if up_res.get("id") else "")
                fecha_hora_hoy = datetime.now().strftime("%d/%m/%Y %H:%M")

                filas = []
                for it in filas_a_guardar:
                    cof_nom = it.get("cofradia", "General")
                    filas.append([nombre_def, fecha_doc, periodico, cof_nom, it.get("resumen", ""), it.get("anecdota", ""), _parse_valoracion(it.get("valoracion", 5)), "SIN USAR", f"BOT-LV-CARM ({fecha_hora_hoy})", drive_url])
                    registrados.add((fecha_norm, per_limpio, _clave_cofradia(cof_nom)))

                _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A:J", valueInputOption="RAW", body={"values": filas}))
                existentes.add(nombre_def)
                bases_existentes.add(re.sub(r"^\d+-", "", nombre_def).lower())
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    mem_lote.append([clave_doc, "LV_CARM", fecha_norm, "GUARDADO", datetime.now().strftime("%Y-%m-%d %H:%M")])
                if fecha_norm:
                    ultima_fecha_procesada = fecha_norm
                guardados_total += 1
                if doc["origen"] == "LV":
                    guardados_lv += 1
                elif doc["origen"] == "CARM":
                    guardados_carm += 1
                print(f"   -> [GUARDADO {guardados_total}/{MAX_DESCARGAS_TOTAL}] [{prov_us}] {nombre_def} ({periodico})")

            _flush_memoria(mem_lote)
            if modo_demanda:
                guardar_cursor_anio(cursor_key, cursor_info, ANIO_INICIO_HISTORICO, pagina + 1, ultima_fecha_procesada, "ACTIVO")
            else:
                actualizar_termino_lv_carm(fila, pagina + 1)
    finally:
        try:
            _flush_memoria(mem_lote)
        except Exception as e:
            print(f"   [bot_laverdad L966] {type(e).__name__}: {str(e)[:60]}")
        try:
            s.close()
        except Exception as e:
            print(f"   [bot_laverdad L970] {type(e).__name__}: {str(e)[:60]}")

    print(f"\n[FIN LV+CARM v3] Guardados Murcia Capital: {guardados_total} | Tiempo: {int(time.time() - inicio)}s")


if __name__ == "__main__":
    main()