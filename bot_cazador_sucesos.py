import base64
import difflib
import html
import io
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime
from urllib.parse import parse_qs, quote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from PIL import Image, ImageOps

import ia_comite
import herramientas_respaldo
from herramientas_respaldo import ocr_rapidocr_imagen

try:
    import pymupdf
except Exception:
    pymupdf = None

try:
    import pytesseract
except Exception:
    pytesseract = None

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

# Nivel B: docling para OCR/HTR de PDFs escaneados sin texto embebido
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
    if not s or "os.environ" in sl or "${{" in sl or "github.event" in sl or sl in ("none", "null", "auto"):
        return ""
    return s


RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
TEMA_LIBRE = _sanear_env_input(os.environ.get("TEMA_CAZADOR", ""))

PESTANA_DATOS = "Hemeroteca"
PESTANA_MEMORIA = "Memoria_Bots"
PESTANA_CURSORES = "Cursor_Anos_Bots"

MAX_GUARDADOS_TURNO = 4
MAX_CONSULTAS_IA = 12
MAX_IA_POR_QUERY = 6
MAX_CANDS_RECORRER = 20
MAX_FALLOS_IA_SEGUIDOS = 3
MAX_SEGUNDOS_TURNO = 300
MAX_PAGINAS_CURSOR = 25

MISIONES_CAZA = [
    ("accidentes_pasos", [
        "caida trono murcia",
        "caida paso murcia",
        "volco trono murcia",
        "veronica cayo murcia",
        "flagelacion accidente murcia",
        "huerto palmera murcia",
        "rotura trono murcia",
        "ala angel murcia",
        "paso desplomo murcia",
        "trono suelo murcia",
    ]),
    ("revueltas_guardia", [
        "guardia civil procesion murcia",
        "suspendida procesion murcia",
        "pasos acera murcia",
        "tumulto procesion murcia",
        "protesta procesion murcia",
        "parroco suspendio procesion murcia",
        "altercado procesion murcia",
        "incidente procesion murcia",
    ]),
    ("emocion_enfermos", [
        "dolorosa enfermo murcia",
        "virgen cama murcia",
        "cabo andas enfermo murcia",
        "saetas carcel murcia",
        "colera procesion murcia",
        "rogativa epidemia murcia",
        "promesa virgen procesion murcia",
        "homenaje nazareno murcia",
    ]),
    ("esquelas_cofrades", [
        "cabo andas fallecio murcia",
        "estante esquela murcia",
        "mayordomo esquela murcia",
        "esquela cofradia murcia",
        "sepelio nazareno murcia",
        "fallecio estante murcia",
    ]),
    ("curiosidades_costumbres", [
        "lluvia suspendio procesion murcia",
        "vendaval procesion murcia",
        "multa procesion murcia",
        "pleito cofradia murcia",
        "robo imagen iglesia murcia",
        "apagon procesion murcia",
        "riada procesion murcia",
        "insolito semana santa murcia",
    ]),
]

OTROS_MUNICIPIOS = {
    "cartagena", "lorca", "villena", "alicante", "orihuela", "elche", "albacete",
    "cieza", "jumilla", "yecla", "totana", "caravaca", "cehegin", "mula", "bullas",
    "alcantarilla", "molina de segura", "aguilas", "fortuna", "marrajos",
    "californios", "paso azul", "paso blanco",
}

MARCADORES_MURCIA = {
    "ciudad de murcia", "murcia capital", "san nicolas", "san antolin", "san andres",
    "san bartolome", "san esteban", "san lorenzo", "santa eulalia", "santa catalina",
    "el carmen", "san juan de dios", "capuchinos", "iglesia de jesus", "museo salzillo",
    "los coloraos", "los salzillos", "procesiones de murcia", "semana santa de murcia",
}

STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con", "un", "una", "or", "and"}

_RX_CARM_FILE_NOISE = re.compile(r"^(?:FOT_NEG|FOT_POS|NEG[-_]|POS[-_]|FN[-_]|AFM\d)", re.I)
_RX_CARM_TEXT_NOISE = re.compile(
    r"\b(?:negativo|post\s*mortem|retrato\s+familiar|retrato\s+de|fotograf[ií]a\s+familiar|"
    r"mobiliario|estudio\s+fotogr|tarjeta\s+de\s+visita|vivienda|sal[oó]n)\b",
    re.I,
)

_RX_PROCESION = re.compile(
    r"\b(?:semana\s+santa|procesion\w*|cofrad\w*|archicofrad\w*|hermandad\w*|nazaren\w*|"
    r"estante\w*|cabo\s+de\s+andas|mayordom\w*|trono\w*|paso\w*|salzill\w*|colorao\w*|"
    r"dolorosa|veronica|flagelacion|oracion\s+en\s+el\s+huerto|sepulcro|servitas|"
    r"misericordia|resucitado|amparo|esperanza|perdon|rescate|refugio|silencio|yacente|"
    r"soledad|angustias|caridad|capuchin\w*|san\s+nicolas|san\s+antolin|san\s+bartolome|"
    r"san\s+esteban|san\s+juan\s+de\s+dios|capuz|capuces|enaguas|cingul\w*|burlas?|"
    r"virgen|cristo|imagen(?:es)?)\b",
    re.I,
)

_PATRONES_SUCESO_PESO = (
    (re.compile(r"\b(?:volc\w*|vuelc\w*|desplom\w*|precipit\w*|derrib\w*)", re.I), 24),
    (re.compile(r"\b(?:caid\w*|cayo|cayeron|se\s+cayo|al\s+suelo|por\s+el\s+suelo)", re.I), 20),
    (re.compile(r"\b(?:accident\w*|choqu\w*|choc\w*|embist\w*|estrell\w*|atropell\w*)", re.I), 22),
    (re.compile(r"\b(?:rotur\w*|rompi\w*|roto|rota|quebr\w*|fractur\w*|desprend\w*|destroz\w*|desperfect\w*)", re.I), 22),
    (re.compile(r"\b(?:palmera|ala\s+de[l]?\s+angel|alas\s+de[l]?\s+angel)", re.I), 26),
    (re.compile(r"\b(?:incendi\w*|ardi\w*|llamas?|fuego)", re.I), 22),
    (re.compile(r"\b(?:herid\w*|contusion\w*|aplast\w*|panic\w*|desmay\w*|alarma\w*)", re.I), 18),
    (re.compile(r"\b(?:guardia\s+civil|polici\w*|sereno\w*|alguacil\w*|detenid\w*)", re.I), 22),
    (re.compile(r"\b(?:motin\w*|revuelt\w*|tumult\w*|alborot\w*|altercad\w*|escandal\w*|protest\w*|boicot\w*|ri[n]a\w*|pelea\w*)", re.I), 22),
    (re.compile(r"\b(?:suspend\w*|suspens\w*|prohib\w*|desaloj\w*|acera)", re.I), 18),
    (re.compile(r"\b(?:pleit\w*|querell\w*|litigi\w*|multa\w*|denunci\w*|disput\w*)", re.I), 18),
    (re.compile(r"\b(?:robad\w*|robo|hurt\w*|sustracc\w*|desaparic\w*)", re.I), 20),
    (re.compile(r"\b(?:cama|lecho|enferm\w*|agoniz\w*|moribund\w*|hospital\w*|asilo)", re.I), 22),
    (re.compile(r"\b(?:saeta\w*|carcel\w*|reclus\w*|presos?|prision)", re.I), 24),
    (re.compile(r"\b(?:colera|epidemi\w*|tifus|gripe|rogativ\w*|riada|inundac\w*)", re.I), 22),
    (re.compile(r"\b(?:torment\w*|vendaval\w*|lluvi\w*|graniz\w*|apagon\w*)", re.I), 14),
    (re.compile(r"\b(?:esquela\w*|fallec\w*|obito\w*|deceso\w*|sepelio|funeral|difunt\w*)", re.I), 20),
    (re.compile(r"\b(?:companer\w*|lagrim\w*|llanto|emotiv\w*|emocion\w*|homenaj\w*|promesa|milagr\w*|prodigi\w*)", re.I), 16),
    (re.compile(r"\b(?:insolit\w*|curios\w*|anecdot\w*|singular\w*)", re.I), 14),
    (re.compile(r"\b(?:tromba|granizada|pedrisco|ventolera|rafaga|viento\s+fuerte)", re.I), 18),
    (re.compile(r"\b(?:cortocircuito|apagon|oscurec\w*|electric\w*)", re.I), 16),
    (re.compile(r"\b(?:balcon|ventana|tejado|cornisa|derrumb\w*|desprendimiento)", re.I), 20),
    (re.compile(r"\b(?:nino|nina|ninos|chiquillo|chiquilla|muchacho|muchacha)\b", re.I), 12),
)

PROMPT_CAZADOR_SUCESOS = """
Eres el Cazador de Joyas Documentales de 'Las Correlativas Murcianas' (Semana Santa de MURCIA CAPITAL).
Objetivo buscado: "{termino}"
Pista del catálogo: "{pista_archivo}"

FILTRO DE INTERÉS EXCEPCIONAL (RESPONDE es_relevante: false SI NO CUMPLE):
Solo nos interesan noticias con HISTORIA HUMANA, SUCESO O CURIOSIDAD CONCRETA, por ejemplo:
- Accidentes, vuelcos, caídas o roturas de pasos, tronos, imágenes, alas, palmeras o faroles.
- Revueltas, suspensiones conflictivas, desacuerdos con párrocos/autoridades, pasos en la acera, pleitos, multas, robos o intervención de la Guardia Civil/policía.
- Episodios emotivos o singulares (imágenes llevadas junto a un enfermo, rogativas en epidemias, saetas en cárceles, lluvia/vendaval dramático, apagones).
- Esquelas o semblanzas emotivas de estantes, cabos de andas, mayordomos o cofrades con dedicatorias de sus compañeros.

REGLAS INQUEBRANTABLES:
1. PROHIBIDO usar memoria externa: extrae SOLO hechos, nombres, cifras y citas « » literalmente presentes en el documento.
2. ÁMBITO ESTRICTO MURCIA CAPITAL: si trata de Cartagena, Lorca, Cieza, Yecla, Jumilla, Alicante, Orihuela, etc., pon "es_relevante": false.
3. LÉXICO MURCIANO (fuera de citas literales « »): usa 'estante', 'cabo de andas', 'capuz', 'enaguas', 'sená', 'cíngulo' y 'trono'/'paso'.
4. Si es una fotografía de catálogo sin crónica escrita, o un simple anuncio genérico de horario/itinerario sin suceso, accidente, conflicto, curiosidad ni esquela emotiva, pon "es_relevante": false.

Devuelve SOLO JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "Nombre de la cabecera",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre exacto de la cofradía de Murcia o 'Cabildo / General'",
      "resumen": "Resumen riguroso basado SOLO en el documento",
      "anecdota": "El suceso, accidente, conflicto, gesto emotivo o cita literal « » más potente",
      "valoracion": 9
    }
  ]
}
"""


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


def _flush_memoria(sheets_svc, mem_lote: list[list]):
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


def _limpiar(txt: str) -> str:
    t = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(txt or ""))
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn").lower().strip()


def _slug(txt: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _limpiar(txt)).strip("_")[:34]


def _titulo_similar(a: str, b: str, umbral: float = 0.72) -> bool:
    """True si dos títulos son suficientemente similares (dedup por título)."""
    ta = " ".join(w for w in _limpiar(a).split() if w not in STOP_WORDS)
    tb = " ".join(w for w in _limpiar(b).split() if w not in STOP_WORDS)
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    return difflib.SequenceMatcher(None, ta, tb).ratio() >= umbral


def _http_get_con_reintento(s, url: str, timeout: int = 14, reintentos: int = 2, **kw):
    """GET con reintentos simples para descargas frágiles."""
    for intento in range(reintentos + 1):
        try:
            r = s.get(url, timeout=timeout, **kw)
            if r.status_code == 200:
                return r
        except Exception:
            if intento < reintentos:
                time.sleep(1.5 * (intento + 1))
    return None


def _es_otro_municipio(txt: str) -> bool:
    t = _limpiar(txt)
    if not t:
        return False
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia", " ", t)
    if not any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS):
        return False
    return not any(c in t_eval for c in MARCADORES_MURCIA)


def _norm_fecha(f_str: str) -> str:
    s = str(f_str or "").strip()
    m = re.search(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](1[8-9]\d{2}|20\d{2})(?!\d)", s)
    if m:
        return f"{int(m.group(1)):02d}/{int(m.group(2)):02d}/{int(m.group(3)):04d}"
    m2 = re.search(r"(?<!\d)(1[8-9]\d{2}|20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)", s)
    if m2:
        return f"{int(m2.group(3)):02d}/{int(m2.group(2)):02d}/{int(m2.group(1)):04d}"
    m3 = re.search(r"(?<!\d)(1[8-9]\d{2}|20\d{2})[/-](\d{1,2})[/-](\d{1,2})(?!\d)", s)
    if m3:
        return f"{int(m3.group(3)):02d}/{int(m3.group(2)):02d}/{int(m3.group(1)):04d}"
    return ""


def _clave_cofradia(obj: str) -> str:
    t = _limpiar(obj)
    t_fe = re.sub(r"\b(?:dar|buena|mala|de|acto\s+de|publica)\s+fe\b", " ", t)
    t_sal = re.sub(r"\b(?:estado\s+de|buena|mala|por|en)\s+salud\b|\bsalud\s+publica\b", " ", t)
    for k, pats in (
        ("yacente", ("yacente", "soledad", "san juan de dios")),
        ("sepulcro", ("sepulcro", "santo entierro", "entierro")),
        ("servitas", ("servitas", "angustias")),
        ("misericordia", ("misericordia", "san esteban")),
        ("resucitado", ("resucitado", "resurreccion")),
        ("amparo", ("amparo", "san nicolas")),
        ("fe", ("capuchino", "cofradia de la fe", "de la fe")),
        ("caridad", ("caridad",)),
        ("esperanza", ("esperanza", "san pedro")),
        ("perdon", ("perdon", "antolin", "malva")),
        ("salud", ("cristo de la salud", "cofradia de la salud")),
        ("rescate", ("rescate", "san juan")),
        ("sangre", ("sangre", "colorao")),
        ("refugio", ("refugio", "silencio")),
        ("jesus", ("cofradia de jesus", "nuestro padre jesus", "los salzillos", "nazareno")),
    ):
        if any(p in t for p in pats):
            return k
    if re.search(r"\b(?:jesus|salzill\w*)\b", t):
        return "jesus"
    if re.search(r"\bfe\b", t_fe) and ("cofrad" in t or "proces" in t):
        return "fe"
    if re.search(r"\bsalud\b", t_sal) and ("cristo" in t or "cofrad" in t or "trono" in t):
        return "salud"
    return "otros"


def evaluar_proximidad_y_ventana(texto: str, radio_prox: int = 550, radio_ctx: int = 750, max_chars: int = 4800) -> tuple[int, str]:
    raw = str(texto or "")
    if not raw.strip():
        return 0, ""
    raw_dehyph = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", raw)
    norm = "".join(c for c in unicodedata.normalize("NFD", raw_dehyph) if unicodedata.category(c) != "Mn").lower()

    pos_proc = [(m.start(), m.end()) for m in _RX_PROCESION.finditer(norm)]
    if not pos_proc:
        return 0, ""

    hits_validos = []
    for rx, peso in _PATRONES_SUCESO_PESO:
        for m in rx.finditer(norm):
            ms, me = m.start(), m.end()
            if any((ps <= me + radio_prox and pe >= ms - radio_prox) for ps, pe in pos_proc):
                hits_validos.append((ms, me, peso, m.group(0)))

    if not hits_validos:
        return 0, ""

    hits_validos.sort(key=lambda x: x[0])
    score = 0
    terminos_vistos = set()
    rangos = []
    for ms, me, peso, tok in hits_validos:
        key_t = tok[:5]
        if key_t not in terminos_vistos:
            terminos_vistos.add(key_t)
            score += peso
        else:
            score += max(2, peso // 5)
        ini = max(0, ms - radio_ctx)
        fin = min(len(raw_dehyph), me + radio_ctx)
        if rangos and ini <= rangos[-1][1] + 100:
            rangos[-1][1] = max(rangos[-1][1], fin)
            rangos[-1][2] += peso
        else:
            rangos.append([ini, fin, peso])

    rangos.sort(key=lambda x: x[2], reverse=True)
    fragmentos = []
    total = 0
    for ini, fin, _ in rangos[:4]:
        frag = raw_dehyph[ini:fin].strip()
        if not frag:
            continue
        if total + len(frag) > max_chars:
            frag = frag[: max(0, max_chars - total)]
        if frag:
            fragmentos.append(frag)
            total += len(frag)
        if total >= max_chars:
            break

    return min(100, score), "\n[...]\n".join(fragmentos)


def _score_pista(pista: str) -> int:
    norm = _limpiar(pista)
    sc = 12 if _RX_PROCESION.search(norm) else 0
    for rx, peso in _PATRONES_SUCESO_PESO:
        if rx.search(norm):
            sc += peso
    return min(100, sc)


def _ocr_local_imagen(img_bytes: bytes) -> str:
    if not img_bytes:
        return ""
    texto_tesseract = ""
    if pytesseract is not None:
        try:
            with Image.open(io.BytesIO(img_bytes)) as raw_im:
                im = ImageOps.exif_transpose(raw_im).convert("L")
            try:
                if max(im.size) > 2200:
                    im.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
                texto_tesseract = (pytesseract.image_to_string(im, lang="spa", config="--psm 6") or "").strip()
            finally:
                im.close()
        except Exception:
            texto_tesseract = ""
    if texto_tesseract:
        return texto_tesseract
    return ocr_rapidocr_imagen(img_bytes)


def _sesion():
    s = cffi_requests.Session(impersonate="chrome")
    s.headers.update({"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Language": "es-ES,es;q=0.9"})
    return s


def _buscar_la_verdad(s, q_raw: str, pag: int, mem: set) -> tuple[list[dict], int]:
    q_clean = re.sub(r'\b(?:OR|AND)\b|"', " ", q_raw)
    q_clean = re.sub(r"\s+", " ", q_clean).strip()
    docs, vistos, raw_hits = [], set(), 0
    try:
        r = s.get(f"https://hemeroteca.laverdad.es/buscador?query={quote(q_clean)}&page={pag}&edition=MUR", timeout=14)
        if r.status_code != 200:
            return [], 0
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.find_all("a", href=True):
            h = a["href"].strip()
            m = re.match(r"^/?(\d{2})/(\d{2})/(\d{4})/(\d+)/[a-f0-9]+\.html(?:\?subedition=[A-Z]+)?", h)
            if not m or h in vistos or any(x in h for x in ("subedition=CT", "subedition=AL", "subedition=AB")):
                continue
            vistos.add(h)
            raw_hits += 1
            dd, mm, yyyy, pnum = m.groups()
            f_pista = f"{dd}/{mm}/{yyyy}"
            clave = f"LV:{f_pista}:p{pnum}:{h.split('?')[0].split('/')[-1]}"
            if clave in mem:
                continue
            pista = re.sub(r"\s+", " ", (a.find_parent(["article", "div", "li"]) or a).get_text(" ", strip=True))[:320]
            if _es_otro_municipio(pista):
                continue
            docs.append({
                "clave_doc": clave, "origen": "LV", "fuente": "La Verdad", "pagina": pnum,
                "url_pagina": "https://hemeroteca.laverdad.es" + ("" if h.startswith("/") else "/") + h,
                "fecha_pista": f_pista, "pista": f"La Verdad {f_pista} Pág {pnum} | {pista}",
            })
    except Exception as e:
        print(f"   [bot_cazador L441] {type(e).__name__}: {str(e)[:60]}")
    return docs, raw_hits


def _buscar_la_opinion(s, q_raw: str, pag: int, mem: set) -> tuple[list[dict], int]:
    """Busca en la hemeroteca de La Opinión de Murcia."""
    q_clean = re.sub(r'\b(?:OR|AND)\b|"', " ", q_raw)
    q_clean = re.sub(r"\s+", " ", q_clean).strip()
    docs, vistos, raw_hits = [], set(), 0
    try:
        r = _http_get_con_reintento(s, f"https://www.laopiniondemurcia.es/buscar/?q={quote(q_clean)}&page={pag}", timeout=14)
        if not r or getattr(r, "status_code", 0) != 200:
            return [], 0
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.find_all("a", href=True):
            h = a["href"].strip()
            if not h.startswith("http"):
                h = urljoin("https://www.laopiniondemurcia.es", h)
            if "laopiniondemurcia.es" not in h:
                continue
            if h in vistos:
                continue
            tit = a.get_text(" ", strip=True)
            if len(tit) < 12:
                continue
            if not any(k in _limpiar(tit) for k in ("procesion", "cofrad", "nazaren", "trono", "paso", "salzill", "semana santa", "esquela", "fallec", "obito", "difunt", "sepelio")):
                continue
            if _es_otro_municipio(f"{tit} {h}"):
                continue
            vistos.add(h)
            raw_hits += 1
            slug_u = re.sub(r"[^a-zA-Z0-9]+", "_", h.split("?")[0][-42:])
            clave = f"LO:{slug_u}"
            if clave in mem:
                continue
            fp = _norm_fecha(tit) or _norm_fecha(h)
            docs.append({
                "clave_doc": clave, "origen": "LO", "fuente": "La Opinión de Murcia",
                "pagina": str(pag), "url_web": h, "fecha_pista": fp,
                "pista": f"La Opinión de Murcia | {tit[:220]}",
            })
    except Exception as e:
        print(f"   [bot_cazador L_OP] {type(e).__name__}: {str(e)[:60]}")
    return docs, raw_hits


def _buscar_archivo_murcia_y_regmurcia(s, q_raw: str, pag: int, mem: set) -> tuple[list[dict], int, int, int]:
    pals = [w for w in _limpiar(re.sub(r'"|\b(?:OR|AND|murcia)\b', " ", q_raw)).split() if w not in STOP_WORDS and len(w) > 2][:2]
    q_p = " ".join(pals)
    if not q_p:
        return [], 0, 0, 0
    offset = (max(1, pag) - 1) * 10
    docs, raw_hits, cnt_am, cnt_rm, vistos_local = [], 0, 0, 0, set()

    for base_u, fuente_n, pref in (
        ("https://archivo.murcia.es/fondos", "Archivo Municipal de Murcia", "AM"),
        ("http://hemeroteca.regmurcia.com", "Hemeroteca RegMurcia", "RM"),
    ):
        try:
            r = s.get(f"{base_u}/results.vm?o=AND&w={quote(q_p)}&f=text&l=12&t=%2Bcreation&g=pages&s={offset}&lang=es", timeout=12)
            if r.status_code != 200:
                continue
            matches = list(re.finditer(r'href=["\']([^"\']*(?:viewer|page|issue)\.vm[^"\']*)["\']', r.text, re.I))
            raw_hits += len(matches)
            for idx, m in enumerate(matches[:10]):
                full = urljoin(base_u + "/", m.group(1).replace("&amp;", "&"))
                qs = parse_qs(urlparse(full).query)
                did, pg = (qs.get("id") or [None])[0], (qs.get("page") or ["1"])[0]
                if not did or not did.isdigit():
                    continue
                clave = f"{pref}:{did}_{pg}"
                if clave in mem or clave in vistos_local:
                    continue
                vistos_local.add(clave)
                fin_t = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(r.text), m.end() + 500)
                pista = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text[m.end():fin_t]))).strip()[:320]
                if _es_otro_municipio(pista):
                    continue
                docs.append({
                    "clave_doc": clave, "origen": pref, "fuente": fuente_n, "pagina": pg,
                    "url_img": f"{base_u}/medium.raw?id={did}&page={pg}",
                    "fecha_pista": _norm_fecha(pista),
                    "pista": f"{fuente_n} | {pista}",
                })
                if pref == "AM":
                    cnt_am += 1
                else:
                    cnt_rm += 1
        except Exception as e:
            print(f"   [bot_cazador L488] {type(e).__name__}: {str(e)[:60]}")
    return docs, raw_hits, cnt_am, cnt_rm


def _buscar_web_y_carm(s, q_raw: str, pag: int, mem: set) -> tuple[list[dict], int, int, int]:
    docs, raw_hits, cnt_web, cnt_carm = [], 0, 0, 0
    q_clean = re.sub(r"\s+", " ", re.sub(r'"|\b(?:OR|AND)\b', " ", q_raw)).strip()

    if DDGS is not None:
        sitios = (
            "(site:laverdad.es OR site:laopiniondemurcia.es OR site:regmurcia.com OR site:murcia.com OR site:elpais.com)"
            if pag % 2 == 1
            else "(site:prensahistorica.mcu.es OR site:hemerotecadigital.bne.es OR site:regmurcia.com OR site:abc.es OR site:elpais.com)"
        )
        try:
            for it in list(DDGS(timeout=12).text(f"{q_clean} {sitios}", region="es-es", max_results=7)):
                u = (it.get("href") or it.get("url") or "").strip()
                tit = (it.get("title") or "").strip()
                body = (it.get("body") or "").strip()
                if not u.startswith("http") or _es_otro_municipio(f"{u} {tit} {body}"):
                    continue
                raw_hits += 1
                slug_u = re.sub(r"[^a-zA-Z0-9]+", "_", u.split("?")[0][-42:])
                clave = f"WEB:{slug_u}"
                if clave in mem:
                    continue
                fp = _norm_fecha(u) or _norm_fecha(f"{tit} {body}")
                if "prensahistorica.mcu.es" in u:
                    fuente_w = "Prensa Histórica (BVPH)"
                elif "hemerotecadigital.bne.es" in u:
                    fuente_w = "Hemeroteca Digital BNE"
                elif "laopinion" in u:
                    fuente_w = "La Opinión de Murcia"
                elif "laverdad" in u:
                    fuente_w = "La Verdad"
                else:
                    fuente_w = "RegMurcia"
                docs.append({
                    "clave_doc": clave, "origen": "WEB", "fuente": fuente_w,
                    "pagina": "1", "url_web": u, "fecha_pista": fp, "pista": f"{tit} | {body[:220]}",
                })
                cnt_web += 1
        except Exception as e:
            print(f"   [bot_cazador L531] {type(e).__name__}: {str(e)[:60]}")

    q_carm = re.sub(r"\s+", " ", re.sub(r"\bmurcia\b", " ", q_clean, flags=re.I)).strip() or q_clean
    try:
        r = s.get(
            "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
            params={"campo_busqueda": q_carm, "filtro_radio": "con_imagenes", "idses": "0", "pagina": str(pag), "num_docs_pagina": "10"},
            timeout=14,
        )
        if r.status_code == 200:
            for tr in BeautifulSoup(r.text, "html.parser").find_all("tr"):
                img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpg", re.I))
                if not img:
                    continue
                iu = img["src"].strip()
                fname = iu.split("/")[-1]
                if _RX_CARM_FILE_NOISE.search(fname):
                    continue
                raw_hits += 1
                clave = f"CARM:{fname}"
                if clave in mem:
                    continue
                txt = " | ".join(td.get_text(" ", strip=True) for td in tr.find_all("td") if td.get_text(strip=True))[:280]
                txt_norm = _limpiar(txt)
                if _es_otro_municipio(txt) or _RX_CARM_TEXT_NOISE.search(txt_norm) or not _RX_PROCESION.search(txt_norm):
                    continue
                docs.append({
                    "clave_doc": clave, "origen": "CARM", "fuente": "Archivo General Región de Murcia",
                    "pagina": "1", "url_img": iu, "fecha_pista": _norm_fecha(txt), "pista": txt,
                })
                cnt_carm += 1
    except Exception as e:
        print(f"   [bot_cazador L563] {type(e).__name__}: {str(e)[:60]}")
    return docs, raw_hits, cnt_web, cnt_carm


# ---------------------------------------------------------------------------
# Nivel B: Búsqueda en Prensa Histórica (BVPH) - nueva fuente de documentos
# ---------------------------------------------------------------------------

_BVPH_BASE = "https://prensahistorica.mcu.es/es/consulta/registro.do"


def _buscar_bvph(s, q_raw: str, pag: int, mem: set) -> tuple[list[dict], int]:
    """Busca en BVPH (Biblioteca Virtual de Prensa Histórica) documentos relevantes.

    Devuelve lista de dicts con claves: clave_doc, fuente, id, pagina, url_high,
    url_img, fecha_pista, pista, termino_exitoso.
    """
    q_clean = re.sub(r"\s+", " ", q_raw.strip()).strip()
    if not q_clean:
        return [], 0

    docs, vistos, raw_hits = [], set(), 0
    try:
        r = s.get(
            "https://prensahistorica.mcu.es/es/consulta/resultado.do",
            params={"q": q_clean, "pagina": pag, "resultado": 20},
            timeout=12,
        )
        if r.status_code != 200:
            return [], 0

        soup = BeautifulSoup(r.text, "html.parser")
        resultados = soup.find_all("div", class_="resultado") or soup.find_all("div", class_="item-resultado")

        if not resultados:
            for a in soup.find_all("a", href=True):
                h = a["href"].strip()
                if "registro.do?id=" not in h:
                    continue
                if h in vistos:
                    continue
                vistos.add(h)
                raw_hits += 1
                titulo = a.get_text(" ", strip=True)[:200]
                clave = f"BVPH:{h.split('id=')[-1] if 'id=' in h else h[-20:]}"
                if clave in mem:
                    continue
                docs.append({
                    "clave_doc": clave, "fuente": "BVPH (Biblioteca Virtual Prensa Histórica)",
                    "id": h.split("id=")[-1] if "id=" in h else clave[-20:],
                    "pagina": str(pag),
                    "url_high": urljoin("https://prensahistorica.mcu.es", h),
                    "url_img": urljoin("https://prensahistorica.mcu.es", h),
                    "fecha_pista": "",
                    "pista": f"BVPH: {titulo}",
                    "termino_exitoso": q_clean,
                })
        else:
            for res in resultados[:10]:
                raw_hits += 1
                a = res.find("a", href=True)
                if not a:
                    continue
                h = a["href"].strip()
                if h in vistos:
                    continue
                vistos.add(h)
                raw_hits += 1
                clave = f"BVPH:{h.split('id=')[-1] if 'id=' in h else h[-20:]}"
                if clave in mem:
                    continue
                titulo = a.get_text(" ", strip=True)[:200]
                fecha = ""
                fecha_el = res.find(["span", "div", "td"], class_=re.compile(r"fecha|date|anno|anio", re.I))
                if fecha_el:
                    fecha = fecha_el.get_text(" ", strip=True)[:10]
                docs.append({
                    "clave_doc": clave, "fuente": "BVPH (Biblioteca Virtual Prensa Histórica)",
                    "id": h.split("id=")[-1] if "id=" in h else clave[-20:],
                    "pagina": str(pag),
                    "url_high": urljoin("https://prensahistorica.mcu.es", h),
                    "url_img": urljoin("https://prensahistorica.mcu.es", h),
                    "fecha_pista": fecha,
                    "pista": f"BVPH: {titulo} | {fecha}",
                    "termino_exitoso": q_clean,
                })
    except Exception as e:
        print(f"   [bot_cazador L_BVPH] {type(e).__name__}: {str(e)[:60]}")
    return docs, raw_hits


# =============================================================================
# Nivel B: docling OCR/HTR para PDFs escaneados sin texto embebido
# =============================================================================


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


def _extraer_registros_hispana_sru(xml_text: str, q_usada: str, mem: set) -> tuple[list[dict], int]:
    if doc["origen"] == "LV":
        try:
            rp = _http_get_con_reintento(s, doc["url_pagina"], timeout=14)
            if not rp or getattr(rp, "status_code", 0) != 200:
                return None, None, None, ""
            for up in re.findall(r'href=["\'](https://hemeroteca\.laverdad\.es/files/download/[^"\']+\.pdf)["\']', rp.text, re.I):
                rf = _http_get_con_reintento(s, up, timeout=22, headers={"Referer": doc["url_pagina"]})
                if rf and getattr(rf, "status_code", 0) == 200 and rf.content.startswith(b"%PDF") and len(rf.content) > 4000:
                    txt = _extraer_texto_documento(rf.content, "application/pdf", rf.content[:20])
                    if len(txt) >= 350:
                        if _es_otro_municipio(txt):
                            return None, None, "DESCARTADO_SIN_SENAL", ""
                        sc, ventana = evaluar_proximidad_y_ventana(txt)
                        if sc < 14:
                            return None, None, "DESCARTADO_SIN_SENAL", ""
                        return rf.content, "pdf", "application/pdf", ventana
                    return rf.content, "pdf", "application/pdf", ""
            for ui in re.findall(r'(?:src|href)=["\']((?:https?:)?//static\.laverdad\.es/hpdf/img/[^"\']+\.jpg)["\']', rp.text, re.I):
                ui_f = ("https:" + ui) if ui.startswith("//") else ui
                ri = _http_get_con_reintento(s, ui_f, timeout=16, headers={"Referer": doc["url_pagina"]})
                if ri and getattr(ri, "status_code", 0) == 200 and ri.content.startswith(b"\xff\xd8\xff"):
                    txt_ocr = _ocr_local_imagen(ri.content)
                    if len(txt_ocr) >= 280:
                        sc, ventana = evaluar_proximidad_y_ventana(txt_ocr)
                        if sc < 14:
                            return None, None, "DESCARTADO_SIN_SENAL", ""
                        return ri.content, "jpg", "image/jpeg", ventana
                    return ri.content, "jpg", "image/jpeg", ""
        except Exception as e:
            print(f"   [bot_cazador L597] {type(e).__name__}: {str(e)[:60]}")
    elif doc["origen"] in ("WEB", "LO"):
        try:
            rw = _http_get_con_reintento(s, doc["url_web"], timeout=14)
            if rw and getattr(rw, "status_code", 0) == 200 and len(rw.text) > 500:
                soup = BeautifulSoup(rw.text, "html.parser")
                tit = soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else doc["fuente"]
                cpo = (trafilatura.extract(rw.text, include_comments=False) or "") if trafilatura else ""
                if len(cpo) < 160:
                    cpo = "\n\n".join(p.get_text(" ", strip=True) for p in soup.find_all("p") if len(p.get_text(strip=True)) > 35)
                if len(cpo) < 160 or _es_otro_municipio(f"{tit} {cpo[:700]}"):
                    return None, None, "DESCARTADO_SIN_SENAL", ""
                sc, ventana = evaluar_proximidad_y_ventana(f"{tit}\n{cpo}")
                if sc < 14:
                    return None, None, "DESCARTADO_SIN_SENAL", ""
                if pymupdf is not None:
                    pdf = pymupdf.open()
                    try:
                        pg = pdf.new_page(width=595, height=842)
                        pg.insert_textbox(pymupdf.Rect(42, 38, 553, 86), f"{doc['fuente'].upper()} • {doc.get('fecha_pista','')}\n{doc['url_web']}", fontsize=9.0, fontname="hebo", color=(0.42, 0.11, 0.10))
                        pg.insert_textbox(pymupdf.Rect(42, 95, 553, 175), tit, fontsize=14.5, fontname="hebo", color=(0.12, 0.12, 0.12))
                        pg.insert_textbox(pymupdf.Rect(42, 182, 553, 800), cpo[:5200], fontsize=10.2, fontname="helv", color=(0.15, 0.15, 0.15))
                        return pdf.tobytes(), "pdf", "application/pdf", ventana or cpo[:4500]
                    finally:
                        pdf.close()
        except Exception as e:
            print(f"   [bot_cazador L623] {type(e).__name__}: {str(e)[:60]}")
    elif doc.get("url_img"):
        try:
            ri = _http_get_con_reintento(s, doc["url_img"], timeout=16)
            if ri and getattr(ri, "status_code", 0) == 200 and len(ri.content) > 3500:
                if ri.content.startswith(b"%PDF"):
                    txt = _extraer_texto_documento(ri.content, "application/pdf", ri.content[:20])
                    if len(txt) >= 350:
                        sc, ventana = evaluar_proximidad_y_ventana(txt)
                        if sc < 14:
                            return None, None, "DESCARTADO_SIN_SENAL", ""
                        return ri.content, "pdf", "application/pdf", ventana
                    return ri.content, "pdf", "application/pdf", ""
                if ri.content.startswith(b"\xff\xd8\xff"):
                    txt_ocr = _ocr_local_imagen(ri.content)
                    if len(txt_ocr) >= 280:
                        sc, ventana = evaluar_proximidad_y_ventana(txt_ocr)
                        if sc < 14:
                            return None, None, "DESCARTADO_SIN_SENAL", ""
                        return ri.content, "jpg", "image/jpeg", ventana
                    return ri.content, "jpg", "image/jpeg", ""
        except Exception as e:
            print(f"   [bot_cazador L645] {type(e).__name__}: {str(e)[:60]}")
    return None, None, None, ""


def _subir_drive(contenido: bytes, nombre: str, mime: str) -> str:
    if not DRIVE_UPLOAD_URL:
        return ""
    try:
        pay = {
            "folderId": DRIVE_FOLDER_ID, "fileName": nombre,
            "mimeType": mime, "fileBase64": base64.b64encode(contenido).decode("utf-8"),
        }
        if WEBAPP_SECRET:
            pay["secret"] = WEBAPP_SECRET
        r = requests.post(DRIVE_UPLOAD_URL, json=pay, timeout=(10, 35))
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            return str(d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else ""))
    except Exception as e:
        print(f"   [bot_cazador L664] {type(e).__name__}: {str(e)[:60]}")
    return ""


def _guardar_cursor(sheets_svc, cursores: dict, ckey: str, pag_val: int, estado: str):
    cinfo = cursores.get(ckey, {"fila": None, "pag": 1})
    vals = [ckey, 1900, pag_val, "", estado, datetime.now().strftime("%Y-%m-%d %H:%M")]
    if cinfo["fila"]:
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A{cinfo['fila']}:F{cinfo['fila']}",
            valueInputOption="RAW", body={"values": [vals]},
        ))
    else:
        _sheets_exec(sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A:F",
            valueInputOption="RAW", body={"values": [vals]},
        ))
    cinfo["pag"] = pag_val
    cursores[ckey] = cinfo


def _rotar_ejes(cursores: dict) -> tuple[list[tuple[str, list[str]]], int]:
    meta_key = "CAZADOR|_META_EJE|ULTIMO"
    meta = cursores.get(meta_key)
    idx_ini = (meta["pag"] % len(MISIONES_CAZA)) if (meta and isinstance(meta.get("pag"), int)) else 0
    return MISIONES_CAZA[idx_ini:] + MISIONES_CAZA[:idx_ini], (idx_ini + 1) % len(MISIONES_CAZA)


def main():
    inicio = time.time()
    print("==========================================================")
    print("  BOT CAZADOR DE SUCESOS, ACCIDENTES Y EMOCIONES (v3)")
    print(f"  Proveedores IA: {ia_comite.resumen_proveedores_activos()}")
    print(f"  Tema forzado: {TEMA_LIBRE or 'Rotación justa 5 ejes'}")
    print("==========================================================")

    sa_json = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(sa_json, scopes=["https://www.googleapis.com/auth/spreadsheets"])
    sheets_svc = build("sheets", "v4", credentials=creds)

    hem_rows = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:H")).get("values", [])
    existentes = {str(r[0]).strip() for r in hem_rows if r and r[0]}
    titulos_existentes = {str(r[4]).strip() if (len(r) > 4 and r[4]) else str(r[0]).strip() for r in hem_rows if r and r[0]}
    registrados = {
        (_norm_fecha(r[1] if len(r) > 1 else ""), _limpiar(r[2] if len(r) > 2 else ""), _clave_cofradia(r[3] if len(r) > 3 else ""))
        for r in hem_rows if r and len(r) > 1
    }

    mem_rows = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A2:A")).get("values", [])
    mem_vistos = {str(r[0]).strip() for r in mem_rows if r and r[0]}

    cur_rows = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A2:F")).get("values", [])
    cursores = {
        str(r[0]).strip(): {"fila": idx + 2, "pag": max(1, int(r[2])) if len(r) > 2 and str(r[2]).isdigit() else 1}
        for idx, r in enumerate(cur_rows) if r and r[0]
    }

    if TEMA_LIBRE:
        qs_libres = [x.strip() for x in re.split(r"[,;]+", TEMA_LIBRE) if x.strip()]
        tareas = [("tema_libre", qs_libres)]
        sig_eje = None
    else:
        tareas, sig_eje = _rotar_ejes(cursores)

    guardados, ia_calls, desc_local, desc_ia, fallos_ia, fallos_seguidos = 0, 0, 0, 0, 0, 0
    mem_lote = []
    s = _sesion()
    try:
        for eje, queries in tareas:
            lote_qs = queries if TEMA_LIBRE else queries[:2]
            for q in lote_qs:
                if (
                    guardados >= MAX_GUARDADOS_TURNO
                    or ia_calls >= MAX_CONSULTAS_IA
                    or fallos_seguidos >= MAX_FALLOS_IA_SEGUIDOS
                    or (time.time() - inicio) > MAX_SEGUNDOS_TURNO
                ):
                    break
                ckey = f"CAZADOR|{eje}|{_slug(q)}"
                cinfo = cursores.get(ckey, {"fila": None, "pag": 1})
                pag = 1 if cinfo["pag"] > MAX_PAGINAS_CURSOR else cinfo["pag"]
                print(f"\n🔎 [{eje}] '{q}' | Pág: {pag}")

                c_lv, r_lv = _buscar_la_verdad(s, q, pag, mem_vistos)
                c_lo, r_lo = _buscar_la_opinion(s, q, pag if isinstance(pag, int) else 1, mem_vistos)
                c_am, r_am, cnt_am, cnt_rm = _buscar_archivo_murcia_y_regmurcia(s, q, pag, mem_vistos)
                c_wb, r_wb, cnt_web, cnt_carm = _buscar_web_y_carm(s, q, pag, mem_vistos)
                c_bv, r_bv = _buscar_bvph(s, q, pag, mem_vistos)

                c_prensa = sorted(
                    c_lv + c_lo + c_am + c_bv + [d for d in c_wb if d.get("origen") != "CARM"],
                    key=lambda d: _score_pista(d.get("pista", "")),
                    reverse=True,
                )
                c_carm = sorted(
                    [d for d in c_wb if d.get("origen") == "CARM"],
                    key=lambda d: _score_pista(d.get("pista", "")),
                    reverse=True,
                )
                cands = c_prensa[:7] + c_carm[:1] + c_prensa[7:]
                # Dedup por similitud de título dentro del lote
                _unicos = []
                for _d in cands:
                    if any(_titulo_similar(_d.get("pista", ""), _x.get("pista", "")) for _x in _unicos):
                        continue
                    _unicos.append(_d)
                cands = _unicos
                raw_tot = r_lv + r_lo + r_am + r_wb + r_bv
                print(f"   → Nuevos: {len(cands)} (LV:{len(c_lv)} LO:{len(c_lo)} AM:{cnt_am} RM:{cnt_rm} WEB:{cnt_web} BVPH:{len(c_bv)} CARM:{cnt_carm}) | brutos:{raw_tot}")

                if not cands:
                    pag_sig = (pag + 1) if (raw_tot > 0 and pag < MAX_PAGINAS_CURSOR) else 1
                    _guardar_cursor(sheets_svc, cursores, ckey, pag_sig, "AVANZANDO_VISTOS" if raw_tot > 0 else "SIN_NUEVOS")
                    continue

                hubo_fallo_ia_en_pag = False
                ia_en_query = 0
                for doc in cands[:MAX_CANDS_RECORRER]:
                    if (
                        guardados >= MAX_GUARDADOS_TURNO
                        or ia_calls >= MAX_CONSULTAS_IA
                        or ia_en_query >= MAX_IA_POR_QUERY
                        or fallos_seguidos >= MAX_FALLOS_IA_SEGUIDOS
                        or (time.time() - inicio) > MAX_SEGUNDOS_TURNO
                    ):
                        break
                    clave_d = doc["clave_doc"]
                    if clave_d in mem_vistos:
                        continue
                    # Dedup por similitud de título frente a Hemeroteca existente
                    pista_doc = str(doc.get("pista", ""))
                    if any(_titulo_similar(pista_doc, t) for t in titulos_existentes):
                        mem_vistos.add(clave_d)
                        mem_lote.append([clave_d, "CAZADOR", doc.get("fecha_pista", ""), "DUPLICADO_TITULO_SIMILAR", datetime.now().strftime("%Y-%m-%d %H:%M")])
                        print(f"   · dedup título similar: {clave_d}")
                        continue

                    cont, ext, mime, ventana = _descargar_candidato(s, doc)
                    if mime == "DESCARTADO_SIN_SENAL":
                        desc_local += 1
                        mem_vistos.add(clave_d)
                        mem_lote.append([clave_d, "CAZADOR", doc.get("fecha_pista", ""), "DESCARTADO_SIN_SENAL", datetime.now().strftime("%Y-%m-%d %H:%M")])
                        continue
                    if not cont:
                        continue

                    # Enriquecimiento NER (prosopografía) sobre el texto extraído
                    texto_ner = ""
                    try:
                        if herramientas_respaldo.ner_disponible() and ventana:
                            _ents = herramientas_respaldo.extraer_entidades_ner(str(ventana)[:1500])
                            if _ents:
                                texto_ner = "\n[ENTIDADES NER] " + ", ".join(
                                    f"{e.get('texto')} ({e.get('tipo')})" for e in _ents[:12]
                                )
                    except Exception:
                        texto_ner = ""
                    prompt = PROMPT_CAZADOR_SUCESOS.replace("{termino}", q).replace("{pista_archivo}", doc.get("pista", ""))
                    ia_calls += 1
                    ia_en_query += 1
                    res = ia_comite.analizar_documento_multimotor(
                        cont, mime, prompt,
                        inicio=inicio, max_seg=MAX_SEGUNDOS_TURNO,
                        texto_extra=(ventana or "") + texto_ner,
                        preferir_texto_externo=bool(ventana),
                    )
                    prov_usado = ia_comite.obtener_ultimo_proveedor() or "ninguno"

                    if not res:
                        fallos_ia += 1
                        fallos_seguidos += 1
                        hubo_fallo_ia_en_pag = True
                        print(f"   ⚠️ IA sin respuesta en {clave_d} (fallo seguido {fallos_seguidos}/{MAX_FALLOS_IA_SEGUIDOS})")
                        continue

                    fallos_seguidos = 0
                    if not bool(res.get("es_relevante", False)):
                        desc_ia += 1
                        motivo = str(res.get("motivo_descarte") or "no cumple criterio")[:95]
                        print(f"   · [{prov_usado}] descartado {clave_d}: {motivo}")
                        mem_vistos.add(clave_d)
                        mem_lote.append([clave_d, "CAZADOR", doc.get("fecha_pista", ""), "DESCARTADO_IA", datetime.now().strftime("%Y-%m-%d %H:%M")])
                        continue

                    f_doc = res.get("fecha_publicacion") or doc.get("fecha_pista") or "01/01/1900"
                    f_norm = _norm_fecha(f_doc)
                    per = res.get("periodico") or doc["fuente"]
                    per_l = _limpiar(per)

                    filas_ok = [
                        it for it in (res.get("analisis") or [])
                        if (f_norm, per_l, _clave_cofradia(it.get("cofradia", ""))) not in registrados
                    ]
                    if not filas_ok:
                        mem_vistos.add(clave_d)
                        mem_lote.append([clave_d, "CAZADOR", f_norm, "DUPLICADO_YA_EXISTE", datetime.now().strftime("%Y-%m-%d %H:%M")])
                        print(f"   · [{prov_usado}] duplicado ya en Hemeroteca: {clave_d}")
                        continue

                    m_f = re.match(r"(\d{2})/(\d{2})/(\d{4})", f_norm)
                    base_n = f"{int(m_f.group(1))}-{int(m_f.group(2))}-{m_f.group(3)}.{ext}" if m_f else f"cazador_{int(time.time())}.{ext}"
                    nom = base_n
                    ord_n = 1
                    while nom in existentes:
                        nom = f"{ord_n}-{base_n}"
                        ord_n += 1

                    url_dr = _subir_drive(cont, nom, mime)
                    ahora_h = datetime.now().strftime("%d/%m/%Y %H:%M")
                    filas_sheet = []
                    for it in filas_ok:
                        cof_s = it.get("cofradia", "Cabildo / General")
                        m_val = re.search(r"\d+", str(it.get("valoracion", 9)))
                        val_n = max(7, min(10, int(m_val.group()))) if m_val else 9
                        filas_sheet.append([nom, f_doc, per, cof_s, it.get("resumen", ""), it.get("anecdota", ""), val_n, "SIN USAR", f"BOT-CAZADOR ({ahora_h})", url_dr])
                        registrados.add((f_norm, per_l, _clave_cofradia(cof_s)))
                        if it.get("resumen"):
                            titulos_existentes.add(str(it.get("resumen")))

                    _sheets_exec(sheets_svc.spreadsheets().values().append(
                        spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A:J", valueInputOption="RAW", body={"values": filas_sheet},
                    ))
                    existentes.add(nom)
                    titulos_existentes.add(nom)
                    mem_vistos.add(clave_d)
                    mem_lote.append([clave_d, "CAZADOR", f_norm, "GUARDADO", datetime.now().strftime("%Y-%m-%d %H:%M")])
                    guardados += 1
                    print(f"   ★ [JOYA CAZADA {guardados}/{MAX_GUARDADOS_TURNO}] [{prov_usado}] {nom} | {per} ({f_doc})")

                _flush_memoria(sheets_svc, mem_lote)
                if hubo_fallo_ia_en_pag:
                    print(f"   ⏸️ Cursor detenido en pág {pag} (reintentará en próximo turno cuando haya IA disponible).")
                else:
                    _guardar_cursor(sheets_svc, cursores, ckey, pag + 1, "ACTIVO")

        if sig_eje is not None:
            _guardar_cursor(sheets_svc, cursores, "CAZADOR|_META_EJE|ULTIMO", sig_eje, "ROTACION")
    finally:
        try:
            _flush_memoria(sheets_svc, mem_lote)
        except Exception as e:
            print(f"   [bot_cazador L874] {type(e).__name__}: {str(e)[:60]}")
        try:
            s.close()
        except Exception as e:
            print(f"   [bot_cazador L878] {type(e).__name__}: {str(e)[:60]}")

    print(
        f"\n[FIN CAZADOR v3] Joyas guardadas: {guardados} | IA enviadas: {ia_calls} | "
        f"Desc. local: {desc_local} | Desc. IA: {desc_ia} | Fallos IA: {fallos_ia} | Tiempo: {int(time.time() - inicio)}s"
    )


if __name__ == "__main__":
    main()
