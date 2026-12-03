import os
import re
import io
import sys
import json
import time
import glob
import base64
import hashlib
import tempfile
import subprocess
import unicodedata
import xml.etree.ElementTree as ET
import requests
import salzillo_agentes
import numpy as np
import cv2
import img2pdf
from bs4 import BeautifulSoup
from urllib.parse import quote, urljoin, parse_qs, urlparse
from datetime import datetime
from PIL import Image
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

try:
    import pymupdf
except Exception:
    pymupdf = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


def _limpiar_cf_token(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
    if m:
        tok = m.group(1).strip()
        return "" if ("{" in tok or "}" in tok) else tok
    return "" if ("\n" in s or "curl " in s or "{" in s) else s


def _limpiar_cf_account(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"/accounts/([a-f0-9]{32})", s)
    if m:
        return m.group(1)
    m2 = re.search(r"\b([a-f0-9]{32})\b", s)
    return m2.group(1) if m2 else ("" if ("\n" in s or " " in s) else s)


# --- 1. CONFIGURACIÓN ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
MODO_EJECUCION = os.environ.get("MODO_EJECUCION", "reprocesar_y_nuevos").strip() or "reprocesar_y_nuevos"

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
CF_ACCOUNT_ID = _limpiar_cf_account(os.environ.get("CF_ACCOUNT_ID", "")) or "efd1615872b59df3c81add2512c09392"
CF_API_TOKEN = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))
MISTRAL_API_KEY = os.environ.get("MISTRAL_API_KEY", "").strip()
NVIDIA_API_KEY = os.environ.get("NVIDIA_API_KEY", "").strip()
SAMBANOVA_API_KEY = os.environ.get("SAMBANOVA_API_KEY", "").strip()
COHERE_API_KEY = os.environ.get("COHERE_API_KEY", "").strip()

GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

TAB_CALLEJERO = "Salzillo_Callejero"
TAB_PLANOS = "Salzillo_Planos_Originales"
TAB_INDICE = "Salzillo_Indice"
TAB_DOCS = "Salzillo_Documentos"
TAB_PROPS = "Salzillo_Propiedades"
TAB_OBRAS = "Salzillo_Obras_Contratos"
TAB_CURSOR = "Salzillo_Cursor"

ANIO_MIN_SALZILLO = 1698
ANIO_MAX_SALZILLO = 1835
MAX_DOCS_TURNO = 5
MAX_FOLIOS_PDF = 36
BATCH_PAGINAS_IA = 4
MAX_SEGUNDOS_TURNO = 660
MAX_BYTES_APPS_SCRIPT = 3_500_000
MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_HTR_DIR = os.path.join(BASE_DIR, "models_htr")

MARCA_V5 = "[v5.7|"
MARCA_V4_TXT = "[Transcripción completa (.txt):"

_GEMINI_AGOTADOS = set()
_PROVS_AGOTADOS = set()

CONSULTAS_SALZILLO_CARM = [
    ("salzillo OR zarzillo OR sarcillo OR salcillo OR saltillo OR salsillo", "Variantes Salzillo"),
    ("Francisco AND (salzillo OR zarzillo OR salcillo)", "Francisco Salzillo"),
    ("Nicolas AND (salzillo OR zarzillo OR salcillo)", "Nicolás Salzillo"),
    ("Juana AND (vallejo OR vallejos OR taibilla)", "Juana Vallejos"),
    ("alcance_con: sal*illo", "alcance:sal*illo"),
    ("titulo_completo: sal*illo", "titulo:sal*illo"),
]

SERIES_MODERNAS_EXCLUIDAS = (
    "IAX,", "EDUCACION_", "DIP,", "GOB,", "JEF,", "AISS,", "TRG,", "POL,", "AUD,", "FIS,", "MIL,", "JUS,", "JTA,"
)

PALABRAS_BASURA_CATALOGO = (
    "tribunal de responsabilidades", "causa general", "sobreseido", "sobreseído",
    "sentencia recaida", "sentencia recaída", "juzgado de instruccion", "juzgado de m",
    "ayuda para el buscador", "expediente personal", "reemplazo", "quintas", "falange",
    "auxilio social", "prision provincial", "prisión provincial", "boletin oficial de la provincia",
)

FIRMAS_PDF_AYUDA = (
    "ayuda para el buscador web", "búsqueda simple", "garcía lorca",
    "puerto de cartagena", "bienes desamortizados", "operadores de búsqueda",
)

GLOSARIO_NOTARIAL_XVIII = """GLOSARIO PALEOGRÁFICO Y NOTARIAL MURCIANO S. XVIII (NO expandir ni inventar si no se lee claro):
- Moneda: Rs vn / Rls = reales de vellón; mrs = maravedíes (34 mrs = 1 real); ducados (11 rs y 1 mrv); doblones; pesos sencillos; quartos.
- Agrimensura huerta Murcia: tahúlla (1.118 m² aprox.), ochava (1/8 tahúlla), braza, cuarta, fanega, celemín; riego por arroba/hila/tanda de acequia mayor (Aljufía / Alquibla / Churra / Caravija).
- Seda y morerales: moreral / moreras, hoja de morera, arroba/libra de hoja o seda en capullo/hilada, onza de simiente de seda, torno, Contraste de la Seda.
- Jurídico: censo al quitar / redimible (rédito anual al 3%), carta de pago, obligación, poder, dote y arras, testamento nuncupativo, codicilo, partición, almoneda, linderos (levante/saliente, poniente, mediodía/sur, norte/tramontana), colación/parroquia, pago/partido.
- Abreviaturas frecuentes: dho/dha = d[ic]ho/a; fha = f[ec]ha; esno = es[criba]no; vzo = v[ecin]o; Franco = Fran[cis]co; Jph = J[ose]ph; Antº = Ant[oni]o; Bme = B[artolo]mé; Mgl = M[i]g[ue]l; Xptobal = C[h]ristóbal; Juª = Jua[n]a; Mª = Mar[í]a; Nra Sra = N[uest]ra S[eño]ra; Ygª = Ig[lesi]a; Inqon = Inq[uisici]ón; Rl = R[ea]l; Mrd = M[e]r[ce]d; S.M. = S[u] M[ajestad]; q.D.g. = q[ue] D[ios] g[uarde]."""

CALLEJERO_BASE_XVIII = [
    ["Calle de San Nicolás", "CALLE", "San Nicolás", "Calle San Nicolás", "37.9844", "-1.1353", "Planero CARM / Ensenada 1756", "Parroquia de San Nicolás; vía hacia Puerta de Castilla"],
    ["Calle de la Acequia (San Miguel)", "CALLE", "San Miguel", "Calle Acisclo Díaz / Calle San Miguel", "37.9868", "-1.1342", "Ensenada 1756 / Casa Salzillo", "Alias: Calle de la Acequia de Aljufía, San Miguel; taller y casa de Salzillo"],
    ["Convento de Capuchinas Descalzas", "CALLE", "San Miguel", "Actual Delegación de Hacienda (Gran Vía / San Miguel)", "37.9862", "-1.1328", "Testamento 1783 / Partida entierro San Miguel", "Lugar donde fue enterrado Francisco Salzillo"],
    ["Plaza de San Agustín / Iglesia de Jesús", "PLAZA", "San Andrés", "Plaza de San Agustín / Museo Salzillo", "37.9862", "-1.1369", "Ensenada 1756", "Alias: Plaza de San Agustín, Ermita de Jesús (Moraos)"],
    ["Calle de la Trapería", "CALLE", "Santa María / San Bartolomé", "Calle Trapería", "37.9860", "-1.1293", "Planero CARM 185/4/1", "Alias: Príncipe Alfonso; eje Catedral-Santo Domingo"],
    ["Calle de la Platería", "CALLE", "San Bartolomé / Santa Catalina", "Calle Platería / Cuatro Esquinas", "37.9857", "-1.1310", "Planero CARM 185/4/1", "Alias: Gremio de Plateros, Cuatro Esquinas"],
    ["Plaza de Santa Catalina", "PLAZA", "Santa Catalina", "Plaza de Santa Catalina", "37.9847", "-1.1322", "Ensenada 1756", "Plaza mayor comercial y capilla del Santo Cristo"],
    ["Calle del Contraste", "CALLE", "Santa Catalina", "Calle Pintor Pascual", "37.9843", "-1.1321", "Contraste de la Seda / AMM", "Alias: Calle del Contraste de la Seda (une Sta. Catalina con Jara Carrillo)"],
    ["Plaza de las Carnicerías", "PLAZA", "San Pedro / Santa Catalina", "Plaza de las Flores", "37.9847", "-1.1331", "Carnicería Mayor s. XVII-XIX", "Alias: Carnicería Mayor, Plaza de las Flores, Díaz Cassou"],
    ["Calle de las Mulas", "CALLE", "San Pedro / Santa Catalina", "Calle Ruipérez", "37.9846", "-1.1326", "Mercado medieval / Plaza Flores", "Alias: Calle de las Mulas (junto a Plaza de las Carnicerías)"],
    ["Calle de Bodegones", "CALLE", "San Pedro", "Calle Arzobispo Simón López", "37.9843", "-1.1332", "Archivo Parroquial San Pedro", "Alias: Calle de Bodegones (mesones tras San Pedro)"],
    ["Calle de la Inquisición", "CALLE", "San Pedro", "Entorno Plaza de San Pedro / Calle Madre de Dios", "37.9838", "-1.1333", "Palacio del Santo Oficio", "Alias: Calle del Santo Oficio / Inquisición (junto a San Pedro)"],
    ["Calle de los Desamparados", "CALLE", "San Pedro", "Calle de los Desamparados", "37.9836", "-1.1336", "Hospital de Niños Huérfanos", "Junto a la parroquia de San Pedro"],
    ["Plaza de San Pedro", "PLAZA", "San Pedro", "Plaza de San Pedro", "37.9840", "-1.1329", "Ensenada 1756", "Alias: Lencería / Zapateros; parroquia de Francisco Salzillo en 1783"],
    ["Plaza de San Julián", "PLAZA", "San Pedro / Verónicas", "Entorno Plaza Julián Romea / Verónicas-San Pedro", "37.9835", "-1.1342", "Hospital de San Julián / AMM", "Alias: Hospital de Peregrinos, Posada del Lebrel, Calle de la Faz"],
    ["Plaza de la Cruz / de las Cadenas", "PLAZA", "Santa María", "Plaza Hernández Amores", "37.9844", "-1.1292", "Planero CARM / Catedral", "Alias: Plaza de la Cruz, Plaza de las Cadenas (frente a la Catedral)"],
    ["Calle de Barrionuevo", "CALLE", "Santa María", "Calle Barrionuevo", "37.9846", "-1.1297", "Planero CARM", "Junto a Plazuela de las Cadenas / Hernández Amores"],
    ["Calle de Lucas", "CALLE", "Santa María", "Calle Lucas", "37.9849", "-1.1295", "Planero CARM", "Junto a la Plaza de la Cruz"],
    ["Calle de la Frenería", "CALLE", "Santa María", "Calle Frenería", "37.9838", "-1.1295", "Planero CARM", "Alias: Freneros, junto a la Catedral y Palacio Episcopal"],
    ["Calle de los Apóstoles", "CALLE", "Santa María", "Calle Apóstoles", "37.9835", "-1.1280", "Planero CARM", "Trasera Catedral / Colegio de San Leandro"],
    ["Plaza del Arenal / de Santa María", "PLAZA", "Santa María", "Plaza del Cardenal Belluga / Glorieta de España", "37.9833", "-1.1288", "Planero CARM", "Alias: El Arenal, Plaza de Palacio, Plaza de Belluga"],
    ["Puerta del Puente / Plaza del Almudí", "PLAZA", "San Pedro / San Nicolás", "Plano de San Francisco / Palacio del Almudí", "37.9826", "-1.1319", "Pósito del Almudí / AMM", "Alias: Puerta de la Aduana, El Almudí, Plano de San Francisco"],
    ["Calle de San Antolín", "CALLE", "San Antolín", "Calle San Antolín / Calle del Pilar", "37.9849", "-1.1384", "Ensenada 1756", "Colación de San Antolín"],
    ["Calle del Rosario", "CALLE", "San Antolín", "Entorno San Antolín / Calle del Rosario", "37.9852", "-1.1391", "AMM s. XVIII", "Parroquia de San Antolín"],
    ["Puerta de Molina / San Roque", "CALLE", "San Antolín / San Miguel", "Entorno Ermita de San Roque / Puerta de Molina", "37.9866", "-1.1388", "AMM s. XVIII", "Salida noroeste hacia Molina"],
    ["Plaza de San Juan", "PLAZA", "San Juan Bautista", "Plaza de San Juan", "37.9829", "-1.1255", "Ensenada 1756", "Colación de San Juan"],
    ["Plaza de Santa Eulalia", "PLAZA", "Santa Eulalia", "Plaza de Santa Eulalia", "37.9856", "-1.1243", "Ensenada 1756", "Alias: Santa Olalla"],
    ["Calle de San Lorenzo", "CALLE", "San Lorenzo", "Calle San Lorenzo", "37.9873", "-1.1277", "Ensenada 1756", "Colación de San Lorenzo"],
    ["Calle del Granero", "CALLE", "San Lorenzo", "Calle Granero", "37.9870", "-1.1272", "AMM / Almudí medieval", "Parroquia de San Lorenzo"],
    ["Calle de los Descabezados", "CALLE", "San Lorenzo", "Entorno San Lorenzo (desaparecida s. XIX)", "37.9875", "-1.1282", "AMM s. XVIII", "Casa de los Descabezados en San Lorenzo"],
    ["Calle de San Esteban", "CALLE", "San Miguel / San Esteban", "Calle Acisclo Díaz / San Esteban", "37.9877", "-1.1318", "Ensenada 1756", "Compañía de Jesús / Iglesia de San Esteban"],
    ["Calle del Pilar", "CALLE", "San Antolín / San Miguel", "Calle del Pilar", "37.9862", "-1.1361", "Planero CARM", "Zona oeste intramuros"],
    ["Calle de la Vidriería", "CALLE", "San Bartolomé", "Calle Vidrieros", "37.9860", "-1.1303", "Planero CARM", "Alias: Vidrieros, Puerta de Vidrieros"],
    ["Calle de las Cadenas / Jabonerías", "CALLE", "Santa Catalina / San Nicolás", "Calle Jabonerías", "37.9863", "-1.1328", "Planero CARM", "Alias: Jaboneros, Palacio de Riquelme"],
    ["Calle de Zarandona", "CALLE", "San Bartolomé / Santa María", "Calle Zarandona", "37.9851", "-1.1302", "AMM / Casa de Zarandona", "Casco antiguo intramuros"],
    ["Calle de Santa Teresa", "CALLE", "San Nicolás / San Pedro", "Calle Santa Teresa", "37.9838", "-1.1359", "Convento Sta. Teresa / Puerta Sta. Florentina", "Junto a la antigua Puerta de Santa Florentina"],
    ["Plaza de Santo Domingo / Puerta de Orihuela", "PLAZA", "San Lorenzo / Santa María", "Plaza de Santo Domingo", "37.9875", "-1.1292", "Convento Santo Domingo", "Alias: Plaza del Mercado, Santo Domingo"],
    ["Barrio de San Benito", "PARTIDO_HUERTA", "San Benito (El Carmen)", "Barrio del Carmen / San Benito", "37.9776", "-1.1292", "Ensenada 1756", "Arrabal sur del Segura; Iglesia del Carmen"],
    ["Pago de La Urdienca", "PARTIDO_HUERTA", "Huerta Este (Monteagudo / El Esparragal)", "La Urdienca / El Esparragal", "38.0382", "-1.0804", "Protocolos Salzillo CARM / Azarbe Mayor", "Morerales documentados en protocolos Salzillo"],
    ["Partido de Cobatillas", "PARTIDO_HUERTA", "Huerta Noreste", "Cobatillas", "38.0342", "-1.0715", "Protocolos Salzillo CARM", "Tierras y morerales familia Salzillo"],
    ["Pago de El Raiguero", "PARTIDO_HUERTA", "Huerta Este (Beniel / Cobatillas)", "El Raiguero-La Villa", "38.0133", "-1.0050", "Protocolos Salzillo CARM", "Documentado en escrituras Salzillo"],
    ["Pago de Belchí", "PARTIDO_HUERTA", "Huerta Oeste (La Arboleja / Aljufía)", "Acequia de Belchí / La Arboleja", "37.9799", "-1.1544", "Protocolos Salzillo CARM / Catastro Ensenada", "Morerales cerrados en La Arboleja"],
    ["Partido de Churra", "PARTIDO_HUERTA", "Huerta Norte", "Churra", "38.0215", "-1.1338", "Ensenada 1756", "Acequia Mayor Churra la Nueva"],
    ["Partido de Espinardo", "PARTIDO_HUERTA", "Huerta Norte", "Espinardo", "38.0102", "-1.1508", "Ensenada 1756", "Huerta y morerales"],
    ["Partido de Aljucer", "PARTIDO_HUERTA", "Huerta Sur", "Aljucer", "37.9628", "-1.1489", "Ensenada 1756", "Huerta y regadío tradicional"],
    ["Partido de Nonduermas", "PARTIDO_HUERTA", "Huerta Oeste", "Nonduermas", "37.9690", "-1.1795", "Ensenada 1756", "Huerta y morerales"],
    ["Partido de La Ñora", "PARTIDO_HUERTA", "Huerta Oeste", "La Ñora / Los Jerónimos", "37.9885", "-1.1904", "Ensenada 1756", "Huerta tradicional"],
    ["Partido de Guadalupe", "PARTIDO_HUERTA", "Huerta Noroeste", "Guadalupe", "38.0056", "-1.1744", "Ensenada 1756", "Huerta y morerales"],
    ["Partido de Beniaján", "PARTIDO_HUERTA", "Huerta Este", "Beniaján", "37.9658", "-1.0762", "Ensenada 1756", "Cordillera Sur / Huerta"],
    ["Partido de Algezares", "PARTIDO_HUERTA", "Huerta Sur", "Algezares", "37.9472", "-1.1095", "Ensenada 1756", "Santuario y huerta"],
    ["Partido de El Palmar", "PARTIDO_HUERTA", "Campo / Huerta Sur", "El Palmar (Lugar de Don Juan)", "37.9390", "-1.1642", "Ensenada 1756", "Alias: Lugar de Don Juan; tierras al sur"],
    ["Partido de Monteagudo", "PARTIDO_HUERTA", "Huerta Noreste", "Monteagudo", "38.0155", "-1.0974", "Ensenada 1756", "Huerta tradicional"],
    ["Partido de Patiño", "PARTIDO_HUERTA", "Huerta Sur", "Patiño", "37.9697", "-1.1271", "Ensenada 1756", "Huerta inmediata al sur"],
    ["Partido de Santiago y Zaraiche", "PARTIDO_HUERTA", "Huerta Norte", "Santiago y Zaraíche", "38.0020", "-1.1260", "Ensenada 1756", "Huerta norte de Murcia"],
    ["Partido de Puente Tocinos", "PARTIDO_HUERTA", "Huerta Este", "Puente Tocinos", "37.9889", "-1.1045", "Ensenada 1756", "Huerta y morerales"],
    ["Partido de Zarandona", "PARTIDO_HUERTA", "Huerta Norte-Este", "Zarandona", "37.9972", "-1.1160", "Ensenada 1756", "Huerta tradicional"],
    ["Partido de La Alberca", "PARTIDO_HUERTA", "Huerta Sur", "La Alberca", "37.9389", "-1.1398", "Ensenada 1756", "Huerta sur de Murcia"],
    ["Partido de Era Alta", "PARTIDO_HUERTA", "Huerta Oeste", "Era Alta", "37.9718", "-1.1652", "Ensenada 1756", "Huerta oeste de Murcia"],
    ["Partido de La Arboleja", "PARTIDO_HUERTA", "Huerta Oeste", "La Arboleja", "37.9810", "-1.1510", "Ensenada 1756", "Acequia Aljufía y Belchí"],
    ["Colación de Santa María", "PARROQUIA", "Santa María (Catedral)", "Entorno Catedral / Belluga", "37.9839", "-1.1286", "Ensenada 1756", "Centro urbano histórico"],
    ["Colación de San Bartolomé", "PARROQUIA", "San Bartolomé", "Plaza San Bartolomé", "37.9854", "-1.1299", "Ensenada 1756", "Centro histórico intramuros"],
    ["Colación de San Miguel", "PARROQUIA", "San Miguel", "Plaza San Miguel", "37.9870", "-1.1346", "Ensenada 1756", "Parroquia de Francisco Salzillo"],
    ["Villa de Alcantarilla", "EXTERIOR_MURCIA", "Vega del Segura", "Alcantarilla", "37.9722", "-1.2134", "Ensenada 1756", "Fuera de término capital"],
]

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"])
sheets_svc = build("sheets", "v4", credentials=creds)


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _norm_sig(sig: str) -> str:
    return re.sub(r"\s+", "", str(sig or "")).upper().strip()


def _extraer_json(txt: str):
    txt = (txt or "").strip()
    try:
        d = json.loads(txt)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", txt)
        if not m:
            return None
        try:
            d = json.loads(m.group())
        except Exception:
            return None
    return d[0] if isinstance(d, list) and d else (d if isinstance(d, dict) else None)


def _coord_valida_murcia(lat_s: str, lon_s: str) -> bool:
    try:
        lat, lon = float(lat_s), float(lon_s)
        return 37.70 <= lat <= 38.25 and -1.40 <= lon <= -0.85
    except Exception:
        return False


def _es_salzillo_explicito_titulo(txt: str) -> bool:
    t = _limpiar(txt)
    return any(w in t for w in ("salzillo", "zarzillo", "salcillo", "sarcillo", "salsillo", "saltillo", "vallejo", "ensenada", "hacienda,3845"))


def _es_texto_basura_catalogo(txt: str) -> bool:
    t = _limpiar(txt)
    if any(pref.lower() in t for pref in SERIES_MODERNAS_EXCLUIDAS):
        return True
    if any(pal in t for pal in PALABRAS_BASURA_CATALOGO):
        return True
    if (t.startswith(("fm,", "fr_ahn")) or "/indice" in t) and not _es_salzillo_explicito_titulo(t):
        return True
    sin_sig = re.sub(r"\b(?:NOT|CAJ|LEG|IAX|PLANERO|HACIENDA|DOC|EXP)[,_/ -]*\d+[^\s|;]*", " ", txt, flags=re.I)
    if re.search(r"\b(18[4-9]\d|19\d{2}|20[0-2]\d)\b", sin_sig):
        if not _es_salzillo_explicito_titulo(t):
            return True
        if any(w in t for w in ("juzgado", "tribunal", "causa", "reemplazo", "sobreseido", "policia")):
            return True
    return False


def _extraer_anio_real_carm(texto_fila: str) -> int:
    if _es_texto_basura_catalogo(texto_fila):
        return 0
    limpio = re.sub(r"\b(?:NOT|CAJ|LEG|IAX|PLANERO|HACIENDA|DOC|EXP)[,_/ -]*\d+[^\s|;]*", " ", texto_fila, flags=re.I)
    if re.search(r"\b(18[4-9]\d|19\d{2}|20[0-2]\d)\b", limpio):
        return 0
    m_f = re.search(r"\b\d{1,2}[/-]\d{1,2}[/-](169\d|17\d{2}|18[0-3]\d)\b", limpio)
    if m_f:
        return int(m_f.group(1))
    m_y = re.search(r"\b(169[89]|17\d{2}|18[0-3]\d)\b", limpio)
    return int(m_y.group(1)) if m_y else 0


# --- 2. GOOGLE SHEETS Y DEDUPLICACIÓN ---
def asegurar_hojas_salzillo() -> dict:
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    sheet_ids = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}
    definiciones = {
        TAB_CALLEJERO: ["Toponimo_XVIII", "Tipo", "Parroquia_Partido", "Equivalente_Actual", "Latitud", "Longitud", "Fuente_Historica", "Notas"],
        TAB_PLANOS: ["Signatura", "Titulo_Plano", "Anio", "URL_Fuente", "URL_Drive", "Toponimos_Extraidos", "Fecha_Registro"],
        TAB_INDICE: ["Clave_Doc", "Anio", "Signatura", "Grafia_Origen", "Titulo_Catalogo", "URL_Fuente", "Img_Portada", "Estado"],
        TAB_DOCS: ["Clave_Doc", "Anio", "Fecha_Exacta", "Signatura_Archivo", "Escribano_Notario", "Protagonista", "Categoria", "Titulo_Catalogo", "Transcripcion_Fiel", "Citas_Literales", "URL_Fuente", "URL_Drive", "Grado_Verificacion", "Fecha_Registro"],
        TAB_PROPS: ["Anio", "Fecha", "Signatura", "Comprador_Vendedor", "Tipo_Bien", "Ubicacion_Literal_XVIII", "Parroquia_Partido", "Callejero_Match", "Latitud", "Longitud", "Extension_Tahullas", "Importe_Literal", "Importe_Reales_Vellon", "Observaciones_Verificadas", "URL_Drive", "Precision_Geo", "GeoJSON_Parcela"],
        TAB_OBRAS: ["Anio", "Fecha", "Signatura", "Autor", "Obra_Escultura_Retablo", "Comitente_Cofradia_Templo", "Lugar", "Importe_Literal", "Importe_Reales_Vellon", "Plazos_Condiciones", "Estado_Doc", "URL_Drive"],
        TAB_CURSOR: ["Clave", "Valor_1", "Valor_2", "Valor_3", "Actualizado"],
    }
    for nombre, cols in definiciones.items():
        if nombre not in sheet_ids:
            resp = sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]}).execute()
            sheet_ids[nombre] = resp["replies"][0]["addSheet"]["properties"]["sheetId"]
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1", valueInputOption="USER_ENTERED", body={"values": [cols]}).execute()
        elif nombre == TAB_PROPS:
            try:
                sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPS}'!P1:Q1", valueInputOption="USER_ENTERED", body={"values": [["Precision_Geo", "GeoJSON_Parcela"]]}).execute()
            except Exception:
                pass

    vals_cal = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A2:F").execute().get("values", [])
    existentes_cal = {_limpiar(r[0]) for r in vals_cal if r and r[0]}
    faltan_cal = [fila for fila in CALLEJERO_BASE_XVIII if _limpiar(fila[0]) not in existentes_cal]
    if faltan_cal:
        sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A:H", valueInputOption="RAW", body={"values": faltan_cal}).execute()
    return sheet_ids


def _borrar_filas_sheet(sheet_id: int, indices_cero_based: list[int]):
    if not indices_cero_based:
        return
    reqs = [
        {"deleteDimension": {"range": {"sheetId": sheet_id, "dimension": "ROWS", "startIndex": idx, "endIndex": idx + 1}}}
        for idx in sorted(set(indices_cero_based), reverse=True)
        if idx >= 1
    ]
    for i in range(0, len(reqs), 50):
        sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": reqs[i:i+50]}).execute()


def deduplicar_registros_repetidos(sheet_ids: dict):
    """Elimina filas repetidas del mismo (año, signatura) en Documentos, Obras y Propiedades."""
    rows_d = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_DOCS}'!A2:N").execute().get("values", [])
    grupos_d = {}
    for i, r in enumerate(rows_d):
        if not r or len(r) < 4:
            continue
        k = (str(r[1]).strip(), _norm_sig(r[3]))
        grupos_d.setdefault(k, []).append((i + 1, r))
    borrar_d = []
    for k, items in grupos_d.items():
        if len(items) <= 1:
            continue
        items.sort(key=lambda it: (1 if (len(it[1]) > 11 and str(it[1][11]).strip()) else 0, len(str(it[1][8] if len(it[1]) > 8 else ""))), reverse=True)
        for idx_b, _ in items[1:]:
            borrar_d.append(idx_b)
    if borrar_d:
        _borrar_filas_sheet(sheet_ids[TAB_DOCS], borrar_d)

    rows_o = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_OBRAS}'!A2:L").execute().get("values", [])
    grupos_o, borrar_o = {}, []
    for i, r in enumerate(rows_o):
        if not r or len(r) < 5:
            continue
        k = (str(r[0]).strip(), _norm_sig(r[2]), _limpiar(r[4])[:45])
        grupos_o.setdefault(k, []).append((i + 1, r))
    for k, items in grupos_o.items():
        if len(items) > 1:
            items.sort(key=lambda it: (1 if (len(it[1]) > 11 and str(it[1][11]).strip()) else 0, len(str(it[1][7] if len(it[1]) > 7 else ""))), reverse=True)
            for idx_b, _ in items[1:]:
                borrar_o.append(idx_b)
    if borrar_o:
        _borrar_filas_sheet(sheet_ids[TAB_OBRAS], borrar_o)

    rows_p = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPS}'!A2:Q").execute().get("values", [])
    grupos_p, borrar_p = {}, []
    for i, r in enumerate(rows_p):
        if not r or len(r) < 6:
            continue
        k = (str(r[0]).strip(), _norm_sig(r[2]), _limpiar(r[5])[:45])
        grupos_p.setdefault(k, []).append((i + 1, r))
    for k, items in grupos_p.items():
        if len(items) > 1:
            items.sort(key=lambda it: (1 if (len(it[1]) > 14 and str(it[1][14]).strip()) else 0), reverse=True)
            for idx_b, _ in items[1:]:
                borrar_p.append(idx_b)
    if borrar_p:
        _borrar_filas_sheet(sheet_ids[TAB_PROPS], borrar_p)

    if borrar_d or borrar_o or borrar_p:
        print(f"   ✓ Deduplicados en Sheets: {len(borrar_d)} Docs, {len(borrar_o)} Obras, {len(borrar_p)} Propiedades.")


def eliminar_registros_previos_doc(sheet_ids: dict, clave_doc: str, signatura: str, anio: int, url_drive: str = ""):
    rows_d = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_DOCS}'!A2:L").execute().get("values", [])
    urls_d, idx_d = set(), []
    sig_n = _norm_sig(signatura)
    for i, r in enumerate(rows_d):
        if not r:
            continue
        coincide_clave = str(r[0]).strip() == str(clave_doc).strip()
        coincide_sig = len(r) >= 4 and str(r[1]).strip() == str(anio) and _norm_sig(r[3]) == sig_n
        if coincide_clave or coincide_sig:
            idx_d.append(i + 1)
            if len(r) > 11 and r[11]:
                urls_d.add(str(r[11]).strip())
    if url_drive:
        urls_d.add(str(url_drive).strip())
    if idx_d:
        _borrar_filas_sheet(sheet_ids[TAB_DOCS], idx_d)

    rows_p = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPS}'!A2:O").execute().get("values", [])
    idx_p = [
        i + 1 for i, r in enumerate(rows_p)
        if ((len(r) > 14 and str(r[14]).strip() in urls_d) or (len(r) >= 3 and str(r[0]).strip() == str(anio) and _norm_sig(r[2]) == sig_n))
    ]
    if idx_p:
        _borrar_filas_sheet(sheet_ids[TAB_PROPS], idx_p)

    rows_o = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_OBRAS}'!A2:L").execute().get("values", [])
    idx_o = [
        i + 1 for i, r in enumerate(rows_o)
        if ((len(r) > 11 and str(r[11]).strip() in urls_d) or (len(r) >= 3 and str(r[0]).strip() == str(anio) and _norm_sig(r[2]) == sig_n))
    ]
    if idx_o:
        _borrar_filas_sheet(sheet_ids[TAB_OBRAS], idx_o)


def leer_cursor_kv(clave: str, default_v1: str = "") -> tuple[int | None, str, str, str]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CURSOR}'!A2:E").execute().get("values", [])
    for idx, r in enumerate(rows):
        if r and r[0] == clave:
            return idx + 2, (r[1] if len(r) > 1 else default_v1), (r[2] if len(r) > 2 else ""), (r[3] if len(r) > 3 else "")
    return None, default_v1, "", ""


def guardar_cursor_kv(clave: str, fila: int | None, v1: str, v2: str = "", v3: str = ""):
    vals = [[clave, v1, v2, v3, datetime.now().strftime("%Y-%m-%d %H:%M")]]
    if fila:
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_CURSOR}'!A{fila}:E{fila}", valueInputOption="USER_ENTERED", body={"values": vals}).execute()
    else:
        sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_CURSOR}'!A:E", valueInputOption="USER_ENTERED", body={"values": vals}).execute()


# --- 3. DRIVE (CON COMPRESIÓN AUTOMÁTICA <= 3.5 MB PARA APPS SCRIPT) ---
def _preparar_bytes_para_drive(contenido_bytes: bytes, imgs_raw: list[bytes], mime_type: str) -> bytes:
    if len(contenido_bytes) <= MAX_BYTES_APPS_SCRIPT:
        return contenido_bytes
    if mime_type == "application/pdf" and imgs_raw and pymupdf is not None:
        for max_lado, cal in ((1500, 74), (1300, 64), (1100, 56)):
            doc = pymupdf.open()
            for b in imgs_raw:
                try:
                    im = Image.open(io.BytesIO(b)).convert("RGB")
                    if max(im.size) > max_lado:
                        im.thumbnail((max_lado, max_lado), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=cal, optimize=True)
                    w, h = im.size
                    p = doc.new_page(width=w, height=h)
                    p.insert_image(pymupdf.Rect(0, 0, w, h), stream=buf.getvalue())
                except Exception:
                    pass
            out = doc.tobytes()
            if len(out) <= MAX_BYTES_APPS_SCRIPT:
                print(f"   -> PDF comprimido para Drive: {len(contenido_bytes)//1024} KB -> {len(out)//1024} KB")
                return out
        return out
    return contenido_bytes


def subir_a_drive(contenido_bytes: bytes, nombre_archivo: str, mime_type: str, imgs_raw: list[bytes] = None) -> str:
    if not DRIVE_UPLOAD_URL or not contenido_bytes:
        return ""
    data_enviar = _preparar_bytes_para_drive(contenido_bytes, imgs_raw or [], mime_type)
    b64 = base64.b64encode(data_enviar).decode("utf-8")
    payload = {
        "folderId": DRIVE_FOLDER_ID or "INVESTIGACION_SALZILLO",
        "fileName": nombre_archivo,
        "mimeType": mime_type,
        "fileBase64": b64,
    }
    try:
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=False, timeout=(15, 110))
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            for intento in range(3):
                time.sleep(1.2 + intento)
                recho = requests.get(r.headers["Location"], timeout=25)
                if recho.status_code == 200 and recho.text.strip().startswith("{"):
                    d = recho.json()
                    if d.get("error"):
                        print(f"   [Drive doPost ERROR] {d['error']}")
                        break
                    u = d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else "")
                    if u:
                        return u
                else:
                    print(f"   [Drive echo HTTP {recho.status_code}] {recho.text[:140]}")
        elif r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            if d.get("error"):
                print(f"   [Drive doPost ERROR] {d['error']}")
            else:
                u = d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else "")
                if u:
                    return u
        else:
            print(f"   [Drive POST HTTP {r.status_code}] {r.text[:140]}")

        time.sleep(1.8)
        for f_try in (DRIVE_FOLDER_ID, "INVESTIGACION_SALZILLO"):
            if not f_try:
                continue
            rfind = requests.get(DRIVE_UPLOAD_URL, params={"buscarArchivo": nombre_archivo, "folderId": f_try}, timeout=20)
            if rfind.status_code == 200 and rfind.text.strip().startswith("{"):
                df = rfind.json()
                if df.get("id"):
                    return df.get("url") or f"https://drive.google.com/file/d/{df['id']}/view"
    except Exception as e:
        print(f"   ⚠️ Error subiendo a Drive: {e}")
    return ""


def listar_archivos_salzillo_drive() -> list[dict]:
    if not DRIVE_UPLOAD_URL:
        return []
    try:
        r = requests.post(
            DRIVE_UPLOAD_URL,
            json={"accion": "listar_carpeta", "folderId": DRIVE_FOLDER_ID or "INVESTIGACION_SALZILLO"},
            allow_redirects=True,
            timeout=25,
        )
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            if d.get("ok"):
                return [f for f in (d.get("files") or []) if str(f.get("name", "")).startswith(("SALZILLO_", "PLANO_MURCIA_"))]
    except Exception:
        pass
    return []


def eliminar_archivo_drive(url_o_id: str) -> bool:
    if not DRIVE_UPLOAD_URL or not url_o_id:
        return False
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", url_o_id) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", url_o_id)
    fid = m.group(1) if m else (url_o_id.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", url_o_id.strip()) else "")
    if not fid:
        return False
    try:
        r = requests.post(DRIVE_UPLOAD_URL, json={"accion": "eliminar_archivo", "fileId": fid}, allow_redirects=True, timeout=20)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            return bool(r.json().get("ok"))
    except Exception:
        pass
    return False


def descargar_pdf_desde_drive_url(url_o_id: str) -> bytes:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", url_o_id or "") or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", url_o_id or "")
    fid = m.group(1) if m else (url_o_id.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", str(url_o_id or "").strip()) else "")
    if not fid:
        return b""
    try:
        r = cffi_requests.Session(impersonate="chrome").get(
            f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
            timeout=35,
        )
        if r.status_code == 200 and len(r.content) > 1500 and "text/html" not in (r.headers.get("content-type") or "").lower():
            return r.content
    except Exception:
        pass
    return b""


# --- 4. CARTOGRAFÍA HISTÓRICA ---
def cargar_callejero_mapa() -> list[dict]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A2:H").execute().get("values", [])
    return [
        {
            "toponimo": r[0], "tipo": r[1] if len(r) > 1 else "",
            "parroquia": r[2] if len(r) > 2 else "", "actual": r[3] if len(r) > 3 else "",
            "lat": r[4] if len(r) > 4 else "", "lon": r[5] if len(r) > 5 else "",
            "notas": r[7] if len(r) > 7 else "",
        }
        for r in rows if r and r[0]
    ]


def _geocodificar_cartociudad_ign(consulta: str) -> tuple[str, str]:
    try:
        r = requests.get(
            "https://www.cartociudad.es/geocoder/api/geocoder/candidates",
            params={"q": f"{consulta}, Murcia", "poblacion_filter": "Murcia", "limit": 5},
            timeout=10,
        )
        if r.status_code == 200:
            cands = r.json()
            if isinstance(cands, list):
                for c in cands:
                    muni = _limpiar(c.get("muni") or c.get("municipality") or c.get("address") or "")
                    if muni and "murcia" not in muni:
                        continue
                    lat, lon = str(c.get("lat") or ""), str(c.get("lng") or c.get("lon") or "")
                    if _coord_valida_murcia(lat, lon):
                        return lat, lon
                    if c.get("id") and c.get("type"):
                        rf = requests.get(
                            "https://www.cartociudad.es/geocoder/api/geocoder/find",
                            params={"q": c.get("address") or consulta, "id": c["id"], "type": c["type"]},
                            timeout=10,
                        )
                        if rf.status_code == 200:
                            fd = rf.json()
                            lat2, lon2 = str(fd.get("lat") or ""), str(fd.get("lng") or fd.get("lon") or "")
                            if _coord_valida_murcia(lat2, lon2):
                                return lat2, lon2
    except Exception:
        pass
    return "", ""


def _geocodificar_osm(consulta: str) -> tuple[str, str]:
    try:
        r = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": f"{consulta}, Murcia, España", "format": "json", "limit": 1},
            headers={"User-Agent": "CorrelativasSalzilloBot/2.7"},
            timeout=10,
        )
        if r.status_code == 200 and r.json():
            hit = r.json()[0]
            lat, lon = str(hit.get("lat", "")), str(hit.get("lon", ""))
            if _coord_valida_murcia(lat, lon):
                return lat, lon
    except Exception:
        pass
    return "", ""


def resolver_equivalencia_calle_historica_web(ubicacion_txt: str, parroquia_txt: str) -> tuple[str, str]:
    if not GEMINI_KEYS or not ubicacion_txt:
        return "", ""
    prompt = (
        f"Eres historiador del callejero antiguo de la ciudad de Murcia (siglo XVIII).\n"
        f"En un protocolo notarial de época aparece esta ubicación o nombre popular antiguo: '{ubicacion_txt}' (colación/partido: '{parroquia_txt}').\n"
        f"Busca en fuentes históricas murcianas a qué calle, plaza o pedanía ACTUAL de Murcia equivale exactamente.\n"
        f"PROHIBIDO inventar: si no estás seguro devuelve cadena vacía.\n"
        f'SOLO JSON: {{"equivalente_actual": "...", "explicacion": "..."}}'
    )
    for idx_k, k in enumerate(GEMINI_KEYS[:2]):
        for mod in MODELOS_GEMINI:
            if (idx_k, mod) in _GEMINI_AGOTADOS:
                continue
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000))
                resp = client.models.generate_content(
                    model=mod, contents=prompt,
                    config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.0),
                )
                d = _extraer_json(resp.text)
                if d and d.get("equivalente_actual"):
                    return str(d["equivalente_actual"]).strip(), str(d.get("explicacion") or "").strip()
            except Exception:
                pass
    return "", ""


def obtener_parcela_catastro_wfs(lat_s: str, lon_s: str) -> str:
    if not _coord_valida_murcia(lat_s, lon_s):
        return ""
    try:
        lat, lon = float(lat_s), float(lon_s)
        d = 0.00018
        r = requests.get(
            "https://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx",
            params={
                "service": "WFS", "version": "2.0.0", "request": "GetFeature",
                "TYPENAMES": "CP.CadastralParcel", "SRSNAME": "EPSG:4326",
                "BBOX": f"{lat - d},{lon - d},{lat + d},{lon + d},EPSG:4326", "COUNT": "1",
            },
            timeout=10,
        )
        if r.status_code != 200 or "<" not in r.text:
            return ""
        root = ET.fromstring(r.text)
        for elem in root.iter():
            if elem.tag.lower().endswith("poslist") and elem.text:
                nums = [float(x) for x in elem.text.strip().split()]
                if len(nums) >= 6:
                    coords = [[round(nums[i + 1], 6), round(nums[i], 6)] for i in range(0, len(nums) - 1, 2)]
                    if coords[0] != coords[-1]:
                        coords.append(coords[0])
                    return json.dumps({"type": "Polygon", "coordinates": [coords]}, ensure_ascii=False)
    except Exception:
        pass
    return ""


def emparejar_con_callejero(ubicacion_txt: str, parroquia_txt: str, callejero: list[dict]) -> tuple[str, str, str, str, str]:
    ub_clean = _limpiar(ubicacion_txt)
    par_clean = _limpiar(parroquia_txt)
    if not ub_clean and not par_clean:
        return "", "", "", "SIN_UBICAR", ""

    genericas = {
        "calle", "plaza", "plazuela", "partido", "pago", "barrio", "villa", "colacion",
        "parroquia", "acequia", "huerta", "murcia", "mayor", "camino", "real", "santa", "santo", "alias",
    }

    mejor_item, mejor_score = None, 0
    for item in callejero:
        candidatos_texto = [item["toponimo"], item.get("actual", "")]
        notas_str = item.get("notas", "")
        if "alias:" in _limpiar(notas_str):
            candidatos_texto.extend(re.split(r"[,;]", notas_str.split(":")[-1]))

        for cand in candidatos_texto:
            tokens = [w for w in re.findall(r"[a-z]{4,}", _limpiar(cand)) if w not in genericas]
            if not tokens or not ub_clean:
                continue
            hits = sum(1 for w in tokens if re.search(rf"\b{re.escape(w)}\b", ub_clean))
            if hits == len(tokens) or hits >= 2:
                if hits > mejor_score:
                    mejor_score = hits
                    mejor_item = item

    m_portal = re.search(r"\b(?:n[ºo°.]?|num(?:ero)?)\s*(\d{1,3})\b", ub_clean)
    tiene_portal = bool(m_portal)

    if mejor_item:
        prec = "CALLEJERO_VERIFICADO" if mejor_item.get("tipo") in ("CALLE", "PLAZA", "PARTIDO_HUERTA") else "APROXIMADA"
        if m_portal:
            calle_base = mejor_item.get("actual") or mejor_item["toponimo"]
            num_portal = m_portal.group(1)
            lat_p, lon_p = _geocodificar_cartociudad_ign(f"{calle_base} {num_portal}")
            if lat_p and lon_p:
                geojson = obtener_parcela_catastro_wfs(lat_p, lon_p)
                return mejor_item["toponimo"], lat_p, lon_p, "EXACTA", geojson
        return mejor_item["toponimo"], mejor_item["lat"], mejor_item["lon"], prec, ""

    if ubicacion_txt and len(ubicacion_txt) >= 5 and "[ilegible]" not in ub_clean:
        eq_actual, expl = resolver_equivalencia_calle_historica_web(ubicacion_txt, parroquia_txt)
        q_geo = eq_actual or ubicacion_txt
        lat_g, lon_g = _geocodificar_cartociudad_ign(q_geo)
        fuente_geo = "Protocolo + Equivalencia Web + IGN" if eq_actual else "Protocolo + IGN CartoCiudad"
        if not (lat_g and lon_g):
            lat_g, lon_g = _geocodificar_osm(q_geo)
            fuente_geo = "Protocolo + Equivalencia Web + OSM" if eq_actual else "Protocolo + OSM"
        if lat_g and lon_g:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A:H", valueInputOption="RAW",
                body={"values": [[ubicacion_txt, "CALLE", parroquia_txt, eq_actual or ubicacion_txt, lat_g, lon_g, fuente_geo, expl[:180] or "Verificado Murcia"]]},
            ).execute()
            callejero.append({"toponimo": ubicacion_txt, "tipo": "CALLE", "parroquia": parroquia_txt, "actual": eq_actual or ubicacion_txt, "lat": lat_g, "lon": lon_g, "notas": expl})
            geojson = obtener_parcela_catastro_wfs(lat_g, lon_g) if tiene_portal else ""
            return ubicacion_txt, lat_g, lon_g, ("EXACTA" if tiene_portal else "CALLEJERO_VERIFICADO"), geojson

    busq = f"{ub_clean} {par_clean}"
    for item in callejero:
        pal_par = [w for w in re.findall(r"[a-z]{4,}", _limpiar(item["parroquia"])) if w not in genericas]
        if pal_par and all(re.search(rf"\b{re.escape(w)}\b", busq) for w in pal_par[:2]):
            return item["toponimo"], item["lat"], item["lon"], "APROXIMADA", ""

    return "", "", "", "SIN_UBICAR", ""


# --- 5. BUSCADOR Y EXTRACTOR QUIRÚRGICO CARM ---
def descubrir_buscador_carm(s) -> dict:
    info = {
        "url": "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
        "desde_key": "", "hasta_key": "", "docs_key": "num_docs_pagina",
        "radio_key": "filtro_radio", "radio_img_val": "con_imagenes",
    }
    try:
        r = s.get(info["url"], timeout=15)
        if r.status_code != 200:
            return info
        soup = BeautifulSoup(r.text, "html.parser")
        for inp in soup.find_all(["input", "select"]):
            name = (inp.get("name") or "").strip()
            nl = name.lower()
            if not name:
                continue
            if any(k in nl for k in ("desde", "fecha_ini", "fec_ini", "fecha1", "fechad")):
                info["desde_key"] = name
            elif any(k in nl for k in ("hasta", "fecha_fin", "fec_fin", "fecha2", "fechah")):
                info["hasta_key"] = name
            elif "num_docs" in nl:
                info["docs_key"] = name
    except Exception:
        pass
    return info


def _es_url_imagen_doc_carm(u: str) -> bool:
    low = (u or "").lower()
    if not low.endswith((".jpg", ".jpeg", ".png", ".tif", ".tiff")):
        return False
    if any(x in low for x in ("logo", "banner", "icono", "icon", "ayuda", "sprite", "button", "cabecera", "pie")):
        return False
    return ("archivoconsulta.carm.es" in low) or ("/tiles/" in low) or ("/imagenes" in low) or ("/final/" in low)


def _es_url_pdf_valido_carm(u: str) -> bool:
    low = (u or "").lower()
    if ".pdf" not in low:
        return False
    if any(x in low for x in ("ayuda", "manual", "guia", "help", "buscador", "tutorial", "instrucciones")):
        return False
    return ("archivoconsulta.carm.es" in low) or ("archidocweb" in low)


def _extraer_recursos_visor_carm(html_text: str, base_url: str) -> tuple[list[str], list[str], int]:
    soup = BeautifulSoup(html_text, "html.parser")
    pdfs, imgs = [], []

    m_rec = re.search(r"Recuperados\s+(\d+)\s+im[aá]genes", html_text, re.I)
    total_esperado = int(m_rec.group(1)) if m_rec else 0

    for nav in soup.find_all(["header", "nav", "footer"]):
        nav.decompose()

    def _add_url(raw_u: str):
        u = raw_u.replace("\\/", "/").strip().strip("\"'")
        if not u or u.startswith(("data:", "javascript:")):
            return
        full = urljoin(base_url, u)
        if "fichero=" in full:
            try:
                for fv in parse_qs(urlparse(full).query).get("fichero", []):
                    _add_url(fv)
            except Exception:
                pass
        u_clean = full.split("?")[0]
        if _es_url_pdf_valido_carm(u_clean):
            if full not in pdfs:
                pdfs.append(full)
        elif _es_url_imagen_doc_carm(u_clean):
            if u_clean not in imgs:
                imgs.append(u_clean)

    zona_html = str(soup)
    for pat in (
        r'(https?://archivoconsulta\.carm\.es/[^\s"\'<>\\]+\.(?:pdf|jpe?g|png|tiff?)(?:\?[^\s"\'<>\\]*)?)',
        r'((?:https?://|/)?[^\s"\'<>\\]*ARG\.mostrar_visor[^\s"\'<>\\]+)',
        r'fichero=([^\s"\'<>\\&]+\.(?:pdf|jpe?g|png|tiff?))',
    ):
        for m in re.findall(pat, zona_html, re.I):
            _add_url(m)

    for tag in soup.find_all(["a", "iframe", "frame", "embed", "img"]):
        for attr in ("href", "src", "data", "onclick"):
            val = tag.get(attr)
            if val:
                for sub in re.findall(r"(https?://[^\s'\"<>]+)", str(val)):
                    _add_url(sub)
                if str(val).startswith("/") or "fichero=" in str(val) or "mostrar_visor" in str(val):
                    _add_url(str(val))

    return pdfs, imgs, total_esperado


def _es_pdf_basura(pdf_bytes: bytes) -> bool:
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
        return True
    if pymupdf is None:
        return False
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        txt = _limpiar(" ".join((doc[i].get_text("text") or "") for i in range(min(len(doc), 3))))
        if any(sig in txt for sig in FIRMAS_PDF_AYUDA):
            return True
    except Exception:
        pass
    return False


def _unir_imagenes_a_pdf_sin_perdida(imgs_bytes: list[bytes], calidad_fallback: int = 84) -> bytes:
    if not imgs_bytes:
        return b""
    try:
        jpgs_validos = []
        for b in imgs_bytes:
            im = Image.open(io.BytesIO(b))
            if im.mode != "RGB" or im.format != "JPEG":
                buf = io.BytesIO()
                im.convert("RGB").save(buf, format="JPEG", quality=92)
                jpgs_validos.append(buf.getvalue())
            else:
                jpgs_validos.append(b)
        pdf_out = img2pdf.convert(jpgs_validos)
        if len(pdf_out) <= 28_000_000:
            return pdf_out
    except Exception:
        pass

    if pymupdf is not None:
        doc = pymupdf.open()
        max_lado = 1850 if len(imgs_bytes) > 8 else 2200
        for b in imgs_bytes:
            try:
                im = Image.open(io.BytesIO(b)).convert("RGB")
                if max(im.size) > max_lado:
                    im.thumbnail((max_lado, max_lado))
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=calidad_fallback)
                w, h = im.size
                p = doc.new_page(width=w, height=h)
                p.insert_image(pymupdf.Rect(0, 0, w, h), stream=buf.getvalue())
            except Exception:
                pass
        return doc.tobytes()
    return imgs_bytes[0]


def _renderizar_pdf_a_imagenes(pdf_bytes: bytes) -> list[bytes]:
    if pymupdf is None or not pdf_bytes:
        return []
    imgs = []
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        for i in range(min(len(doc), MAX_FOLIOS_PDF)):
            imgs.append(doc[i].get_pixmap(dpi=210, alpha=False).tobytes("jpeg"))
    except Exception:
        pass
    return imgs


def _url_valida_recurso(s, u: str) -> bytes | None:
    try:
        r = s.get(u, timeout=22)
        if r.status_code == 200 and len(r.content) > 3000:
            ct = (r.headers.get("content-type") or "").lower()
            if "html" not in ct or r.content.startswith(b"%PDF-"):
                return r.content
    except Exception:
        pass
    return None


def _sondear_folios_correlativos_carm(s, url_base: str, imgs_encontradas: list[str], vistas_hashes: set, max_pags: int):
    limpia = url_base.split("?")[0]
    m = re.match(r"^(.*?)(\d{1,5})(\.jpe?g)$", limpia, re.I)
    if not m:
        return
    pref, num_s, ext = m.groups()
    ancho, num_ini = len(num_s), int(num_s)
    for delta in range(1, max_pags):
        cand = f"{pref}{str(num_ini + delta).zfill(ancho)}{ext}"
        if cand in imgs_encontradas:
            continue
        b = _url_valida_recurso(s, cand)
        if b:
            h = hashlib.md5(b).hexdigest()
            if h not in vistas_hashes:
                vistas_hashes.add(h)
                imgs_encontradas.append(cand)
        else:
            break


def _extraer_enlace_detalle_tr(tr) -> str:
    for a in tr.find_all("a", href=True):
        h = a["href"].strip()
        if h and not h.lower().startswith("javascript:") and h != "#":
            return urljoin("https://archivo.carm.es/ArchivoGeneral/", h)
        oc = (a.get("onclick") or "")
        m_oc = re.search(r"['\"]((?:https?://|/)?[^'\"]*(?:Ver|Detalle|Archidoc|Visor|mostrar_visor)[^'\"]*)['\"]", oc, re.I)
        if m_oc:
            return urljoin("https://archivo.carm.es/ArchivoGeneral/", m_oc.group(1))
    return ""


def _localizar_fila_especifica_carm(s, doc: dict) -> tuple[str, str]:
    url_f = doc.get("url_fuente") or ""
    img_p = doc.get("img_url") or ""
    if url_f and "BuscarArchidocWebArchivo" not in url_f:
        return url_f, img_p
    sig = (doc.get("signatura") or "").strip()
    if sig:
        try:
            q = f'ref_id: "{sig}"' if "," in sig else f'"{sig}"'
            r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params={"campo_busqueda": q, "filtro_radio": "todos", "idses": "0", "pagina": "1", "num_docs_pagina": "50"}, timeout=15)
            if r.status_code == 200:
                sig_c = _limpiar(sig)
                for tr in BeautifulSoup(r.text, "html.parser").find_all("tr"):
                    if sig_c in _limpiar(tr.get_text(" ", strip=True)):
                        det = _extraer_enlace_detalle_tr(tr)
                        img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpe?g", re.I))
                        return det or url_f, (img["src"].strip() if img else img_p)
        except Exception:
            pass
    return url_f, img_p


def descargar_documento_completo_carm(s, doc: dict) -> tuple[bytes | None, str, str, list[bytes], str, str]:
    doc_url, img_portada = _localizar_fila_especifica_carm(s, doc)
    pdf_urls, img_urls, total_esperado = [], [], 0

    for u_in in (doc_url, img_portada):
        if u_in and "fichero=" in u_in:
            for fv in parse_qs(urlparse(u_in).query).get("fichero", []):
                if _es_url_pdf_valido_carm(fv) and fv not in pdf_urls:
                    pdf_urls.append(fv)
                elif _es_url_imagen_doc_carm(fv) and fv not in img_urls:
                    img_urls.append(fv)

    if doc_url and "BuscarArchidocWebArchivo" not in doc_url:
        try:
            r = s.get(doc_url, timeout=18)
            if r.status_code == 200:
                if ("pdf" in (r.headers.get("content-type") or "").lower() or r.content.startswith(b"%PDF-")) and not _es_pdf_basura(r.content):
                    imgs = _renderizar_pdf_a_imagenes(r.content)
                    return r.content, "pdf", "application/pdf", imgs, doc_url, img_portada

                p1, i1, tot1 = _extraer_recursos_visor_carm(r.text, doc_url)
                total_esperado = max(total_esperado, tot1)
                for u in p1:
                    if u not in pdf_urls: pdf_urls.append(u)
                for u in i1:
                    if u not in img_urls: img_urls.append(u)

                soup = BeautifulSoup(r.text, "html.parser")
                sub_links = []
                for tag in soup.find_all(["iframe", "frame", "a"]):
                    u_raw = tag.get("src") or tag.get("href") or ""
                    if any(k in u_raw.lower() for k in ("visor", "mostrar_visor", "archidoc", "fichero=")):
                        sub_links.append(urljoin(doc_url, u_raw))
                    oc = tag.get("onclick") or ""
                    for m_oc in re.findall(r"['\"]((?:https?://|/)?[^'\"]*(?:visor|mostrar_visor|fichero=)[^'\"]*)['\"]", oc, re.I):
                        sub_links.append(urljoin(doc_url, m_oc))
                for u_sub in list(dict.fromkeys(sub_links))[:8]:
                    try:
                        rs = s.get(u_sub, timeout=12)
                        if rs.status_code == 200:
                            p2, i2, tot2 = _extraer_recursos_visor_carm(rs.text, u_sub)
                            total_esperado = max(total_esperado, tot2)
                            for u in p2:
                                if u not in pdf_urls: pdf_urls.append(u)
                            for u in i2:
                                if u not in img_urls: img_urls.append(u)
                    except Exception:
                        pass
        except Exception:
            pass

    if img_portada and _es_url_imagen_doc_carm(img_portada) and img_portada.split("?")[0] not in img_urls:
        img_urls.insert(0, img_portada.split("?")[0])

    paginas_bytes, vistas_hashes = [], set()
    if img_urls:
        primer_b = _url_valida_recurso(s, img_urls[0])
        if primer_b and not primer_b.startswith(b"%PDF-"):
            vistas_hashes.add(hashlib.md5(primer_b).hexdigest())
            paginas_bytes.append(primer_b)
        max_lim = min(MAX_FOLIOS_PDF, total_esperado) if total_esperado > 0 else MAX_FOLIOS_PDF
        if len(img_urls) == 1:
            _sondear_folios_correlativos_carm(s, img_urls[0], img_urls, vistas_hashes, max_lim)
        for u in img_urls[1:max_lim]:
            b = _url_valida_recurso(s, u)
            if b and not b.startswith(b"%PDF-"):
                h = hashlib.md5(b).hexdigest()
                if h not in vistas_hashes:
                    vistas_hashes.add(h)
                    paginas_bytes.append(b)
        if total_esperado:
            print(f"   -> Visor CARM: {len(paginas_bytes)}/{total_esperado} páginas descargadas.")

    if paginas_bytes:
        if len(paginas_bytes) == 1:
            return paginas_bytes[0], "jpg", "image/jpeg", paginas_bytes, doc_url, img_portada
        return _unir_imagenes_a_pdf_sin_perdida(paginas_bytes), "pdf", "application/pdf", paginas_bytes, doc_url, img_portada

    for u_pdf in pdf_urls:
        pb = _url_valida_recurso(s, u_pdf)
        if pb and not _es_pdf_basura(pb):
            imgs = _renderizar_pdf_a_imagenes(pb)
            if imgs:
                return pb, "pdf", "application/pdf", imgs, doc_url, img_portada

    return None, "", "", [], doc_url, img_portada


def _parsear_filas_carm(html_text: str, grafia: str, solo_digitalizados: bool = False) -> list[dict]:
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    for tr in soup.find_all("tr"):
        celdas = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all("td") if td.get_text(strip=True)]
        if not celdas:
            continue
        txt = " | ".join(celdas)[:600]
        anio = _extraer_anio_real_carm(txt)
        if anio == 0 or anio < ANIO_MIN_SALZILLO or anio > ANIO_MAX_SALZILLO:
            continue
        img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpe?g", re.I))
        if solo_digitalizados and not img:
            continue
        m_sig = re.search(r"\b(NOT,\d+[^\s|;]*|HACIENDA,\d+[^\s|;]*|CAJ,\d+[^\s|;]*|LEG,\d+[^\s|;]*|PLANERO,[^\s|;]+|[A-Z]{2,8},\d+[^\s|;]*)", txt)
        sig = m_sig.group(1) if m_sig else re.sub(r"\W+", "_", txt[:36])
        det_url = _extraer_enlace_detalle_tr(tr)
        m_id = re.search(r"[?&]id=(\d+)", det_url)
        sufijo_unico = m_id.group(1) if m_id else hashlib.md5(txt.encode("utf-8")).hexdigest()[:8]
        out.append({
            "clave_doc": f"CARM:{sig}:{anio}:{sufijo_unico}",
            "anio": anio,
            "signatura": sig,
            "grafia": grafia,
            "titulo_catalogo": txt,
            "url_fuente": det_url or f"https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo?campo_busqueda={quote(grafia)}",
            "img_url": img["src"].strip() if img else "",
        })
    return out


def ampliar_indice_exhaustivo(s, inicio: float):
    rows_ind = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!A2:H").execute().get("values", [])
    claves_ya = {str(r[0]).strip() for r in rows_ind if r and r[0]}
    sig_anio_ya = {(str(r[1]).strip(), _norm_sig(r[2])) for r in rows_ind if r and len(r) >= 3}
    busc = descubrir_buscador_carm(s)
    nuevos = []

    f_ci, idx_ci_s, pag_s, done_ci = leer_cursor_kv("INDICE_SALZILLO_V52", "0")
    if done_ci == "COMPLETADO":
        return

    idx_c = int(idx_ci_s) if str(idx_ci_s).isdigit() else 0
    pag = int(pag_s) if str(pag_s).isdigit() else 1

    while idx_c < len(CONSULTAS_SALZILLO_CARM) and (time.time() - inicio) < 150:
        query_carm, etq = CONSULTAS_SALZILLO_CARM[idx_c]
        while pag <= 30 and (time.time() - inicio) < 150:
            params = {
                "campo_busqueda": query_carm,
                busc["radio_key"]: busc["radio_img_val"],
                "idses": "0",
                "pagina": str(pag),
                busc["docs_key"]: "100",
            }
            if busc["desde_key"]:
                params[busc["desde_key"]] = str(ANIO_MIN_SALZILLO)
            if busc["hasta_key"]:
                params[busc["hasta_key"]] = str(ANIO_MAX_SALZILLO)

            try:
                r = s.get(busc["url"], params=params, timeout=18)
                if r.status_code != 200:
                    break
                filas_tr = BeautifulSoup(r.text, "html.parser").find_all("tr")
                lote = _parsear_filas_carm(r.text, etq, solo_digitalizados=True)
                for d in lote:
                    k_sa = (str(d["anio"]), _norm_sig(d["signatura"]))
                    if d["clave_doc"] not in claves_ya and k_sa not in sig_anio_ya:
                        claves_ya.add(d["clave_doc"])
                        sig_anio_ya.add(k_sa)
                        nuevos.append(d)
                print(f"   [Índice CARM] {etq} pág {pag} -> {len(lote)} válidos ({len(filas_tr)} filas)")
                if len(filas_tr) < 15:
                    break
                pag += 1
            except Exception:
                break
        if (time.time() - inicio) >= 150:
            guardar_cursor_kv("INDICE_SALZILLO_V52", f_ci, str(idx_c), str(pag), "EN_CURSO")
            break
        idx_c += 1
        pag = 1
    else:
        guardar_cursor_kv("INDICE_SALZILLO_V52", f_ci, str(idx_c), "1", "COMPLETADO" if idx_c >= len(CONSULTAS_SALZILLO_CARM) else "EN_CURSO")

    if nuevos:
        nuevos.sort(key=lambda x: (x["anio"], x["signatura"]))
        vals = [[d["clave_doc"], d["anio"], d["signatura"], d["grafia"], d["titulo_catalogo"], d["url_fuente"], d["img_url"], "PENDIENTE"] for d in nuevos]
        for i in range(0, len(vals), 50):
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!A:H", valueInputOption="USER_ENTERED", body={"values": vals[i:i+50]}).execute()
        print(f"   ✓ Añadidos {len(nuevos)} documentos reales digitalizados (1698–1835) al índice.")


# --- 6. FASE 0: PLANOS CARM + ENSENADA ---
def construir_callejero_y_planos_fase0(s, callejero: list[dict]):
    ya_planos = {
        str(r[0]).strip()
        for r in sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_PLANOS}'!A2:A").execute().get("values", [])
        if r and r[0]
    }
    if len(ya_planos) >= 4:
        return

    print("-> [FASE 0 CARTOGRÁFICA] Buscando planos reales de Murcia y Catastro de Ensenada (1756)...")
    consultas_planos = [
        ("ref_id: PLANERO*", "PLANERO"),
        ("ref_id: HACIENDA,3845*", "HACIENDA3845"),
        ("(alcance_con: Ensenada) AND (alcance_con: Murcia)", "ENSENADA"),
    ]
    for q, tipo_q in consultas_planos:
        if len(ya_planos) >= 5:
            break
        try:
            r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params={"campo_busqueda": q, "filtro_radio": "con_imagenes", "idses": "0", "pagina": "1", "num_docs_pagina": "25"}, timeout=15)
            trs = BeautifulSoup(r.text, "html.parser").find_all("tr") if r.status_code == 200 else []
            if r.status_code != 200:
                continue
            for tr in trs:
                if len(ya_planos) >= 5:
                    break
                celdas = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all("td") if td.get_text(strip=True)]
                if not celdas:
                    continue
                txt = " | ".join(celdas)[:450]
                t_low = _limpiar(txt)
                if _es_texto_basura_catalogo(txt):
                    continue
                m_sig = re.search(r"\b(PLANERO,[^\s|;]+|HACIENDA,\d+[^\s|;]*|[A-Z]{2,8},\d+[^\s|;]*)", txt)
                sig = m_sig.group(1) if m_sig else txt[:32]
                if sig in ya_planos or sig.startswith("JTA,"):
                    continue
                if tipo_q == "PLANERO" and ("murcia" not in t_low or not sig.startswith("PLANERO")):
                    continue
                if tipo_q == "HACIENDA3845" and not sig.startswith("HACIENDA"):
                    continue
                img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpe?g", re.I))
                doc_pl = {"signatura": sig, "grafia": tipo_q, "anio": "", "url_fuente": _extraer_enlace_detalle_tr(tr), "img_url": img["src"].strip() if img else ""}
                cont, ext, mime, imgs_pl, url_res, _ = descargar_documento_completo_carm(s, doc_pl)
                if not cont:
                    continue
                sig_seg = re.sub(r"[^A-Za-z0-9_-]", "_", sig)
                drive_u = subir_a_drive(cont, f"PLANO_MURCIA_{sig_seg}.{ext}", mime, imgs_raw=imgs_pl)
                toponimos_nuevos = []
                if imgs_pl:
                    p_plano = "Extrae SOLO nombres literales de calles, plazas, colaciones/parroquias o pagos de huerta de Murcia visibles en este documento/plano. Devuelve JSON: {\"toponimos\": [\"...\"]}"
                    res_p = _llamar_ia_json(p_plano, imgs_pl[:2])
                    if res_p and isinstance(res_p.get("toponimos"), list):
                        toponimos_nuevos = [str(t).strip() for t in res_p["toponimos"] if str(t).strip()][:18]
                        existentes_c = {_limpiar(c["toponimo"]) for c in callejero}
                        for top in toponimos_nuevos:
                            if _limpiar(top) not in existentes_c and len(top) >= 5:
                                lat, lon = _geocodificar_cartociudad_ign(top)
                                if not (lat and lon):
                                    lat, lon = _geocodificar_osm(top)
                                if lat and lon:
                                    sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_CALLEJERO}'!A:H", valueInputOption="RAW", body={"values": [[top, "CALLE", "Murcia", top, lat, lon, f"Plano/Catastro CARM {sig}", "Extraído de cartografía histórica"]]}).execute()
                                    callejero.append({"toponimo": top, "tipo": "CALLE", "parroquia": "Murcia", "actual": top, "lat": lat, "lon": lon, "notas": ""})
                                    existentes_c.add(_limpiar(top))
                m_y = re.search(r"\b(17\d{2}|18\d{2}|19\d{2})\b", txt)
                sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_PLANOS}'!A:G", valueInputOption="USER_ENTERED", body={"values": [[sig, txt[:220], m_y.group(1) if m_y else "s. XVIII-XIX", url_res or doc_pl["url_fuente"], drive_u, ", ".join(toponimos_nuevos) or "Plano archivado", datetime.now().strftime("%Y-%m-%d %H:%M")]]}).execute()
                ya_planos.add(sig)
                print(f"   ✓ Plano/Catastro guardado: {sig} ({len(toponimos_nuevos)} topónimos geocodificados)")
        except Exception as e:
            print(f"   [Fase 0 ERROR] {e}")


# --- 7. PALEOGRAFÍA RÁPIDA EN LOTES DE 4 + KRAKEN SOLO DE RESPALDO ---
def _preparar_img_vlm(img_bytes: bytes, max_lado: int = 1500, calidad: int = 82) -> bytes:
    try:
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        if max(im.size) > max_lado:
            im.thumbnail((max_lado, max_lado), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=calidad, optimize=True)
        return buf.getvalue()
    except Exception:
        return img_bytes


def _pagina_parece_en_blanco(img_bytes: bytes) -> bool:
    try:
        gray = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return False
        h, w = gray.shape
        centro = gray[int(h * 0.12):int(h * 0.88), int(w * 0.12):int(w * 0.88)]
        edges = cv2.Canny(cv2.GaussianBlur(centro, (5, 5), 0), 50, 140)
        return (float(np.count_nonzero(edges)) / max(1, edges.size)) < 0.0025
    except Exception:
        return False


def _encontrar_modelo_kraken() -> str:
    if not os.path.isdir(MODELS_HTR_DIR):
        return ""
    for pat in ("**/ticha*.safetensors", "**/ticha*.mlmodel", "**/*.safetensors", "**/*.mlmodel"):
        hits = glob.glob(os.path.join(MODELS_HTR_DIR, pat), recursive=True)
        if hits:
            return hits[0]
    return ""


def dividir_si_doble_folio(img_bytes: bytes) -> list[tuple[str, bytes]]:
    try:
        img = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return [("folio único", img_bytes)]
        h, w = img.shape[:2]
        if w > int(h * 1.18):
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            col_means = np.mean(gray[int(h * 0.15):int(h * 0.85), :], axis=0)
            c_ini, c_fin = int(w * 0.42), int(w * 0.58)
            franja = col_means[c_ini:c_fin]
            x_min_local = int(np.argmin(franja))
            x_lomo = c_ini + x_min_local
            brillo_lados = float(np.median(col_means[int(w * 0.2):int(w * 0.35)]) + np.median(col_means[int(w * 0.65):int(w * 0.8)])) / 2.0
            if float(franja[x_min_local]) < (brillo_lados * 0.86) or w > int(h * 1.38):
                c_izq = min(w, x_lomo + int(w * 0.025))
                c_der = max(0, x_lomo - int(w * 0.025))
                ok1, e1 = cv2.imencode(".jpg", img[:, :c_izq], [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                ok2, e2 = cv2.imencode(".jpg", img[:, c_der:], [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                if ok1 and ok2:
                    return [("mitad izquierda", e1.tobytes()), ("mitad derecha", e2.tobytes())]
    except Exception:
        pass
    return [("folio único", img_bytes)]


def mejorar_imagen_paleografica(img_bytes: bytes) -> bytes:
    try:
        img = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return img_bytes
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        fondo = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (35, 35)))
        norm = cv2.divide(gray, fondo, scale=255)
        mejorada = cv2.createCLAHE(clipLimit=2.3, tileGridSize=(8, 8)).apply(norm)
        ok, enc = cv2.imencode(".jpg", mejorada, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        return enc.tobytes() if ok else img_bytes
    except Exception:
        return img_bytes


def ejecutar_kraken_htr(img_mejorada_bytes: bytes) -> str:
    modelo_htr = _encontrar_modelo_kraken()
    if not modelo_htr:
        return ""
    tmp_dir = tempfile.mkdtemp(prefix="htr_")
    in_path, out_path = os.path.join(tmp_dir, "page.jpg"), os.path.join(tmp_dir, "page.txt")
    try:
        with open(in_path, "wb") as f:
            f.write(img_mejorada_bytes)
        for cmd in (
            ["kraken", "-d", "cpu", "-i", in_path, out_path, "segment", "-bl", "ocr", "-m", modelo_htr],
            ["kraken", "-i", in_path, out_path, "segment", "-bl", "ocr", "-m", modelo_htr],
        ):
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=65)
                if res.returncode == 0 and os.path.exists(out_path):
                    with open(out_path, "r", encoding="utf-8", errors="ignore") as fout:
                        txt = fout.read().strip()
                        if txt:
                            return txt[:4800]
            except Exception:
                continue
    finally:
        for p in (in_path, out_path):
            try:
                if os.path.exists(p): os.remove(p)
            except Exception: pass
        try: os.rmdir(tmp_dir)
        except Exception: pass
    return ""


def _llamar_openai_compat(prov: str, url: str, token: str, modelos: list[str], prompt: str, imgs_comp: list[bytes], json_mode: bool = False, extra_params: dict = None) -> str:
    if not token or prov in _PROVS_AGOTADOS:
        return ""
    for mod in modelos:
        try:
            content = [{"type": "text", "text": prompt}]
            if imgs_comp:
                for b in imgs_comp[:3]:
                    content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode("utf-8")}})
            payload = {"model": mod, "messages": [{"role": "user", "content": content}], "temperature": 0.0, "max_tokens": 3000}
            if extra_params:
                payload.update(extra_params)
            if json_mode and prov in ("Groq", "SambaNova", "Mistral"):
                payload["response_format"] = {"type": "json_object"}
            r = cffi_requests.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=payload,
                timeout=42,
            )
            if r.status_code == 200:
                txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if txt:
                    return txt
            else:
                print(f"   [{prov} {mod} HTTP {r.status_code}] {r.text[:140]}")
                if r.status_code in (401, 402, 403, 429):
                    _PROVS_AGOTADOS.add(prov)
                    break
        except Exception as e:
            print(f"   [{prov} {mod} ERROR] {type(e).__name__}: {str(e)[:120]}")
    return ""


def _llamar_ia_texto_o_vision(prompt: str, partes_binarias: list[bytes], json_mode: bool = False, preferir_groq: bool = False) -> str:
    imgs_comp = [_preparar_img_vlm(b) for b in (partes_binarias or [])[:4]]
    es_vis = bool(imgs_comp)
    etq = "VIS" if es_vis else "TXT"

    if preferir_groq and GROQ_API_KEY:
        m_g = ["qwen/qwen3.8-27b"] if es_vis else ["openai/gpt-oss-120b"]
        ex_g = {"reasoning_effort": "none"} if es_vis else None
        out = _llamar_openai_compat(f"Groq_{etq}", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, m_g, prompt, imgs_comp, json_mode, ex_g)
        if out:
            return out

    for mod in MODELOS_GEMINI:
        for idx_k, k in enumerate(GEMINI_KEYS):
            if (idx_k, mod) in _GEMINI_AGOTADOS:
                continue
            client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=45_000))
            try:
                parts = [types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in imgs_comp] + [prompt]
                cfg = types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0) if json_mode else types.GenerateContentConfig(temperature=0.0)
                r = client.models.generate_content(model=mod, contents=parts, config=cfg)
                if r.text and r.text.strip():
                    time.sleep(1.0)
                    return r.text.strip()
            except Exception as e:
                err = str(e)
                print(f"   [Gemini {mod} k{idx_k+1}] {err[:140]}")
                if any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                    _GEMINI_AGOTADOS.add((idx_k, mod))
                elif any(c in err for c in ("403", "API_KEY_INVALID")):
                    for m_all in MODELOS_GEMINI:
                        _GEMINI_AGOTADOS.add((idx_k, m_all))

    cascada = []
    if not preferir_groq and GROQ_API_KEY:
        cascada.append((f"Groq_{etq}", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, ["qwen/qwen3.8-27b"] if es_vis else ["openai/gpt-oss-120b"], {"reasoning_effort": "none"} if es_vis else None))
    if SAMBANOVA_API_KEY:
        cascada.append(("SambaNova", "https://api.sambanova.ai/v1/chat/completions", SAMBANOVA_API_KEY, ["gemma-4-31B-it", "MiniMax-M3.1-Flash"] if es_vis else ["gpt-oss-120b", "gemma-4-31B-it"], None))
    if MISTRAL_API_KEY:
        cascada.append(("Mistral", "https://api.mistral.ai/v1/chat/completions", MISTRAL_API_KEY, ["mistral-small-latest", "ministral-14b-2512"] if es_vis else ["mistral-small-latest", "mistral-large-latest"], None))
    if NVIDIA_API_KEY:
        cascada.append(("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", NVIDIA_API_KEY, ["nvidia/nemotron-3.5-super-vl-120b-a12b", "deepseek-ai/deepseek-v4.1-flash"] if es_vis else ["meta/llama-3.3-70b-instruct", "deepseek-ai/deepseek-v4.1-flash"], None))
    if COHERE_API_KEY:
        cascada.append(("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", COHERE_API_KEY, ["command-a-vision-07-2025", "aya-vision-32b"] if es_vis else ["command-a-03-2025"], None))
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        cf_url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1/chat/completions"
        cascada.append(("Cloudflare", cf_url, CF_API_TOKEN, ["@cf/google/gemma-4-26b-a4b-it", "@cf/qwen/qwen3.8-27b", "@cf/meta/llama-3.2-11b-vision-instruct"] if es_vis else ["@cf/openai/gpt-oss-120b", "@cf/google/gemma-4-26b-a4b-it"], None))
    if OPENROUTER_API_KEY:
        cascada.append(("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, ["google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-super-vl:free", "openrouter/free"] if es_vis else ["openrouter/free"], None))

    for prov, url, tok, mods, ex in cascada:
        out = _llamar_openai_compat(prov, url, tok, mods, prompt, imgs_comp, json_mode, ex)
        if out:
            time.sleep(0.6)
            return out
    return ""


def _llamar_ia_json(prompt: str, partes_binarias: list, preferir_groq: bool = False) -> dict | None:
    return _extraer_json(_llamar_ia_texto_o_vision(prompt, partes_binarias, json_mode=True, preferir_groq=preferir_groq))


def filtro_previo_pagina1(doc: dict, primera_img: bytes) -> tuple[bool, str, bool]:
    p = f"""Inspecciona únicamente esta primera imagen del registro CARM ({doc['signatura']}, año catálogo {doc['anio']}).
Responde "aceptar": false si ocurre CUALQUIERA de estas cosas:
1) Es un impreso moderno de los siglos XIX-XXI (ej. ficha mecanografiada de 1940, juzgado, tribunal, sentencia, boletín oficial, manual de ayuda de buscador).
2) Es un mero índice alfabético de nombres/escribanos de todo un año sin escritura desarrollada sobre Salzillo.
3) NO es un documento de la época 1698-1835 ni trata de la familia Salzillo / Juana Vallejos / Catastro Ensenada / obras de Salzillo.
SOLO JSON: {{"aceptar": true/false, "motivo": "..."}}"""
    d = _llamar_ia_json(p, [primera_img, mejorar_imagen_paleografica(primera_img)])
    if d is None:
        return True, "SIN_IA", False
    if d.get("aceptar") is False:
        return False, str(d.get("motivo") or "descartado en filtro previo"), True
    return True, "OK", True


def descifrar_todas_las_paginas(doc: dict, imgs_raw: list[bytes], inicio: float, es_salz_en_titulo: bool) -> tuple[str, list[bytes], bool]:
    if not imgs_raw:
        return "", [], False

    sub_folios_validos = []
    imgs_muestra = []
    for idx, img_pagina in enumerate(imgs_raw, start=1):
        if (time.time() - inicio) > (MAX_SEGUNDOS_TURNO - 60):
            break
        for etq_sub, img_orig in dividir_si_doble_folio(img_pagina):
            if _pagina_parece_en_blanco(img_orig):
                print(f"   -> Folio {idx}/{len(imgs_raw)} ({etq_sub}): en blanco/guarda, omitido.")
                continue
            img_clahe = mejorar_imagen_paleografica(img_orig)
            if len(imgs_muestra) < 4:
                imgs_muestra.extend([img_orig, img_clahe])
            sub_folios_validos.append({
                "etiqueta": f"FOLIO {idx}/{len(imgs_raw)} ({etq_sub})",
                "img_clahe": img_clahe,
            })

    if not sub_folios_validos:
        return "", imgs_muestra, False

    transcripciones = []
    for start_i in range(0, len(sub_folios_validos), BATCH_PAGINAS_IA):
        if (time.time() - inicio) > (MAX_SEGUNDOS_TURNO - 45):
            print("   ⏱️ Límite de tiempo del turno alcanzado; consolidando folios leídos.")
            break
        lote = sub_folios_validos[start_i:start_i + BATCH_PAGINAS_IA]
        imgs_lote = [it["img_clahe"] for it in lote]
        etqs = ", ".join(it["etiqueta"] for it in lote)

        prompt_lote = f"""Eres paleógrafo experto en escritura notarial castellana del siglo XVIII (Murcia).
Se adjuntan {len(lote)} imágenes contrastadas (CLAHE) en orden: {etqs} — Signatura: {doc['signatura']}, Año: {doc['anio']}.
{GLOSARIO_NOTARIAL_XVIII}

INSTRUCCIONES:
- Transcribe fielmente CADA imagen adjunta en orden con su título (ej. === FOLIO X ===).
- Lee nombres, calles/pagos, linderos, precios en reales/maravedíes, fechas y firmas. PROHIBIDO inventar; usa [ilegible] si es borroso."""

        lectura = _llamar_ia_texto_o_vision(prompt_lote, imgs_lote, json_mode=False)

        if not lectura or len(lectura) < 220:
            print(f"   -> Vision escasa en [{etqs}]; activando respaldo Kraken HTR...")
            htr_lote = []
            for it in lote:
                if (time.time() - inicio) > (MAX_SEGUNDOS_TURNO - 35):
                    break
                h_txt = ejecutar_kraken_htr(it["img_clahe"])
                htr_lote.append(f"=== {it['etiqueta']} (Kraken HTR) ===\n{h_txt or '[Sin lectura]'}")
            lectura = "\n\n".join(htr_lote)

        transcripciones.append(lectura)
        print(f"   -> Lote [{etqs}] descifrado ({len(lectura)} chars).")

        if start_i == 0 and not es_salz_en_titulo and len(sub_folios_validos) > 6:
            l1_low = _limpiar(lectura)
            if not any(w in l1_low for w in ("salz", "zarz", "sarc", "salc", "vallej", "ensenada", "escult")):
                print("   ✗ Corte temprano: los folios 1-4 no mencionan a Salzillo ni a su familia.")
                return "\n\n".join(transcripciones), imgs_muestra, True

    return "\n\n".join(transcripciones), imgs_muestra, False


def _recortar_transcripcion_conservando_extremos(texto: str, max_chars: int = 34000) -> str:
    if len(texto) <= max_chars:
        return texto
    mitad = max_chars // 2 - 200
    return texto[:mitad] + "\n\n[... FOLIOS INTERMEDIOS RESUMIDOS ...]\n\n" + texto[-mitad:]


def buscar_corroboracion_academica(s, anio: int) -> str:
    hallazgos = []
    try:
        r = s.get("https://digitum.um.es/digitum_server/api/discover/search/objects", params={"query": f"Salzillo {anio}", "size": "3"}, headers={"Accept": "application/json"}, timeout=10)
        if r.status_code == 200 and "json" in r.headers.get("content-type", "").lower():
            for obj in r.json().get("_embedded", {}).get("searchResult", {}).get("_embedded", {}).get("objects", []):
                nom = obj.get("_embedded", {}).get("indexableObject", {}).get("name", "")
                if nom:
                    hallazgos.append(f"DIGITUM: {nom}")
    except Exception:
        pass
    for rev in ("imafronte", "rmu"):
        try:
            r2 = s.get(f"https://revistas.um.es/{rev}/search/search", params={"query": f"Salzillo {anio}"}, timeout=8)
            if r2.status_code == 200:
                for a in BeautifulSoup(r2.text, "html.parser").find_all("a", href=re.compile(r"/article/view/\d+", re.I))[:2]:
                    t = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
                    if t:
                        hallazgos.append(f"UM/{rev}: {t}")
        except Exception:
            pass
    try:
        r3 = s.get("https://hispana.mcu.es/es/sru/sru.do", params={"version": "1.1", "operation": "searchRetrieve", "query": f'"Salzillo" AND "Murcia" AND "{anio}"', "maximumRecords": 3}, timeout=10)
        if r3.status_code == 200:
            for tit in re.findall(r"<dc:title>([^<]+)</dc:title>", r3.text)[:2]:
                hallazgos.append(f"Hispana: {tit}")
    except Exception:
        pass
    return "\n".join(hallazgos)[:750]


def analizar_y_verificar_documento(doc: dict, transcripcion_completa: str, imgs_muestra: list[bytes], total_paginas: int, corr_academica: str) -> dict | None:
    trans_eval = _recortar_transcripcion_conservando_extremos(transcripcion_completa, 34000)
    bloque_corr = f"Referencias académicas:\n{corr_academica}" if corr_academica else ""
    prompt_p1 = f"""Eres paleógrafo e historiador del s. XVIII de Murcia. Extrae datos estructurados con RIGOR DE MUSEO (cero invención):
Signatura: {doc['signatura']} | Año: {doc['anio']} | Páginas leídas: {total_paginas}
Ficha catálogo CARM: {doc['titulo_catalogo']}
{bloque_corr}
{GLOSARIO_NOTARIAL_XVIII}

TRANSCRIPCIÓN PALEOGÁFICA COMPLETA (inicio y fin preservados):
{trans_eval}

REGLAS: PROHIBIDO inventar cifras, calles o nombres que no aparezcan en los folios transcritos. Si un dato no se lee claro escribe [ilegible].
Si el documento es moderno (>1835) o ajeno a Nicolás/Francisco Salzillo o Juana Vallejos, pon "es_familia_salzillo": false.
Devuelve SOLO JSON:
{{
  "es_familia_salzillo": true,
  "fecha_exacta": "DD/MM/AAAA o AAAA",
  "escribano_notario": "...",
  "protagonista": "Nicolás Salzillo | Francisco Salzillo | Juana Vallejos | Herederos | Otro",
  "categoria": "COMPRAVENTA_CASA | COMPRAVENTA_HUERTO_MORERALES | ARRENDAMIENTO | CENSO | TESTAMENTO | PARTICION_HERENCIA | CONTRATO_ESCULTURA | SUMINISTRO_SEDA | DEUDA_PODER | VECINDARIO_CATASTRO | OTRO",
  "grado_verificacion": "VERIFICADO_CATALOGO_Y_FACSIMIL | PALEOGRAFIA_PARCIAL_REVISAR",
  "transcripcion_fiel": "Síntesis fiel y detallada de todos los folios...",
  "citas_literales": "«...»",
  "propiedades": [{{"comprador_vendedor":"","tipo_bien":"CASA|HUERTO_MORERALES|SEDA_GUSANOS|CENSO|HERENCIA","ubicacion_literal":"","parroquia_partido":"","linderos":"","linderos_estructurados":{{"levante":"","poniente":"","mediodia":"","norte":"","acequia_riego":"","hito_cercano":""}},"extension_tahullas":"-","importe_literal":"[ilegible]","importe_reales_num":0,"observaciones":""}}],
  "obras_escultoricas": [{{"autor":"Francisco Salzillo","obra":"","comitente":"","lugar":"Murcia","importe_literal":"[ilegible]","importe_reales_num":0,"plazos_condiciones":""}}]
}}"""

    d1 = _llamar_ia_json(prompt_p1, imgs_muestra[:2], preferir_groq=False)
    if not d1 or not d1.get("es_familia_salzillo"):
        return d1

    prompt_v2 = f"""Verificador Supremo Anti-Invención. Coteja este JSON contra la transcripción paleográfica:
FICHA CARM: {doc['titulo_catalogo']} | Año: {doc['anio']}
TRANSCRIPCIÓN: {trans_eval[:14000]}
JSON: {json.dumps(d1, ensure_ascii=False)[:4500]}
Si una cifra, calle o nombre no aparece en el texto, pon [ilegible] y 0 en importe_reales_num. Devuelve el JSON validado."""
    d2 = _llamar_ia_json(prompt_v2, [], preferir_groq=True)
    return d2 if (d2 and "es_familia_salzillo" in d2) else d1


# --- 8. MODO PURGAR_Y_REPARAR ---
def ejecutar_purga_total_basura(sheet_ids: dict):
    print("-> [MODO PURGAR_Y_REPARAR] Auditando documentos, planos, duplicados y archivos huérfanos en Drive...")
    deduplicar_registros_repetidos(sheet_ids)

    rows_d = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_DOCS}'!A2:N").execute().get("values", [])
    rows_i = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!A2:H").execute().get("values", [])
    rows_pl = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_PLANOS}'!A2:G").execute().get("values", [])

    claves_purgar, borrados_drive, urls_validas = set(), 0, set()

    for r in rows_d:
        if not r or not r[0]:
            continue
        clave = str(r[0]).strip()
        anio = int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else 0
        tit = str(r[7] if len(r) > 7 else "")
        trans = str(r[8] if len(r) > 8 else "")
        url_drive = str(r[11] if len(r) > 11 else "").strip()

        es_basura, motivo = False, ""
        if _es_texto_basura_catalogo(f"{tit} {trans[:900]}") or anio < ANIO_MIN_SALZILLO or anio > ANIO_MAX_SALZILLO:
            es_basura, motivo = True, "fuera de época o serie moderna"
        elif any(sig in _limpiar(trans) for sig in FIRMAS_PDF_AYUDA):
            es_basura, motivo = True, "texto PDF Ayuda CARM"
        elif url_drive:
            b = descargar_pdf_desde_drive_url(url_drive)
            if b and _es_pdf_basura(b):
                es_basura, motivo = True, "PDF Ayuda CARM en Drive"

        if es_basura:
            print(f"   🗑️ Purgando Doc {clave} ({motivo})...")
            claves_purgar.add(clave)
            if url_drive and eliminar_archivo_drive(url_drive):
                borrados_drive += 1
            eliminar_registros_previos_doc(sheet_ids, clave, r[3] if len(r) > 3 else "", anio, url_drive)
        elif url_drive:
            urls_validas.add(url_drive)

    idx_borrar_pl = []
    for i, r in enumerate(rows_pl):
        if not r or not r[0]:
            continue
        sig = str(r[0]).strip()
        tit = str(r[1] if len(r) > 1 else "")
        u_dr = str(r[4] if len(r) > 4 else "").strip()
        if sig.startswith(SERIES_MODERNAS_EXCLUIDAS) or _es_texto_basura_catalogo(tit):
            print(f"   🗑️ Purgando Plano falso {sig}...")
            idx_borrar_pl.append(i + 1)
            if u_dr and eliminar_archivo_drive(u_dr):
                borrados_drive += 1
        elif u_dr:
            urls_validas.add(u_dr)
    if idx_borrar_pl:
        _borrar_filas_sheet(sheet_ids[TAB_PLANOS], idx_borrar_pl)

    ids_validos = set()
    for u in urls_validas:
        m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", u) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", u)
        if m:
            ids_validos.add(m.group(1))
    for r in rows_d:
        if r and str(r[0]).strip() not in claves_purgar and len(r) > 8:
            for fid_txt in re.findall(r"/d/([a-zA-Z0-9_-]{15,})", str(r[8])):
                ids_validos.add(fid_txt)

    archivos_dr = listar_archivos_salzillo_drive()
    huerfanos_borrados = 0
    for af in archivos_dr:
        fid = str(af.get("id") or "")
        nom = str(af.get("name") or "")
        if not fid or fid in ids_validos:
            continue
        print(f"   🗑️ Borrando archivo huérfano/basura en Drive: {nom}")
        if eliminar_archivo_drive(fid):
            borrados_drive += 1
            huerfanos_borrados += 1

    idx_borrar_ind, updates_ind = [], []
    vistos_ind_sa = set()
    for i, r in enumerate(rows_i):
        if not r or not r[0]:
            continue
        clave = str(r[0]).strip()
        anio_s = str(r[1] if len(r) > 1 else "").strip()
        sig_s = _norm_sig(r[2] if len(r) > 2 else "")
        tit = str(r[4] if len(r) > 4 else "")
        est = str(r[7] if len(r) > 7 else "").upper()
        k_sa = (anio_s, sig_s)

        if _es_texto_basura_catalogo(tit) or est in ("DESCARTADO_AJENO", "DUPLICADO"):
            idx_borrar_ind.append(i + 1)
        elif k_sa in vistos_ind_sa:
            idx_borrar_ind.append(i + 1)
        else:
            vistos_ind_sa.add(k_sa)
            if clave in claves_purgar or est in ("SOLO_CATALOGO_SIN_IMAGEN", "SIN_IMAGEN_CARM", "ERROR_IA_REINTENTAR"):
                updates_ind.append({"range": f"'{TAB_INDICE}'!H{i + 2}", "values": [["PENDIENTE"]]})

    if idx_borrar_ind:
        _borrar_filas_sheet(sheet_ids[TAB_INDICE], idx_borrar_ind)
    if updates_ind:
        sheets_svc.spreadsheets().values().batchUpdate(spreadsheetId=SHEET_ID, body={"valueInputOption": "USER_ENTERED", "data": updates_ind}).execute()

    for ck in ("INDICE_SALZILLO_V52", "INDICE_SALZILLO_V5", "INDICE_CON_IMAGENES", "INDICE_GRAFIAS", "BARRIDO_ANUAL"):
        fc, _, _, _ = leer_cursor_kv(ck)
        if fc:
            guardar_cursor_kv(ck, fc, "0", "1", "PENDIENTE")

    print(
        f"✓ Purga completada: {len(claves_purgar)} docs + {len(idx_borrar_pl)} planos falsos eliminados | "
        f"{borrados_drive} archivos borrados en Drive ({huerfanos_borrados} huérfanos) | "
        f"{len(idx_borrar_ind)} falsos/duplicados quitados del Índice | {len(updates_ind)} reseteados a PENDIENTE."
    )


# --- 9. ORQUESTADOR PRINCIPAL ---
def _leer_indice_dict() -> list[dict]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!A2:H").execute().get("values", [])
    lista = []
    for idx, r in enumerate(rows):
        if not r or not r[0]:
            continue
        lista.append({
            "fila": idx + 2, "clave_doc": r[0],
            "anio": int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else 9999,
            "signatura": r[2] if len(r) > 2 else "", "grafia": r[3] if len(r) > 3 else "",
            "titulo_catalogo": r[4] if len(r) > 4 else "", "url_fuente": r[5] if len(r) > 5 else "",
            "img_url": r[6] if len(r) > 6 else "", "estado": r[7] if len(r) > 7 else "PENDIENTE",
        })
    return lista


def _leer_docs_estado_maps() -> tuple[dict, set]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_DOCS}'!A2:N").execute().get("values", [])
    por_clave, por_sig_anio_con_drive = {}, set()
    for r in rows:
        if not r or not r[0]:
            continue
        clave = str(r[0]).strip()
        anio_s = str(r[1] if len(r) > 1 else "").strip()
        sig_n = _norm_sig(r[3] if len(r) > 3 else "")
        trans = str(r[8] if len(r) > 8 else "")
        drive_u = str(r[11] if len(r) > 11 else "").strip()
        por_clave[clave] = {"completo_v5": ("[v5." in trans and bool(drive_u)), "drive_url": drive_u}
        if anio_s and sig_n and drive_u:
            por_sig_anio_con_drive.add((anio_s, sig_n))
    return por_clave, por_sig_anio_con_drive


def main():
    inicio = time.time()
    print("==========================================================")
    print("  BOT INVESTIGADOR SALZILLO v5.7 (SIN DUPLICADOS + DRIVE <=3.5MB)")
    print(f"  Modo: {MODO_EJECUCION} | Modelo HTR respaldo: {_encontrar_modelo_kraken() or 'Solo Vision'}")
    print(
        f"  IAs activas -> Gemini:{len(GEMINI_KEYS)} | Groq:{bool(GROQ_API_KEY)} | "
        f"SambaNova:{bool(SAMBANOVA_API_KEY)} | Mistral:{bool(MISTRAL_API_KEY)} | "
        f"NVIDIA:{bool(NVIDIA_API_KEY)} | Cohere:{bool(COHERE_API_KEY)} | "
        f"Cloudflare:{bool(CF_API_TOKEN)} | OpenRouter:{bool(OPENROUTER_API_KEY)}"
    )
    print("==========================================================")

    sheet_ids = asegurar_hojas_salzillo()
    callejero = cargar_callejero_mapa()
    s = cffi_requests.Session(impersonate="chrome")
    sb_ctx = {
        "dividir_si_doble_folio": dividir_si_doble_folio,
        "pagina_parece_en_blanco": _pagina_parece_en_blanco,
        "mejorar_imagen_paleografica": mejorar_imagen_paleografica,
        "ejecutar_kraken_htr": ejecutar_kraken_htr,
        "llamar_ia_texto_o_vision": _llamar_ia_texto_o_vision,
        "llamar_ia_json": _llamar_ia_json,
        "emparejar_con_callejero": emparejar_con_callejero,
        "obtener_parcela_catastro_wfs": obtener_parcela_catastro_wfs,
        "geocodificar_ign": _geocodificar_cartociudad_ign,
        "glosario": GLOSARIO_NOTARIAL_XVIII,
        "max_seg": MAX_SEGUNDOS_TURNO,
    }

    if MODO_EJECUCION == "purgar_y_reparar":
        ejecutar_purga_total_basura(sheet_ids)
        construir_callejero_y_planos_fase0(s, callejero)
        ampliar_indice_exhaustivo(s, inicio)
        return

    if MODO_EJECUCION == "construir_callejero":
        construir_callejero_y_planos_fase0(s, callejero)
        return

    # Limpieza instantánea de duplicados de turnos previos
    deduplicar_registros_repetidos(sheet_ids)

    construir_callejero_y_planos_fase0(s, callejero)
    if MODO_EJECUCION not in ("solo_reprocesar_incompletos", "reanalizar_drive"):
        ampliar_indice_exhaustivo(s, inicio)

    indice = _leer_indice_dict()
    docs_por_clave, docs_sig_anio_ok = _leer_docs_estado_maps()

    incompletos_previos = []
    for d in indice:
        if not (ANIO_MIN_SALZILLO <= d["anio"] <= ANIO_MAX_SALZILLO) or _es_texto_basura_catalogo(d["titulo_catalogo"]):
            continue
        if d["estado"] == "GUARDADO":
            info_d = docs_por_clave.get(d["clave_doc"])
            k_sa = (str(d["anio"]), _norm_sig(d["signatura"]))
            # Si falta URL_Drive o falta v5 (y no hay otro duplicado ya guardado con Drive), reprocesar
            if MODO_EJECUCION in ("forzar_todos_guardados", "reanalizar_drive") or (not info_d and k_sa not in docs_sig_anio_ok) or (info_d and not info_d["completo_v5"]):
                d["_es_reproceso"] = True
                d["_drive_url_prev"] = (info_d or {}).get("drive_url", "")
                incompletos_previos.append(d)

    nuevos_pendientes = [
        dict(d, _es_reproceso=False, _drive_url_prev="")
        for d in indice
        if d["estado"] in ("PENDIENTE", "ERROR_IA_REINTENTAR")
        and ANIO_MIN_SALZILLO <= d["anio"] <= ANIO_MAX_SALZILLO
        and not _es_texto_basura_catalogo(d["titulo_catalogo"])
    ]

    incompletos_previos.sort(key=lambda x: (0 if _es_salzillo_explicito_titulo(x["titulo_catalogo"]) else 1, 0 if (x.get("_drive_url_prev") or x["img_url"]) else 1, x["anio"], x["signatura"]))
    nuevos_pendientes.sort(key=lambda x: (0 if _es_salzillo_explicito_titulo(x["titulo_catalogo"]) else 1, 0 if x["img_url"] else 1, x["anio"], x["signatura"]))

    if MODO_EJECUCION in ("solo_reprocesar_incompletos", "forzar_todos_guardados", "reanalizar_drive"):
        cola = incompletos_previos
    elif MODO_EJECUCION == "solo_nuevos":
        cola = nuevos_pendientes
    else:
        cola = incompletos_previos + nuevos_pendientes

    prioritarios = sum(1 for x in nuevos_pendientes if _es_salzillo_explicito_titulo(x["titulo_catalogo"]))
    print(f"-> Reproceso/Drive pendiente: {len(incompletos_previos)} | Pendientes nuevos: {len(nuevos_pendientes)} ({prioritarios} explícitos de Salzillo) | Índice: {len(indice)}")

    guardados = 0
    procesados_turno_sa = set(docs_sig_anio_ok) if MODO_EJECUCION not in ("forzar_todos_guardados", "reanalizar_drive") else set()
    updates_dup_ind = []

    for doc in cola:
        if guardados >= MAX_DOCS_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break

        k_sa = (str(doc["anio"]), _norm_sig(doc["signatura"]))
        if k_sa in procesados_turno_sa:
            if doc["estado"] != "GUARDADO":
                updates_dup_ind.append({"range": f"'{TAB_INDICE}'!H{doc['fila']}", "values": [["DUPLICADO"]]})
            continue

        es_salz_tit = _es_salzillo_explicito_titulo(doc["titulo_catalogo"])
        etq_modo = "REANALIZANDO" if doc.get("_es_reproceso") else ("PRIORITARIO" if es_salz_tit else "NUEVO")
        print(f"\n-> [{etq_modo}] [{doc['anio']}] {doc['signatura']} ({doc['grafia']})")
        contenido, ext, mime, imgs_raw, url_resuelta, img_resuelta = None, "", "", [], "", ""
        drive_url = doc.get("_drive_url_prev") or ""

        if drive_url and MODO_EJECUCION in ("reanalizar_drive", "reprocesar_y_nuevos", "solo_reprocesar_incompletos"):
            b_dr = descargar_pdf_desde_drive_url(drive_url)
            if b_dr and not _es_pdf_basura(b_dr):
                if b_dr.startswith(b"%PDF-"):
                    contenido, ext, mime, imgs_raw = b_dr, "pdf", "application/pdf", _renderizar_pdf_a_imagenes(b_dr)
                else:
                    contenido, ext, mime, imgs_raw = b_dr, "jpg", "image/jpeg", [b_dr]
            elif b_dr:
                print("   🗑️ Detectado PDF basura en Drive previo; eliminando y reintentando descarga real en CARM...")
                eliminar_archivo_drive(drive_url)
                drive_url = ""

        if not imgs_raw:
            contenido, ext, mime, imgs_raw, url_resuelta, img_resuelta = descargar_documento_completo_carm(s, doc)
            if url_resuelta and url_resuelta != doc["url_fuente"]:
                sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!F{doc['fila']}:G{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [[url_resuelta, img_resuelta or doc["img_url"]]]}).execute()
                doc["url_fuente"] = url_resuelta

        if not imgs_raw:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [["SIN_IMAGEN_CARM"]]}).execute()
            continue

        ok_p1, motivo_p1, hubo_ia = filtro_previo_pagina1(doc, imgs_raw[0])
        if not hubo_ia:
            print("   ⛔ Ningún proveedor IA Vision respondió en página 1; abortando turno sin quemar páginas.")
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [["ERROR_IA_REINTENTAR"]]}).execute()
            break
        if not ok_p1:
            print(f"   ✗ Descartado en filtro previo ({motivo_p1}); NO se sube a Drive.")
            if drive_url:
                eliminar_archivo_drive(drive_url)
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [["DESCARTADO_AJENO"]]}).execute()
            eliminar_registros_previos_doc(sheet_ids, doc["clave_doc"], doc["signatura"], doc["anio"], drive_url)
            continue

        res_desc = salzillo_agentes.descifrar_folios_consejo_paleografico(doc, imgs_raw, inicio, sb_ctx)
        if isinstance(res_desc, tuple) and len(res_desc) == 3:
            transcripcion_completa, imgs_muestra, abortado_lote1 = res_desc
        else:
            transcripcion_completa, imgs_muestra = res_desc
            abortado_lote1 = False

        if abortado_lote1:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [["DESCARTADO_AJENO"]]}).execute()
            continue

        corr = buscar_corroboracion_academica(s, doc["anio"])
        analisis = analizar_y_verificar_documento(doc, transcripcion_completa, imgs_muestra, len(imgs_raw), corr)
        if not analisis:
            print("   ❌ Sin JSON válido del Comité IA; marcado ERROR_IA_REINTENTAR.")
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [["ERROR_IA_REINTENTAR"]]}).execute()
            continue

        if not analisis.get("es_familia_salzillo"):
            print("   ✗ Descartado por análisis completo (no pertenece a Salzillo); NO se sube a Drive.")
            if drive_url:
                eliminar_archivo_drive(drive_url)
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [["DESCARTADO_AJENO"]]}).execute()
            eliminar_registros_previos_doc(sheet_ids, doc["clave_doc"], doc["signatura"], doc["anio"], drive_url)
            continue

        sig_limpia = re.sub(r"[^A-Za-z0-9_-]", "_", doc["signatura"])
        if contenido and not drive_url:
            nom_f = f"SALZILLO_{doc['anio']}_{sig_limpia}.{ext}"
            drive_url = subir_a_drive(contenido, nom_f, mime, imgs_raw=imgs_raw)
            print(f"   ✓ Subido a Drive ({ext.upper()}, {len(imgs_raw)} pág(s)): {drive_url or 'FALLO_DRIVE'}")

        txt_url = subir_a_drive(transcripcion_completa.encode("utf-8"), f"SALZILLO_{doc['anio']}_{sig_limpia}_TRANSCRIPCION_v57.txt", "text/plain") if transcripcion_completa else ""

        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_INDICE}'!H{doc['fila']}", valueInputOption="USER_ENTERED", body={"values": [["GUARDADO"]]}).execute()
        eliminar_registros_previos_doc(sheet_ids, doc["clave_doc"], doc["signatura"], doc["anio"], drive_url)

        fecha_ex = analisis.get("fecha_exacta") or str(doc["anio"])
        grado = analisis.get("grado_verificacion") or "VERIFICADO_CATALOGO_Y_FACSIMIL"
        cabecera_v5 = f"{MARCA_V5} {MARCA_V4_TXT} {txt_url or 'sin_enlace'} | Páginas: {len(imgs_raw)}]\n\n"
        texto_sheet = (cabecera_v5 + (transcripcion_completa or analisis.get("transcripcion_fiel", "")))[:45000]

        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID, range=f"'{TAB_DOCS}'!A:N", valueInputOption="USER_ENTERED",
            body={"values": [[doc["clave_doc"], doc["anio"], fecha_ex, doc["signatura"], analisis.get("escribano_notario", "[ilegible]"), analisis.get("protagonista", "Francisco Salzillo"), analisis.get("categoria", "OTRO"), doc["titulo_catalogo"][:450], texto_sheet, analisis.get("citas_literales", ""), doc["url_fuente"], drive_url, grado, datetime.now().strftime("%Y-%m-%d %H:%M")]]},
        ).execute()

        filas_p = []
        for p in (analisis.get("propiedades") or []):
            ub, par = str(p.get("ubicacion_literal") or "").strip(), str(p.get("parroquia_partido") or "").strip()
            match_cal, lat, lon, prec_geo, geojson_parc, nota_geo = salzillo_agentes.geolocalizar_propiedad_con_agentes(p, callejero, sb_ctx)
            obs = str(p.get("observaciones") or "").strip()
            lind = str(p.get("linderos") or "").strip()
            if lind and lind not in obs:
                obs = f"Linderos: {lind}" + (f" | {obs}" if obs else "")
            if nota_geo and nota_geo not in obs:
                obs = (obs + " | " + nota_geo).strip(" | ")
            filas_p.append([doc["anio"], fecha_ex, doc["signatura"], p.get("comprador_vendedor", ""), p.get("tipo_bien", ""), ub, par, match_cal, lat, lon, p.get("extension_tahullas", "-"), p.get("importe_literal", "[ilegible]"), p.get("importe_reales_num", 0), obs, drive_url, prec_geo, geojson_parc])

        if filas_p:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPS}'!A:Q", valueInputOption="USER_ENTERED", body={"values": filas_p}).execute()

        filas_o = [
            [doc["anio"], fecha_ex, doc["signatura"], o.get("autor", "Francisco Salzillo"), o.get("obra", ""), o.get("comitente", ""), o.get("lugar", "Murcia"), o.get("importe_literal", "[ilegible]"), o.get("importe_reales_num", 0), o.get("plazos_condiciones", ""), grado, drive_url]
            for o in (analisis.get("obras_escultoricas") or [])
        ]
        if filas_o:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_OBRAS}'!A:L", valueInputOption="USER_ENTERED", body={"values": filas_o}).execute()

        procesados_turno_sa.add(k_sa)
        guardados += 1
        print(f"   ✓ [GUARDADO #{guardados}] {doc['anio']} | {doc['signatura']} | {len(imgs_raw)} pág(s) | {analisis.get('categoria')}")

    if updates_dup_ind:
        sheets_svc.spreadsheets().values().batchUpdate(spreadsheetId=SHEET_ID, body={"valueInputOption": "USER_ENTERED", "data": updates_dup_ind[:80]}).execute()
        print(f"   ✓ Marcados {len(updates_dup_ind[:80])} registros duplicados en el Índice.")

    print(f"\n[FIN TURNO SALZILLO v5.7] Guardados verificados en este turno: {guardados} | Tiempo: {int(time.time() - inicio)}s")


if __name__ == "__main__":
    main()
