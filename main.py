import os
import re
import io
import sys
import json
import time
import html
import base64
import unicodedata
import requests
import ia_comite
from urllib.parse import urlparse, parse_qs, urljoin, quote
from datetime import datetime
from PIL import Image
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

try:
    from bs4 import BeautifulSoup
except Exception:
    BeautifulSoup = None

try:
    import pymupdf
except Exception:
    pymupdf = None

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

# ---------------------------------------------------------------------------
# Nivel B: docling para OCR/HTR de PDFs escaneados sin texto embebido
# ---------------------------------------------------------------------------
try:
    from docling.document_converter import DocumentConverter
    from docling.datamodel.document import ConversionResult
    DOCUMENT_CONVERTER_AVAILABLE = True
except Exception:
    DocumentConverter = None
    ConversionResult = None
    DOCUMENT_CONVERTER_AVAILABLE = False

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


# =============================================================================
# Nivel B: APIs culturales oficiales (Hispana SRU, Europeana)
# =============================================================================

# Caché de respuestas de APIs culturales para evitar re-peticiones
_APIS_CACHE: dict[tuple[str, str], tuple[list[dict], float]] = {}
_APIS_CACHE_TTL_S = 6 * 3600  # 6 horas

# Contadores de APIs culturales
_METRICAS_APIS: dict[str, dict[str, int]] = {}


def _metrica_api(nombre: str, campo: str, delta: int = 1) -> None:
    est = _METRICAS_APIS.setdefault(
        nombre, {"peticiones": 0, "ok": 0, "bloqueos": 0, "errores": 0, "resultados": 0}
    )
    est[campo] = est.get(campo, 0) + delta


def _cache_apis_get(key: tuple[str, str]) -> tuple[list[dict], float] | None:
    if key not in _APIS_CACHE:
        return None
    ts, datos = _APIS_CACHE[key]
    if time.time() - ts > _APIS_CACHE_TTL_S:
        _APIS_CACHE.pop(key, None)
        return None
    return datos


def _cache_apis_set(key: tuple[str, str], datos: list[dict]) -> None:
    _APIS_CACHE[key] = (time.time(), datos)


# ---------------------------------------------------------------------------
# Europeana API (https://api.europeana.eu/record/v2/search.json)
# Fuente cultural gratuita con clave opcional. Busca en millones de objetos
# digitalizados de archivos, bibliotecas y museos europeos.
# ---------------------------------------------------------------------------
_EUROPEANA_API_KEY = os.environ.get("EUROPEANA_API_KEY", "").strip()
_EUROPEANA_BASE = "https://api.europeana.eu/record/v2/search.json"


def _buscar_en_europeana(termino: str, max_resultados: int = 10) -> list[dict]:
    """Busca en Europeana (archivos, bibliotecas, museos europeos).

    Devuelve lista de dicts con claves: clave_doc, fuente, id, pagina, url_high,
    url_img, fecha_pista, pista, termino_exitoso.
    """
    if not _EUROPEANA_API_KEY:
        return []

    cache_key = ("europeana", termino.lower().strip())
    cached = _cache_apis_get(cache_key)
    if cached is not None:
        _metrica_api("europeana", "cache_hit")
        return cached

    params = {
        "query": f'{termino} AND (Murcia OR "Semana Santa" OR cofradia OR procesion)',
        "wskey": _EUROPEANA_API_KEY,
        "rows": max_resultados,
        "profile": "standard",
    }

    try:
        r = _requests_get(_EUROPEANA_BASE, params=params, timeout=15)
        if r.status_code != 200:
            _metrica_api("europeana", "errores")
            print(f"   [Europeana] HTTP {r.status_code}")
            return []

        data = r.json()
        items = data.get("items", []) or []
        resultados = []
        for item in items:
            titulo = (item.get("title") or [""])[0] if item.get("title") else ""
            fecha = (
                (item.get("edm:begin") or item.get("dc:date") or [""])[0]
                if item.get("edm:begin") or item.get("dc:date")
                else ""
            )
            enlace = (item.get("edm:isShownAt") or [""])[0] if item.get("edm:isShownAt") else ""
            id_edo = (item.get("id") or [""])[0] if item.get("id") else ""

            clave = f"EUROPEANA:{id_edo or titulo[:30]}"
            resultados.append(
                {
                    "clave_doc": clave,
                    "fuente": "Europeana",
                    "id": id_edo or clave,
                    "pagina": "1",
                    "url_high": enlace or "",
                    "url_img": enlace or "",
                    "fecha_pista": fecha or "",
                    "pista": f'Europeana: {titulo} | {fecha}',
                    "termino_exitoso": termino,
                }
            )

        _metrica_api("europeana", "ok")
        _metrica_api("europeana", "resultados", len(resultados))
        _cache_apis_set(cache_key, resultados)
        print(f"   [Europeana] {len(resultados)} resultados para '{termino}'")
        return resultados

    except Exception as e:
        _metrica_api("europeana", "errores")
        print(f"   [Europeana] Error: {type(e).__name__}: {str(e)[:60]}")
        return []


def _requests_get(url: str, params: dict | None = None, timeout: int = 15):
    """Wrapper para peticiones HTTP con requests."""
    return requests.get(url, params=params, timeout=timeout)


# ---------------------------------------------------------------------------
# docling OCR/HTR para PDFs escaneados sin texto embebido
# ---------------------------------------------------------------------------


def _extraer_texto_con_docling(contenido_bytes: bytes, nombre_archivo: str = "documento.pdf") -> str:
    """Extrae texto de PDF escaneado usando docling (OCR/HTR).

    Devuelve el texto extraído o cadena vacía si falla.
    """
    if not DOCUMENT_CONVERTER_AVAILABLE:
        print("   [docling] No disponible (no instalado)")
        return ""

    try:
        import tempfile
        import os as _os

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tf.write(contenido_bytes)
            tmp_path = tf.name

        try:
            converter = DocumentConverter()
            resultado: ConversionResult = converter.convert(tmp_path)
            texto = (
                resultado.document.export_to_markdown()
                if hasattr(resultado.document, "export_to_markdown")
                else str(resultado.document)
            )
            return texto or ""
        finally:
            try:
                _os.unlink(tmp_path)
            except Exception:
                pass
    except Exception as e:
        print(f"   [docling] Error: {type(e).__name__}: {str(e)[:60]}")
        return ""


def _necesita_ocr(contenido_bytes: bytes, mime_type: str) -> bool:
    """Detecta si un PDF probablemente necesita OCR (pocos caracteres de texto)."""
    if mime_type != "application/pdf":
        return False
    if pymupdf is None:
        return True  # Si no hay pymupdf, asumimos que necesita OCR
    try:
        doc = pymupdf.open(stream=contenido_bytes, filetype="pdf")
        chars_totales = 0
        paginas = min(3, doc.page_count)
        for i in range(paginas):
            pagina = doc[i]
            chars_totales += len(pagina.get_text())
        doc.close()
        return chars_totales < 50  # Menos de 50 caracteres en 3 páginas = probablemente escaneado
    except Exception:
        return True


def _extraer_texto_documento(contenido: bytes, mime_type: str, nombre_archivo: str = "documento.pdf") -> str:
    """Extrae texto de un documento. Usa pymupdf primero, docling como respaldo para PDFs escaneados."""
    if mime_type != "application/pdf":
        return ""

    # 1. Intentar con pymupdf (texto embebido)
    if pymupdf is not None:
        try:
            doc = pymupdf.open(stream=contenido, filetype="pdf")
            texto = ""
            for pagina in doc:
                texto += pagina.get_text()
            doc.close()
            if len(texto.strip()) >= 50:
                return texto
        except Exception:
            pass

    # 2. Si pymupdf no extrae suficiente texto, probar docling (OCR/HTR)
    if DOCUMENT_CONVERTER_AVAILABLE:
        texto_ocr = _extraer_texto_con_docling(contenido, nombre_archivo)
        if texto_ocr and len(texto_ocr.strip()) >= 50:
            print("   [docling] Texto extraído con OCR/HTR")
            return texto_ocr

    return ""


# =============================================================================
# Constantes y configuración del bot
# =============================================================================

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
COFRADIA_OBJETIVO = _sanear_env_input(os.environ.get("COFRADIA_OBJETIVO", ""))
ASUNTO_OBJETIVO = _sanear_env_input(os.environ.get("ASUNTO_OBJETIVO", ""))
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()

GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
indice_clave = 0

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("/folders/")[1].split("/")[0] if "/folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
PESTANA_MEMORIA = "Memoria_Bots"
PESTANA_CURSORES = "Cursor_Anos_Bots"

ANIO_INICIO_HISTORICO = 1850
MAX_DESCARGAS_TURNO = 4
MAX_CONSULTAS_IA_TURNO = 8
MAX_SEGUNDOS_TURNO = 195
MAX_PAGINAS_DEMANDA = 40

_METRICAS_FUENTES: dict[str, dict[str, int]] = {}
_HISPANA_CIRCUITO_HASTA = 0.0
_HISPANA_CACHE: dict[tuple[str, int], tuple[list[dict], int]] = {}
# Caché negativa de Hispana: consultas que devolvieron 0 resultados -> no reintentar hasta expirar
_HISPANA_CACHE_NEGATIVO: dict[tuple[str, int], float] = {}
# Backoff exponencial para Hispana: cada 429 multiplica el cooldown
_HISPANA_BACKOFF_FACTOR = 1.0


def _metrica_fuente(nombre: str, campo: str, delta: int = 1) -> None:
    est = _METRICAS_FUENTES.setdefault(
        nombre, {"peticiones": 0, "ok": 0, "bloqueos": 0, "errores": 0}
    )
    est[campo] = est.get(campo, 0) + delta


def _publicar_resumen(resumen: dict[str, object]) -> None:
    print("\n[RESUMEN] " + json.dumps(resumen, ensure_ascii=False, sort_keys=True))
    destino = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not destino:
        return
    try:
        with open(destino, "a", encoding="utf-8") as fh:
            fh.write("\n### Bot Correlativas diario\n\n```json\n")
            fh.write(json.dumps(resumen, ensure_ascii=False, indent=2))
            fh.write("\n```\n")
    except OSError as exc:
        print(f"   [Resumen] No se pudo escribir step summary: {type(exc).__name__}")


try:
    MODELOS_GEMINI = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)
except Exception:
    MODELOS_GEMINI = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]

STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con", "un", "una"}
STOP_WORDS_ASUNTO = STOP_WORDS | {"sobre", "nuevo", "nueva", "nuevos", "nuevas", "presentacion", "asunto", "tema", "paso", "cofradia", "hermandad", "acto", "historia", "noticia", "archivo", "buscar"}

ACENTOS_HISTORICOS = {
    "oraciion": "oración", "oracion": "oración", "veronica": "verónica", "caida": "caída",
    "sabado": "sábado", "miercoles": "miércoles", "resurrecion": "resurrección", "resurreccion": "resurrección",
    "perdon": "perdón", "nicolas": "nicolás", "lopez": "lópez", "gonzalez": "gonzález",
    "jesus": "jesús", "maria": "maría", "pasion": "pasión", "procesion": "procesión",
    "cofradia": "cofradía", "inundacion": "inundación", "tradicion": "tradición",
    "anton": "antón", "andres": "andrés", "agustin": "agustín", "tranvia": "tranvía", "flagelacion": "flagelación",
}

TESAURO_MURCIANO = {
    "estantes": ["estantes", "nazareno estante"],
    "cabo de andas": ["cabo de andas", "mayordomo de paso"],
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
    "otros": ["Cabildo Superior de Cofradías", "Pregón Semana Santa", "Semana Santa Murcia"],
}

CONTEXTO_NAZARENO = {
    "semana santa", "nazareno", "nazarenos", "cofradia", "cofradía", "hermandad",
    "procesion", "procesión", "procesiones", "paso", "pasos", "estante", "estantes",
    "cabo de andas", "mayordomo", "trono", "salzillo", "bussi", "roque lopez", "roque lópez",
    "cristo", "virgen", "dolorosa", "soledad", "viernes santo", "jueves santo",
    "miercoles santo", "miércoles santo", "martes santo", "lunes santo", "domingo de ramos",
    "resucitado", "santo entierro", "sepulcro", "penitente", "túnica", "tunica",
    "capuz", "coloraos", "sangre", "perdon", "perdón", "caridad",
    "esperanza", "misericordia", "servitas", "yacente", "amparo", "rescate", "refugio",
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

TERMINOS_INEQUIVOCOS = {
    "cofradia", "cofradía", "hermandad", "salzillo", "nazareno", "nazarenos", "semana santa",
    "procesion", "procesión", "dolorosa", "veronica", "verónica", "oracion", "oración",
    "caida", "caída", "sepulcro", "servitas", "coloraos", "resucitado", "perdon", "perdón",
    "caridad", "esperanza", "misericordia", "amparo", "rescate", "refugio", "yacente",
    "estante", "estantes", "cabo de andas", "capuz", "bussi", "roque lopez",
}

FALSOS_POSITIVOS_PISTA = {
    "hoguera", "hogueras", "verbena", "noche de san juan", "boletín de minas",
    "paso doble", "pasodoble", "monárquicos", "republicanos", "pozos artesianos",
    "prófugos", "requisitorias", "boletín oficial de la provincia",
}

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"])
sheets_svc = build("sheets", "v4", credentials=creds)

PROMPT_ANALISTA_MURCIANO = """
Actúa como archivero experto e historiador de la Semana Santa de la CIUDAD DE MURCIA (Murcia capital) para 'Correlativas Murcianas'.

Término buscado: "{termino}"
Pista del catálogo del archivo: "{pista_archivo}"
{bloque_filtro_asunto}

REGLAS ESTRICTAS DE CERO INVENCIÓN Y ÁMBITO GEOGRÁFICO:
1. PROHIBIDO USAR TU MEMORIA EXTERNA: Resume EXCLUSIVAMENTE los hechos, nombres, imagineros y detalles impresos literalmente en la página adjunta.
2. ÁMBITO ESTRICTO — SOLO MURCIA CAPITAL: Si la noticia trata de la Semana Santa de Cartagena, Villena, Lorca, Cieza, Jumilla, Yecla, Orihuela, Elche, Alicante, Albacete, Mula, Totana, Caravaca, Alcantarilla, Fortuna o cualquier localidad ajena a Murcia capital, responde OBLIGATORIAMENTE "es_relevante": false.
3. Si es SOLO portada sin artículo desarrollado o no trata sobre Semana Santa / historia cofrade / tradiciones de Murcia capital, pon "es_relevante": false.
4. Si SÍ trata sobre Murcia capital, pon "es_relevante": true y extrae cabecera y fecha DD/MM/AAAA.

Devuelve ESTRICTAMENTE este JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "Nombre Diario",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de Cofradía o 'General'",
      "resumen": "Resumen riguroso basado SOLO en el texto impreso",
      "anecdota": "Detalle literal presente en el documento",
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


def es_de_otro_municipio(texto: str) -> bool:
    t = _limpiar_str(texto)
    if not t:
        return False
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia|archivo municipal de cartagena", " ", t)
    if not any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS):
        return False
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
    return data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else None)


def investigar_contexto_asunto_previo(cofradia: str, asunto: str) -> dict:
    info_def = {"anio_inicio": ANIO_INICIO_HISTORICO, "escultor": "", "terminos": [], "resumen_contexto": ""}
    if not asunto:
        return info_def
    prompt = f"Eres historiador de Semana Santa de Murcia capital. Cofradía: '{cofradia}', Asunto: '{asunto}'. Calcula anio_inicio_recomendado (estreno - 3 años) y 3 búsquedas cortas SIN poner 'Murcia' dentro de comillas. SOLO JSON: {{\"anio_inicio_recomendado\": 1991, \"escultor\": \"...\", \"terminos_busqueda\": [\"...\"], \"resumen_contexto\": \"...\"}}"
    for k in GEMINI_KEYS:
        for mod in MODELOS_GEMINI:
            try:
                resp = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=18_000)).models.generate_content(
                    model=mod, contents=prompt, config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.0)
                )
                data = _extraer_json_texto(resp.text)
                if data and data.get("anio_inicio_recomendado"):
                    anio_rec = int(data["anio_inicio_recomendado"])
                    if 1850 <= anio_rec <= datetime.now().year:
                        info_def["anio_inicio"] = max(ANIO_INICIO_HISTORICO, anio_rec)
                    info_def["escultor"] = str(data.get("escultor") or "").strip()
                    info_def["resumen_contexto"] = str(data.get("resumen_contexto") or "").strip()
                    info_def["terminos"] = [str(t).strip() for t in (data.get("terminos_busqueda") or []) if str(t).strip()][:4]
                    return info_def
            except Exception as e:
                print(f"   [main L302] {type(e).__name__}: {str(e)[:60]}")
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
    consultas = _extraer_consultas_asunto(asunto, clave, inv_info)[0] if asunto else list(TERMINOS_POR_COFRADIA.get(clave, [objetivo]))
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


def normalizar_acentos_consulta(texto: str) -> str:
    return " ".join(ACENTOS_HISTORICOS.get(p.lower(), p) for p in texto.strip().split())


def tiene_contexto_nazareno(texto: str) -> bool:
    return bool(texto) and any(p in texto.lower() for p in CONTEXTO_NAZARENO)


def es_falso_positivo_obvio(pista: str) -> bool:
    if not pista:
        return False
    if es_de_otro_municipio(pista):
        return True
    p = pista.lower()
    return any(fp in p for fp in FALSOS_POSITIVOS_PISTA) and not tiene_contexto_nazareno(p)


def construir_consultas_pandora(termino: str):
    t_norm = normalizar_acentos_consulta(termino.strip())
    bases = [t_norm]
    for clave, sins in TESAURO_MURCIANO.items():
        if clave in t_norm.lower():
            for s in sins:
                if s.lower() not in [b.lower() for b in bases]:
                    bases.append(s)
    consultas, vistas = [], set()
    def _add(q_str, desc):
        if q_str not in vistas:
            vistas.add(q_str)
            consultas.append((q_str, desc))
    if not any(ti in t_norm.lower() for ti in TERMINOS_INEQUIVOCOS):
        _add(f'"{t_norm}" procesión', f'ancla "{t_norm}" + procesión')
        _add(f'"{t_norm}" cofradía', f'ancla "{t_norm}" + cofradía')
    for b in bases:
        _add(f'"{b}"' if " " in b else b, b)
        palabras = [p for p in b.split() if p.lower() not in STOP_WORDS and len(p) > 2]
        if len(palabras) >= 2:
            _add(" ".join(palabras), "AND " + " ".join(palabras))
    return consultas[:6]


def analizar_con_comite_ia(contenido_bytes, mime_type, termino, pista_archivo="", inicio=0.0, inv_info=None):
    bloque_filtro = ""
    if ASUNTO_OBJETIVO:
        anio_min = (inv_info or {}).get("anio_inicio", 0)
        bloque_filtro = f"\nFILTRO ESTRICTO: Busca EXCLUSIVAMENTE '{ASUNTO_OBJETIVO}' en '{COFRADIA_OBJETIVO}'." + (f" Descarta si es anterior a {anio_min}." if anio_min else "")
    prompt = PROMPT_ANALISTA_MURCIANO.replace("{termino}", termino).replace("{pista_archivo}", pista_archivo or "").replace("{bloque_filtro_asunto}", bloque_filtro)
    return ia_comite.analizar_documento_multimotor(contenido_bytes, mime_type, prompt, inicio=inicio, max_seg=MAX_SEGUNDOS_TURNO)


def subir_a_drive(contenido_bytes, nombre_archivo, mime_type):
    if not DRIVE_UPLOAD_URL:
        return {}
    try:
        payload = {
            "folderId": DRIVE_FOLDER_ID,
            "fileName": nombre_archivo,
            "mimeType": mime_type,
            "fileBase64": base64.b64encode(contenido_bytes).decode("utf-8"),
        }
        if WEBAPP_SECRET:
            payload["secret"] = WEBAPP_SECRET
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=(8, 22))
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        print(f"   [main L408] {type(e).__name__}: {str(e)[:60]}")
    return {}


def asegurar_pestana_sheet(nombre_pestana: str, cabeceras: list):
    try:
        titulos = [s["properties"]["title"] for s in sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute().get("sheets", [])]
        if nombre_pestana not in titulos:
            sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre_pestana}}}]}).execute()
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{nombre_pestana}'!A1", valueInputOption="RAW", body={"values": [cabeceras]}).execute()
    except Exception as e:
        print(f"   [main L419] {type(e).__name__}: {str(e)[:60]}")


def leer_estado_hemeroteca():
    existentes, bases_existentes, fechas_cofradia, fechas_fuente, utilizados, registrados = set(), set(), set(), set(), set(), set()
    try:
        res = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:H").execute()
        for f in res.get("values", []):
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
    vistos = set()
    try:
        for f in sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A2:A").execute().get("values", []):
            if f and f[0]:
                vistos.add(str(f[0]).strip())
    except Exception as e:
        print(f"   [main L459] {type(e).__name__}: {str(e)[:60]}")
    return vistos


def registrar_en_memoria_bots(clave_doc: str, bot_tag: str, fecha_doc: str, estado: str):
    if not clave_doc:
        return
    try:
        sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A:E", valueInputOption="RAW", body={"values": [[clave_doc, bot_tag, fecha_doc, estado, datetime.now().strftime("%Y-%m-%d %H:%M")]]}).execute()
    except Exception as e:
        print(f"   [main L469] {type(e).__name__}: {str(e)[:60]}")


def leer_cursor_anio(clave_cursor: str, anio_defecto: int):
    asegurar_pestana_sheet(PESTANA_CURSORES, ["Clave_Cursor", "Anio_Actual", "Pagina_Actual", "Ultima_Fecha", "Estado", "Actualizado"])
    try:
        for idx, f in enumerate(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A2:F").execute().get("values", [])):
            if f and str(f[0]).strip() == clave_cursor:
                return {"fila": idx + 2, "anio": int(f[1]) if len(f) > 1 and str(f[1]).strip().isdigit() else anio_defecto, "pagina": max(1, int(f[2])) if len(f) > 2 and str(f[2]).strip().isdigit() else 1, "ultima_fecha": str(f[3]).strip() if len(f) > 3 else ""}
    except Exception as e:
        print(f"   [main L479] {type(e).__name__}: {str(e)[:60]}")
    return {"fila": None, "anio": anio_defecto, "pagina": 1, "ultima_fecha": ""}


def guardar_cursor_anio(clave_cursor: str, cursor_info: dict, anio: int, pagina: int, ultima_fecha: str, estado: str):
    vals = [clave_cursor, anio, max(1, pagina), ultima_fecha or cursor_info.get("ultima_fecha", ""), estado, datetime.now().strftime("%Y-%m-%d %H:%M")]
    try:
        if cursor_info.get("fila"):
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A{cursor_info['fila']}:F{cursor_info['fila']}", valueInputOption="RAW", body={"values": [vals]}).execute()
        else:
            res = sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A:F", valueInputOption="RAW", body={"values": [vals]}).execute()
            rng = ((res.get("updates") or {}).get("updatedRange") or "")
            m_row = re.search(r"!A(\d+):", rng)
            if m_row:
                cursor_info["fila"] = int(m_row.group(1))
    except Exception as e:
        print(f"   [main L495] {type(e).__name__}: {str(e)[:60]}")


def leer_cola_carrusel():
    cola = []
    for idx, f in enumerate(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:D").execute().get("values", [])):
        termino = f[0].strip() if len(f) > 0 and f[0] else ""
        if not termino or (len(f) > 3 and f[3].strip().upper() == "PAUSADO"):
            continue
        cola.append({"fila": idx + 2, "termino": termino, "pagina": max(1, int(f[1])) if len(f) > 1 and str(f[1]).isdigit() else 1, "fecha": f[2].strip() if len(f) > 2 else ""})
    cola.sort(key=lambda x: x["fecha"] if x["fecha"] else "0000-00-00 00:00")
    return cola


def actualizar_termino(fila, pag):
    if fila:
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!B{fila}:C{fila}", valueInputOption="RAW", body={"values": [[max(1, pag), datetime.now().strftime("%Y-%m-%d %H:%M")]]}).execute()


def calcular_nombre(fecha_str, ext, existentes, bases_existentes, pista="", pag=""):
    if (not fecha_str or "desconocid" in fecha_str.lower() or "1900" in fecha_str) and pista:
        m = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
        if m:
            fecha_str = m.group(1)
    try:
        p = fecha_str.split("/")
        d, m_val, y = int(p[0]) or 1, int(p[1]) or 1, (p[2] if int(p[2]) > 1000 else '1900')
        sufijo_pag = f"-pag{pag}" if (pag and str(pag).strip() not in ("1", "0", "")) else ""
        base = f"{d}-{m_val}-{y}{sufijo_pag}.{ext}"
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
    s.headers.update({"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Language": "es-ES,es;q=0.9"})
    return s


def _extraer_pista_html(html_text: str, pos_inicio: int, pos_fin: int) -> str:
    trozo = re.sub(r"<[^>]+>", " ", re.sub(r"<[^>]*$", " ", re.sub(r"^[^<]*>", " ", html_text[pos_inicio:pos_fin])))
    return html.unescape(re.sub(r"\s+", " ", trozo)).strip()[:320]


def _priorizar_candidatos(docs: list[dict]) -> list[dict]:
    return sorted(docs, key=lambda d: (1 if es_falso_positivo_obvio(d.get("pista", "")) else 0, _tupla_fecha(d.get("fecha_pista") or d.get("pista", "")), 0 if tiene_contexto_nazareno(d.get("pista", "")) else 1, 1 if str(d.get("pagina")) == "1" else 0))


def _extraer_docs_archivo_murcia(html_text: str, base_am: str, q_usada: str, mem: set) -> tuple[list[dict], int]:
    matches = list(re.finditer(r'href=["\']([^"\']*viewer\.vm[^"\']*)["\']', html_text, re.I))
    docs, vistos = [], set()
    for i, m in enumerate(matches):
        h = m.group(1).replace("&amp;", "&")
        qs = parse_qs(urlparse(urljoin(base_am + "/", h)).query)
        did, pag = (qs.get("id") or [None])[0], (qs.get("page") or ["1"])[0]
        clave = f"AM:{did}_{pag}"
        if did and did.isdigit() and f"{did}_{pag}" not in vistos and clave not in mem:
            vistos.add(f"{did}_{pag}")
            pista = _extraer_pista_html(html_text, m.end(), matches[i + 1].start() if i + 1 < len(matches) else min(len(html_text), m.end() + 700))
            if es_de_otro_municipio(pista):
                continue
            m_f = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
            docs.append({"clave_doc": clave, "fuente": "Archivo Municipal de Murcia", "id": did, "pagina": pag, "url_high": f"{base_am}/medium.raw?id={did}&page={pag}", "url_img": f"{base_am}/medium.raw?id={did}&page={pag}", "fecha_pista": _normalizar_fecha_str(m_f.group(1)) if m_f else "", "pista": pista, "termino_exitoso": q_usada})
    return docs, len(matches)


def _buscar_web_hemeroteca_moderna(termino: str, anio_min: int, mem: set) -> tuple[list[dict], int]:
    candidatos, vistas, raw_hits = [], set(), 0
    def _add_web(u: str, tit: str):
        nonlocal raw_hits
        url_c = (u or "").split("?")[0].strip()
        low = url_c.lower()
        if not url_c or url_c in vistas or es_de_otro_municipio(f"{url_c} {tit}"):
            return
        if not any(dom in low for dom in ("laopiniondemurcia.es", "laverdad.es", "regmurcia.com", "carmesi.regmurcia.com", "murcia.es")):
            return
        if any(x in low for x in ("/cartagena/", "/lorca/", "/alicante/", "/villena/", "/yecla/", "/jumilla/")):
            return
        vistas.add(url_c)
        raw_hits += 1
        clave = f"WEB:{url_c.rstrip('/').split('/')[-1][:40]}"
        if clave in mem:
            return
        m_f = re.search(r"/(\d{4})/(\d{2})/(\d{2})/", url_c)
        fecha_pista = f"{m_f.group(3)}/{m_f.group(2)}/{m_f.group(1)}" if m_f else ""
        fuente_n = "La Opinión de Murcia" if "laopiniondemurcia" in low else ("La Verdad" if "laverdad.es" in low else "Proyecto Carmesí / RegMurcia")
        candidatos.append({"clave_doc": clave, "fuente": fuente_n, "id": clave, "pagina": "2", "tipo_pagina_resolver": "ARTICULO_WEB", "url_high": url_c, "url_img": url_c, "fecha_pista": fecha_pista, "pista": f"{fuente_n} {fecha_pista} | {tit}", "termino_exitoso": termino})
    if DDGS is not None:
        try:
            for q_w in (f"site:laopiniondemurcia.es {termino} Murcia", f"site:laverdad.es {termino} Murcia", f"site:carmesi.regmurcia.com {termino}"):
                for it in list(DDGS(timeout=12).text(q_w, region="es-es", max_results=5)):
                    _add_web(it.get("href") or it.get("url") or "", it.get("title") or "")
        except Exception as e:
            print(f"   [main L596] {type(e).__name__}: {str(e)[:60]}")
    return candidatos, raw_hits


def _extraer_registros_hispana_sru(xml_text: str, q_usada: str, mem: set) -> tuple[list[dict], int]:
    lote_h, raw_hits = [], 0
    bloques = re.findall(r"<srw:record>([\s\S]*?)</srw:record>", xml_text, re.I) or [xml_text]
    for blk in bloques:
        txt_plano = html.unescape(re.sub(r"<[^>]+>", " ", blk))
        txt_plano = re.sub(r"\s+", " ", txt_plano).strip()[:320]
        if es_de_otro_municipio(txt_plano):
            continue
        m_f = re.search(r"\b(\d{1,2}/\d{1,2}/\d{4}|\d{4})\b", txt_plano)
        fecha_pista = _normalizar_fecha_str(m_f.group(1)) if (m_f and "/" in m_f.group(1)) else (f"01/01/{m_f.group(1)}" if m_f else "")

        for did in dict.fromkeys(re.findall(r"https?://archivo\.murcia\.es/fondos/(?:medium\.raw|viewer\.vm)\?id=([0-9]+)", blk)):
            raw_hits += 1
            if f"HISP:{did}" not in mem:
                lote_h.append({"clave_doc": f"HISP:{did}", "fuente": "Hispana -> Archivo Murcia", "id": did, "pagina": "1", "url_high": f"https://archivo.murcia.es/fondos/medium.raw?id={did}", "url_img": f"https://archivo.murcia.es/fondos/medium.raw?id={did}", "fecha_pista": fecha_pista, "pista": txt_plano or f"Archivo Murcia Hispana ({q_usada})", "termino_exitoso": q_usada})

        for base_mcu, nombre_mcu, pref in (
            ("prensahistorica.mcu.es", "Biblioteca Virtual de Prensa Histórica (BVPH)", "BVPH"),
            ("bvpb.mcu.es", "Biblioteca Virtual Patrimonio Bibliográfico (BVPB)", "BVPB"),
        ):
            for u_mcu in dict.fromkeys(re.findall(rf"https?://{re.escape(base_mcu)}/es/consulta/registro\.do\?id=([0-9]+)", blk)):
                raw_hits += 1
                clave = f"{pref}:{u_mcu}"
                if clave not in mem:
                    url_reg = f"https://{base_mcu}/es/consulta/registro.do?id={u_mcu}"
                    lote_h.append({"clave_doc": clave, "fuente": nombre_mcu, "id": u_mcu, "pagina": "2", "tipo_pagina_resolver": "BVPH_BVPB", "url_high": url_reg, "url_img": url_reg, "fecha_pista": fecha_pista, "pista": txt_plano or f"{nombre_mcu} ({q_usada})", "termino_exitoso": q_usada})
    return lote_h, raw_hits


_AM_CIRCUITO_ABIERTO_HASTA = 0.0
# Caché negativa Archivo Murcia: consultas con 0 resultados no se reintentan en el turno
_AM_CACHE_NEGATIVO: dict[tuple[str, int], float] = {}


_REG_CIRCUITO_HASTA = 0.0
# Caché negativa RegMurcia: consultas sin documentos nuevos no se reintentan en el turno
_REG_CACHE_NEGATIVO: dict[tuple[str, int], float] = {}
_REG_CACHE_NEGATIVA_CLAVE = "main_regmurcia_cache_negativa"
_REG_CACHE_NEGATIVA_PERSIST_TTL_S = 12 * 3600


def _cargar_cache_negativa_regmurcia(svc: object) -> int:
    """Hidrata la caché negativa de RegMurcia desde RAG_Estado (entre runs)."""
    sp_fn = getattr(svc, "spreadsheets", None)
    if not callable(sp_fn):
        return 0
    try:
        values_fn = getattr(sp_fn(), "values", None)
        if not callable(values_fn):
            return 0
        get_fn = getattr(values_fn(), "get", None)
        if not callable(get_fn):
            return 0
        resp: object = get_fn(spreadsheetId=SHEET_ID, range="'RAG_Estado'!A2:C").execute()
        rows: object = resp.get("values", []) if isinstance(resp, dict) else []
    except Exception:
        return 0
    cargadas = 0
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, list) or len(row) < 2 or str(row[0]).strip() != _REG_CACHE_NEGATIVA_CLAVE:
            continue
        try:
            datos: object = json.loads(str(row[1]))
        except Exception:
            return 0
        if not isinstance(datos, list):
            return 0
        ahora = time.time()
        for item in datos:
            if not isinstance(item, list) or len(item) < 3:
                continue
            try:
                q = str(item[0])
                off = int(str(item[1]))
                exp = float(str(item[2]))
            except (TypeError, ValueError):
                continue
            if exp > ahora:
                _REG_CACHE_NEGATIVO[(q, off)] = exp
                cargadas += 1
        break
    return cargadas


def _guardar_cache_negativa_regmurcia(svc: object) -> None:
    """Guarda en RAG_Estado las consultas RegMurcia sin documentos nuevos (TTL 12 h, máx. 200)."""
    sp_fn = getattr(svc, "spreadsheets", None)
    if not callable(sp_fn):
        return
    ahora = time.time()
    datos = [
        [q, off, int(exp)]
        for (q, off), exp in sorted(_REG_CACHE_NEGATIVO.items(), key=lambda it: it[1], reverse=True)
        if exp > ahora
    ][:200]
    if not datos:
        return
    try:
        values_fn = getattr(sp_fn(), "values", None)
        if not callable(values_fn):
            return
        v_api = values_fn()
        get_fn = getattr(v_api, "get", None)
        if not callable(get_fn):
            return
        resp: object = get_fn(spreadsheetId=SHEET_ID, range="'RAG_Estado'!A2:C").execute()
        rows: object = resp.get("values", []) if isinstance(resp, dict) else []
        fila = None
        for idx, row in enumerate(rows if isinstance(rows, list) else [], start=2):
            if isinstance(row, list) and row and str(row[0]).strip() == _REG_CACHE_NEGATIVA_CLAVE:
                fila = idx
                break
        cuerpo = {
            "values": [
                [
                    _REG_CACHE_NEGATIVA_CLAVE,
                    json.dumps(datos, ensure_ascii=False),
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                ]
            ]
        }
        if fila is not None:
            update_fn = getattr(v_api, "update", None)
            if callable(update_fn):
                update_fn(
                    spreadsheetId=SHEET_ID,
                    range=f"'RAG_Estado'!A{fila}:C{fila}",
                    valueInputOption="RAW",
                    body=cuerpo,
                ).execute()
        else:
            append_fn = getattr(v_api, "append", None)
            if callable(append_fn):
                append_fn(
                    spreadsheetId=SHEET_ID,
                    range="'RAG_Estado'!A:C",
                    valueInputOption="RAW",
                    body=cuerpo,
                ).execute()
    except Exception as e:
        print(f"   [main] No se pudo guardar la caché negativa RegMurcia: {type(e).__name__}: {str(e)[:80]}")


_HISPANA_CIRCUITO_HASTA = 0.0


def buscar_paginas_con_sinonimos_murcianos(termino, pagina, inicio, anio_min=0, memoria_vistos=None):
    global _AM_CIRCUITO_ABIERTO_HASTA, _AM_CACHE_NEGATIVO, _REG_CIRCUITO_HASTA, _REG_CACHE_NEGATIVO, _HISPANA_CIRCUITO_HASTA, _HISPANA_BACKOFF_FACTOR
    offset, mem = (pagina - 1) * 10, (memoria_vistos or set())
    consultas = construir_consultas_pandora(termino)
    s, hubo_error_red, todos_docs, claves_acum, raw_hits_total = _crear_sesion_cffi(), False, [], set(), 0

    def _agregar_lote(lote: list[dict]):
        for d in lote:
            cd = d.get("clave_doc", "")
            if cd and cd in claves_acum:
                continue
            if cd:
                claves_acum.add(cd)
            todos_docs.append(d)

    base_am = "https://archivo.murcia.es/fondos"
    if time.time() < _AM_CIRCUITO_ABIERTO_HASTA:
        print("   [Archivo Murcia] Omitido: circuito abierto tras bloqueo HTTP (403/429)")
    else:
        try:
            _metrica_fuente("Archivo Murcia", "peticiones")
            r_idx = s.get(f"{base_am}/index.vm?view=hemeroteca&lang=es", timeout=10)
            if r_idx.status_code in (401, 403, 429, 451) or r_idx.status_code >= 500:
                _metrica_fuente("Archivo Murcia", "bloqueos")
                _AM_CIRCUITO_ABIERTO_HASTA = time.time() + 3600
                print(f"   [Archivo Murcia] Circuito abierto 60 min: portada HTTP {r_idx.status_code}")
            else:
                _metrica_fuente("Archivo Murcia", "ok")
                for q, desc in consultas[:4]:
                    if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                        break
                    # Caché negativa Archivo Murcia: consulta con 0 resultados no se reintenta en el turno
                    clave_am_cache = (q, offset)
                    if clave_am_cache in _AM_CACHE_NEGATIVO and time.time() < _AM_CACHE_NEGATIVO[clave_am_cache]:
                        print(f"   [Archivo Murcia] ({q}) -> caché negativa (0 resultados, expira en {int(_AM_CACHE_NEGATIVO[clave_am_cache] - time.time())}s)")
                        continue
                    _metrica_fuente("Archivo Murcia", "peticiones")
                    r = s.get(f"{base_am}/results.vm?o=AND&w={quote(q)}&f=text&l=15&t=%2Bcreation&g=pages&s={offset}&c=1&lang=es&view=hemeroteca", timeout=12)
                    if r.status_code in (401, 403, 429, 451):
                        _metrica_fuente("Archivo Murcia", "bloqueos")
                        _AM_CIRCUITO_ABIERTO_HASTA = time.time() + 3600
                        print(f"   [Archivo Murcia] Circuito abierto 60 min: resultados HTTP {r.status_code}")
                        break
                    if r.status_code == 200:
                        _metrica_fuente("Archivo Murcia", "ok")
                    else:
                        _metrica_fuente("Archivo Murcia", "errores")
                    docs, raw_am = _extraer_docs_archivo_murcia(r.text, base_am, q, mem) if r.status_code == 200 else ([], 0)
                    raw_hits_total += raw_am
                    print(f"   [Archivo Murcia] ({desc}) -> HTTP {r.status_code} | {len(docs)} nuevas (brutos={raw_am})")
                    if len(docs) == 0:
                        # Caché negativa: 0 resultados -> no reintentar hasta expirar backoff
                        _AM_CACHE_NEGATIVO[clave_am_cache] = time.time() + 300
                    _agregar_lote(docs)
                    if len(todos_docs) >= 6:
                        break
                if _AM_CIRCUITO_ABIERTO_HASTA <= time.time() and len(todos_docs) < 4 and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
                    for q, _ in consultas[:2]:
                        _metrica_fuente("Archivo Murcia", "peticiones")
                        r_all = s.get(f"{base_am}/results.vm?o=AND&w={quote(q)}&f=text&l=15&t=%2Bcreation&g=pages&s={offset}&lang=es", timeout=12)
                        if r_all.status_code in (401, 403, 429, 451):
                            _metrica_fuente("Archivo Murcia", "bloqueos")
                            _AM_CIRCUITO_ABIERTO_HASTA = time.time() + 3600
                            break
                        if r_all.status_code == 200:
                            _metrica_fuente("Archivo Murcia", "ok")
                        else:
                            _metrica_fuente("Archivo Murcia", "errores")
                        if r_all.status_code == 200:
                            d_all, raw_all = _extraer_docs_archivo_murcia(r_all.text, base_am, q, mem)
                            raw_hits_total += raw_all
                            _agregar_lote(d_all)
        except Exception:
            hubo_error_red = True

    base_reg = "http://hemeroteca.regmurcia.com"
    try:
        if time.time() < _REG_CIRCUITO_HASTA:
            print("   [RegMurcia] Omitido: circuito abierto tras bloqueo HTTP (403/429)")
        else:
            _metrica_fuente("RegMurcia", "peticiones")
            r_reg_idx = s.get(f"{base_reg}/index.vm?lang=es", timeout=10)
            if r_reg_idx.status_code == 200:
                _metrica_fuente("RegMurcia", "ok")
            elif r_reg_idx.status_code in (401, 403, 429, 451) or r_reg_idx.status_code >= 500:
                _metrica_fuente("RegMurcia", "bloqueos")
                _REG_CIRCUITO_HASTA = time.time() + 3600
                print(f"   [RegMurcia] Circuito abierto 60 min: índice HTTP {r_reg_idx.status_code}")
            else:
                _metrica_fuente("RegMurcia", "errores")
        for q_reg, _ in consultas[:3]:
            if time.time() < _REG_CIRCUITO_HASTA:
                break
            if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            q = q_reg.replace('"', '').strip() or q_reg
            # Caché negativa RegMurcia: consulta con 0 resultados no se reintenta en el turno
            clave_reg_cache = (q, offset)
            if clave_reg_cache in _REG_CACHE_NEGATIVO and time.time() < _REG_CACHE_NEGATIVO[clave_reg_cache]:
                print(f"   [RegMurcia] ({q}) -> caché negativa (sin documentos nuevos, expira en {int(_REG_CACHE_NEGATIVO[clave_reg_cache] - time.time())}s)")
                continue
            _metrica_fuente("RegMurcia", "peticiones")
            r = s.get(f"{base_reg}/results.vm?o=AND&w={quote(q)}&f=text&t=%2Bcreation&g=pages&view=hemeroteca&l=15&s={offset}&lang=es", timeout=12)
            if r.status_code == 200:
                _metrica_fuente("RegMurcia", "ok")
                matches = list(re.finditer(r'href=["\']([^"\']*(?:page|issue)\.vm[^"\']*)["\']', r.text, re.I))
                raw_hits_total += len(matches)
                if len(matches) == 0:
                    # Caché negativa: 0 resultados -> no reintentar hasta expirar backoff
                    _REG_CACHE_NEGATIVO[clave_reg_cache] = time.time() + 300
                vistos, lote_rm = set(), []
                for idx, m in enumerate(matches[:12]):
                    full = urljoin(base_reg + "/", m.group(1).replace("&amp;", "&"))
                    qs = parse_qs(urlparse(full).query)
                    did = (qs.get("id") or [None])[0]
                    if not did or not did.isdigit() or did in vistos:
                        continue
                    vistos.add(did)
                    pista = _extraer_pista_html(r.text, m.end(), matches[idx + 1].start() if idx + 1 < len(matches) else min(len(r.text), m.end() + 500))
                    if es_de_otro_municipio(pista):
                        continue
                    m_f = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
                    pag = (qs.get("page") or ["2"])[0]
                    clave = f"RM:{did}_{'OCR' if 'page.vm' in full else pag}"
                    if clave in mem:
                        continue
                    lote_rm.append({"clave_doc": clave, "fuente": "Hemeroteca RegMurcia", "id": did, "pagina": pag, "url_high": f"{base_reg}/high.raw?id={did}" if "page.vm" in full else f"{base_reg}/high.raw?id={did}&page={pag}", "url_img": f"{base_reg}/medium.raw?id={did}" if "page.vm" in full else f"{base_reg}/medium.raw?id={did}&page={pag}", "fecha_pista": _normalizar_fecha_str(m_f.group(1)) if m_f else "", "pista": pista, "termino_exitoso": q})
                _agregar_lote(lote_rm)
                if lote_rm:
                    break
                if len(matches) > 0:
                    # Resultados ya vistos o filtrados: no repetir la consulta en 5 min
                    _REG_CACHE_NEGATIVO[clave_reg_cache] = time.time() + 300
                    print(f"   [RegMurcia] ({q}) -> 0 documentos nuevos; caché negativa 300s")
            elif r.status_code in (401, 403, 429, 451):
                _metrica_fuente("RegMurcia", "bloqueos")
                _REG_CIRCUITO_HASTA = time.time() + 3600
                print(f"   [RegMurcia] Circuito abierto 60 min: resultados HTTP {r.status_code}")
                break
            else:
                _metrica_fuente("RegMurcia", "errores")
    except Exception:
        hubo_error_red = True

    if (anio_min >= 1980 or ASUNTO_OBJETIVO) and pagina == 1 and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        _metrica_fuente("Web", "peticiones")
        lote_w, raw_w = _buscar_web_hemeroteca_moderna(termino, anio_min, mem)
        _metrica_fuente("Web", "ok" if lote_w or raw_w else "errores")
        raw_hits_total += raw_w
        _agregar_lote(lote_w)

    # --- NUEVO: Búsqueda en Europeana (API cultural oficial) ---
    if (anio_min >= 1980 or ASUNTO_OBJETIVO) and pagina == 1 and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        _metrica_api("europeana", "peticiones")
        try:
            lote_eu = _buscar_en_europeana(termino, max_resultados=10)
            if lote_eu:
                _metrica_api("europeana", "ok")
                _metrica_api("europeana", "resultados", len(lote_eu))
                print(f"   [Europeana] {len(lote_eu)} resultados para '{termino}'")
                _agregar_lote(lote_eu)
                raw_hits_total += len(lote_eu)
            else:
                _metrica_api("europeana", "ok")
                print(f"   [Europeana] 0 resultados para '{termino}'")
        except Exception as e:
            _metrica_api("europeana", "errores")
            print(f"   [Europeana] Error: {type(e).__name__}: {str(e)[:60]}")

    for q, _ in consultas[:2]:
        if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break
        if time.time() < _HISPANA_CIRCUITO_HASTA:
            print("   [Hispana/BVPH/BVPB] Omitido: circuito abierto tras HTTP 429/5xx")
            continue
        q_sru = q if q.startswith('"') else f'"{q}"'
        query_cql = f'Murcia AND {q_sru} NOT Cartagena NOT Villena NOT Lorca NOT Alicante NOT Orihuela'
        # Caché negativa: si la consulta ya devolvió 0 resultados recientemente, no reintentar
        clave_cache = (query_cql, offset)
        if clave_cache in _HISPANA_CACHE_NEGATIVO and time.time() < _HISPANA_CACHE_NEGATIVO[clave_cache]:
            print(f"   [Hispana/BVPH/BVPB] ({q}) -> caché negativa (0 resultados, expira en {int(_HISPANA_CACHE_NEGATIVO[clave_cache] - time.time())}s)")
            continue
        if clave_cache in _HISPANA_CACHE:
            lote_h, raw_h = _HISPANA_CACHE[clave_cache]
            raw_hits_total += raw_h
            if lote_h:
                print(f"   [Hispana/BVPH/BVPB] ({q}) -> caché {len(lote_h)} registros")
            _agregar_lote(lote_h)
            continue
        _metrica_fuente("Hispana/BVPH/BVPB", "peticiones")
        try:
            r = s.get("https://hispana.mcu.es/es/sru/sru.do", params={"version": "1.1", "operation": "searchRetrieve", "query": query_cql, "startRecord": offset + 1, "maximumRecords": 12}, timeout=12)
            if r.status_code == 200:
                _metrica_fuente("Hispana/BVPH/BVPB", "ok")
                lote_h, raw_h = _extraer_registros_hispana_sru(r.text, q, mem)
                _HISPANA_CACHE[clave_cache] = (lote_h, raw_h)
                raw_hits_total += raw_h
                print(f"   [Hispana/BVPH/BVPB] ({q}) -> {len(lote_h)} registros válidos")
                _agregar_lote(lote_h)
                if not lote_h:
                    # Caché negativa: 0 resultados -> no reintentar hasta expirar backoff
                    ttl = 300 * (_HISPANA_BACKOFF_FACTOR + 1)
                    _HISPANA_CACHE_NEGATIVO[clave_cache] = time.time() + ttl
                    print(f"   [Hispana/BVPH/BVPB] ({q}) -> 0 resultados, caché negativa {int(ttl)}s")
            elif r.status_code in (429, 500, 502, 503, 504):
                _metrica_fuente("Hispana/BVPH/BVPB", "bloqueos")
                # Backoff exponencial: cooldown crece con cada 429
                _HISPANA_BACKOFF_FACTOR = min(_HISPANA_BACKOFF_FACTOR * 2, 8.0)
                cooldown = 60 * _HISPANA_BACKOFF_FACTOR
                _HISPANA_CIRCUITO_HASTA = time.time() + cooldown
                print(f"   [Hispana/BVPH/BVPB] HTTP {r.status_code}; backoff {int(cooldown)}s.")
            else:
                _metrica_fuente("Hispana/BVPH/BVPB", "errores")
                print(f"   [Hispana/BVPH/BVPB] HTTP {r.status_code}")
        except Exception as e:
            _metrica_fuente("Hispana/BVPH/BVPB", "errores")
            print(f"   [main L717] {type(e).__name__}: {str(e)[:60]}")

    return _priorizar_candidatos(todos_docs), hubo_error_red, raw_hits_total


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


def _render_articulo_web_archivo(cabecera: str, fecha_art: str, url_real: str, tit: str, cuerpo: str):
    if pymupdf is not None:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_textbox(pymupdf.Rect(42, 38, 553, 88), f"{cabecera.upper()}  •  {fecha_art or 'ARCHIVO DIGITAL'}\nFuente: {url_real}", fontsize=10, fontname="hebo", color=(0.42, 0.11, 0.10))
        page.draw_line((42, 86), (553, 86), color=(0.42, 0.11, 0.10), width=1.2)
        page.insert_textbox(pymupdf.Rect(42, 96, 553, 175), tit, fontsize=15, fontname="hebo", color=(0.12, 0.12, 0.12))
        page.insert_textbox(pymupdf.Rect(42, 182, 553, 800), cuerpo[:4800], fontsize=10.5, fontname="helv", color=(0.15, 0.15, 0.15))
        return doc.tobytes(), "pdf", "application/pdf"
    return None, None, None


def _resolver_y_descargar_bvph_bvpb(s, url_reg: str):
    try:
        r = s.get(url_reg, timeout=15)
        if r.status_code != 200:
            return None, None, None
        if es_de_otro_municipio(r.text[:4000]):
            return None, None, "DESCARTADO_OCR"
        m_pdf = re.search(r'href=["\']([^"\']*\.pdf[^"\']*)["\']', r.text, re.I)
        if m_pdf:
            u_pdf = urljoin(url_reg, html.unescape(m_pdf.group(1)))
            rp = s.get(u_pdf, timeout=22)
            if rp.status_code == 200 and rp.content.startswith(b"%PDF") and len(rp.content) < 16_000_000:
                return rp.content, "pdf", "application/pdf"
        m_grp = re.search(r'href=["\']([^"\']*catalogo_imagenes/grupo\.do\?[^"\']+)["\']', r.text, re.I)
        if m_grp:
            rg = s.get(urljoin(url_reg, html.unescape(m_grp.group(1))), timeout=15)
            if rg.status_code == 200:
                m_img = re.search(r'(?:src|href)=["\']([^"\']*(?:imagen\.do|archivo)[^"\']+)["\']', rg.text, re.I)
                if m_img:
                    ri = s.get(urljoin(url_reg, html.unescape(m_img.group(1))), timeout=18)
                    if ri.status_code == 200 and ri.content.startswith(b"\xff\xd8\xff") and len(ri.content) > 4000:
                        return _optimizar_imagen_para_ia(ri.content), "jpg", "image/jpeg"
                    if ri.status_code == 200 and ri.content.startswith(b"%PDF"):
                        return ri.content, "pdf", "application/pdf"
    except Exception as e:
        print(f"   [main L772] {type(e).__name__}: {str(e)[:60]}")
    return None, None, None


def descargar_facsimil(doc):
    s = _crear_sesion_cffi()
    if doc.get("tipo_pagina_resolver") == "BVPH_BVPB":
        return _resolver_y_descargar_bvph_bvpb(s, doc["url_high"])

    if doc.get("tipo_pagina_resolver") == "ARTICULO_WEB":
        try:
            r = s.get(doc["url_high"], timeout=14)
            if r.status_code != 200 or len(r.text) < 500:
                return None, None, None
            soup = BeautifulSoup(r.text, "html.parser") if BeautifulSoup else None
            tit = (soup.find("h1").get_text(" ", strip=True) if soup and soup.find("h1") else doc["fuente"])
            cuerpo = (trafilatura.extract(r.text, include_comments=False, include_tables=False) or "") if trafilatura else ""
            if len(cuerpo) < 150 and soup:
                cuerpo = "\n\n".join(p.get_text(" ", strip=True) for p in (soup.find("article") or soup).find_all("p") if len(p.get_text(strip=True)) > 35)
            if len(cuerpo) < 180 or es_de_otro_municipio(f"{tit} {cuerpo[:500]}"):
                return None, None, "DESCARTADO_OCR"
            doc["pista"] = f"{doc['fuente']} {doc.get('fecha_pista','')} | {tit}"
            return _render_articulo_web_archivo(doc["fuente"], doc.get("fecha_pista", ""), str(getattr(r, "url", doc["url_high"])), tit, cuerpo)
        except Exception:
            return None, None, None

    urls = [doc["url_high"]] if doc["url_high"] == doc["url_img"] else [doc["url_high"], doc["url_img"]]
    s.headers.update({"Accept": "image/*,application/pdf"})
    for url in urls:
        try:
            r = s.get(url, timeout=14)
            if r.status_code == 200 and 3000 < len(r.content) < 15_000_000:
                if r.content.startswith(b"\xff\xd8\xff"):
                    return _optimizar_imagen_para_ia(r.content), "jpg", "image/jpeg"
                if r.content.startswith(b"%PDF"):
                    # Nivel B: intentar extraer texto con docling si es PDF escaneado
                    contenido_pdf = r.content
                    texto_extraido = _extraer_texto_documento(contenido_pdf, "application/pdf", doc.get("origen_id", "documento.pdf"))
                    if texto_extraido:
                        # Devolver el texto extraído como contenido para el análisis de IA
                        return texto_extraido.encode("utf-8"), "txt", "text/plain"
                    return r.content, "pdf", "application/pdf"
        except Exception as e:
            print(f"   [main L809] {type(e).__name__}: {str(e)[:60]}")
    return None, None, None


def _parse_valoracion(val):
    m = re.search(r"\d+", str(val))
    return max(1, min(10, int(m.group()))) if m else 5


def _es_relevante(datos_ia: dict) -> bool:
    val = datos_ia.get("es_relevante", True)
    return val if isinstance(val, bool) else str(val).strip().lower() in {"true", "1", "si", "sí"}


def main():
    inicio = time.time()
    existentes, bases_existentes, fechas_cofradia, fechas_fuente, utilizados, registrados = leer_estado_hemeroteca()
    memoria_vistos = leer_memoria_bots()
    cola = leer_cola_carrusel()
    if _cargar_cache_negativa_regmurcia(sheets_svc):
        print(f"   [RegMurcia] Caché negativa persistente cargada ({len(_REG_CACHE_NEGATIVO)} consultas).")

    modo_demanda = bool(COFRADIA_OBJETIVO) and (
        bool(ASUNTO_OBJETIVO) or _limpiar_str(COFRADIA_OBJETIVO) not in ("semana santa de murcia", "semana santa murcia", "general")
    )
    cof_key = _clave_cofradia(COFRADIA_OBJETIVO) if modo_demanda else ""
    inv_info = investigar_contexto_asunto_previo(COFRADIA_OBJETIVO, ASUNTO_OBJETIVO) if (modo_demanda and ASUNTO_OBJETIVO) else {"anio_inicio": ANIO_INICIO_HISTORICO, "escultor": "", "terminos": [], "resumen_contexto": ""}
    anio_inicio_acotado = inv_info["anio_inicio"] if (modo_demanda and ASUNTO_OBJETIVO) else ANIO_INICIO_HISTORICO
    _, slug_asunto = _extraer_consultas_asunto(ASUNTO_OBJETIVO, cof_key, inv_info) if ASUNTO_OBJETIVO else ([], "")
    cursor_prefix = f"MAIN|{cof_key}|{slug_asunto}" if slug_asunto else f"MAIN|{cof_key}"

    if modo_demanda:
        cola = construir_tareas_cofradia_objetivo(cola, COFRADIA_OBJETIVO, ASUNTO_OBJETIVO, inv_info)
    if not cola:
        return

    _METRICAS_FUENTES.clear()
    guardados, consultas_ia = 0, 0
    descartes: dict[str, int] = {}

    def _descarte(motivo: str) -> None:
        descartes[motivo] = descartes.get(motivo, 0) + 1

    for tarea in cola:
        if guardados >= MAX_DESCARGAS_TURNO or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break
        termino = tarea["termino"]
        fila = tarea["fila"]
        cursor_key = f"{cursor_prefix}|{_slug_cursor(termino)}"
        cursor_info = leer_cursor_anio(cursor_key, anio_inicio_acotado) if modo_demanda else None
        pagina = cursor_info["pagina"] if cursor_info else tarea["pagina"]
        ultima_fecha_procesada = cursor_info["ultima_fecha"] if cursor_info else ""

        print(f"\n[PROBANDO TURNO MURCIA CAPITAL] '{termino}' | Pág: {pagina} | Modo: {'DEMANDA' if modo_demanda else 'CARRUSEL_AUTO'}")
        documentos, _, raw_hits = buscar_paginas_con_sinonimos_murcianos(termino, pagina, inicio, anio_min=anio_inicio_acotado if modo_demanda else 0, memoria_vistos=memoria_vistos)
        if not documentos:
            if modo_demanda:
                if raw_hits > 0 and pagina < MAX_PAGINAS_DEMANDA:
                    guardar_cursor_anio(cursor_key, cursor_info, ANIO_INICIO_HISTORICO, pagina + 1, ultima_fecha_procesada, "AVANZANDO_VISTOS")
                else:
                    guardar_cursor_anio(cursor_key, cursor_info, ANIO_INICIO_HISTORICO, 1, ultima_fecha_procesada, "COMPLETADO")
            else:
                pag_sig = (pagina + 1) if (raw_hits > 0 and pagina < MAX_PAGINAS_DEMANDA) else 1
                actualizar_termino(fila, pag_sig)
            continue

        for doc in documentos[:12]:
            if guardados >= MAX_DESCARGAS_TURNO or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            clave_doc = doc.get("clave_doc", "")
            fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
            fuente_doc_limpia = _limpiar_str(doc.get("fuente", ""))

            if clave_doc and clave_doc in memoria_vistos:
                _descarte("memoria")
                continue
            if modo_demanda and cof_key not in ("", "otros") and fecha_pista and (fecha_pista, fuente_doc_limpia, cof_key) in utilizados:
                print(f"   🛑 OMITIDO: {doc['fuente']} del {fecha_pista} para '{cof_key}' ya fue UTILIZADO.")
                _descarte("ya_utilizado")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                continue

            pista = doc.get("pista", "")
            if es_falso_positivo_obvio(pista):
                _descarte("falso_positivo")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "MAIN", fecha_pista, "DESCARTADO_PISTA")
                continue

            contenido, ext, mime = descargar_facsimil(doc)
            if mime == "DESCARTADO_OCR":
                _descarte("descartado_municipio")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "MAIN", fecha_pista, "DESCARTADO_MUNICIPIO")
                continue
            if not contenido:
                _descarte("descarga_fallida")
                continue

            datos_ia = analizar_con_comite_ia(contenido, mime, termino, doc.get("pista", pista), inicio=inicio, inv_info=inv_info)
            consultas_ia += 1
            if not datos_ia:
                _descarte("sin_ia")
                print("   ⚠️ Sin respuesta válida de IA; se reintentará en otra ocasión (no bloqueado en Memoria_Bots).")
                continue
            if not _es_relevante(datos_ia):
                _descarte("no_relevante")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "MAIN", fecha_pista, "DESCARTADO_IA")
                continue

            fecha_doc = datos_ia.get("fecha_publicacion") or doc.get("fecha_pista") or "01/01/1900"
            fecha_norm = _normalizar_fecha_str(fecha_doc) or fecha_pista
            periodico = datos_ia.get("periodico", doc["fuente"])
            per_limpio = _limpiar_str(periodico)

            analisis_lista = datos_ia.get("analisis", [])
            filas_a_guardar = []
            for it in analisis_lista:
                cof_nom = it.get("cofradia", "General")
                cof_k = _clave_cofradia(cof_nom)
                if (fecha_norm, per_limpio, cof_k) in utilizados or (cof_k != "otros" and (fecha_norm, cof_k) in utilizados):
                    print(f"   🛑 OMITIDO: {periodico} ({fecha_doc}) para {cof_nom} ya fue UTILIZADO previamente.")
                    continue
                if (fecha_norm, per_limpio, cof_k) in registrados:
                    print(f"   🛑 OMITIDO: Ya existe en Hemeroteca {periodico} ({fecha_doc}) para {cof_nom}.")
                    continue
                filas_a_guardar.append(it)

            if not filas_a_guardar:
                _descarte("ya_registrado")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "MAIN", fecha_norm, "DESCARTADO_YA_REGISTRADO")
                continue

            nombre_def = calcular_nombre(fecha_doc, ext, existentes, bases_existentes, pista, doc.get("pagina", ""))

            up_res = subir_a_drive(contenido, nombre_def, mime) or {}
            drive_url = up_res.get("url") or (f"https://drive.google.com/file/d/{up_res['id']}/view" if up_res.get("id") else "")
            fecha_hora_hoy = datetime.now().strftime("%d/%m/%Y %H:%M")

            filas = []
            for it in filas_a_guardar:
                cof_res = it.get("cofradia", "General")
                cof_k = _clave_cofradia(cof_res)
                filas.append([nombre_def, fecha_doc, periodico, cof_res, it.get("resumen", ""), it.get("anecdota", ""), _parse_valoracion(it.get("valoracion", 5)), "SIN USAR", f"BOT ({fecha_hora_hoy})", drive_url])
                registrados.add((fecha_norm, per_limpio, cof_k))

            if filas:
                sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A:J", valueInputOption="RAW", body={"values": filas}).execute()

            existentes.add(nombre_def)
            bases_existentes.add(re.sub(r"^\d+-", "", nombre_def).lower())
            if clave_doc:
                memoria_vistos.add(clave_doc)
                registrar_en_memoria_bots(clave_doc, "MAIN", fecha_norm, "GUARDADO")
            if fecha_norm:
                ultima_fecha_procesada = fecha_norm
            guardados += 1
            _descarte("guardado")
            print(f"   -> [GUARDADO {guardados}/{MAX_DESCARGAS_TURNO}] {nombre_def} ({periodico})")

        if modo_demanda:
            guardar_cursor_anio(cursor_key, cursor_info, ANIO_INICIO_HISTORICO, pagina + 1, ultima_fecha_procesada, "ACTIVO")
        else:
            actualizar_termino(fila, pagina + 1)

    print(f"\n[FIN] Guardados Murcia Capital: {guardados}")
    _publicar_resumen({
        "proceso": "bot_correlativas_diario",
        "guardados": guardados,
        "consultas_ia": consultas_ia,
        "segundos": int(time.time() - inicio),
        "fuentes": _METRICAS_FUENTES,
        "apis": _METRICAS_APIS,
        "descartes": descartes,
    })
    _guardar_cache_negativa_regmurcia(sheets_svc)


if __name__ == "__main__":
    main()