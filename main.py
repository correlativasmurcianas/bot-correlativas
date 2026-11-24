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
COFRADIA_OBJETIVO = os.environ.get("COFRADIA_OBJETIVO", "").strip()
ASUNTO_OBJETIVO = os.environ.get("ASUNTO_OBJETIVO", "").strip()

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()

GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
indice_clave = 0
carm_bloqueado = False

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
PESTANA_MEMORIA = "Memoria_Bots"
PESTANA_CURSORES = "Cursor_Anos_Bots"

ANIO_INICIO_HISTORICO = 1850
MAX_DESCARGAS_TURNO = 2
MAX_CONSULTAS_IA_TURNO = 6
MAX_SEGUNDOS_TURNO = 140
MAX_PAGINAS_AVANCE = 6

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con", "un", "una"}
STOP_WORDS_ASUNTO = STOP_WORDS | {
    "sobre", "nuevo", "nueva", "nuevos", "nuevas", "presentacion", "asunto", "tema",
    "paso", "cofradia", "hermandad", "acto", "historia", "noticia", "archivo", "buscar",
}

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
    "flagelacion": "flagelación",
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
    "hernandez navarro", "hernández navarro", "cristo", "virgen", "dolorosa", "soledad",
    "viernes santo", "jueves santo", "miercoles santo", "miércoles santo", "martes santo",
    "lunes santo", "domingo de ramos", "viernes de dolores", "resucitado", "santo entierro",
    "sepulcro", "penitente", "túnica", "tunica", "capirote", "capuz",
    "auroros", "coloraos", "sangre", "perdon", "perdón", "caridad",
    "esperanza", "misericordia", "servitas", "despojado", "caída", "caida",
    "azotes", "yacente", "caramelos", "oración", "huerto", "cena", "verónica",
    "flagelación", "flagelacion", "amparo",
}

TERMINOS_INEQUIVOCOS = {
    "cofradia", "cofradía", "hermandad", "salzillo", "nazareno", "nazarenos",
    "semana santa", "procesion", "procesión", "dolorosa", "veronica", "verónica",
    "oracion", "oración", "caida", "caída", "sepulcro", "servitas", "coloraos",
    "resucitado", "perdon", "perdón", "caridad", "esperanza", "misericordia",
    "estante", "estantes", "cabo de varas", "capirote", "bussi", "roque lopez",
    "roque lópez", "san juan", "la cena", "cristo", "virgen", "auroros",
    "tunica", "túnica", "mayordomo", "bando de la huerta", "riada", "flagelacion", "flagelación",
}

FALSOS_POSITIVOS_PISTA = {
    "hoguera", "hogueras", "verbena", "noche de san juan",
    "boletín de minas", "paso doble", "pasodoble", "monárquicos",
    "republicanos", "pozos artesianos", "prófugos", "requisitorias",
    "boletín oficial de la provincia",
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
    return genai.Client(api_key=k, http_options=types.HttpOptions(timeout=18_000))


ai_client = get_ai_client()

ias_activas = []
if GEMINI_KEYS:
    ias_activas.append("Gemini Flash (Principal)")
if GROQ_API_KEY:
    ias_activas.append("Groq Vision + GPT-OSS")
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
{bloque_acotacion}

REGLAS ESTRICTAS DE CERO INVENCIÓN Y FILTRADO (MUY IMPORTANTE):
1. PROHIBIDO USAR TU MEMORIA EXTERNA O CONOCIMIENTO PREVIO: Resume EXCLUSIVAMENTE los hechos, nombres, imagineros y detalles que aparezcan LITERALMENTE impresos y legibles dentro de la página adjunta. Nunca completes ni añadas datos que no estén escritos en este documento.
2. Si la página adjunta es SOLO una portada/sumario con apenas un titular breve o llamada a página interior sin el artículo desarrollado en la propia página, O si no trata sobre Semana Santa / historia cofrade / tradiciones de Murcia (anuncios, hogueras/verbenas, sucesos comunes, texto ilegible), responde OBLIGATORIAMENTE:
   "es_relevante": false
   y explica en "motivo_descarte" qué contiene realmente la página.
3. Si SÍ contiene un artículo o información legible y desarrollada sobre el tema, pon "es_relevante": true, extrae la cabecera real (ej. 'El Diario de Murcia', 'Las Provincias de Levante', 'La Juventud Literaria', 'Línea', 'La Verdad', 'El Liberal', 'La Paz', 'El Tiempo') y la fecha exacta DD/MM/AAAA (si la página interior no tiene fecha impresa, usa la pista del catálogo).

Devuelve ESTRICTAMENTE este JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "Nombre Diario",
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


def _extraer_consultas_asunto(asunto: str, cofradia_clave: str) -> tuple[list, str]:
    palabras_orig = [p for p in re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ]+", asunto) if len(p) >= 3]
    palabras_clave = [p for p in palabras_orig if _limpiar_str(p) not in STOP_WORDS_ASUNTO]
    if not palabras_clave:
        palabras_clave = [p for p in palabras_orig if _limpiar_str(p) not in STOP_WORDS]

    slug = "_".join(_limpiar_str(p) for p in palabras_clave[:3])[:32] or "asunto"
    tag_cof = "" if cofradia_clave == "otros" else cofradia_clave
    consultas = []
    if palabras_clave:
        if tag_cof:
            consultas.append(" ".join(palabras_clave[:3] + [tag_cof]))
        consultas.append(" ".join(palabras_clave[:3] + ["Murcia"]))
        if len(palabras_clave) >= 2 and tag_cof:
            consultas.append(" ".join(palabras_clave[:2] + [tag_cof]))
        consultas.append(" ".join(palabras_clave[:2]))
    if len(asunto.split()) <= 5:
        consultas.append(f"{asunto} Murcia")
    unicas = []
    for c in consultas:
        c_s = c.strip()
        if c_s and _limpiar_str(c_s) not in [_limpiar_str(x) for x in unicas]:
            unicas.append(c_s)
    return unicas[:4], slug


def construir_tareas_cofradia_objetivo(cola_base, objetivo: str, asunto: str = ""):
    clave = _clave_cofradia(objetivo)
    consultas = []
    if asunto:
        c_asunto, _ = _extraer_consultas_asunto(asunto, clave)
        consultas.extend(c_asunto)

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


def es_falso_positivo_obvio(pista: str) -> bool:
    if not pista:
        return False
    p = pista.lower()
    return any(fp in p for fp in FALSOS_POSITIVOS_PISTA) and not tiene_contexto_nazareno(p)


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
                json={"model": modelo, "messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "max_tokens": 1200},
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


# --- AGENTE 4: COMITÉ VISUAL MULTI-IA (GEMINI 3.8 FLASH PRINCIPAL + RESPALDOS) ---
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


def _llamar_openai_vision(nombre, url, token, modelo, prompt, contenido_bytes, mime_type):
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
        "max_tokens": 900,
    }

    try:
        print(f"   -> Analizando con {nombre} ({modelo})...")
        r = cffi_requests.post(
            url,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=20,
        )
        if r.status_code == 200:
            txt = r.json()["choices"][0]["message"].get("content") or ""
            return _extraer_json_texto(txt)
        print(f"   [{nombre} HTTP {r.status_code}] {r.text[:140]}")
    except Exception as e:
        print(f"   [{nombre} ERROR] {type(e).__name__}: {e}")
    return None


def analizar_con_comite_ia(contenido_bytes, mime_type, termino, pista_archivo="", inicio=0.0):
    termino_ctx = f"{termino} (Foco específico: {ASUNTO_OBJETIVO})" if ASUNTO_OBJETIVO else termino
    prompt = PROMPT_ANALISTA_MURCIANO.replace("{termino}", termino_ctx).replace(
        "{pista_archivo}", pista_archivo or "Sin metadatos previos"
    )

    if GEMINI_KEYS and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        datos = _llamar_gemini_vision(prompt, contenido_bytes, mime_type, inicio)
        if datos:
            return datos

    if GROQ_API_KEY and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        datos = _llamar_openai_vision(
            "Groq Vision",
            "https://api.groq.com/openai/v1/chat/completions",
            GROQ_API_KEY,
            "qwen/qwen3.8-27b",
            prompt,
            contenido_bytes,
            mime_type,
        )
        if datos:
            return datos

    if OPENROUTER_API_KEY and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
        for mod_or in ("google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-super-vl:free", "openrouter/free"):
            datos = _llamar_openai_vision(
                "OpenRouter Free",
                "https://openrouter.ai/api/v1/chat/completions",
                OPENROUTER_API_KEY,
                mod_or,
                prompt,
                contenido_bytes,
                mime_type,
            )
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
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=(8, 22))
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


# --- MEMORIA PERSISTENTE EN SHEETS ---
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
    if not fila:
        return
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID,
        range=f"'{PESTANA_CONTROL}'!B{fila}:C{fila}",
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
        tiene_cofrade = 0 if tiene_contexto_nazareno(pista) else 1
        es_portada = 1 if str(doc.get("pagina")) == "1" else 0
        return (falso, fecha_ord, tiene_cofrade, es_portada)
    return sorted(docs, key=_peso)


def _extraer_docs_archivo_murcia(html_text: str, base_am: str, q_usada: str, mem: set):
    matches = list(re.finditer(r'href=["\']([^"\']*viewer\.vm[^"\']*)["\']', html_text, re.I))
    docs, vistos = [], set()
    for i, m in enumerate(matches):
        h = m.group(1).replace("&amp;", "&")
        qs = parse_qs(urlparse(urljoin(base_am + "/", h)).query)
        did = (qs.get("id") or [None])[0]
        pag = (qs.get("page") or ["1"])[0]
        clave = f"AM:{did}_{pag}"
        if did and did.isdigit() and f"{did}_{pag}" not in vistos and clave not in mem:
            vistos.add(f"{did}_{pag}")
            lim_izq = m.end()
            lim_der = matches[i + 1].start() if i + 1 < len(matches) else min(len(html_text), m.end() + 700)
            pista = _extraer_pista_html(html_text, lim_izq, lim_der)
            m_f = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
            fecha_pista = _normalizar_fecha_str(m_f.group(1)) if m_f else ""
            docs.append({
                "clave_doc": clave,
                "fuente": "Archivo Municipal de Murcia",
                "id": did,
                "pagina": pag,
                "url_high": f"{base_am}/medium.raw?id={did}&page={pag}",
                "url_img": f"{base_am}/medium.raw?id={did}&page={pag}",
                "fecha_pista": fecha_pista,
                "pista": pista,
                "termino_exitoso": q_usada,
            })
    return docs


def buscar_paginas_con_sinonimos_murcianos(termino, pagina, inicio, anio_min=0, memoria_vistos=None):
    global carm_bloqueado
    offset = (pagina - 1) * 10
    mem = memoria_vistos or set()
    consultas = construir_consultas_pandora(termino)
    print(f"-> Consultas de precisión a probar: {[c[0] for c in consultas]}")

    s = _crear_sesion_cffi()
    hubo_error_red = False
    todos_docs = []
    claves_acum = set()

    def _agregar_lote(lote: list[dict]):
        for d in lote:
            cd = d.get("clave_doc", "")
            if cd and cd in claves_acum:
                continue
            if cd:
                claves_acum.add(cd)
            todos_docs.append(d)

    # 1) ARCHIVO MUNICIPAL DE MURCIA (view=hemeroteca + fondo completo, o=AND y respaldo o=OR)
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
            docs = _extraer_docs_archivo_murcia(r.text, base_am, q, mem) if r.status_code == 200 else []
            print(f"   [Archivo Murcia] ({desc}) -> HTTP {r.status_code} | {len(docs)} nuevas")
            _agregar_lote(docs)
            if len(todos_docs) >= 6:
                break

        # Fondo completo (programas de mano, bandos, carteles, fotografías, actas) si hay pocos resultados
        if len(todos_docs) < 4 and (time.time() - inicio) <= MAX_SEGUNDOS_TURNO:
            for q, desc in consultas[:2]:
                url_all = (
                    f"{base_am}/results.vm?o=AND&w={quote(q)}&f=text&l=15"
                    f"&t=%2Bcreation&g=pages&s={offset}&lang=es"
                )
                r_all = s.get(url_all, timeout=12)
                docs_all = _extraer_docs_archivo_murcia(r_all.text, base_am, q, mem) if r_all.status_code == 200 else []
                print(f"   [Archivo Murcia Fondo Completo] ({desc}) -> HTTP {r_all.status_code} | {len(docs_all)} nuevas")
                _agregar_lote(docs_all)
                if len(docs_all) >= 4:
                    break
    except Exception as e:
        hubo_error_red = True
        print(f"   [Archivo Murcia ERROR] {type(e).__name__}: {e}")

    # 2) HEMEROTECA REGIONAL DE MURCIA (SIEMPRE se consulta, aunque Archivo Murcia tenga resultados)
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
                for idx, m in enumerate(matches[:12]):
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
                        clave = f"RM:{did}_OCR"
                        if clave in mem:
                            continue
                        try:
                            rp = s.get(full, timeout=8)
                            if not tiene_contexto_nazareno(rp.text):
                                continue
                        except Exception:
                            pass
                        resultados.append({
                            "clave_doc": clave,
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
                        clave = f"RM:{did}_{pag}"
                        if clave in mem:
                            continue
                        resultados.append({
                            "clave_doc": clave,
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
                    _agregar_lote(resultados)
                    break
    except Exception as e:
        hubo_error_red = True
        print(f"   [RegMurcia ERROR] {type(e).__name__}: {e}")

    # 3) HISPANA SRU -> ARCHIVO MURCIA + PRENSA HISTÓRICA MCU + HEMEROTECA DIGITAL BNE
    for q, desc in consultas[:2]:
        if (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break
        try:
            q_sru = q if q.startswith('"') else f'"{q}"'
            query_cql = f"Murcia AND {q_sru}" + (f" AND date >= {anio_min}" if anio_min else "")
            r = s.get(
                "https://hispana.mcu.es/es/sru/sru.do",
                params={
                    "version": "1.1",
                    "operation": "searchRetrieve",
                    "query": query_cql,
                    "startRecord": offset + 1,
                    "maximumRecords": 12,
                },
                timeout=12,
            )
            print(f"   [Hispana SRU] ({desc}) -> HTTP {r.status_code}")
            if r.status_code == 200:
                lote_hisp = []
                for did in dict.fromkeys(re.findall(r'https?://archivo\.murcia\.es/fondos/(?:medium\.raw|viewer\.vm)\?id=([0-9]+)', r.text)):
                    clave = f"HISP:{did}"
                    if clave not in mem:
                        lote_hisp.append({
                            "clave_doc": clave,
                            "fuente": "Hispana -> Archivo Murcia",
                            "id": did,
                            "pagina": "1",
                            "url_high": f"https://archivo.murcia.es/fondos/medium.raw?id={did}",
                            "url_img": f"https://archivo.murcia.es/fondos/medium.raw?id={did}",
                            "fecha_pista": "",
                            "pista": f"Registro Hispana para {q}",
                            "termino_exitoso": q,
                        })

                for ph_id in dict.fromkeys(re.findall(r'https?://prensahistorica\.mcu\.es/es/consulta/registro\.do\?id=([0-9]+)', r.text)):
                    clave = f"PH:{ph_id}"
                    if clave not in mem:
                        lote_hisp.append({
                            "clave_doc": clave,
                            "fuente": "Prensa Histórica MCU",
                            "id": ph_id,
                            "pagina": "2",
                            "tipo_pagina_resolver": "PRENSA_HISTORICA",
                            "url_high": f"https://prensahistorica.mcu.es/es/consulta/registro.do?id={ph_id}",
                            "url_img": f"https://prensahistorica.mcu.es/es/consulta/registro.do?id={ph_id}",
                            "fecha_pista": "",
                            "pista": f"Prensa Histórica MCU para {q}",
                            "termino_exitoso": q,
                        })

                for bne_url in dict.fromkeys(re.findall(r'https?://hemerotecadigital\.bne\.es/(?:issue\.vm\?id=[0-9]+[^"<\s]*|hd/es/[^"<\s]+)', r.text)):
                    bne_id = re.sub(r"[^0-9A-Za-z_-]", "", bne_url.split("id=")[-1])[:30]
                    clave = f"BNE:{bne_id}"
                    if clave not in mem:
                        lote_hisp.append({
                            "clave_doc": clave,
                            "fuente": "Hemeroteca Digital BNE",
                            "id": bne_id,
                            "pagina": "2",
                            "tipo_pagina_resolver": "BNE",
                            "url_high": bne_url,
                            "url_img": bne_url,
                            "fecha_pista": "",
                            "pista": f"Hemeroteca Digital BNE para {q}",
                            "termino_exitoso": q,
                        })

                _agregar_lote(lote_hisp)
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
                lote_agrm = []
                for img in dict.fromkeys(imgs):
                    clave = f"AGRM:{img.split('/')[-1]}"
                    if clave not in mem:
                        lote_agrm.append({
                            "clave_doc": clave,
                            "fuente": "Archivo General Región de Murcia",
                            "id": img.split("/")[-1],
                            "pagina": "1",
                            "url_high": img,
                            "url_img": img,
                            "fecha_pista": "",
                            "pista": f"Fotografía AGRM para {termino}",
                            "termino_exitoso": termino,
                        })
                _agregar_lote(lote_agrm)
        except Exception:
            carm_bloqueado = True
            print("   [AGRM CARM] WAF activo desde este runner; omitido el resto del turno.")

    return _priorizar_candidatos(todos_docs), hubo_error_red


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

    # Resolver página HTML de Prensa Histórica MCU o BNE hacia PDF/JPG directo
    resolver = doc.get("tipo_pagina_resolver")
    if resolver == "PRENSA_HISTORICA":
        try:
            rp = s.get(doc["url_high"], timeout=12)
            if rp.status_code == 200:
                m_pdf = re.search(r'href=["\']([^"\']*descargar\.do[^"\']*|[^"\']*\.pdf)["\']', rp.text, re.I)
                m_img = re.search(r'(?:src|href)=["\']([^"\']*(?:obtenerImagen|imagen\.do|pagina\.raw)[^"\']*)["\']', rp.text, re.I)
                extra = []
                if m_pdf:
                    extra.append(urljoin(doc["url_high"], html.unescape(m_pdf.group(1))))
                if m_img:
                    extra.append(urljoin(doc["url_high"], html.unescape(m_img.group(1))))
                if not extra:
                    return None, None, None
                urls = extra
            else:
                return None, None, None
        except Exception:
            return None, None, None
    elif resolver == "BNE":
        try:
            rp = s.get(doc["url_high"], timeout=12)
            if rp.status_code == 200:
                m_raw = re.search(r'(?:src|href)=["\']([^"\']*(?:high\.raw|medium\.raw|page\.raw|pdf\.raw)[^"\']*)["\']', rp.text, re.I)
                if not m_raw:
                    return None, None, None
                urls = [urljoin(doc["url_high"], html.unescape(m_raw.group(1)))]
            else:
                return None, None, None
        except Exception:
            return None, None, None
    else:
        urls = [doc["url_high"]] if doc["url_high"] == doc["url_img"] else [doc["url_high"], doc["url_img"]]

    s.headers.update({"Accept": "image/*,application/pdf"})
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
    existentes, fechas_cofradia, fechas_fuente = leer_estado_hemeroteca()
    memoria_vistos = leer_memoria_bots()
    cola = leer_cola_carrusel()

    modo_demanda = bool(COFRADIA_OBJETIVO)
    cof_key = _clave_cofradia(COFRADIA_OBJETIVO) if modo_demanda else ""
    _, slug_asunto = _extraer_consultas_asunto(ASUNTO_OBJETIVO, cof_key) if ASUNTO_OBJETIVO else ([], "")
    cursor_key = f"MAIN|{cof_key}|{slug_asunto}" if slug_asunto else f"MAIN|{cof_key}"
    cursor_info = leer_cursor_anio(cursor_key, ANIO_INICIO_HISTORICO) if modo_demanda else None

    if modo_demanda:
        cola = construir_tareas_cofradia_objetivo(cola, COFRADIA_OBJETIVO, ASUNTO_OBJETIVO)
        print(
            f"[MODO BAJO DEMANDA CRONOLÓGICO] '{COFRADIA_OBJETIVO}'"
            + (f" | Asunto: '{ASUNTO_OBJETIVO}'" if ASUNTO_OBJETIVO else "")
            + f" | Cursor: año {cursor_info['anio']}, pág {cursor_info['pagina']} | Última fecha: {cursor_info['ultima_fecha'] or 'inicio'}"
        )

    if not cola:
        print("[INFO] No hay términos activos en Control_Bot.")
        return

    print("==================================================")
    print(f"CARRUSEL ACTIVO: {len(cola)} términos | Límite tiempo: {MAX_SEGUNDOS_TURNO}s")
    print("==================================================")

    guardados = 0
    consultas_ia = 0
    saltados_memoria = 0
    anio_actual_global = cursor_info["anio"] if cursor_info else 0
    pagina_actual_global = cursor_info["pagina"] if cursor_info else 1
    ultima_fecha_procesada = cursor_info["ultima_fecha"] if cursor_info else ""

    for tarea in cola:
        if guardados >= MAX_DESCARGAS_TURNO or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
            break

        termino = tarea["termino"]
        pagina = pagina_actual_global if modo_demanda else tarea["pagina"]
        fila = tarea["fila"]

        paginas_avanzadas = 0
        while True:
            if guardados >= MAX_DESCARGAS_TURNO or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break

            print(f"\n[PROBANDO TURNO] '{termino}' | Página: {pagina}" + (f" | Desde año: {anio_actual_global}" if modo_demanda else ""))
            documentos, hubo_error_red = buscar_paginas_con_sinonimos_murcianos(
                termino, pagina, inicio, anio_min=anio_actual_global if modo_demanda else 0, memoria_vistos=memoria_vistos
            )

            if not documentos:
                if hubo_error_red:
                    print(f"-> Fallo de red consultando '{termino}'. Se mantiene en página {pagina}.")
                    if not modo_demanda:
                        actualizar_termino(fila, pagina)
                else:
                    print(f"-> Sin resultados históricos nuevos para '{termino}'. Pasando al siguiente...")
                    if modo_demanda:
                        pagina_actual_global = 1
                        guardar_cursor_anio(cursor_key, cursor_info, anio_actual_global, 1, ultima_fecha_procesada, "COMPLETADO_CONSULTA")
                    else:
                        actualizar_termino(fila, pagina + 1)
                break

            termino_usado = documentos[0].get("termino_exitoso", termino)
            print(f"-> [CANDIDATOS NUEVOS: {len(documentos)}] Encontrados con: '{termino_usado}'")

            cursor_actualizado = False
            algun_candidato_elegible = False
            for doc in documentos[:10]:
                if guardados >= MAX_DESCARGAS_TURNO or consultas_ia >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                    break

                clave_doc = doc.get("clave_doc", "")
                fecha_pista = _normalizar_fecha_str(doc.get("fecha_pista", ""))
                anio_doc = _anio_de_fecha(fecha_pista or doc.get("pista", ""))

                if clave_doc and clave_doc in memoria_vistos:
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
                if modo_demanda and anio_doc and anio_doc < anio_actual_global:
                    saltados_memoria += 1
                    continue

                algun_candidato_elegible = True
                pista = doc.get("pista", "")
                if es_falso_positivo_obvio(pista):
                    print(f"\n[OMITIDO PRE-FILTRO] Falso positivo obvio id={doc['id']}: {pista[:120]}")
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        registrar_en_memoria_bots(clave_doc, "MAIN", fecha_pista, "DESCARTADO_PISTA")
                    continue

                print(f"\nDescargando ({doc['fuente']}) id={doc['id']} pág={doc['pagina']}...")
                if pista:
                    print(f"   [PISTA CATÁLOGO] {pista[:180]}")

                contenido, ext, mime = descargar_facsimil(doc)
                if not contenido:
                    continue

                datos_ia = analizar_con_comite_ia(
                    contenido, mime, termino, pista, inicio=inicio
                )
                consultas_ia += 1
                if not datos_ia:
                    print("   [AVISO] Ninguna IA del comité pudo analizar este archivo.")
                    continue

                if not _es_relevante(datos_ia):
                    print(f"   [DESCARTADO POR IA] No es Semana Santa/Murcia: {datos_ia.get('motivo_descarte', 'sin detalle')}")
                    if clave_doc:
                        memoria_vistos.add(clave_doc)
                        registrar_en_memoria_bots(clave_doc, "MAIN", fecha_pista, "DESCARTADO_IA")
                    continue

                fecha_doc = datos_ia.get("fecha_publicacion", "01/01/1900")
                fecha_norm = _normalizar_fecha_str(fecha_doc) or fecha_pista
                periodico = datos_ia.get("periodico", doc["fuente"])
                nombre_def = calcular_nombre(fecha_doc, ext, existentes, pista)

                print(f"   -> [RELEVANTE] Subiendo a Drive personal: {nombre_def} ({periodico} - {fecha_doc})...")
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
                        f"BOT ({fecha_hora_hoy})",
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
                    registrar_en_memoria_bots(clave_doc, "MAIN", fecha_norm, "GUARDADO")
                if fecha_norm:
                    ultima_fecha_procesada = fecha_norm
                    anio_e = _anio_de_fecha(fecha_norm)
                    if modo_demanda and anio_e > anio_actual_global:
                        anio_actual_global = anio_e

                guardados += 1
                print(f"   -> [GUARDADO {guardados}/{MAX_DESCARGAS_TURNO}] Registrado en Sheet y Drive: {nombre_def}")

                if not cursor_actualizado:
                    if modo_demanda:
                        pagina_actual_global = pagina + 1
                        guardar_cursor_anio(cursor_key, cursor_info, anio_actual_global, pagina_actual_global, ultima_fecha_procesada, "ACTIVO")
                        cursor_info = leer_cursor_anio(cursor_key, anio_actual_global)
                    else:
                        actualizar_termino(fila, pagina + 1)
                    cursor_actualizado = True

            if not cursor_actualizado:
                if modo_demanda:
                    pagina_actual_global = pagina + 1
                    guardar_cursor_anio(cursor_key, cursor_info, anio_actual_global, pagina_actual_global, ultima_fecha_procesada, "ACTIVO")
                    cursor_info = leer_cursor_anio(cursor_key, anio_actual_global)
                else:
                    actualizar_termino(fila, pagina + 1)

            if modo_demanda and not algun_candidato_elegible and paginas_avanzadas < MAX_PAGINAS_AVANCE and (time.time() - inicio) < (MAX_SEGUNDOS_TURNO - 25):
                pagina += 1
                paginas_avanzadas += 1
                continue
            break

    duracion = int(time.time() - inicio)
    print("\n==================================================")
    print(f"[FIN] Turno completado en {duracion} segundos.")
    print(f"Archivos reales válidos guardados hoy: {guardados} | Saltados memoria/duplicados: {saltados_memoria}")
    print("==================================================")


if __name__ == "__main__":
    main()
