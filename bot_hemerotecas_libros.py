import base64
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urljoin, urlparse
from zoneinfo import ZoneInfo

import ia_comite
import pymupdf
import requests
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

try:
    from rapidfuzz import fuzz as _rf_fuzz
except ImportError:
    _rf_fuzz = None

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


# --- 1. CONFIGURACIÓN E IDENTIFICADORES ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
COFRADIA_OBJETIVO = _sanear_env_input(os.environ.get("COFRADIA_OBJETIVO", ""))
ASUNTO_OBJETIVO = _sanear_env_input(os.environ.get("ASUNTO_OBJETIVO", ""))
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = (
    RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0]
    if "folders/" in RAW_DRIVE_ID
    else RAW_DRIVE_ID
)

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
PESTANA_MEMORIA = "Memoria_Bots"
PESTANA_CURSORES = "Cursor_Anos_Bots"

CURSOR_PREFIX = "HEMLIB3"
ANIO_INICIO_HISTORICO = 1850
MAX_BYTES_PDF_REMOTO = 45_000_000
MAX_DESCARGAS_FUENTE = 2
MAX_DESCARGAS_TOTAL = 5
MAX_CONSULTAS_IA_TURNO = 10
MAX_SEGUNDOS_TURNO = 240
MAX_TERMINOS_TURNO = 12
MAX_PAGINAS_HEMLIB = 12

_HOSTS_FALLOS: dict[str, int] = {}
_HOSTS_BLOQUEADOS: set[str] = set()


def _host_de(url: str) -> str:
    try:
        return (urlparse(url).netloc or "").lower()
    except Exception:
        return ""


def _marcar_fallo_host(url: str) -> None:
    host = _host_de(url)
    if not host:
        return
    _HOSTS_FALLOS[host] = _HOSTS_FALLOS.get(host, 0) + 1
    if _HOSTS_FALLOS[host] >= 2:
        _HOSTS_BLOQUEADOS.add(host)


def _publicar_resumen(resumen: dict[str, object]) -> None:
    print("\n[RESUMEN] " + json.dumps(resumen, ensure_ascii=False, sort_keys=True))
    destino = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not destino:
        return
    try:
        with open(destino, "a", encoding="utf-8") as fh:
            fh.write("\n### Bot Hemerotecas y Libros\n\n```json\n")
            fh.write(json.dumps(resumen, ensure_ascii=False, indent=2))
            fh.write("\n```\n")
    except OSError as exc:
        print(f"   [Resumen] No se pudo escribir step summary: {type(exc).__name__}")

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con", "un", "una", "superior"}

ACENTOS_HISTORICOS = {
    "oraciion": "oración",
    "oracion": "oración",
    "veronica": "verónica",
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

TERMINOS_POR_COFRADIA = {
    "amparo": ["Cristo del Amparo Murcia", "Cofradía del Amparo Murcia", "San Nicolás Semana Santa Murcia"],
    "fe": ["Cofradía de la Fe Murcia", "Cristo de la Fe Capuchinos Murcia"],
    "caridad": ["Cristo de la Caridad Murcia", "Cofradía de la Caridad Murcia"],
    "esperanza": ["Cristo de la Esperanza Murcia", "Cofradía de la Esperanza Murcia"],
    "perdon": ["Cofradía del Perdón Murcia", "Cristo del Perdón San Antolín Murcia"],
    "salud": ["Cristo de la Salud Murcia", "Cofradía de la Salud Murcia"],
    "rescate": ["Cristo del Rescate Murcia", "Esclavitud del Rescate Murcia"],
    "sangre": ["Archicofradía de la Sangre Murcia", "Los Coloraos Murcia", "Cristo de la Sangre Bussy Murcia"],
    "refugio": ["Cristo del Refugio Murcia", "Procesión del Silencio Murcia"],
    "jesus": ["Cofradía de Jesús Salzillo", "Nuestro Padre Jesús Nazareno Murcia"],
    "misericordia": ["Cofradía de la Misericordia Murcia", "Cristo de la Misericordia Murcia"],
    "servitas": ["Cofradía de Servitas Murcia", "Virgen de las Angustias Murcia"],
    "sepulcro": ["Santo Sepulcro Murcia", "Santo Entierro Murcia"],
    "yacente": ["Cristo Yacente Murcia", "Virgen de la Soledad Murcia"],
    "resucitado": ["Archicofradía del Resucitado Murcia", "Procesión del Resucitado Murcia"],
    "otros": ["Semana Santa Murcia", "Salzillo Murcia", "Cofradías Murcia", "Nazarenos Murcia"],
    "lunes santo": '("Cristo del Perdon" OR "San Antolin") AND Murcia',
    "martes santo": '("Cristo del Rescate" OR "Cristo de la Salud") AND Murcia',
    "miercoles santo": '("Los Coloraos" OR "Cristo de la Sangre" OR "Iglesia del Carmen") AND Murcia',
    "miércoles santo": '("Los Coloraos" OR "Cristo de la Sangre" OR "Iglesia del Carmen") AND Murcia',
    "jueves santo": '("Cristo del Refugio" OR "Silencio") AND Murcia',
    "viernes santo": '("Cofradia de Jesus" OR Salzillo OR "Santo Sepulcro" OR Servitas) AND Murcia',
    "sabado santo": '("Cristo Yacente" OR "Soledad") AND Murcia',
    "sábado santo": '("Cristo Yacente" OR "Soledad") AND Murcia',
    "domingo de ramos": '("Cristo de la Esperanza" OR "San Pedro") AND Murcia',
    "domingo de resurreccion": '("El Resucitado" OR "Santa Eulalia") AND Murcia',
    "domingo de resurrección": '("El Resucitado" OR "Santa Eulalia") AND Murcia',
    "viernes de dolores": '("Cristo del Amparo" OR "San Nicolas") AND Murcia',
    "sabado de pasion": '("Cofradia de la Fe" OR "Cristo de la Caridad") AND Murcia',
    "sábado de pasión": '("Cofradia de la Fe" OR "Cristo de la Caridad") AND Murcia',
    "estante mayor": '("estantes" OR "cabo de andas") AND (trono OR nazarenos) AND Murcia',
    "estante murciano": '("estantes" OR "cabo de andas") AND (trono OR nazarenos) AND Murcia',
    "nueva tarima": '("trono" OR "paso") AND cofradia AND Murcia',
    "nuevo paso": '("trono" OR "paso" OR escultor) AND cofradia AND Murcia',
    "nuevo trono": '("trono" OR "andas") AND cofradia AND Murcia',
}

CONTEXTO_COFRADE_ESTRICTO = {
    "semana santa",
    "cofradia",
    "cofradía",
    "archicofradia",
    "archicofradía",
    "hermandad",
    "procesion",
    "procesión",
    "procesiones",
    "nazareno",
    "nazarenos",
    "salzillo",
    "bussi",
    "roque lopez",
    "roque lópez",
    "gonzalez moreno",
    "capirote",
    "capuz",
    "estante",
    "cabo de andas",
    "cabo de varas",
    "viernes santo",
    "jueves santo",
    "miercoles santo",
    "miércoles santo",
    "martes santo",
    "lunes santo",
    "domingo de ramos",
    "santo entierro",
    "cabildo superior",
    "desfile procesional",
    "trono",
    "coloraos",
    "servitas",
}

FALSOS_POSITIVOS_ADMIN = {
    "trafico",
    "tráfico",
    "licencias de conduccion",
    "permiso de conducir",
    "carnet de conducir",
    "jefatura provincial de trafico",
    "servicio militar",
    "requisitorias",
    "pozos artesianos",
    "boletin de minas",
    "illustrated london news",
    "rescate naval",
    "naufragio",
    "boletin oficial del estado",
    "sainete",
    "comedia en",
    "drama historico",
    "drama histórico",
    "zarzuela",
    "almanaque",
    "el paso electric",
    "environmental",
    "arkansas",
    "texas",
    "bogota",
    "bogotá",
    "mexico",
    "méxico",
    "paco plaza",
    "pelicula",
    "película",
    "horror",
    "terror",
    "novela",
    "poesia",
    "poesía",
    "listado provisional",
    "adjudicacion",
    "adjudicación",
    "adjudicatarios",
    "profesores",
    "ensenanza",
    "enseñanza",
    "oposiciones",
    "aspirantes",
    "consejeria de educacion",
    "consejería de educación",
    "plaza en primaria",
}

OTROS_MUNICIPIOS = {
    "voz de fortuna",
    "sodales",
    "lvf",
    "cartagena",
    "lorca",
    "cieza",
    "jumilla",
    "yecla",
    "totana",
    "caravaca",
    "cehegin",
    "abaran",
    "bullas",
    "alhama de murcia",
    "alcantarilla",
    "molina de segura",
    "aguilas",
    "mazarron",
    "san javier",
    "san pedro del pinatar",
    "torre pacheco",
    "archena",
    "calasparra",
    "moratalla",
    "ricote",
    "ulea",
    "librilla",
    "pliego",
    "beniel",
    "santomera",
    "paso azul",
    "paso blanco",
    "marrajos",
    "californios",
    "resucitado de cartagena",
}

# Municipios que coinciden con palabras comunes del español: exigir contexto geográfico
_OTROS_MUNICIPIOS_AMBIGUOS_RE = re.compile(
    r"\b(?:"
    r"(?:voz de|de|en|municipio de|ayuntamiento de|semana santa de|balneario de)\s+fortuna"
    r"|(?:de|en|municipio de|ayuntamiento de|semana santa de|villa de)\s+blanca"
    r"|(?:de|en|municipio de|ayuntamiento de|valle de|pueblo de)\s+ojos"
    r"|(?:de|en|ciudad de|municipio de|ayuntamiento de|semana santa de)\s+mula"
    r"|(?:de|en|municipio de|ayuntamiento de|semana santa de|sierra minera de)\s+la union"
    r"|la union\s*,\s*murcia"
    r")\b"
)

MARCADORES_MURCIA_CAPITAL = {
    "ciudad de murcia",
    "capital del segura",
    "murcia capital",
    "cabildo superior de cofradias de murcia",
    "cabildo superior de cofradias",
    "san nicolas",
    "san antolin",
    "san andres",
    "san bartolome",
    "san esteban",
    "san lorenzo",
    "santa eulalia",
    "el carmen",
    "san juan de dios",
    "capuchinos",
    "iglesia de jesus",
    "museo salzillo",
    "los coloraos",
    "los salzillos",
    "semana santa de murcia",
    "semana santa murciana",
    "procesiones de murcia",
}

FALSOS_POSITIVOS_PISTA = {
    "hoguera",
    "hogueras",
    "verbena",
    "noche de san juan",
    "paso doble",
    "pasodoble",
    "partido de futbol",
    "liga de futbol",
}

PROMPT_ANALISTA_MURCIANO = """
Actúa como el Comité de Archiveros e Historiadores Veteranos de 'Las Correlativas Murcianas' especializados en la Semana Santa, cofradías, gremios e historia de la CIUDAD DE MURCIA (Murcia capital).

Término buscado: "{termino}"
Pista del catálogo del archivo (si aparece): "{pista_archivo}"

APLICA LA TÉCNICA DE "MARCAJE DE PÁRRAFOS CON LUPA" Y ANÁLISIS METICULOSO:
1. BARRIDO DE RELEVANCIA: busca Crónica y Culto, Sucesos/Accidentes/Curiosidades, Patrimonio y Economía (reales, maravedíes, pesetas, imagineros) y Citas literarias « ».
2. ÁMBITO GEOGRÁFICO ESTRICTO — SOLO MURCIA CAPITAL: Si trata de OTRO municipio (Fortuna, Cartagena, Lorca, Cieza, Jumilla, Yecla, Mula, Totana, Caravaca, etc.), responde "es_relevante": false indicando el municipio real.
3. LÉXICO MURCIANO (fuera de citas « »): usa 'estante', 'cabo de andas', 'capuz', 'enaguas', 'sená', 'cíngulo' y 'trono'/'paso'.
4. VALORACIÓN (0-10): 0-3 vacío; 4-6 ordinario; 7-8 patrimonio/estrenos; 9-10 joyas con accidentes, testamentos, pleitos o cifras exactas.
5. CERO INVENCIÓN: todo debe constar literalmente en el texto.
{regla_cofradia_objetivo}

Devuelve ESTRICTAMENTE este JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "Nombre de la cabecera, libro o revista",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de Cofradía o 'General'",
      "resumen": "Resumen riguroso basado en el documento",
      "anecdota": "Suceso, accidente o cita literal « » más valiosa",
      "valoracion": 9
    }
  ]
}
"""

_HTTP = requests.Session()
_IA_FONDOS_VISTOS = False
sheets_svc = None


def _get_sheets_svc():
    global sheets_svc
    if sheets_svc is None:
        if not SA_KEY_RAW:
            raise RuntimeError("Falta la variable de entorno GCP_SA_KEY.")
        sa_key_json = json.loads(SA_KEY_RAW)
        creds = service_account.Credentials.from_service_account_info(
            sa_key_json, scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
        sheets_svc = build("sheets", "v4", credentials=creds)
    return sheets_svc


def _log_seguro(msg: object) -> str:
    s = str(msg)
    return s.replace(WEBAPP_SECRET, "***") if WEBAPP_SECRET else s


def _ahora_es(fmt: str) -> str:
    return datetime.now(TZ_ES).strftime(fmt)


def _anio_actual_es() -> int:
    return datetime.now(TZ_ES).year


def _sheets_exec_seguro(request_obj):
    for intento in range(4):
        try:
            return request_obj.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(15 * (intento + 1))
                continue
            raise
        except (requests.exceptions.RequestException, TimeoutError, OSError):
            if intento < 3:
                time.sleep(6 * (intento + 1))
                continue
            raise


def _limpiar_str(texto: str) -> str:
    t = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(texto or ""))
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn").lower().strip()


def _slug_cursor(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _limpiar_str(texto)).strip("_")[:32]


def afinar_termino_para_repositorios(termino_raw: str) -> str:
    t = _limpiar_str(termino_raw)
    if "lunes santo" in t:
        return '("Cristo del Perdon" OR "San Antolin") AND Murcia'
    if "martes santo" in t:
        return '("Cristo del Rescate" OR "Cristo de la Salud") AND Murcia'
    if "miercoles santo" in t or "colorao" in t:
        return '("Los Coloraos" OR "Cristo de la Sangre" OR "Iglesia del Carmen") AND Murcia'
    if "jueves santo" in t or "silencio" in t:
        return '("Cristo del Refugio" OR "Silencio") AND Murcia'
    if "viernes santo" in t:
        return '("Cofradia de Jesus" OR Salzillo OR "Santo Sepulcro" OR Servitas) AND Murcia'
    if "sabado santo" in t or "soledad" in t:
        return '("Cristo Yacente" OR "Soledad") AND Murcia'
    if "domingo de ramos" in t:
        return '("Cristo de la Esperanza" OR "San Pedro") AND Murcia'
    if "resurreccion" in t or "resucitado" in t:
        return '("El Resucitado" OR "Santa Eulalia") AND Murcia'
    if "dolores" in t or "amparo" in t:
        return '("Cristo del Amparo" OR "San Nicolas") AND Murcia'
    if "pasion" in t or re.search(r"\bfe\b", t) or "caridad" in t:
        return '("Cofradia de la Fe" OR "Cristo de la Caridad") AND Murcia'
    if "estante" in t:
        return '("estantes" OR "cabo de andas") AND Murcia'
    if "trono" in t or "paso" in t or "tarima" in t:
        return '("trono" OR "paso") AND cofradia AND Murcia'
    pals = [w for w in t.split() if w not in STOP_WORDS and len(w) > 2]
    base = " ".join(pals[:3]) if pals else "Semana Santa"
    return f'("{base}") AND Murcia' if "murcia" not in base else base


def _clave_cofradia(objetivo: str) -> str:
    t = _limpiar_str(objetivo)
    if not t or t in ("general", "otros"):
        return "otros"
    if t in ("fe", "la fe"):
        return "fe"
    if t in ("jesus", "salzillo", "salzillos", "nuestro padre jesus"):
        return "jesus"
    if t in ("silencio", "el silencio"):
        return "refugio"
    if t in ("soledad", "la soledad"):
        return "yacente"
    if "amparo" in t or "san nicolas" in t:
        return "amparo"
    if "capuchinos" in t or "cristo de la fe" in t or "cofradia de la fe" in t or "hermandad de la fe" in t:
        return "fe"
    if "caridad" in t:
        return "caridad"
    # Rescate ANTES que Esperanza y Jesús (tiene M.ª Stma. de la Esperanza y N. P. Jesús del Rescate)
    if (
        "rescate" in t
        or "maria santisima de la esperanza" in t
        or "virgen de la esperanza" in t
        or "iglesia de san juan" in t
        or "parroquia de san juan" in t
    ):
        return "rescate"
    if "yacente" in t or "virgen de la luz" in t or "nuestra senora de la luz" in t or "san juan de dios" in t or "soledad" in t:
        return "yacente"
    if "esperanza" in t or "san pedro" in t:
        return "esperanza"
    if "perdon" in t or "san antolin" in t:
        return "perdon"
    if "salud" in t:
        return "salud"
    if "sangre" in t or "colorao" in t:
        return "sangre"
    if "refugio" in t or "procesion del silencio" in t or "del silencio" in t:
        return "refugio"
    if "misericordia" in t or "san esteban" in t:
        return "misericordia"
    if "servitas" in t or "angustias" in t:
        return "servitas"
    if "sepulcro" in t or "santo entierro" in t:
        return "sepulcro"
    if "resucitado" in t or "resurreccion" in t:
        return "resucitado"
    if (
        "salzillos" in t
        or "nuestro padre jesus nazareno" in t
        or "cofradia de nuestro padre jesus" in t
        or "cofradia de jesus" in t
        or "iglesia de jesus" in t
        or "padre jesus" in t
    ):
        return "jesus"
    return "otros"


def _normalizar_fecha_str(fecha_str: str) -> str:
    s = str(fecha_str or "").strip()
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12 and 1800 <= y <= 2100:
            return f"{d:02d}/{mo:02d}/{y:04d}"
    m_iso = re.search(r"\b(18\d{2}|19\d{2}|20[0-3]\d)-(\d{2})-(\d{2})\b", s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            return f"{d:02d}/{mo:02d}/{y:04d}"
    m_y = re.search(r"\b(18\d{2}|19\d{2}|20[0-3]\d)\b", s)
    return f"01/01/{m_y.group(1)}" if m_y else ""


def _tupla_fecha(fecha_str: str) -> tuple[int, int, int]:
    norm = _normalizar_fecha_str(fecha_str)
    if norm:
        d, mo, y = norm.split("/")
        return int(y), int(mo), int(d)
    return 9999, 12, 31


def _anio_de_fecha(fecha_str: str) -> int:
    t = _tupla_fecha(fecha_str)
    return t[0] if t[0] < 9999 else 0


def _clave_orden_doc(doc: dict) -> tuple:
    return _tupla_fecha(doc.get("fecha_pista") or doc.get("pista", "")), doc.get("origen", "")


def normalizar_acentos_consulta(texto: str) -> str:
    return " ".join(ACENTOS_HISTORICOS.get(p.lower(), p) for p in texto.strip().split())


def tiene_contexto_cofrade_estricto(texto: str) -> bool:
    t = _limpiar_str(texto)
    return bool(t) and any(p in t for p in CONTEXTO_COFRADE_ESTRICTO)


def es_expediente_admin_ajeno(texto: str) -> bool:
    t = _limpiar_str(texto)
    return bool(t) and any(adm in t for adm in FALSOS_POSITIVOS_ADMIN) and not tiene_contexto_cofrade_estricto(t)


def es_de_otro_municipio(texto: str) -> bool:
    t = _limpiar_str(texto)
    if not t:
        return False
    t_eval = re.sub(r"diocesis de cartagena|archivo municipal de cartagena|region de murcia", " ", t)
    tiene_otro = any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS) or bool(
        _OTROS_MUNICIPIOS_AMBIGUOS_RE.search(t_eval)
    )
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
    p = _limpiar_str(pista)
    return any(fp in p for fp in FALSOS_POSITIVOS_PISTA) and not tiene_contexto_cofrade_estricto(p)


def construir_tareas_cofradia_objetivo(cola_base: list[dict], objetivo: str) -> list[dict]:
    clave = _clave_cofradia(objetivo)
    consultas = list(TERMINOS_POR_COFRADIA.get(clave, [objetivo]))
    if ASUNTO_OBJETIVO:
        q_asunto = f"{ASUNTO_OBJETIVO} {objetivo}".strip()
        if q_asunto not in consultas:
            consultas.insert(0, q_asunto)
    if objetivo.strip() and objetivo.strip() not in consultas:
        consultas.append(objetivo.strip())
    coinciden, vistas = [], set()
    for item in cola_base:
        t_low = _limpiar_str(item["termino"])
        if clave != "otros" and (_clave_cofradia(item["termino"]) == clave or clave in t_low):
            coinciden.append(item)
            vistas.add(t_low)
    for q in consultas:
        q_low = _limpiar_str(q)
        if q_low not in vistas:
            coinciden.append({"fila": None, "termino": q, "pagina": 1, "fecha": ""})
            vistas.add(q_low)
    return coinciden


def asegurar_pestana_sheet(nombre_pestana: str, cabeceras: list) -> None:
    try:
        svc = _get_sheets_svc()
        meta = _sheets_exec_seguro(svc.spreadsheets().get(spreadsheetId=SHEET_ID))
        if nombre_pestana not in [s["properties"]["title"] for s in meta.get("sheets", [])]:
            _sheets_exec_seguro(
                svc.spreadsheets().batchUpdate(
                    spreadsheetId=SHEET_ID,
                    body={"requests": [{"addSheet": {"properties": {"title": nombre_pestana}}}]},
                )
            )
            _sheets_exec_seguro(
                svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID,
                    range=f"'{nombre_pestana}'!A1",
                    valueInputOption="RAW",
                    body={"values": [cabeceras]},
                )
            )
    except Exception as e:
        print(f"   [bot_hemerotecas L611] {type(e).__name__}: {str(e)[:60]}")


def leer_estado_hemeroteca():
    existentes, bases_existentes, fechas_cofradia, fechas_fuente, utilizados, registrados = (
        set(),
        set(),
        set(),
        set(),
        set(),
        set(),
    )
    try:
        svc = _get_sheets_svc()
        for f in (
            _sheets_exec_seguro(
                svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:J")
            ).get("values", [])
        ):
            if not f:
                continue
            arch = str(f[0]).strip() if len(f) > 0 else ""
            fecha = _normalizar_fecha_str(f[1]) if len(f) > 1 else ""
            fuente = _limpiar_str(f[2]) if len(f) > 2 else ""
            cof = _clave_cofradia(f[3]) if len(f) > 3 else "otros"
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


def leer_memoria_bots() -> set[str]:
    asegurar_pestana_sheet(PESTANA_MEMORIA, ["Clave_Doc", "Bot", "Fecha_Doc", "Estado", "Fecha_Registro"])
    try:
        svc = _get_sheets_svc()
        return {
            str(f[0]).strip()
            for f in _sheets_exec_seguro(
                svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A2:A")
            ).get("values", [])
            if f and f[0]
        }
    except Exception:
        return set()


def leer_todos_cursores() -> dict:
    asegurar_pestana_sheet(
        PESTANA_CURSORES,
        ["Clave_Cursor", "Anio_Actual", "Pagina_Actual", "Ultima_Fecha", "Estado", "Actualizado"],
    )
    anio_hoy, cache = _anio_actual_es(), {}
    try:
        svc = _get_sheets_svc()
        for idx, f in enumerate(
            _sheets_exec_seguro(
                svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A2:F")
            ).get("values", [])
        ):
            if not f or not str(f[0]).strip():
                continue
            clave = str(f[0]).strip()
            anio_raw = int(f[1]) if len(f) > 1 and str(f[1]).strip().isdigit() else ANIO_INICIO_HISTORICO
            anio = ANIO_INICIO_HISTORICO if (anio_raw < ANIO_INICIO_HISTORICO or anio_raw > anio_hoy) else anio_raw
            pag = 1 if anio != anio_raw else (int(f[2]) if len(f) > 2 and str(f[2]).strip().isdigit() else 1)
            if clave not in cache:
                cache[clave] = {
                    "fila": idx + 2,
                    "anio": anio,
                    "pagina": max(1, pag),
                    "ultima_fecha": str(f[3]).strip() if len(f) > 3 else "",
                }
    except Exception as e:
        print(f"   [bot_hemerotecas L694] {type(e).__name__}: {str(e)[:60]}")
    return cache


def obtener_cursor_cache(cache: dict, clave_cursor: str, anio_defecto: int) -> dict:
    if clave_cursor in cache:
        return cache[clave_cursor]
    return {"fila": None, "anio": anio_defecto, "pagina": 1, "ultima_fecha": ""}


def volcar_pendientes_sheets(memoria_buffer: list, updates_batch: list, nuevos_cursores: list) -> None:
    try:
        svc = _get_sheets_svc()
        if updates_batch:
            # Deduplicar por rango conservando la última actualización
            por_rango = {u["range"]: u for u in updates_batch}
            _sheets_exec_seguro(
                svc.spreadsheets().values().batchUpdate(
                    spreadsheetId=SHEET_ID,
                    body={"valueInputOption": "RAW", "data": list(por_rango.values())},
                )
            )
        if nuevos_cursores:
            _sheets_exec_seguro(
                svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{PESTANA_CURSORES}'!A:F",
                    valueInputOption="RAW",
                    body={"values": nuevos_cursores},
                )
            )
        for i in range(0, len(memoria_buffer), 200):
            _sheets_exec_seguro(
                svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{PESTANA_MEMORIA}'!A:E",
                    valueInputOption="RAW",
                    body={"values": memoria_buffer[i : i + 200]},
                )
            )
    except Exception as e:
        print(f"   [AVISO VOLCADO SHEETS] {e}")


def leer_cola_carrusel() -> list[dict]:
    svc = _get_sheets_svc()
    res = _sheets_exec_seguro(
        svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:H")
    )
    cola = []
    for idx, f in enumerate(res.get("values", [])):
        termino = f[0].strip() if len(f) > 0 and f[0] else ""
        if not termino or (len(f) > 3 and f[3].strip().upper() == "PAUSADO"):
            continue
        cola.append({
            "fila": idx + 2,
            "termino": termino,
            "pagina": max(1, int(f[6])) if len(f) > 6 and str(f[6]).strip().isdigit() else 1,
            "fecha": f[7].strip() if len(f) > 7 else "",
        })
    cola.sort(key=lambda x: x["fecha"] if x["fecha"] else "0000-00-00 00:00")
    return cola


def calcular_nombre(fecha_str, ext, existentes, bases_existentes, pista="", pag="") -> str:
    del bases_existentes  # mantenido por compatibilidad de firma
    if (not fecha_str or "desconocid" in fecha_str.lower() or "1900" in fecha_str) and pista:
        m = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
        if m:
            fecha_str = m.group(1)
    try:
        p = str(fecha_str).split("/")
        d, m_val, y = int(p[0]) or 1, int(p[1]) or 1, (p[2] if int(p[2]) > 1000 else "1900")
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


def subir_a_drive(contenido_bytes: bytes, nombre_archivo: str, mime_type: str) -> dict:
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
        r = _HTTP.post(DRIVE_UPLOAD_URL, json=payload, timeout=(10, 35))
        if r.status_code == 200 and r.text.strip().startswith("{"):
            return r.json()
    except Exception as e:
        print(f"   [ERROR DRIVE] {_log_seguro(e)}")
    return {}


def _contar_coincidencias_termino(palabras: list[str], txt_p: str) -> int:
    hits = 0
    pals_txt = set(re.findall(r"[a-z0-9]{3,}", txt_p)) if _rf_fuzz is not None else set()
    for w in palabras:
        if w in txt_p:
            hits += 1
        elif _rf_fuzz is not None and len(w) >= 6:
            if any(len(wt) >= 6 and _rf_fuzz.ratio(w, wt) >= 88 for wt in pals_txt):
                hits += 1
    return hits


def _recortar_pdf_por_termino(
    pdf_bytes: bytes, termino: str, max_pags: int = 3, pista: str = ""
) -> tuple[bytes | None, int, str, str]:
    doc = None
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        total_pags = len(doc)
        if total_pags == 0:
            return None, 0, "VACIO", ""
        muestra_txt = " ".join((doc[i].get_text("text") or "") for i in range(min(total_pags, 12))).strip()
        if total_pags > 4 and len(muestra_txt) < 120:
            if tiene_contexto_cofrade_estricto(pista) and "murcia" in _limpiar_str(pista):
                nuevo = pymupdf.open()
                try:
                    for p in range(min(total_pags, max_pags)):
                        nuevo.insert_pdf(doc, from_page=p, to_page=p)
                    return nuevo.tobytes(deflate=True), 1, "OK", ""
                finally:
                    nuevo.close()
            return None, 0, "SIN_TEXTO_OCR", ""
        if total_pags <= max_pags:
            txt_p = " ".join(
                re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", doc[i].get_text("text") or "")
                for i in range(total_pags)
            )
            if es_de_otro_municipio(txt_p) or es_expediente_admin_ajeno(txt_p):
                return None, 0, "DESCARTADO_MUNICIPIO", ""
            return pdf_bytes, 1, "OK", txt_p[:12000]

        palabras = [w for w in _limpiar_str(termino).split() if w not in STOP_WORDS and len(w) > 2]
        puntuadas = []
        for idx in range(min(total_pags, 180)):
            txt_p = _limpiar_str(doc[idx].get_text("text") or "")
            if not txt_p or es_expediente_admin_ajeno(txt_p) or ("murcia" not in txt_p and "salzillo" not in txt_p):
                continue
            hits = _contar_coincidencias_termino(palabras, txt_p)
            if hits > 0 and tiene_contexto_cofrade_estricto(txt_p) and not es_de_otro_municipio(txt_p):
                puntuadas.append((hits, idx))
        if not puntuadas:
            return None, 0, "SIN_COINCIDENCIA_TEXTO", ""

        puntuadas.sort(key=lambda x: (-x[0], x[1]))
        primera = puntuadas[0][1]
        pags_elegidas = sorted(range(primera, min(total_pags, primera + max_pags)))
        nuevo = pymupdf.open()
        try:
            txt_rec = []
            for p in pags_elegidas:
                nuevo.insert_pdf(doc, from_page=p, to_page=p)
                txt_rec.append(re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", doc[p].get_text("text") or ""))
            return nuevo.tobytes(deflate=True), pags_elegidas[0] + 1, "OK", "\n\n".join(txt_rec)[:12000]
        finally:
            nuevo.close()
    except Exception:
        return pdf_bytes, 1, "OK", ""
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception as e:
                print(f"   [bot_hemerotecas L871] {type(e).__name__}: {str(e)[:60]}")


def analizar_con_comite_ia(
    contenido_bytes,
    mime_type,
    termino,
    pista_archivo="",
    inicio=0.0,
    es_modo_demanda=False,
    texto_extra="",
):
    regla_obj = (
        f"6. FILTRO ESTRICTO DE COFRADÍA OBJETIVO: El usuario busca específicamente sobre '{COFRADIA_OBJETIVO}'. "
        "Si trata únicamente de otra cofradía distinta, responde 'es_relevante': false.\n"
        if (es_modo_demanda and COFRADIA_OBJETIVO)
        else "6. MODO CARRUSEL GENERAL: Si trata sobre CUALQUIER cofradía, imagen, escultor o historia de la Semana Santa de Murcia capital, SÍ ES RELEVANTE.\n"
    )
    prompt = (
        PROMPT_ANALISTA_MURCIANO.replace("{termino}", termino)
        .replace("{pista_archivo}", pista_archivo or "Sin metadatos previos")
        .replace("{regla_cofradia_objetivo}", regla_obj)
    )
    return ia_comite.analizar_documento_multimotor(
        contenido_bytes,
        mime_type,
        prompt,
        inicio=inicio,
        max_seg=MAX_SEGUNDOS_TURNO,
        texto_extra=texto_extra,
        preferir_texto_externo=bool(len(texto_extra.strip()) >= 350),
    )


def _sesion():
    s = cffi_requests.Session(impersonate="chrome")
    s.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9",
    })
    return s


def _descargar_pdf_seguro(s, url_pdf: str, referer: str = "") -> bytes | None:
    if _host_de(url_pdf) in _HOSTS_BLOQUEADOS:
        return None
    try:
        r = s.get(url_pdf, headers=({"Referer": referer} if referer else {}), timeout=15)
        if r.status_code != 200:
            if r.status_code in (401, 403, 429, 451) or r.status_code >= 500:
                _marcar_fallo_host(url_pdf)
            return None
        if 4000 < len(r.content) <= MAX_BYTES_PDF_REMOTO and r.content.startswith(b"%PDF"):
            return r.content
        if "html" in (r.headers.get("content-type") or "").lower() and len(r.content) < 600_000:
            html_t = r.text
            m_pdf = (
                re.search(
                    r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']([^"\']+)["\']',
                    html_t,
                    re.I,
                )
                or re.search(r'href=["\']([^"\']*/article/download/\d+/\d+(?:/\d+)?)["\']', html_t, re.I)
                or re.search(r'["\']([^"\']*\.pdf(?:\?[^"\']*)?)["\']', html_t, re.I)
            )
            if m_pdf:
                u2 = urljoin(url_pdf, m_pdf.group(1).strip())
                if u2 != url_pdf:
                    r2 = s.get(u2, headers={"Referer": url_pdf}, timeout=15)
                    if r2.status_code == 200 and 4000 < len(r2.content) <= MAX_BYTES_PDF_REMOTO and r2.content.startswith(b"%PDF"):
                        return r2.content
    except Exception as e:
        _marcar_fallo_host(url_pdf)
        print(f"   [bot_hemerotecas L939] {type(e).__name__}: {str(e)[:60]}")
    return None


def _hash_corto_estable(texto: str) -> str:
    # MD5 conservado intencionadamente para compatibilidad con claves ya guardadas en Memoria_Bots
    return hashlib.md5(texto.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]


def buscar_en_archive_org(s, termino: str, pagina: int, anio_desde: int = 1850):
    global _IA_FONDOS_VISTOS
    del anio_desde  # reservado para futuras consultas filtradas por rango
    candidatos, vistos = [], set()
    q_afinado = afinar_termino_para_repositorios(termino)
    queries = [
        f"({q_afinado}) AND mediatype:texts",
        '(title:(Murcia) OR description:(Murcia)) AND ("Semana Santa" OR Salzillo OR cofradia OR procesion OR "Pasion Murciana") AND mediatype:texts',
    ]
    for idx_q, q_ia in enumerate(queries):
        if idx_q == 1 and _IA_FONDOS_VISTOS:
            break
        if idx_q == 1:
            _IA_FONDOS_VISTOS = True
        try:
            r = s.get(
                "https://archive.org/advancedsearch.php",
                params={
                    "q": q_ia,
                    "fl[]": ["identifier", "title", "date", "year"],
                    "sort[]": "downloads desc",
                    "rows": "10",
                    "start": str((max(1, pagina) - 1) * 10),
                    "output": "json",
                },
                timeout=12,
            )
            if r.status_code == 200:
                docs = r.json().get("response", {}).get("docs", [])
                for d in docs:
                    ident = str(d.get("identifier", "")).strip()
                    titulo = str(d.get("title", "")).strip()
                    if not ident or ident in vistos or es_de_otro_municipio(f"{ident} {titulo}") or es_expediente_admin_ajeno(titulo):
                        continue
                    vistos.add(ident)
                    fecha_raw = str(d.get("date") or d.get("year") or "").strip()
                    fecha_pista = _normalizar_fecha_str(fecha_raw)
                    candidatos.append({
                        "clave_doc": f"IA:{ident}",
                        "origen": "IA",
                        "fuente": "Internet Archive",
                        "identifier": ident,
                        "fecha_pista": fecha_pista,
                        "pista": f"Archive.org ({fecha_pista or fecha_raw}) | {titulo[:200]}",
                    })
                if docs:
                    break
        except Exception as e:
            print(f"   [bot_hemerotecas L996] {type(e).__name__}: {str(e)[:60]}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def descargar_archive_org(s, doc: dict, termino: str):
    ident = doc["identifier"]
    try:
        r_meta = s.get(f"https://archive.org/metadata/{ident}/files", timeout=12)
        if r_meta.status_code != 200:
            return None, None, None, ""
        pdfs = [
            f
            for f in r_meta.json().get("result", [])
            if str(f.get("name", "")).lower().endswith(".pdf")
            and str(f.get("size", "0")).isdigit()
            and 10_000 < int(f["size"]) < MAX_BYTES_PDF_REMOTO
        ]
        if not pdfs:
            return None, None, None, ""
        pdfs.sort(key=lambda x: (0 if "text pdf" in str(x.get("format", "")).lower() else 1, int(x["size"])))
        pdf_bytes = _descargar_pdf_seguro(s, f"https://archive.org/download/{ident}/{quote(pdfs[0]['name'])}")
        if not pdf_bytes:
            return None, None, None, ""
        pdf_rec, pag_match, estado, txt_rec = _recortar_pdf_por_termino(
            pdf_bytes, termino, max_pags=3, pista=doc.get("pista", "")
        )
        if estado in ("DESCARTADO_OCR", "SIN_COINCIDENCIA_TEXTO", "SIN_TEXTO_OCR", "DESCARTADO_MUNICIPIO"):
            return None, None, estado, ""
        if pdf_rec:
            doc["pagina_match"] = pag_match
            print(f"   -> PDF Archive.org ({ident}, pág ~{pag_match}, {len(pdf_rec) // 1024} KB)")
            return pdf_rec, "pdf", "application/pdf", txt_rec
    except Exception as e:
        print(f"   [bot_hemerotecas L1030] {type(e).__name__}: {str(e)[:60]}")
    return None, None, None, ""


def buscar_en_europeana(s, termino: str, pagina: int):
    api_key = os.environ.get("EUROPEANA_API_KEY", "").strip()
    if not api_key:
        return []
    candidatos, vistos = [], set()
    q_eur = f"{afinar_termino_para_repositorios(termino)} AND (Salzillo OR \"Semana Santa\" OR Murcia)"
    try:
        r = s.get(
            "https://api.europeana.eu/record/v2/search.json",
            params={
                "wskey": api_key,
                "query": q_eur,
                "qf": 'TYPE:"TEXT"',
                "reusability": "open",
                "rows": "10",
                "start": str((max(1, pagina) - 1) * 10),
            },
            timeout=12,
        )
        if r.status_code != 200:
            return []
        for it in r.json().get("items") or []:
            eid = str(it.get("id") or "").strip()
            titulo = " ".join(str(x) for x in (it.get("title") or []))[:200]
            if not eid or eid in vistos or es_de_otro_municipio(titulo) or es_expediente_admin_ajeno(titulo):
                continue
            url_pdf = ""
            for u in it.get("edmIsShownBy") or []:
                if str(u).lower().split("?")[0].endswith(".pdf"):
                    url_pdf = str(u)
                    break
            if not url_pdf:
                continue
            vistos.add(eid)
            fecha_raw = str(it.get("year") or "")
            fecha_pista = _normalizar_fecha_str(fecha_raw)
            candidatos.append({
                "clave_doc": f"EU:{eid}",
                "origen": "EU",
                "fuente": "Europeana",
                "url_pdf": url_pdf,
                "fecha_pista": fecha_pista,
                "pista": f"Europeana ({fecha_pista or fecha_raw}) | {titulo}",
            })
    except Exception as e:
        print(f"   [bot_hemerotecas Europeana] {type(e).__name__}: {str(e)[:60]}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def buscar_en_um_academico(s, termino: str, pagina: int):
    candidatos, vistos = [], set()
    q_afinado = afinar_termino_para_repositorios(termino).replace('"', "").replace(" AND ", " ").replace(" OR ", " ")
    pals = [w for w in _limpiar_str(q_afinado).split() if w not in STOP_WORDS and len(w) > 2]
    q_base = " ".join(pals[:3]) if pals else "semana santa murcia"
    q_dig = q_base if "murcia" in q_base else f"{q_base} murcia"

    for p_try in ([pagina, 1] if pagina > 1 else [1]):
        try:
            r = s.get(
                "https://digitum.um.es/digitum_server/api/discover/search/objects",
                params={"query": q_dig, "sort": "dc.date.issued,ASC", "size": "10", "page": str(max(0, p_try - 1))},
                headers={"Accept": "application/json"},
                timeout=12,
            )
            if r.status_code == 200 and "json" in r.headers.get("content-type", "").lower():
                objs = r.json().get("_embedded", {}).get("searchResult", {}).get("_embedded", {}).get("objects", [])
                for obj in objs:
                    item = obj.get("_embedded", {}).get("indexableObject", {})
                    uuid, titulo = item.get("uuid"), item.get("name", "")
                    if not uuid or uuid in vistos or es_de_otro_municipio(titulo) or es_expediente_admin_ajeno(titulo):
                        continue
                    vistos.add(uuid)
                    fecha_vals = item.get("metadata", {}).get("dc.date.issued", [])
                    fecha_raw = fecha_vals[0].get("value", "") if fecha_vals else ""
                    fecha_pista = _normalizar_fecha_str(fecha_raw)
                    candidatos.append({
                        "clave_doc": f"DIG:{uuid}",
                        "origen": "UM",
                        "fuente": "DIGITUM Universidad de Murcia",
                        "uuid_digitum": uuid,
                        "fecha_pista": fecha_pista,
                        "pista": f"DIGITUM UM ({fecha_pista or fecha_raw}) | {titulo[:200]}",
                    })
                if objs:
                    break
        except Exception as e:
            print(f"   [bot_hemerotecas L1071] {type(e).__name__}: {str(e)[:60]}")

    for rev in ("imafronte", "rmu", "analeshc", "estudiosromanicos", "monteagudo"):
        try:
            r_ojs = s.get(
                f"https://revistas.um.es/{rev}/search/search",
                params={"query": q_base, "searchPage": str(pagina)},
                timeout=8,
            )
            if r_ojs.status_code == 200:
                for a in BeautifulSoup(r_ojs.text, "html.parser").find_all("a", href=re.compile(r"/article/view/\d+", re.I)):
                    u = urljoin("https://revistas.um.es", a["href"].split("#")[0])
                    if u in vistos:
                        continue
                    txt = re.sub(r"\s+", " ", (a.find_parent(["div", "li", "article"]) or a).get_text(" ", strip=True))[:240]
                    if es_de_otro_municipio(txt) or es_expediente_admin_ajeno(txt):
                        continue
                    vistos.add(u)
                    fecha_pista = _normalizar_fecha_str(txt)
                    candidatos.append({
                        "clave_doc": f"REVUM:{u.split('/')[-1]}",
                        "origen": "UM",
                        "fuente": "Revistas Universidad de Murcia",
                        "url_ojs": u,
                        "fecha_pista": fecha_pista,
                        "pista": f"Revistas UM/{rev} ({fecha_pista}) | {txt[:200]}",
                    })
        except Exception as e:
            print(f"   [bot_hemerotecas L1099] {type(e).__name__}: {str(e)[:60]}")

    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def descargar_um_academico(s, doc: dict, termino: str):
    try:
        u_pdf = ""
        if doc.get("uuid_digitum"):
            r_bundles = s.get(
                f"https://digitum.um.es/digitum_server/api/core/items/{doc['uuid_digitum']}/bundles",
                headers={"Accept": "application/json"},
                timeout=12,
            )
            if r_bundles.status_code == 200 and "json" in r_bundles.headers.get("content-type", "").lower():
                for b in r_bundles.json().get("_embedded", {}).get("bundles", []):
                    if b.get("name") == "ORIGINAL":
                        href_bs = b.get("_links", {}).get("bitstreams", {}).get("href")
                        if href_bs:
                            r_bs = s.get(href_bs, headers={"Accept": "application/json"}, timeout=12)
                            if r_bs.status_code == 200 and "json" in r_bs.headers.get("content-type", "").lower():
                                for bs in r_bs.json().get("_embedded", {}).get("bitstreams", []):
                                    if str(bs.get("name", "")).lower().endswith(".pdf"):
                                        u_pdf = bs.get("_links", {}).get("content", {}).get("href", "")
                                        break
                    if u_pdf:
                        break
        elif doc.get("url_ojs"):
            r_art = s.get(doc["url_ojs"], timeout=12)
            if r_art.status_code == 200:
                m_gal = re.search(r'href=["\']([^"\']*/article/view/\d+/\d+)["\']', r_art.text, re.I)
                if m_gal:
                    u_pdf = urljoin(doc["url_ojs"], m_gal.group(1)).replace("/article/view/", "/article/download/")
        if not u_pdf:
            return None, None, None, ""
        pdf_bytes = _descargar_pdf_seguro(s, u_pdf, referer=doc.get("url_ojs", ""))
        if not pdf_bytes:
            return None, None, None, ""
        pdf_rec, pag_match, estado, txt_rec = _recortar_pdf_por_termino(
            pdf_bytes, termino, max_pags=3, pista=doc.get("pista", "")
        )
        if estado in ("DESCARTADO_OCR", "SIN_COINCIDENCIA_TEXTO", "SIN_TEXTO_OCR", "DESCARTADO_MUNICIPIO"):
            return None, None, estado, ""
        if pdf_rec:
            doc["pagina_match"] = pag_match
            print(f"   -> PDF UM recortado (pág ~{pag_match}, {len(pdf_rec) // 1024} KB)")
            return pdf_rec, "pdf", "application/pdf", txt_rec
    except Exception as e:
        print(f"   [bot_hemerotecas L1148] {type(e).__name__}: {str(e)[:60]}")
    return None, None, None, ""


def buscar_en_openalex_pdf(s, termino: str, pagina: int):
    candidatos, vistos = [], set()
    q_afinado = afinar_termino_para_repositorios(termino).replace('"', "").replace(" AND ", " ").replace(" OR ", " ")
    pals = [w for w in _limpiar_str(q_afinado).split() if w not in STOP_WORDS and len(w) > 2]
    q_oa = " ".join(pals[:4]) if pals else "semana santa murcia"
    if "murcia" not in q_oa:
        q_oa += " murcia"

    for flt in ("is_oa:true,language:es", "is_oa:true"):
        try:
            r = s.get(
                "https://api.openalex.org/works",
                params={"search": q_oa, "filter": flt, "per-page": "10", "page": str(max(1, pagina))},
                headers={"User-Agent": "CorrelativasMurcianasBot/2.0 (mailto:archivo@correlativas.es)"},
                timeout=12,
            )
            if r.status_code != 200:
                continue
            for w in r.json().get("results", []):
                wid = str(w.get("id") or "").split("/")[-1]
                tit = str(w.get("title") or "").strip()
                if not wid or not tit or wid in vistos or es_de_otro_municipio(tit) or es_expediente_admin_ajeno(tit):
                    continue
                pdf_u = (
                    ((w.get("best_oa_location") or {}).get("pdf_url"))
                    or ((w.get("primary_location") or {}).get("pdf_url"))
                    or next((loc["pdf_url"] for loc in (w.get("locations") or []) if loc.get("pdf_url")), "")
                )
                if not pdf_u or "digitum.um.es" in pdf_u:
                    continue
                combo_txt = f"{tit} {' '.join((w.get('abstract_inverted_index') or {}).keys())}"
                if not (tiene_contexto_cofrade_estricto(combo_txt) or "murcia" in _limpiar_str(tit)):
                    continue
                vistos.add(wid)
                anio_w = str(w.get("publication_year") or "")
                fuente_w = (((w.get("primary_location") or {}).get("source") or {}).get("display_name")) or "OpenAlex / Revista Académica"
                candidatos.append({
                    "clave_doc": f"OA:{wid}",
                    "origen": "OA",
                    "fuente": fuente_w[:80],
                    "url_pdf": pdf_u,
                    "fecha_pista": _normalizar_fecha_str(anio_w),
                    "pista": f"OpenAlex/{fuente_w[:35]} ({anio_w}) | {tit[:180]}",
                })
            if candidatos:
                break
        except Exception as e:
            print(f"   [bot_hemerotecas L1199] {type(e).__name__}: {str(e)[:60]}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def buscar_en_hemerotecas_web_pdf(s, termino: str, pagina: int):
    candidatos, vistos = [], set()
    pals = [w for w in _limpiar_str(re.sub(r"[()\[\]]", " ", termino)).split() if w not in STOP_WORDS and len(w) > 2]
    q_web = " ".join(pals[:4]) if pals else termino
    if "murcia" not in _limpiar_str(q_web):
        q_web += " murcia"

    ddgs_cls = None
    try:
        from ddgs import DDGS as ddgs_cls
    except Exception:
        try:
            from duckduckgo_search import DDGS as ddgs_cls
        except Exception:
            ddgs_cls = None

    if ddgs_cls is not None and pagina <= 2:
        q_ddg = (
            f"{q_web} filetype:pdf "
            "(site:dialnet.unirioja.es OR site:prensahistorica.mcu.es OR site:bne.es "
            "OR site:regmurcia.com OR site:cervantesvirtual.com OR site:archivogeneral.carm.es)"
        )
        # 1ª consulta: dominios de hemeroteca; si no da nada, 2 reintentos abiertos (DDGS a veces devuelve 0 con site:)
        consultas_ddg = (
            (q_ddg, 8),
            (f"{q_web} hemeroteca pdf", 6),
            (f"{q_web} pdf", 6),
        )
        for idx_ddg, (q_try, max_r) in enumerate(consultas_ddg):
            if idx_ddg > 0 and candidatos:
                break
            try:
                resultados = list(ddgs_cls(timeout=12).text(q_try, region="es-es", max_results=max_r) or [])
                for it in resultados:
                    u = (it.get("href") or it.get("url") or "").strip()
                    tit = (it.get("title") or "").strip()
                    body_it = (it.get("body") or "").strip()
                    combo = _limpiar_str(f"{tit} {body_it} {u}")
                    if (
                        not u.startswith("http")
                        or u in vistos
                        or es_de_otro_municipio(f"{tit} {u}")
                        or es_expediente_admin_ajeno(tit)
                        or ("murcia" not in combo and "salzillo" not in combo)
                    ):
                        continue
                    vistos.add(u)
                    h_u = _hash_corto_estable(u)
                    fecha_p = _normalizar_fecha_str(f"{tit} {body_it}")
                    fuente_web = (
                        "Dialnet"
                        if "dialnet" in u
                        else (
                            "Proyecto Carmesí / RegMurcia"
                            if "regmurcia" in u
                            else (
                                "Prensa Histórica MCU"
                                if "prensahistorica" in u
                                else ("BNE / Hemeroteca Digital" if "bne.es" in u else "Hemeroteca Histórica ES")
                            )
                        )
                    )
                    candidatos.append({
                        "clave_doc": f"WEB:{h_u}",
                        "origen": "WEB",
                        "fuente": fuente_web,
                        "url_pdf": u,
                        "fecha_pista": fecha_p,
                        "pista": f"Portal ES ({fecha_p or 'PDF'}) | {tit[:190]}",
                    })
            except Exception as e:
                print(f"   [bot_hemerotecas L1266] {type(e).__name__}: {str(e)[:60]}")

    try:
        rw = s.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srnamespace": "6",
                "srsearch": f"{q_web} filetype:pdf",
                "srlimit": "5",
                "format": "json",
            },
            timeout=10,
        )
        if rw.status_code == 200:
            for hit in (rw.json().get("query") or {}).get("search") or []:
                tit_f = str(hit.get("title") or "")
                tl = _limpiar_str(tit_f)
                if (
                    not tl.endswith(".pdf")
                    or tit_f in vistos
                    or not (
                        ("murcia" in tl or "salzillo" in tl)
                        and any(k in tl for k in ("semana", "cofrad", "salzillo", "nazaren", "cristo", "virgen", "iglesia", "procesi"))
                    )
                ):
                    continue
                ri = s.get(
                    "https://commons.wikimedia.org/w/api.php",
                    params={"action": "query", "titles": tit_f, "prop": "imageinfo", "iiprop": "url", "format": "json"},
                    timeout=10,
                )
                if ri.status_code != 200:
                    continue
                for pg in ((ri.json().get("query") or {}).get("pages") or {}).values():
                    u_pdf = (pg.get("imageinfo") or [{}])[0].get("url", "")
                    if u_pdf:
                        vistos.add(tit_f)
                        h_t = _hash_corto_estable(tit_f)
                        candidatos.append({
                            "clave_doc": f"WCPDF:{h_t}",
                            "origen": "WEB",
                            "fuente": "Wikimedia Commons PDF",
                            "url_pdf": u_pdf,
                            "fecha_pista": _normalizar_fecha_str(tit_f),
                            "pista": f"Wikimedia PDF | {tit_f[:180]}",
                        })
    except Exception as e:
        print(f"   [bot_hemerotecas L1315] {type(e).__name__}: {str(e)[:60]}")

    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def descargar_pdf_generico(s, doc: dict, termino: str):
    u_pdf = doc.get("url_pdf", "")
    if not u_pdf:
        return None, None, None, ""
    pdf_bytes = _descargar_pdf_seguro(s, u_pdf)
    if not pdf_bytes:
        return None, None, None, ""
    pdf_rec, pag_match, estado, txt_rec = _recortar_pdf_por_termino(
        pdf_bytes, termino, max_pags=3, pista=doc.get("pista", "")
    )
    if estado in ("DESCARTADO_OCR", "SIN_COINCIDENCIA_TEXTO", "SIN_TEXTO_OCR", "DESCARTADO_MUNICIPIO"):
        return None, None, estado, ""
    if pdf_rec:
        doc["pagina_match"] = pag_match
        print(f"   -> PDF {doc['origen']} recortado (pág ~{pag_match}, {len(pdf_rec) // 1024} KB)")
        return pdf_rec, "pdf", "application/pdf", txt_rec
    return None, None, None, ""


def _parse_valoracion(val) -> int:
    m = re.search(r"\d+", str(val))
    return max(1, min(10, int(m.group()))) if m else 5


def _es_relevante(datos_ia: dict) -> bool:
    val = datos_ia.get("es_relevante", True)
    return val if isinstance(val, bool) else str(val).strip().lower() in {"true", "1", "si", "sí"}


def main() -> None:
    global _IA_FONDOS_VISTOS
    _IA_FONDOS_VISTOS = False
    inicio = time.time()
    print("==========================================================")
    print("  BOT HEMEROTECAS Y LIBROS v3.3 (MD5 ESTABLE + FILTRO FINO)")
    print(f"  Proveedores IA: {ia_comite.resumen_proveedores_activos()}")
    print(f"  Objetivo: {COFRADIA_OBJETIVO or 'Modo Carrusel Auto'}")
    print("==========================================================")

    existentes, bases_existentes, fechas_cofradia, _, utilizados, registrados = leer_estado_hemeroteca()
    memoria_vistos = leer_memoria_bots()
    cursores_cache = leer_todos_cursores()
    cola = leer_cola_carrusel()

    modo_demanda = bool(COFRADIA_OBJETIVO) and (
        bool(ASUNTO_OBJETIVO)
        or _limpiar_str(COFRADIA_OBJETIVO) not in ("semana santa de murcia", "semana santa murcia", "general")
    )
    cof_key = _clave_cofradia(COFRADIA_OBJETIVO) if modo_demanda else "AUTO"
    cursor_base = obtener_cursor_cache(cursores_cache, f"{CURSOR_PREFIX}|{cof_key}", ANIO_INICIO_HISTORICO)

    if modo_demanda:
        cola = construir_tareas_cofradia_objetivo(cola, COFRADIA_OBJETIVO)
    if not cola:
        print("⚠️ No hay términos activos en 'Control_Bot'.")
        return

    s = _sesion()
    svc = _get_sheets_svc()
    guardados_total = 0
    guardados_por_origen = {"IA": 0, "UM": 0, "OA": 0, "WEB": 0, "EU": 0}
    consultas_ia = saltados_memoria = terminos_procesados = 0
    descartes: dict[str, int] = {}
    fuentes_estado: dict[str, dict[str, int]] = {}

    def _descarte(motivo: str) -> None:
        descartes[motivo] = descartes.get(motivo, 0) + 1

    def _fuente_estado(nombre: str, campo: str) -> None:
        est = fuentes_estado.setdefault(nombre, {"candidatos": 0})
        est[campo] = est.get(campo, 0) + 1
    anio_actual_hoy = _anio_actual_es()
    memoria_buffer: list[list] = []
    updates_batch: list[dict] = []
    nuevos_cursores: dict[str, list] = {}

    def _cola_memoria(clave_doc: str, fecha_doc: str, estado: str) -> None:
        if clave_doc:
            memoria_buffer.append([clave_doc, "HEMLIB", fecha_doc, estado, _ahora_es("%Y-%m-%d %H:%M")])

    def _cola_cursor_y_control(cursor_key, cursor_info, anio_c, pag_s, ult_f, estado_c, fila_ctrl) -> None:
        ahora = _ahora_es("%Y-%m-%d %H:%M")
        anio_limpio = max(ANIO_INICIO_HISTORICO, min(anio_actual_hoy, int(anio_c or ANIO_INICIO_HISTORICO)))
        pag_limpia = max(1, int(pag_s or 1))
        vals = [cursor_key, anio_limpio, pag_limpia, ult_f or cursor_info.get("ultima_fecha", ""), estado_c, ahora]
        if cursor_info.get("fila"):
            updates_batch.append({
                "range": f"'{PESTANA_CURSORES}'!A{cursor_info['fila']}:F{cursor_info['fila']}",
                "values": [vals],
            })
        else:
            nuevos_cursores[cursor_key] = vals
            cursores_cache[cursor_key] = {
                "fila": None,
                "anio": anio_limpio,
                "pagina": pag_limpia,
                "ultima_fecha": ult_f or cursor_info.get("ultima_fecha", ""),
            }
        if not modo_demanda and fila_ctrl:
            updates_batch.append({
                "range": f"'{PESTANA_CONTROL}'!G{fila_ctrl}:H{fila_ctrl}",
                "values": [[pag_limpia, ahora]],
            })

    try:
        for tarea in cola:
            if (
                guardados_total >= MAX_DESCARGAS_TOTAL
                or consultas_ia >= MAX_CONSULTAS_IA_TURNO
                or (time.time() - inicio) > MAX_SEGUNDOS_TURNO
                or terminos_procesados >= MAX_TERMINOS_TURNO
            ):
                break
            termino, fila = tarea["termino"], tarea["fila"]
            terminos_procesados += 1
            cursor_key = f"{CURSOR_PREFIX}|{cof_key}|{_slug_cursor(termino)}"
            cursor_info = obtener_cursor_cache(cursores_cache, cursor_key, cursor_base["anio"])
            anio_cursor, pagina, ultima_fecha_procesada = (
                cursor_info["anio"],
                cursor_info["pagina"],
                cursor_info["ultima_fecha"],
            )
            if pagina > MAX_PAGINAS_HEMLIB:
                pagina = 1

            print(
                f"\n🔍 [BÚSQUEDA] '{termino}' | Pág: {pagina} | Modo: {'DEMANDA' if modo_demanda else 'CARRUSEL_AUTO'}"
            )
            cands_ia = (
                buscar_en_archive_org(s, termino, pagina, anio_desde=anio_cursor)
                if guardados_por_origen["IA"] < MAX_DESCARGAS_FUENTE
                else []
            )
            cands_um = (
                buscar_en_um_academico(s, termino, pagina)
                if guardados_por_origen["UM"] < MAX_DESCARGAS_FUENTE
                else []
            )
            cands_oa = (
                buscar_en_openalex_pdf(s, termino, pagina)
                if guardados_por_origen["OA"] < MAX_DESCARGAS_FUENTE
                else []
            )
            cands_web = (
                buscar_en_hemerotecas_web_pdf(s, termino, pagina)
                if guardados_por_origen["WEB"] < MAX_DESCARGAS_FUENTE
                else []
            )
            cands_eu = (
                buscar_en_europeana(s, termino, pagina)
                if guardados_por_origen["EU"] < MAX_DESCARGAS_FUENTE
                else []
            )
            for nombre_f, lista_f in (
                ("Internet Archive", cands_ia),
                ("Europeana", cands_eu),
                ("UM", cands_um),
                ("OpenAlex", cands_oa),
                ("Web", cands_web),
            ):
                if lista_f:
                    _fuente_estado(nombre_f, "candidatos")
                    _fuente_estado(nombre_f, "terminos_con_candidatos")

            def _filtrar(lista):
                nonlocal saltados_memoria
                val = []
                for doc in lista:
                    clave_doc = doc.get("clave_doc", "")
                    fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
                    if clave_doc and clave_doc in memoria_vistos:
                        saltados_memoria += 1
                        _descarte("memoria")
                        continue
                    if (
                        modo_demanda
                        and cof_key not in ("", "otros", "AUTO")
                        and fecha_pista
                        and (fecha_pista, cof_key) in fechas_cofradia
                    ):
                        saltados_memoria += 1
                        if clave_doc:
                            memoria_vistos.add(clave_doc)
                        continue
                    val.append(doc)
                return val

            combinados = sorted(
                _filtrar(cands_ia)[:4]
                + _filtrar(cands_eu)[:4]
                + _filtrar(cands_um)[:4]
                + _filtrar(cands_oa)[:4]
                + _filtrar(cands_web)[:4],
                key=_clave_orden_doc,
            )
            if not combinados:
                hay_brutos = (len(cands_ia) + len(cands_eu) + len(cands_um) + len(cands_oa) + len(cands_web)) > 0
                sig_pag = (pagina + 1) if (hay_brutos and pagina < MAX_PAGINAS_HEMLIB) else 1
                _cola_cursor_y_control(
                    cursor_key,
                    cursor_info,
                    anio_cursor,
                    sig_pag,
                    ultima_fecha_procesada,
                    "AVANZANDO_VISTOS" if hay_brutos else "SIN_NUEVOS",
                    fila,
                )
                continue

            for doc in combinados:
                if (
                    guardados_total >= MAX_DESCARGAS_TOTAL
                    or consultas_ia >= MAX_CONSULTAS_IA_TURNO
                    or (time.time() - inicio) > MAX_SEGUNDOS_TURNO
                ):
                    break
                orig = doc["origen"]
                if guardados_por_origen.get(orig, 0) >= MAX_DESCARGAS_FUENTE:
                    continue
                clave_doc = doc.get("clave_doc", "")
                fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
                pista = doc.get("pista", "")
                fuente_doc_limpia = _limpiar_str(doc.get("fuente", ""))
                if clave_doc and clave_doc in memoria_vistos:
                    continue
                if (
                    modo_demanda
                    and cof_key not in ("", "otros", "AUTO")
                    and fecha_pista
                    and (fecha_pista, fuente_doc_limpia, cof_key) in utilizados
                ):
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                    continue
                if es_falso_positivo_obvio(pista):
                    _descarte("falso_positivo")
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        _cola_memoria(clave_doc, fecha_pista, "DESCARTADO_PISTA")
                    continue

                if orig == "IA":
                    contenido, ext, mime, txt_rec = descargar_archive_org(s, doc, termino)
                elif orig == "UM":
                    contenido, ext, mime, txt_rec = descargar_um_academico(s, doc, termino)
                else:
                    contenido, ext, mime, txt_rec = descargar_pdf_generico(s, doc, termino)

                if mime in ("DESCARTADO_OCR", "SIN_COINCIDENCIA_TEXTO", "SIN_TEXTO_OCR", "DESCARTADO_MUNICIPIO"):
                    _descarte(mime.lower())
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        _cola_memoria(clave_doc, fecha_pista, mime)
                    continue
                if not contenido:
                    _descarte("descarga_fallida")
                    continue
                if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                    break

                datos_ia = analizar_con_comite_ia(
                    contenido,
                    mime,
                    termino,
                    pista,
                    inicio=inicio,
                    es_modo_demanda=modo_demanda,
                    texto_extra=txt_rec,
                )
                prov_us = ia_comite.obtener_ultimo_proveedor() or "ninguno"
                consultas_ia += 1
                if not datos_ia:
                    _descarte("sin_ia")
                    continue
                if not _es_relevante(datos_ia):
                    _descarte("no_relevante")
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        _cola_memoria(clave_doc, fecha_pista, "DESCARTADO_IA")
                    continue

                fecha_doc = datos_ia.get("fecha_publicacion") or doc.get("fecha_pista") or "01/01/1900"
                fecha_norm = _normalizar_fecha_str(fecha_doc) or fecha_pista
                periodico = datos_ia.get("periodico") or doc["fuente"]
                per_limpio = _limpiar_str(periodico)

                filas_a_guardar = []
                for it in datos_ia.get("analisis") or []:
                    if not isinstance(it, dict):
                        continue
                    if not str(it.get("resumen") or "").strip() and not str(it.get("anecdota") or "").strip():
                        continue
                    cof_it = _clave_cofradia(it.get("cofradia", ""))
                    ya_util = (fecha_norm, per_limpio, cof_it) in utilizados or (
                        cof_it != "otros" and (fecha_norm, cof_it) in utilizados
                    )
                    ya_reg = (fecha_norm, per_limpio, cof_it) in registrados
                    if not ya_util and not ya_reg:
                        filas_a_guardar.append(it)

                if not filas_a_guardar:
                    _descarte("ya_registrado")
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        _cola_memoria(clave_doc, fecha_norm, "DESCARTADO_YA_REGISTRADO")
                    continue

                nombre_def = calcular_nombre(
                    fecha_doc, ext, existentes, bases_existentes, pista, doc.get("pagina_match", "")
                )
                up_res = subir_a_drive(contenido, nombre_def, mime) or {}
                drive_url = up_res.get("url") or (
                    f"https://drive.google.com/file/d/{up_res['id']}/view" if up_res.get("id") else ""
                )
                if not drive_url:
                    print(f"   [AVISO] {nombre_def} se guarda en Hemeroteca sin URL de Drive (falló subida).")
                fecha_hoy = _ahora_es("%d/%m/%Y")

                filas = []
                for it in filas_a_guardar:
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
                        f"BOT-HEMLIB ({fecha_hoy})",
                        drive_url,
                    ])
                    registrados.add((fecha_norm, per_limpio, _clave_cofradia(cof_res)))

                _sheets_exec_seguro(
                    svc.spreadsheets().values().append(
                        spreadsheetId=SHEET_ID,
                        range=f"'{PESTANA_DATOS}'!A:J",
                        valueInputOption="RAW",
                        body={"values": filas},
                    )
                )
                existentes.add(nombre_def)
                bases_existentes.add(re.sub(r"^\d+-", "", nombre_def).lower())
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    _cola_memoria(clave_doc, fecha_norm, "GUARDADO")
                if fecha_norm:
                    ultima_fecha_procesada = fecha_norm
                    anio_e = _anio_de_fecha(fecha_norm)
                    if anio_cursor < anio_e <= anio_actual_hoy:
                        anio_cursor = anio_e
                guardados_total += 1
                guardados_por_origen[orig] = guardados_por_origen.get(orig, 0) + 1
                _descarte("guardado")
                print(f"   ✓ [GUARDADO {guardados_total}/{MAX_DESCARGAS_TOTAL}] [{prov_us}] {nombre_def}")

            _cola_cursor_y_control(cursor_key, cursor_info, anio_cursor, pagina + 1, ultima_fecha_procesada, "ACTIVO", fila)
    finally:
        volcar_pendientes_sheets(memoria_buffer, updates_batch, list(nuevos_cursores.values()))
        try:
            s.close()
        except Exception as e:
            print(f"   [bot_hemerotecas L1652] {type(e).__name__}: {str(e)[:60]}")

    print(
        f"\n[FIN HEMLIB v3.3] {int(time.time() - inicio)}s | Guardados: {guardados_total} "
        f"({guardados_por_origen}) | Saltados: {saltados_memoria}"
    )
    _publicar_resumen({
        "proceso": "bot_hemerotecas_libros",
        "guardados": guardados_total,
        "guardados_por_origen": guardados_por_origen,
        "consultas_ia": consultas_ia,
        "terminos": terminos_procesados,
        "segundos": int(time.time() - inicio),
        "fuentes": fuentes_estado,
        "descartes": descartes,
        "hosts_bloqueados": sorted(_HOSTS_BLOQUEADOS),
    })


if __name__ == "__main__":
    main()