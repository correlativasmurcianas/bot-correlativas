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
from urllib.parse import quote, urljoin, urlparse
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
PESTANA_MEMORIA = "Memoria_Bots"
PESTANA_CURSORES = "Cursor_Anos_Bots"

ANIO_INICIO_HISTORICO = 1850
ANIO_MIN_REVISTAS_MN = 2015
MAX_BYTES_PDF_REMOTO = 45_000_000
MAX_DESCARGAS_FUENTE = 1
MAX_DESCARGAS_TOTAL = 4
MAX_CONSULTAS_IA_TURNO = 8
MAX_SEGUNDOS_TURNO = 220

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

TERMINOS_POR_COFRADIA = {
    "amparo": ["Cristo del Amparo Murcia", "Cofradía del Amparo Murcia"],
    "fe": ["Cofradía de la Fe Murcia", "Cristo de la Fe Capuchinos", "Santísimo Cristo de la Fe"],
    "caridad": ["Cristo de la Caridad Murcia", "Cofradía de la Caridad Murcia"],
    "esperanza": ["Cristo de la Esperanza Murcia", "Cofradía de la Esperanza Murcia"],
    "perdon": ["Cofradía del Perdón Murcia", "Cristo del Perdón San Antolín"],
    "salud": ["Cristo de la Salud Murcia", "Cofradía de la Salud Murcia"],
    "rescate": ["Cristo del Rescate Murcia", "Esclavitud del Rescate Murcia"],
    "sangre": ["Archicofradía de la Sangre Murcia", "Los Coloraos Murcia"],
    "refugio": ["Cristo del Refugio Murcia", "Procesión del Silencio Murcia"],
    "jesus": ["Cofradía de Jesús Salzillo", "Nuestro Padre Jesús Nazareno Murcia"],
    "misericordia": ["Cofradía de la Misericordia Murcia", "Cristo de la Misericordia Murcia"],
    "servitas": ["Cofradía de Servitas Murcia", "Virgen de las Angustias Murcia"],
    "sepulcro": ["Santo Sepulcro Murcia", "Santo Entierro Murcia"],
    "yacente": ["Cristo Yacente Murcia", "Virgen de la Soledad Murcia"],
    "resucitado": ["Archicofradía del Resucitado Murcia", "Procesión del Resucitado Murcia"],
    "otros": ["Semana Santa Murcia", "Cabildo Superior de Cofradías Murcia", "Salzillo Murcia"],
}

REVISTA_POR_COFRADIA = {
    "amparo": ["azules"],
    "fe": ["confesiones"],
    "caridad": ["rosario", "corinto"],
    "esperanza": ["esperanza"],
    "perdon": ["magenta"],
    "rescate": ["rescate"],
    "sangre": ["coloraos", "sangre"],
    "refugio": ["silencio"],
    "jesus": ["nazarenos"],
    "sepulcro": ["concordia"],
    "resucitado": ["resucit"],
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

FALSOS_POSITIVOS_PISTA = {
    "hoguera", "hogueras", "verbena", "noche de san juan",
    "paso doble", "pasodoble", "monárquicos", "republicanos",
    "partido de fútbol", "liga de fútbol",
}

PROMPT_ANALISTA_MURCIANO = """
Actúa como archivero experto e historiador de la Semana Santa y tradiciones de la CIUDAD DE MURCIA (Murcia capital) para 'Correlativas Murcianas'.

Término buscado: "{termino}"
Pista del catálogo del archivo (si aparece): "{pista_archivo}"

REGLAS ESTRICTAS DE CERO INVENCIÓN Y FILTRADO (MUY IMPORTANTE):
1. PROHIBIDO USAR TU MEMORIA EXTERNA O CONOCIMIENTO PREVIO: Resume EXCLUSIVAMENTE los hechos, nombres, imagineros y detalles que aparezcan LITERALMENTE impresos y legibles dentro del documento adjunto. Nunca completes ni añadas datos que no estén escritos en este archivo.
2. ÁMBITO GEOGRÁFICO ESTRICTO — SOLO MURCIA CAPITAL: Aunque la publicación sea de la Región de Murcia o coincida el nombre de la cofradía (por ejemplo 'Cristo del Perdón', 'Santo Sepulcro', 'Sangre', 'Servitas' o 'Jesús'), si trata sobre OTRO municipio (Fortuna, Cartagena, Lorca, Cieza, Jumilla, Yecla, Mula, Totana, Caravaca, Alcantarilla, etc.) o es prensa local de otro pueblo (como 'La Voz de Fortuna'), responde OBLIGATORIAMENTE "es_relevante": false y explica en "motivo_descarte" a qué municipio pertenece.
3. Si el archivo es SOLO una portada/sumario con fotografías sin desarrollo, un catálogo vacío, un expediente administrativo ajeno (tráfico, permisos de conducir, quintas, padrones), o no trata sobre Semana Santa / historia cofrade / tradiciones de Murcia capital, responde OBLIGATORIAMENTE "es_relevante": false.
4. Si SÍ contiene información histórica, crónica o artículo desarrollado sobre Murcia capital, pon "es_relevante": true, extrae la cabecera/editorial/revista real y la fecha exacta DD/MM/AAAA (si solo aparece el año, usa 01/01/AAAA).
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


def get_ai_client():
    global indice_clave
    k = GEMINI_KEYS[indice_clave] if GEMINI_KEYS else ""
    return genai.Client(api_key=k, http_options=types.HttpOptions(timeout=22_000))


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
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12 and 1800 <= y <= 2100:
            return f"{d:02d}/{mo:02d}/{y:04d}"
    m_iso = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)-(\d{2})-(\d{2})\b", s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            return f"{d:02d}/{mo:02d}/{y:04d}"
    m_y = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", s)
    if m_y:
        return f"01/01/{m_y.group(1)}"
    return ""


def _tupla_fecha(fecha_str: str) -> tuple:
    norm = _normalizar_fecha_str(fecha_str)
    if norm:
        d, mo, y = norm.split("/")
        return (int(y), int(mo), int(d))
    return (9999, 12, 31)


def _anio_de_fecha(fecha_str: str) -> int:
    t = _tupla_fecha(fecha_str)
    return t[0] if t[0] < 9999 else 0


def _clave_orden_doc(doc: dict) -> tuple:
    return (_tupla_fecha(doc.get("fecha_pista") or doc.get("pista", "")), doc.get("origen", ""))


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


# --- 3. MEMORIA Y CURSORES EN GOOGLE SHEETS (COLUMNAS G:H) ---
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
    existentes, fechas_cofradia, fechas_fuente = set(), set(), set()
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
    anio_hoy = datetime.now().year

    def _acotar(a: int) -> int:
        return anio_defecto if (a < ANIO_INICIO_HISTORICO or a > anio_hoy) else a

    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A2:F"
        ).execute()
        for idx, f in enumerate(res.get("values", [])):
            if f and str(f[0]).strip() == clave_cursor:
                anio_raw = int(f[1]) if len(f) > 1 and str(f[1]).strip().isdigit() else anio_defecto
                anio = _acotar(anio_raw)
                pag = int(f[2]) if len(f) > 2 and str(f[2]).strip().isdigit() else 1
                if anio != anio_raw:
                    pag = 1
                ult = str(f[3]).strip() if len(f) > 3 else ""
                return {"fila": idx + 2, "anio": anio, "pagina": max(1, pag), "ultima_fecha": ult}
    except Exception:
        pass
    return {"fila": None, "anio": _acotar(anio_defecto), "pagina": 1, "ultima_fecha": ""}


def guardar_cursor_anio(clave_cursor: str, cursor_info: dict, anio: int, pagina: int, ultima_fecha: str, estado: str):
    anio_hoy = datetime.now().year
    anio_limpio = max(ANIO_INICIO_HISTORICO, min(anio_hoy, int(anio or ANIO_INICIO_HISTORICO)))
    pag_limpia = max(1, int(pagina or 1))
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    fila_vals = [clave_cursor, anio_limpio, pag_limpia, ultima_fecha or cursor_info.get("ultima_fecha", ""), estado, ahora]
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
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!G1:H1"
        ).execute()
        vals = res.get("values", [[]])[0] if res.get("values") else []
        if len(vals) < 2 or not vals[0] or not vals[1]:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_CONTROL}'!G1:H1",
                valueInputOption="USER_ENTERED",
                body={"values": [["Pagina_Hem_Libros", "Ultima_Hem_Libros"]]},
            ).execute()
    except Exception:
        pass


def leer_cola_carrusel():
    asegurar_cabeceras_control()
    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:H"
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
        pag = int(f[6]) if len(f) > 6 and str(f[6]).strip().isdigit() else 1
        ult = f[7].strip() if len(f) > 7 else ""
        cola.append({"fila": idx + 2, "termino": termino, "pagina": pag, "fecha": ult})

    cola.sort(key=lambda x: x["fecha"] if x["fecha"] else "0000-00-00 00:00")
    return cola


def actualizar_termino_hemlib(fila, pag):
    if not fila:
        return
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID,
        range=f"'{PESTANA_CONTROL}'!G{fila}:H{fila}",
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
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=(10, 28))
        if r.status_code == 200:
            return r.json()
        print(f"   [AVISO DRIVE] HTTP {r.status_code}: {r.text[:120]}")
    except Exception as e:
        print(f"   [ERROR DRIVE] {type(e).__name__}: {e}")
    return {}


# --- 4. PRE-FILTRO Y RECORTE INTELIGENTE DE PDF + COMITÉ IA ---
def _recortar_pdf_por_termino(pdf_bytes: bytes, termino: str, max_pags: int = 3) -> tuple[bytes | None, int, str]:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        total_pags = len(doc)
        if total_pags == 0:
            return None, 0, "VACIO"

        muestra_txt = " ".join((doc[i].get_text("text") or "") for i in range(min(total_pags, 12))).strip()
        if total_pags > 4 and len(muestra_txt) < 120:
            doc.close()
            return None, 0, "SIN_TEXTO_OCR"

        texto_global = " ".join((doc[i].get_text("text") or "") for i in range(min(total_pags, 80))).strip()
        if len(texto_global) > 200 and not tiene_contexto_cofrade_estricto(texto_global):
            doc.close()
            return None, 0, "DESCARTADO_OCR"
        if es_expediente_admin_ajeno(texto_global):
            doc.close()
            return None, 0, "DESCARTADO_OCR"

        if total_pags <= max_pags:
            if es_de_otro_municipio(texto_global):
                doc.close()
                return None, 0, "DESCARTADO_MUNICIPIO"
            doc.close()
            return pdf_bytes, 1, "OK"

        palabras = [w for w in _limpiar_str(termino).split() if w not in STOP_WORDS and len(w) > 2]
        puntuadas = []
        for idx in range(total_pags):
            txt_p = _limpiar_str(doc[idx].get_text("text") or "")
            if not txt_p:
                continue
            hits = sum(1 for w in palabras if w in txt_p)
            if hits > 0 and (hits == len(palabras) or tiene_contexto_cofrade_estricto(txt_p)):
                if not es_de_otro_municipio(txt_p) and not es_expediente_admin_ajeno(txt_p):
                    puntuadas.append((hits, idx))

        if not puntuadas:
            doc.close()
            return None, 0, "SIN_COINCIDENCIA_TEXTO"

        puntuadas.sort(key=lambda x: (-x[0], x[1]))
        primera = puntuadas[0][1]
        pags_elegidas = sorted({p for p in range(primera, min(total_pags, primera + max_pags))})

        texto_recortado = " ".join(doc[p].get_text("text") or "" for p in pags_elegidas)
        if es_de_otro_municipio(texto_recortado):
            doc.close()
            return None, 0, "DESCARTADO_MUNICIPIO"

        nuevo = pymupdf.open()
        for p in pags_elegidas:
            nuevo.insert_pdf(doc, from_page=p, to_page=p)
        out = nuevo.tobytes(deflate=True)
        nuevo.close()
        doc.close()
        return out, pags_elegidas[0] + 1, "OK"
    except Exception:
        return pdf_bytes, 1, "OK"


def _pdf_primera_pagina_a_jpg(pdf_bytes: bytes) -> bytes | None:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        if len(doc) == 0:
            return None
        return doc[0].get_pixmap(dpi=150).tobytes("jpeg", jpg_quality=85)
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
    if GEMINI_KEYS and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        datos = _llamar_gemini_vision(prompt, contenido_bytes, mime_type, inicio)
        if datos:
            return datos
    if (GROQ_API_KEY or OPENROUTER_API_KEY) and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        return _llamar_respaldo_vision(prompt, contenido_bytes, mime_type)
    return None


# --- 5. CONECTORES ABIERTOS (DE MÁS ANTIGUO A MÁS ACTUAL) ---
def _sesion():
    s = cffi_requests.Session(impersonate="chrome")
    s.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9",
    })
    return s


def _descargar_pdf_seguro(s, url_pdf: str, referer: str = "") -> bytes | None:
    headers = {"Referer": referer} if referer else {}
    try:
        r = s.get(url_pdf, headers=headers, timeout=30)
        if r.status_code != 200:
            return None
        if len(r.content) > MAX_BYTES_PDF_REMOTO or len(r.content) < 4000:
            return None
        if r.content.startswith(b"%PDF"):
            return r.content
    except Exception as e:
        print(f"   [DESC PDF ERROR] {type(e).__name__}: {e}")
    return None


def _query_con_murcia(termino: str) -> str:
    t = normalizar_acentos_consulta(re.sub(r"[()\[\]]", " ", termino)).strip()
    if "murcia" in _limpiar_str(t):
        return t
    return f'"{t}" Murcia' if " " in t else f"{t} Murcia"


# 5.1) INTERNET ARCHIVE (filtrado estrictamente a Murcia capital y orden date asc)
def buscar_en_archive_org(s, termino: str, pagina: int, anio_desde: int = 1850):
    candidatos = []
    t_limpio = normalizar_acentos_consulta(re.sub(r"[()\[\]]", " ", termino)).strip()
    anio_hoy = datetime.now().year
    y1 = max(1700, anio_desde or 1850)
    exclusiones = "-fortuna -cartagena -lorca -cieza -jumilla -yecla -totana -caravaca -mula"
    q_ia = f'("{t_limpio}") AND ("Murcia") AND ("Semana Santa" OR cofradia OR procesion OR salzillo) {exclusiones} AND mediatype:(texts) AND year:[{y1} TO {anio_hoy}]'
    try:
        r = s.get(
            "https://archive.org/advancedsearch.php",
            params={
                "q": q_ia,
                "fl[]": ["identifier", "title", "date", "year"],
                "sort[]": "date asc",
                "rows": "8",
                "page": str(pagina),
                "output": "json",
            },
            timeout=15,
        )
        print(f"   [Archive.org] q='{t_limpio}' desde={y1} pág={pagina} -> HTTP {r.status_code}")
        if r.status_code != 200:
            return []
        docs = r.json().get("response", {}).get("docs", [])
        for d in docs:
            ident = str(d.get("identifier", "")).strip()
            titulo = str(d.get("title", "")).strip()
            if not ident or es_de_otro_municipio(f"{ident} {titulo}") or es_expediente_admin_ajeno(titulo):
                continue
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
    except Exception as e:
        print(f"   [Archive.org ERROR] {type(e).__name__}: {e}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def descargar_archive_org(s, doc: dict, termino: str):
    ident = doc["identifier"]
    try:
        r_meta = s.get(f"https://archive.org/metadata/{ident}/files", timeout=15)
        if r_meta.status_code != 200:
            return None, None, None
        files = r_meta.json().get("result", [])
        pdfs = [
            f for f in files
            if str(f.get("name", "")).lower().endswith(".pdf")
            and str(f.get("size", "0")).isdigit()
            and 10_000 < int(f["size"]) < MAX_BYTES_PDF_REMOTO
        ]
        if not pdfs:
            return None, None, None
        pdfs.sort(key=lambda x: (0 if "text pdf" in str(x.get("format", "")).lower() else 1, int(x["size"])))
        u_pdf = f"https://archive.org/download/{ident}/{quote(pdfs[0]['name'])}"
        pdf_bytes = _descargar_pdf_seguro(s, u_pdf)
        if not pdf_bytes:
            return None, None, None
        pdf_rec, pag_match, estado = _recortar_pdf_por_termino(pdf_bytes, termino, max_pags=3)
        if estado in ("DESCARTADO_OCR", "SIN_COINCIDENCIA_TEXTO", "SIN_TEXTO_OCR", "DESCARTADO_MUNICIPIO"):
            return None, None, estado
        if pdf_rec:
            print(f"   -> PDF Archive.org ({ident}, pág ~{pag_match}, {len(pdf_rec) // 1024} KB)")
            return pdf_rec, "pdf", "application/pdf"
    except Exception as e:
        print(f"   [Descarga IA ERROR] {type(e).__name__}: {e}")
    return None, None, None


# 5.2) DIGITUM (/digitum_server/api) + REVISTAS UNIVERSIDAD DE MURCIA (OJS)
def buscar_en_um_academico(s, termino: str, pagina: int):
    candidatos = []
    vistos = set()
    q = _query_con_murcia(termino)

    try:
        r = s.get(
            "https://digitum.um.es/digitum_server/api/discover/search/objects",
            params={"query": q, "sort": "dc.date.issued,ASC", "size": "6", "page": str(max(0, pagina - 1))},
            headers={"Accept": "application/json"},
            timeout=15,
        )
        ct = r.headers.get("content-type", "").lower()
        print(f"   [DIGITUM UM] q='{q}' pág={pagina} -> HTTP {r.status_code}")
        if r.status_code == 200 and "json" in ct:
            objs = r.json().get("_embedded", {}).get("searchResult", {}).get("_embedded", {}).get("objects", [])
            for obj in objs:
                item = obj.get("_embedded", {}).get("indexableObject", {})
                uuid = item.get("uuid")
                titulo = item.get("name", "")
                if not uuid or uuid in vistos or es_de_otro_municipio(titulo) or es_expediente_admin_ajeno(titulo):
                    continue
                vistos.add(uuid)
                meta = item.get("metadata", {})
                fecha_vals = meta.get("dc.date.issued", [])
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
    except Exception as e:
        print(f"   [DIGITUM ERROR] {type(e).__name__}: {e}")

    try:
        r_ojs = s.get(
            "https://revistas.um.es/index/search/search",
            params={"query": q, "searchPage": str(pagina)},
            timeout=15,
        )
        if r_ojs.status_code == 200:
            soup = BeautifulSoup(r_ojs.text, "html.parser")
            for a in soup.find_all("a", href=re.compile(r"/article/view/\d+", re.I)):
                u = urljoin("https://revistas.um.es", a["href"].split("#")[0])
                if u in vistos:
                    continue
                cont = a.find_parent(["div", "li", "article"]) or a
                txt = re.sub(r"\s+", " ", cont.get_text(" ", strip=True))[:240]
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
                    "pista": f"Revistas UM ({fecha_pista}) | {txt[:200]}",
                })
    except Exception:
        pass

    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def descargar_um_academico(s, doc: dict, termino: str):
    try:
        u_pdf = ""
        if doc.get("uuid_digitum"):
            uuid = doc["uuid_digitum"]
            r_bundles = s.get(
                f"https://digitum.um.es/digitum_server/api/core/items/{uuid}/bundles",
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
            r_art = s.get(doc["url_ojs"], timeout=15)
            if r_art.status_code == 200:
                m_gal = re.search(r'href=["\']([^"\']*/article/view/\d+/\d+)["\']', r_art.text, re.I)
                if m_gal:
                    u_pdf = urljoin(doc["url_ojs"], m_gal.group(1)).replace("/article/view/", "/article/download/")

        if not u_pdf:
            return None, None, None
        pdf_bytes = _descargar_pdf_seguro(s, u_pdf)
        if not pdf_bytes:
            return None, None, None
        pdf_rec, pag_match, estado = _recortar_pdf_por_termino(pdf_bytes, termino, max_pags=3)
        if estado in ("DESCARTADO_OCR", "SIN_COINCIDENCIA_TEXTO", "SIN_TEXTO_OCR", "DESCARTADO_MUNICIPIO"):
            return None, None, estado
        if pdf_rec:
            print(f"   -> PDF UM recortado (pág ~{pag_match}, {len(pdf_rec) // 1024} KB)")
            return pdf_rec, "pdf", "application/pdf"
    except Exception as e:
        print(f"   [Descarga UM ERROR] {type(e).__name__}: {e}")
    return None, None, None


# 5.3) HISPANA SRU -> PRENSA HISTÓRICA (BVPH) + BIBLIOTECA DIGITAL HISPÁNICA (BNE)
def buscar_en_hispana_bvph_bdh(s, termino: str, pagina: int, anio_min: int = 1850):
    candidatos = []
    vistos = set()
    t_limpio = normalizar_acentos_consulta(re.sub(r"[()\[\]]", " ", termino)).strip()
    q_cql = f'"Murcia" AND "{t_limpio}"' + (f" AND date >= {anio_min}" if anio_min > 1850 else "")
    start = (pagina - 1) * 10 + 1
    try:
        r = s.get(
            "https://hispana.mcu.es/es/sru/sru.do",
            params={"version": "1.1", "operation": "searchRetrieve", "query": q_cql, "startRecord": str(start), "maximumRecords": "12"},
            timeout=15,
        )
        print(f"   [Hispana BVPH/BDH] q='{t_limpio}' desde={anio_min} pág={pagina} -> HTTP {r.status_code}")
        if r.status_code != 200 or "<" not in r.text:
            return []
        soup_xml = BeautifulSoup(r.text, "xml")
        for rec in soup_xml.find_all(re.compile(r"record$", re.I)):
            txt_rec = rec.get_text(" ", strip=True)
            tit_tag = rec.find(re.compile(r"title$", re.I))
            fec_tag = rec.find(re.compile(r"date$", re.I))
            titulo = tit_tag.get_text(" ", strip=True) if tit_tag else ""
            if es_de_otro_municipio(f"{titulo} {txt_rec}") or es_expediente_admin_ajeno(f"{titulo} {txt_rec}"):
                continue
            fecha_pista = _normalizar_fecha_str((fec_tag.get_text(" ", strip=True) if fec_tag else "") + " " + txt_rec)

            m_bvph = re.search(r"https?://prensahistorica\.mcu\.es/es/consulta/registro\.do\?id=([0-9]+)", txt_rec)
            if m_bvph and f"BVPH:{m_bvph.group(1)}" not in vistos:
                did = m_bvph.group(1)
                vistos.add(f"BVPH:{did}")
                candidatos.append({
                    "clave_doc": f"BVPH:{did}",
                    "origen": "BVPH",
                    "fuente": "Biblioteca Virtual Prensa Histórica",
                    "url_reg": m_bvph.group(0),
                    "fecha_pista": fecha_pista,
                    "pista": f"BVPH ({fecha_pista}) | {titulo[:200]}",
                })
                continue

            m_bdh = re.search(r"https?://bdh-rd\.bne\.es/viewer\.vm\?id=([0-9]+)", txt_rec)
            if m_bdh and f"BDH:{m_bdh.group(1)}" not in vistos:
                did = m_bdh.group(1)
                vistos.add(f"BDH:{did}")
                candidatos.append({
                    "clave_doc": f"BDH:{did}",
                    "origen": "BDH",
                    "fuente": "Biblioteca Digital Hispánica (BNE)",
                    "id_bdh": did,
                    "url_viewer": m_bdh.group(0),
                    "fecha_pista": fecha_pista,
                    "pista": f"BDH BNE ({fecha_pista}) | {titulo[:200]}",
                })
    except Exception as e:
        print(f"   [Hispana BVPH/BDH ERROR] {type(e).__name__}: {e}")
    candidatos.sort(key=_clave_orden_doc)
    return candidatos


def descargar_bvph_o_bdh(s, doc: dict, termino: str):
    try:
        if doc["origen"] == "BVPH":
            r = s.get(doc["url_reg"], timeout=15)
            if r.status_code != 200:
                return None, None, None
            m_pdf = re.search(r'href=["\']([^"\']*descarga_pdf\.do[^"\']*|[^"\']*\.pdf[^"\']*)["\']', r.text, re.I)
            if not m_pdf:
                return None, None, None
            u_pdf = urljoin(doc["url_reg"], m_pdf.group(1).replace("&amp;", "&"))
            pdf_bytes = _descargar_pdf_seguro(s, u_pdf, referer=doc["url_reg"])
        else:
            did = doc["id_bdh"]
            pdf_bytes = _descargar_pdf_seguro(s, f"https://bdh-rd.bne.es/pdf.raw?id={did}&page=1&view=pages", referer=doc["url_viewer"])
            if not pdf_bytes:
                pdf_bytes = _descargar_pdf_seguro(s, f"https://bdh-rd.bne.es/pdf.raw?id={did}", referer=doc["url_viewer"])

        if not pdf_bytes:
            return None, None, None
        pdf_rec, pag_match, estado = _recortar_pdf_por_termino(pdf_bytes, termino, max_pags=3)
        if estado in ("DESCARTADO_OCR", "SIN_COINCIDENCIA_TEXTO", "SIN_TEXTO_OCR", "DESCARTADO_MUNICIPIO"):
            return None, None, estado
        if pdf_rec:
            print(f"   -> PDF {doc['origen']} recortado (pág ~{pag_match}, {len(pdf_rec) // 1024} KB)")
            return pdf_rec, "pdf", "application/pdf"
    except Exception as e:
        print(f"   [Descarga {doc['origen']} ERROR] {type(e).__name__}: {e}")
    return None, None, None


# 5.4) REVISTAS COFRADES OFICIALES DE MURCIA (murcianazarena.com - solo cuando cursor >= 2015)
def buscar_en_murcia_nazarena(s, cof_key: str, memoria_vistos: set):
    candidatos = []
    vistos = set()
    paginas_indice = [
        "https://www.murcianazarena.com/revistas-la-procesion.html",
        "https://www.murcianazarena.com/",
    ]
    claves_preferidas = REVISTA_POR_COFRADIA.get(cof_key, [])

    try:
        r_home = s.get("https://www.murcianazarena.com/", timeout=12)
        if r_home.status_code == 200:
            soup_h = BeautifulSoup(r_home.text, "html.parser")
            for a in soup_h.find_all("a", href=True):
                u = urljoin("https://www.murcianazarena.com", a["href"].strip())
                ul = _limpiar_str(u + " " + a.get_text(" ", strip=True))
                if "murcianazarena.com" in u and any(w in ul for w in ("revista", "cabildo", "procesion", "azules", "confesiones", "magenta", "coloraos", "silencio")):
                    if u not in paginas_indice and not u.lower().endswith(".pdf"):
                        paginas_indice.append(u)
    except Exception:
        pass

    for u_idx in paginas_indice[:5]:
        try:
            r = s.get(u_idx, timeout=12)
            if r.status_code != 200:
                continue
            for m in re.finditer(r'href=["\']([^"\']+\.pdf(?:\?[^"\']*)?)["\']', r.text, re.I):
                u_pdf = urljoin(u_idx, m.group(1)).split("#")[0]
                if u_pdf in vistos:
                    continue
                vistos.add(u_pdf)
                fname = urlparse(u_pdf).path.split("/")[-1]
                fl = _limpiar_str(fname)
                if any(w in fl for w in ("magna", "itinerario", "horario", "cartel")) or f"MN:{fname}:NO_OCR" in memoria_vistos:
                    continue
                m_y = re.search(r"(19\d{2}|20[0-2]\d)", fname)
                fecha_pista = f"01/01/{m_y.group(1)}" if m_y else ""
                prioridad = 0 if any(cp in fl for cp in claves_preferidas) else 1
                candidatos.append({
                    "clave_doc": f"MN:{fname}:base",
                    "fname": fname,
                    "origen": "MN",
                    "fuente": "Revista Cofrade Murcia Nazarena",
                    "url_pdf": u_pdf,
                    "prioridad_mn": prioridad,
                    "fecha_pista": fecha_pista,
                    "pista": f"Revista Oficial Cofrade ({fecha_pista or fname}) | {fname}",
                })
        except Exception:
            pass

    candidatos.sort(key=lambda d: (d.get("prioridad_mn", 1), _tupla_fecha(d.get("fecha_pista", ""))))
    print(f"   [Murcia Nazarena] Revistas elegibles preparadas: {len(candidatos)} (activas desde {ANIO_MIN_REVISTAS_MN})")
    return candidatos


def descargar_murcia_nazarena(s, doc: dict, termino: str):
    pdf_bytes = _descargar_pdf_seguro(s, doc["url_pdf"])
    if not pdf_bytes:
        return None, None, None
    pdf_rec, pag_match, estado = _recortar_pdf_por_termino(pdf_bytes, termino, max_pags=3)
    if estado in ("DESCARTADO_OCR", "SIN_COINCIDENCIA_TEXTO", "SIN_TEXTO_OCR", "DESCARTADO_MUNICIPIO"):
        return None, None, estado
    if pdf_rec:
        print(f"   -> PDF Revista Cofrade recortado (pág ~{pag_match}, {len(pdf_rec) // 1024} KB): {doc['fname']}")
        return pdf_rec, "pdf", "application/pdf"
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
    cof_key = _clave_cofradia(COFRADIA_OBJETIVO) if modo_demanda else "AUTO"
    cursor_base = leer_cursor_anio(f"HEMLIB|{cof_key}", ANIO_INICIO_HISTORICO)

    if modo_demanda:
        cola = construir_tareas_cofradia_objetivo(cola, COFRADIA_OBJETIVO)
        print(f"[MODO BAJO DEMANDA CRONOLÓGICO] '{COFRADIA_OBJETIVO}' ({cof_key}) | Año base: {cursor_base['anio']}")
    else:
        print(f"[MODO AUTOMÁTICO CRONOLÓGICO] Orden estricto de más antiguo ({ANIO_INICIO_HISTORICO}) a más nuevo")

    if not cola:
        print("[INFO] No hay términos activos en Control_Bot.")
        return

    print("==================================================")
    print(f"BOT 3: ARCHIVE.ORG + DIGITUM/UM + HISPANA(BVPH/BDH) + REVISTAS | Términos: {len(cola)}")
    print("==================================================")

    s = _sesion()
    cands_mn_cache = None

    guardados_total = 0
    guardados_por_origen = {"IA": 0, "UM": 0, "BVPH": 0, "BDH": 0, "MN": 0}
    consultas_ia = 0
    saltados_memoria = 0
    anio_actual_hoy = datetime.now().year

    for tarea in cola:
        if guardados_total >= MAX_DESCARGAS_TOTAL or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break

        termino = tarea["termino"]
        fila = tarea["fila"]

        cursor_key = f"HEMLIB|{cof_key}|{_slug_cursor(termino)}"
        cursor_info = leer_cursor_anio(cursor_key, cursor_base["anio"])
        anio_cursor = cursor_info["anio"]
        pagina = cursor_info["pagina"]
        ultima_fecha_procesada = cursor_info["ultima_fecha"]

        print(f"\n[TURNO BOT 3] '{termino}' | Año cursor: {anio_cursor} | Pág: {pagina}")

        if cands_mn_cache is None:
            cands_mn_cache = buscar_en_murcia_nazarena(s, cof_key, memoria_vistos)

        cands_ia = buscar_en_archive_org(s, termino, pagina, anio_desde=anio_cursor) if guardados_por_origen["IA"] < MAX_DESCARGAS_FUENTE else []
        cands_um = buscar_en_um_academico(s, termino, pagina) if guardados_por_origen["UM"] < MAX_DESCARGAS_FUENTE else []
        cands_hisp = buscar_en_hispana_bvph_bdh(s, termino, pagina, anio_min=anio_cursor) if (guardados_por_origen["BVPH"] < MAX_DESCARGAS_FUENTE or guardados_por_origen["BDH"] < MAX_DESCARGAS_FUENTE) else []

        # Las revistas actuales (2017-2026) solo se consultan cuando el cursor llega a ANIO_MIN_REVISTAS_MN
        cands_mn = [
            dict(d, clave_doc=f"MN:{d['fname']}:{_slug_cursor(termino)}")
            for d in cands_mn_cache
            if f"MN:{d['fname']}:NO_OCR" not in memoria_vistos
        ] if (guardados_por_origen["MN"] < MAX_DESCARGAS_FUENTE and anio_cursor >= ANIO_MIN_REVISTAS_MN) else []

        def _filtrar(lista):
            val = []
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
                if anio_doc and anio_doc < anio_cursor and doc["origen"] != "MN":
                    continue
                val.append(doc)
            return val

        combinados = sorted(
            _filtrar(cands_ia)[:4]
            + _filtrar(cands_um)[:4]
            + _filtrar(cands_hisp)[:5]
            + _filtrar(cands_mn)[:3],
            key=_clave_orden_doc,
        )

        if not combinados:
            print(f"-> Sin candidatos nuevos para '{termino}' (año {anio_cursor}, pág {pagina}).")
            # Si las fuentes históricas antiguas devolvieron 0 resultados en total, avanzar cursor hacia ANIO_MIN_REVISTAS_MN
            if len(cands_ia) == 0 and len(cands_um) == 0 and len(cands_hisp) == 0 and anio_cursor < ANIO_MIN_REVISTAS_MN:
                anio_sig = ANIO_MIN_REVISTAS_MN
                pagina_sig = 1
            else:
                anio_sig = anio_cursor
                pagina_sig = pagina + 1
            guardar_cursor_anio(cursor_key, cursor_info, anio_sig, pagina_sig, ultima_fecha_procesada, "SIN_NUEVOS")
            if not modo_demanda:
                actualizar_termino_hemlib(fila, pagina_sig)
            continue

        for doc in combinados:
            if guardados_total >= MAX_DESCARGAS_TOTAL or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            orig = doc["origen"]
            if guardados_por_origen.get(orig, 0) >= MAX_DESCARGAS_FUENTE:
                continue

            clave_doc = doc.get("clave_doc", "")
            fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
            pista = doc.get("pista", "")

            if es_falso_positivo_obvio(pista):
                print(f"   [PRE-FILTRO] Descartado: {pista[:100]}")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "HEMLIB", fecha_pista, "DESCARTADO_PISTA")
                continue

            if orig == "IA":
                contenido, ext, mime = descargar_archive_org(s, doc, termino)
            elif orig == "UM":
                contenido, ext, mime = descargar_um_academico(s, doc, termino)
            elif orig in ("BVPH", "BDH"):
                contenido, ext, mime = descargar_bvph_o_bdh(s, doc, termino)
            else:
                contenido, ext, mime = descargar_murcia_nazarena(s, doc, termino)

            if mime in ("DESCARTADO_OCR", "SIN_COINCIDENCIA_TEXTO", "SIN_TEXTO_OCR", "DESCARTADO_MUNICIPIO"):
                if orig == "MN" and mime == "SIN_TEXTO_OCR":
                    clave_global = f"MN:{doc['fname']}:NO_OCR"
                    memoria_vistos.add(clave_global)
                    registrar_en_memoria_bots(clave_global, "HEMLIB", fecha_pista, "SIN_TEXTO_OCR")
                elif clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "HEMLIB", fecha_pista, mime)
                continue
            if not contenido:
                continue

            datos_ia = analizar_con_comite_ia(contenido, mime, termino, pista, inicio=inicio)
            consultas_ia += 1
            if not datos_ia:
                continue

            if not _es_relevante(datos_ia):
                print(f"   [DESCARTADO POR IA] {datos_ia.get('motivo_descarte', 'no cofrade')}")
                if clave_doc:
                    memoria_vistos.add(clave_doc)
                    registrar_en_memoria_bots(clave_doc, "HEMLIB", fecha_pista, "DESCARTADO_IA")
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
                    f"BOT-HEMLIB ({fecha_hoy})",
                ])
                if fecha_norm:
                    fechas_cofradia.add((fecha_norm, _clave_cofradia(cof_res)))

            if filas:
                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{PESTANA_DATOS}'!A:I",
                    valueInputOption="USER_ENTERED",
                    body={"values": filas},
                ).execute()

            existentes.add(nombre_def)
            if clave_doc:
                memoria_vistos.add(clave_doc)
                registrar_en_memoria_bots(clave_doc, "HEMLIB", fecha_norm, "GUARDADO")
            if fecha_norm:
                ultima_fecha_procesada = fecha_norm
                anio_e = _anio_de_fecha(fecha_norm)
                if orig != "MN" and anio_e > anio_cursor and anio_e <= anio_actual_hoy:
                    anio_cursor = anio_e

            guardados_total += 1
            guardados_por_origen[orig] = guardados_por_origen.get(orig, 0) + 1
            print(f"   -> [GUARDADO {guardados_total}/{MAX_DESCARGAS_TOTAL}] {nombre_def}")

        guardar_cursor_anio(cursor_key, cursor_info, anio_cursor, pagina + 1, ultima_fecha_procesada, "ACTIVO")
        if not modo_demanda:
            actualizar_termino_hemlib(fila, pagina + 1)

    print(
        f"\n[FIN] Turno completado en {int(time.time() - inicio)}s | "
        f"Guardados: {guardados_total} ({guardados_por_origen}) | "
        f"Saltados memoria/duplicados: {saltados_memoria}"
    )


if __name__ == "__main__":
    main()
