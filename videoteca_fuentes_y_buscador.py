from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

import libro_derechos as ld
import notificador
from ecosistema_contratos import (
    DEFAULT_HTTP_USER_AGENT,
    IDX_VIDEOTECA_INDICE,
    TABS_REALES,
    HttpTransportProtocol,
    UrllibJsonTransport,
    abrir_url_segura,
    cb_en_cooldown,
    cb_listar_abiertos,
    cb_registrar_fallo,
    cb_registrar_ok,
    clasificar_cofradia_key,
    es_tombstone_videoteca,
    escribir_json_atomico,
    hash_estable,
    inicializar_db_ecosistema,
    kv_get,
    kv_set,
    redactar_secretos,
    registrar_tombstone_videoteca,
    url_publica_segura,
    utc_now_iso,
)
from sheets_drive_seguro import SheetsClienteSeguro, eliminar_archivo_drive_seguro

# =============================================================================
# 1. REGLAS UNIFICADAS + ENDPOINTS VERIFICADOS
# =============================================================================

RTVE_NODO_PROGRAM_ID = "50991"
RTVE_PROGRAMAS_SEED: tuple[tuple[str, str], ...] = (
    ("32434", "Noticias Murcia"),
    ("76210", "Semana Santa en RTVE"),
    ("50991", "NO-DO"),
)
_RTVE_PROG_CACHE_KV = "rtve_program_ids_murcia_v5"
_RTVE_LETRAS_ARCHIVO: tuple[str, ...] = ("a", "d", "i", "l", "m", "n", "r", "s")
_RTVE_NOMBRES_ARCHIVO_EXACTOS: tuple[str, ...] = (
    "documentales blanco y negro",
    "archivo historico",
    "revista imagenes",
    "los anos del no-do",
    "no-do",
    "semana santa en rtve",
)

_REGMURCIA_SEED_URLS: tuple[str, ...] = (
    "https://www.regmurcia.com/servlet/s.Sl?sit=c,371,m,1071&r=ReP-13634-DETALLE_REPORTAJESPADRE",
    "https://www.regmurcia.com/servlet/s.Sl?sit=c,371,m,1071",
)

_CINE_PATRIMONIO_QUERIES: tuple[tuple[str, str], ...] = (
    ("Salzillo", "restauraciones_1936"),
    ("Semana Santa", "curiosidades_costumbres"),
    ("procesion", "revueltas_guardia"),
    ("Murcia", "curiosidades_costumbres"),
)

_WMC_CATEGORIAS: tuple[str, ...] = (
    "Category:Holy_Week_in_Murcia",
    "Category:Francisco_Salzillo",
    "Category:Salzillo_Museum",
)

_YTDLP_QUERIES: tuple[tuple[str, str, str], ...] = (
    ("yt_salzillo_1948", "restauraciones_1936", "Murcia y Salzillo 1948"),
    ("yt_nodo", "curiosidades_costumbres", "Semana Santa Murcia NO-DO"),
    ("yt_salzillo", "nuevos_pasos_bendiciones", "La mañana de Salzillo Murcia"),
    ("yt_coloraos", "revueltas_guardia", "Procesion Los Coloraos Murcia"),
    ("yt_archivo_60_80", "curiosidades_costumbres", "Semana Santa Murcia años 70 80 archivo"),
    ("yt_silencio", "emocion_enfermos", "Procesion del Silencio Refugio Murcia"),
    ("yt_museo_salzillo", "restauraciones_1936", "Museo Salzillo documental Murcia"),
    ("yt_amparo", "curiosidades_costumbres", "Cristo del Amparo San Nicolas Murcia"),
    ("yt_esperanza", "nuevos_pasos_bendiciones", "Cristo de la Esperanza San Pedro Murcia"),
    ("yt_perdon", "curiosidades_costumbres", "Cofradia del Perdon San Antolin Murcia"),
    ("yt_rescate", "curiosidades_costumbres", "Cristo del Rescate San Juan Murcia"),
    ("yt_sepulcro", "curiosidades_costumbres", "Santo Sepulcro San Bartolome Murcia"),
    ("yt_servitas", "curiosidades_costumbres", "Servitas Virgen de las Angustias Murcia"),
    ("yt_yacente", "curiosidades_costumbres", "Cristo Yacente San Juan de Dios Murcia"),
    ("yt_resucitado", "curiosidades_costumbres", "Jesucristo Resucitado Murcia archivo"),
    ("yt_7tv", "curiosidades_costumbres", "Semana Santa Murcia 7TV archivo historico"),
)
_YTDLP_LOTES_POR_TURNO = 8

OTROS_MUNICIPIOS_EXCLUIR: frozenset[str] = frozenset(
    {
        "voz de fortuna", "sodales", "lvf",
        "cartagena", "lorca", "cieza", "jumilla", "yecla", "totana", "caravaca",
        "cehegin", "abaran", "bullas", "alhama de murcia", "alcantarilla",
        "molina de segura", "aguilas", "mazarron", "san javier",
        "san pedro del pinatar", "torre pacheco", "archena", "calasparra",
        "moratalla", "ricote", "ulea", "librilla", "pliego", "beniel", "santomera",
        "ceuti", "las torres de cotillas", "alguazas",
        "villena", "alicante", "orihuela", "elche", "albacete", "hellin", "tobarra",
        "elda", "novelda", "aspe", "crevillente", "torrevieja", "benidorm",
        "paso azul", "paso blanco", "marrajos", "californios", "resucitado de cartagena",
        "sevilla", "malaga", "zamora", "valladolid", "cuenca", "toledo", "granada",
        "cordoba", "avila", "leon", "verges", "medina de rioseco",
    }
)

_OTROS_MUNICIPIOS_AMBIGUOS_RE = re.compile(
    r"\b(?:"
    r"(?:voz de|de|en|municipio de|ayuntamiento de|semana santa de|balneario de)\s+fortuna"
    r"|(?:de|en|municipio de|ayuntamiento de|semana santa de|villa de)\s+blanca"
    r"|(?:de|en|municipio de|ayuntamiento de|valle de|pueblo de)\s+ojos"
    r"|(?:de|en|ciudad de|municipio de|ayuntamiento de|semana santa de)\s+mula"
    r"|(?:de|en|municipio de|ayuntamiento de|semana santa de|sierra minera de)\s+la union"
    r"|la union\s*,\s*murcia"
    r")\b",
    re.I,
)

_EDICIONES_AJENAS: tuple[str, ...] = (
    "edicion cartagena", "edicion lorca", "edicion alicante", "edicion albacete", "voz de fortuna",
)

MARCADORES_MURCIA_CAPITAL: tuple[str, ...] = (
    "ciudad de murcia", "capital del segura", "murcia capital",
    "cabildo superior de cofradias de murcia", "cabildo superior de cofradias",
    "san nicolas", "san antolin", "san andres", "san bartolome", "san esteban",
    "san lorenzo", "santa eulalia", "santa catalina", "el carmen",
    "san juan de dios", "capuchinos", "iglesia de jesus", "museo salzillo",
    "los coloraos", "los salzillos", "semana santa de murcia",
    "semana santa murciana", "procesiones de murcia", "puente viejo",
    "traperia", "plateria", "belluga",
)

_RX_PROCESION_ESTRICTA = re.compile(
    r"\b(?:"
    r"semana\s+santa|"
    r"procesion(?:es|al|ales)?|"
    r"cofrad(?:ia|ias|e|es)|"
    r"archicofrad(?:ia|ias)|"
    r"hermandad(?:es)?|"
    r"nazaren(?:o|os|a|as)|"
    r"estante(?:s)?|"
    r"cabo\s+de\s+andas|cabo\s+de\s+varas|"
    r"mayordom(?:o|os)|"
    r"capuz|capuces|capirote(?:s)?|"
    r"enaguas|cingul(?:o|os)|"
    r"penitente(?:s)?|via\s*crucis|"
    r"pregon(?:ero)?\s+de\s+(?:la\s+)?semana\s+santa|"
    r"tronos?|"
    r"paso\s+(?:de\s+(?:cristo|palio|misterio|salzillo|la\s+virgen|la\s+caida|la\s+veronica|la\s+cena|los\s+azotes)|del\s+(?:prendimiento|lavatorio|huerto|sepulcro|rescate|perdon|amparo|refugio|yacente))|"
    r"nuevo\s+paso|caida\s+(?:del\s+)?paso|pasos\s+en\s+la\s+acera|"
    r"salzill(?:o|os)|museo\s+salzillo|iglesia\s+de\s+jesus|"
    r"colora(?:o|os)|mora(?:o|os)|servitas|"
    r"domingo\s+de\s+ramos|lunes\s+santo|martes\s+santo|miercoles\s+santo|"
    r"jueves\s+santo|viernes\s+santo|sabado\s+santo|domingo\s+de\s+resurreccion|"
    r"viernes\s+de\s+dolores|sabado\s+de\s+pasion|"
    r"santo\s+sepulcro|santo\s+entierro|cristo\s+yacente|"
    r"cristo\s+del\s+amparo|cristo\s+de\s+la\s+fe|cristo\s+de\s+la\s+caridad|"
    r"cristo\s+de\s+la\s+esperanza|cristo\s+del\s+perdon|cristo\s+de\s+la\s+salud|"
    r"cristo\s+del\s+rescate|cristo\s+de\s+la\s+sangre|cristo\s+del\s+refugio|"
    r"cristo\s+del\s+silencio|cristo\s+de\s+la\s+misericordia|jesucristo\s+resucitado|"
    r"virgen\s+de\s+las\s+angustias|virgen\s+de\s+la\s+soledad|virgen\s+de\s+la\s+luz|"
    r"nuestro\s+padre\s+jesus|la\s+dolorosa|"
    r"oracion\s+en\s+el\s+huerto|el\s+prendimiento|la\s+flagelacion|"
    r"los\s+azotes|el\s+lavatorio|la\s+santa\s+cena|la\s+veronica|"
    r"marcha(?:s)?\s+procesional(?:es)?|saeta(?:s)?|miserere|enlienzad(?:o|os|a)|"
    r"cabildo\s+superior|desfile\s+procesional|salida\s+procesional|recogida\s+de\s+tronos?|"
    r"burlas\s+de\s+pasion|imaginer(?:o|a|ia)|"
    r"gonzalez\s+moreno|sanchez\s+lozano|roque\s+lopez|nicolas\s+de\s+bussy|bussy"
    r")\b",
    re.I,
)

_RX_SS_NUCLEO_RESCATE = re.compile(
    r"\b(?:semana\s+santa|procesion(?:es|al)?|cofrad(?:ia|ias)|archicofrad(?:ia|ias)|"
    r"nazaren(?:o|os)|estante(?:s)?|colora(?:o|os)|salzill(?:o|os)|museo\s+salzillo|"
    r"santo\s+entierro|santo\s+sepulcro|pregon(?:ero)?\s+de\s+(?:la\s+)?semana\s+santa)\b",
    re.I,
)

_FALSOS_POSITIVOS_ADMIN_Y_CATALOGO: tuple[str, ...] = (
    "jefatura provincial de trafico", "licencias de conduccion", "permiso de conducir", "carnet de conducir",
    "servicio militar", "requisitorias", "pozos artesianos", "boletin de minas",
    "illustrated london news", "rescate naval", "naufragio", "boletin oficial del estado",
    "boletin oficial de la provincia", "sainete", "comedia en", "drama historico",
    "zarzuela", "almanaque", "el paso electric", "environmental", "arkansas", "texas",
    "bogota", "mexico", "paco plaza", "pelicula de terror", "pelicula de horror",
    "listado provisional", "adjudicacion", "adjudicatarios", "profesores", "ensenanza",
    "oposiciones", "aspirantes", "consejeria de educacion", "plaza en primaria",
    "hoguera", "hogueras", "verbena", "noche de san juan", "paso doble", "pasodoble",
    "partido de futbol", "liga de futbol", "resultados deportivos",
    "tribunal de responsabilidades", "causa general", "sobreseido", "sentencia recaida",
    "juzgado de instruccion", "reemplazo", "quintas", "falange", "auxilio social",
    "prision provincial", "post mortem", "retrato familiar", "mobiliario",
    "estudio fotografico", "tarjeta de visita",
)

_RX_RUIDO_COMERCIAL_SALZILLO = re.compile(
    r"\b(?:cafe(?:s)?\s+salzillo|salzillo\s+tea|te\s+salzillo|hotel\s+salzillo|"
    r"restaurante\s+salzillo|aparcamiento\s+salzillo|parking\s+salzillo|"
    r"salzillo\s+inmobiliaria|residencia\s+salzillo|colegio\s+salzillo|"
    r"ies\s+salzillo|calle\s+salzillo|avenida\s+salzillo|cine\s+salzillo)\b",
    re.I,
)

_RX_RUIDO_VIDEO_NO_SS = re.compile(
    r"\b(?:"
    r"teatro\s+romea|romea|casino\s+de\s+murcia|"
    r"bando\s+de\s+la\s+huerta|entierro\s+de\s+la\s+sardina|"
    r"fiestas\s+de\s+primavera|feria\s+de\s+(?:murcia|septiembre)|"
    r"moros\s+y\s+cristianos|plaza\s+de\s+toros|corrida\s+de\s+toros|novillada|tauromaquia|"
    r"real\s+murcia|condomina|futbol|baloncesto|ucam\s+murcia|deporte(?:s)?|"
    r"mar\s+menor|la\s+manga|aeropuerto|trasvase|tajo[- ]segura|"
    r"carnaval|gastronomia|tapas|receta|terra\s+natura|centro\s+comercial|"
    r"plaza\s+de\s+las\s+flores|malecon|senderismo|timelapse|time[- ]lapse|"
    r"elecciones|pleno\s+municipal|huelga|manifestacion|webcam|"
    r"belen\s+de\s+salzillo|navidad"
    r")\b",
    re.I,
)

_PATRONES_SUCESO_PESO: tuple[tuple[re.Pattern[str], str, int], ...] = (
    (re.compile(r"\b(?:palmera|ala\s+de[l]?\s+angel|alas\s+de[l]?\s+angel)", re.I), "accidentes_pasos", 26),
    (re.compile(r"\b(?:volc\w*|vuelc\w*|desplom\w*|precipit\w*|derrib\w*)", re.I), "accidentes_pasos", 24),
    (re.compile(r"\b(?:saeta\w*|carcel\w*|reclus\w*|presos?|prision)", re.I), "emocion_enfermos", 24),
    (re.compile(r"\b(?:accident\w*|choqu\w*|choc\w*|embist\w*|estrell\w*|atropell\w*)", re.I), "accidentes_pasos", 22),
    (re.compile(r"\b(?:rotur\w*|rompi\w*|roto|rota|quebr\w*|fractur\w*|desprend\w*|destroz\w*|desperfect\w*)", re.I), "accidentes_pasos", 22),
    (re.compile(r"\b(?:incendi\w*|ardi\w*|llamas?|fuego)", re.I), "accidentes_pasos", 22),
    (re.compile(r"\b(?:guardia\s+civil|polici\w*|sereno\w*|alguacil\w*|detenid\w*)", re.I), "revueltas_guardia", 22),
    (re.compile(r"\b(?:motin\w*|revuelt\w*|tumult\w*|alborot\w*|altercad\w*|escandal\w*|protest\w*|boicot\w*|rina\w*|pelea\w*)", re.I), "revueltas_guardia", 22),
    (re.compile(r"\b(?:cama|lecho|enferm\w*|agoniz\w*|moribund\w*|hospital\w*|asilo)", re.I), "emocion_enfermos", 22),
    (re.compile(r"\b(?:colera|epidemi\w*|tifus|gripe|rogativ\w*|riada|inundac\w*)", re.I), "emocion_enfermos", 22),
    (re.compile(r"\b(?:bendici\w*|estren\w*|nuevo\s+paso|nuevo\s+trono|nueva\s+imagen|nueva\s+talla|manto|corona|palio|traslad\w*)", re.I), "nuevos_pasos_bendiciones", 22),
    (re.compile(r"\b(?:restaur\w*|1936|1939|mutilad\w*|enlienz\w*|policrom\w*|conservaci\w*|taller)", re.I), "restauraciones_1936", 22),
    (re.compile(r"\b(?:caid\w*|cayo|cayeron|se\s+cayo|al\s+suelo|por\s+el\s+suelo)", re.I), "accidentes_pasos", 20),
    (re.compile(r"\b(?:robad\w*|robo|hurt\w*|sustracc\w*|desaparic\w*)", re.I), "curiosidades_costumbres", 20),
    (re.compile(r"\b(?:esquela\w*|fallec\w*|obito\w*|deceso\w*|sepelio|funeral|difunt\w*)", re.I), "esquelas_cofrades", 20),
    (re.compile(r"\b(?:herid\w*|contusion\w*|aplast\w*|panic\w*|desmay\w*|alarma\w*)", re.I), "accidentes_pasos", 18),
    (re.compile(r"\b(?:suspend\w*|suspens\w*|prohib\w*|desaloj\w*|acera)", re.I), "revueltas_guardia", 18),
    (re.compile(r"\b(?:pleit\w*|querell\w*|litigi\w*|multa\w*|denunci\w*|disput\w*)", re.I), "curiosidades_costumbres", 18),
    (re.compile(r"\b(?:companer\w*|lagrim\w*|llanto|emotiv\w*|emocion\w*|homenaj\w*|promesa|milagr\w*|prodigi\w*)", re.I), "emocion_enfermos", 16),
    (re.compile(r"\b(?:torment\w*|vendaval\w*|lluvi\w*|graniz\w*|apagon\w*)", re.I), "curiosidades_costumbres", 14),
    (re.compile(r"\b(?:insolit\w*|curios\w*|anecdot\w*|singular\w*|vestimenta|caramelos|cine\s+domestico)", re.I), "curiosidades_costumbres", 14),
)

MISIONES_CAZA_VIDEO: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("accidentes_pasos", ("trono Semana Santa Murcia", "nazareno Murcia")),
    ("revueltas_guardia", ("Semana Santa Murcia", "procesion Murcia")),
    ("emocion_enfermos", ("Los Coloraos Murcia", "cofradia Murcia")),
    ("restauraciones_1936", ("Salzillo Murcia", "Museo Salzillo")),
    ("curiosidades_costumbres", ("NO-DO Semana Santa Murcia", "NO-DO Salzillo Murcia")),
)

CABECERAS_VIDEOTECA_INDICE: list[str] = [
    "video_key", "anio", "fecha_doc", "fuente", "cofradia_key", "tipo_suceso",
    "score_suceso", "titulo", "derechos_video", "apto_auto", "estado",
    "duracion_s", "resolucion", "es_murcia_capital", "url_ficha",
    "url_descarga_directa", "licencia_raw", "descripcion", "actualizado_en",
]

CABECERAS_VIDEOTECA_PERMISOS: list[str] = [
    "id_solicitud", "titular_key", "titular_nombre", "tipo_tramite",
    "email_o_portal", "num_documentos", "cofradias", "estado",
    "asunto", "signaturas_resumen", "cuerpo_carta", "actualizado_es",
]

_ESTADOS_HUMANOS_INDICE: frozenset[str] = frozenset(
    {"PRIORIZAR", "IGNORAR", "OMITIDO_DERECHOS", "AUTORIZADO", "REPROCESAR"}
)
_ESTADOS_BORRADO_INDICE: frozenset[str] = frozenset({"BORRAR", "ELIMINAR", "ELIMINADO"})

_MAX_TAMANO_SEGURO_BYTES = 1_800_000_000
_DOMAIN_COOLDOWN_S = 600.0
_DOMAIN_UMBRAL_FALLOS = 4
_DOMAIN_FAILS_MEM: dict[str, int] = {}
_DOMAIN_COOLDOWN_MEM: dict[str, float] = {}


@dataclass(frozen=True, slots=True)
class HallazgoVideo:
    """Registro audiovisual normalizado e idempotente para `videoteca_indice`."""

    video_key: str
    fuente: str
    id_externo: str
    anio: int
    fecha_doc: str
    titulo: str
    descripcion: str
    cofradia_key: str
    tipo_suceso: str
    score_suceso: int
    url_ficha: str
    url_descarga_directa: str
    licencia_raw: str
    derechos_video: str
    duracion_s: int
    resolucion: str
    es_murcia_capital: bool

    def apto_descarga_auto(self) -> bool:
        tiene_url = (
            self.url_descarga_directa.startswith("https://")
            and url_publica_segura(self.url_descarga_directa, verificar_dns=False)
        ) or (
            self.url_ficha.startswith("https://")
            and url_publica_segura(self.url_ficha, verificar_dns=False)
        )
        return ld.permite_monetizacion_video(self.derechos_video) and tiene_url

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["apto_descarga_auto"] = self.apto_descarga_auto()
        return data


def _limpiar(texto: str) -> str:
    t = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(texto or ""))
    norm = unicodedata.normalize("NFD", t)
    sin_tildes = "".join(c for c in norm if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", sin_tildes).lower().strip()


def _limpiar_html_texto(raw_html: object) -> str:
    txt = html.unescape(re.sub(r"<[^>]+>", " ", str(raw_html or "")))
    return re.sub(r"\s+", " ", txt).strip()


def _extraer_str(valor: object, default: str = "") -> str:
    if isinstance(valor, str):
        return valor.strip()
    if isinstance(valor, list) and valor:
        return str(valor[0]).strip()
    return default


def _extraer_url_segura(valor: object) -> str:
    raw = _extraer_str(valor)
    if not raw:
        return ""
    return raw if url_publica_segura(raw, verificar_dns=False) else ""


def _extraer_int(valor: object, default: int = 0) -> int:
    if isinstance(valor, bool):
        return default
    if isinstance(valor, (int, float)):
        return int(valor)
    m = re.search(r"\d+", str(valor or ""))
    return int(m.group(0)) if m is not None else default


def _extraer_duracion_s(valor: object, default: int = 0) -> int:
    if isinstance(valor, bool):
        return default
    if isinstance(valor, (int, float)):
        return max(0, int(round(valor)))
    txt = str(valor or "").strip()
    if not txt:
        return default
    m_hms = re.search(r"(?:(\d+)\s*h)?\s*(?:(\d+)\s*m)?\s*(\d+)\s*s", txt, re.I)
    if m_hms and ("h" in txt.lower() or "m" in txt.lower()):
        hh = int(m_hms.group(1) or 0)
        mm = int(m_hms.group(2) or 0)
        ss = int(m_hms.group(3) or 0)
        return max(0, hh * 3600 + mm * 60 + ss)
    if ":" in txt:
        partes = txt.split(":")
        if 2 <= len(partes) <= 3:
            try:
                nums = [float(p) for p in partes]
                total = 0.0
                for n in nums:
                    total = total * 60.0 + n
                return max(0, int(round(total)))
            except ValueError:
                return default
    try:
        return max(0, int(round(float(txt))))
    except ValueError:
        return _extraer_int(txt, default=default)


def _extraer_anio(texto: str, fallback: int = 9999) -> int:
    m = re.search(r"\b(189\d|19\d{2}|20[0-2]\d)\b", texto)
    return int(m.group(1)) if m is not None else fallback


def _clasificar_cofradia_video(texto: str) -> str:
    t = _limpiar(texto)
    t_fe = re.sub(r"\b(?:dar|buena|mala|de|acto\s+de|publica)\s+fe\b", " ", t)
    t_sal = re.sub(r"\b(?:estado\s+de|buena|mala|por|en)\s+salud\b|\bsalud\s+publica\b", " ", t)

    if "amparo" in t or "san nicolas" in t:
        return "amparo"
    if "capuchinos" in t or "cristo de la fe" in t or "cofradia de la fe" in t or "hermandad de la fe" in t:
        return "fe"
    if "caridad" in t:
        return "caridad"
    if (
        "rescate" in t
        or "maria santisima de la esperanza" in t
        or "virgen de la esperanza" in t
        or "iglesia de san juan" in t
        or "parroquia de san juan" in t
    ):
        return "rescate"
    if (
        "yacente" in t
        or "virgen de la luz" in t
        or "nuestra senora de la luz" in t
        or "san juan de dios" in t
        or "soledad" in t
    ):
        return "yacente"
    if "esperanza" in t or "san pedro" in t:
        return "esperanza"
    if "perdon" in t or "san antolin" in t or "malva" in t:
        return "perdon"
    if "cristo de la salud" in t or "cofradia de la salud" in t:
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
        or "nuestro padre jesus" in t
        or "cofradia de jesus" in t
        or "iglesia de jesus" in t
    ):
        return "jesus"
    if re.search(r"\bfe\b", t_fe) and ("cofrad" in t or "proces" in t):
        return "fe"
    if re.search(r"\bsalud\b", t_sal) and ("cristo" in t or "cofrad" in t or "trono" in t):
        return "salud"
    return clasificar_cofradia_key(texto)


def _es_de_otro_municipio(titulo: str, descripcion: str) -> bool:
    todo = _limpiar(f"{titulo} {descripcion}")
    if not todo:
        return False
    t_eval = re.sub(
        r"diocesis de cartagena|obispado de cartagena|archivo municipal de cartagena|region de murcia",
        " ",
        todo,
    )
    if any(ed in t_eval for ed in _EDICIONES_AJENAS):
        return True
    tiene_otro = any(
        re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS_EXCLUIR
    ) or bool(_OTROS_MUNICIPIOS_AMBIGUOS_RE.search(t_eval))
    if not tiene_otro:
        return False
    tit_eval = re.sub(
        r"diocesis de cartagena|obispado de cartagena|region de murcia",
        " ",
        _limpiar(titulo),
    )
    if any(
        re.search(rf"\b{re.escape(m)}\b", tit_eval)
        for m in ("sevilla", "malaga", "zamora", "valladolid", "cartagena", "lorca", "cieza", "yecla", "jumilla")
    ):
        return False
    return not any(marc in t_eval for marc in MARCADORES_MURCIA_CAPITAL)


def _es_murcia_capital_relevante(titulo: str, descripcion: str) -> bool:
    todo = _limpiar(f"{titulo} {descripcion}")
    if not any(k in todo for k in ("murcia", "salzillo", "colorao", "colorados")):
        return False
    return not _es_de_otro_municipio(titulo, descripcion)


def _motivo_rechazo_tematico(titulo: str, descripcion: str) -> str:
    tit_n = _limpiar(titulo)
    todo_n = _limpiar(f"{titulo} {descripcion}")
    todo_limpio = _RX_RUIDO_COMERCIAL_SALZILLO.sub(" ", todo_n)
    tit_limpio = _RX_RUIDO_COMERCIAL_SALZILLO.sub(" ", tit_n)

    if not _RX_PROCESION_ESTRICTA.search(todo_limpio):
        return "sin_termino_ss"

    for fp in _FALSOS_POSITIVOS_ADMIN_Y_CATALOGO:
        if fp in todo_limpio and not _RX_SS_NUCLEO_RESCATE.search(tit_limpio):
            return f"admin:{fp}"

    if "entierro de la sardina" in todo_limpio and not re.search(
        r"\b(?:santo\s+entierro|santo\s+sepulcro|semana\s+santa)\b", todo_limpio
    ):
        return "entierro_sardina"

    m_ruido = _RX_RUIDO_VIDEO_NO_SS.search(todo_limpio)
    if m_ruido is not None and not _RX_SS_NUCLEO_RESCATE.search(tit_limpio):
        return f"ruido:{m_ruido.group(0)}"

    return ""


def _es_semana_santa_o_salzillo_estricto(titulo: str, descripcion: str) -> bool:
    return _motivo_rechazo_tematico(titulo, descripcion) == ""


def _puntuar_suceso_video(titulo: str, descripcion: str, eje_origen: str = "general") -> tuple[str, int]:
    todo = _limpiar(f"{titulo} {descripcion}")
    todo_limpio = _RX_RUIDO_COMERCIAL_SALZILLO.sub(" ", todo)
    pos_proc = [(m.start(), m.end()) for m in _RX_PROCESION_ESTRICTA.finditer(todo_limpio)]
    if not pos_proc:
        return eje_origen, 0

    radio_prox = 550
    score = 12
    mejor_tipo = eje_origen if eje_origen != "general" else "archivo_general_ss"
    mejor_peso = 0
    vistos_tok: set[str] = set()

    for rx, tipo_eje, peso in _PATRONES_SUCESO_PESO:
        for m in rx.finditer(todo_limpio):
            ms, me = m.start(), m.end()
            if not any((ps <= me + radio_prox and pe >= ms - radio_prox) for ps, pe in pos_proc):
                continue
            tok_k = m.group(0)[:5]
            if tok_k not in vistos_tok:
                vistos_tok.add(tok_k)
                score += peso
            else:
                score += max(2, peso // 5)
            if peso > mejor_peso:
                mejor_peso = peso
                mejor_tipo = tipo_eje

    if any(m in todo_limpio for m in MARCADORES_MURCIA_CAPITAL):
        score += 10
    if "no-do" in todo_limpio or "nodo" in todo_limpio:
        score += 8
    return mejor_tipo, min(100, score)


def _construir_query_lucene_ia(query: str) -> str:
    q = str(query or "").strip()
    if any(op in q for op in (" OR ", " AND ", ":")):
        return f"({q}) AND mediatype:movies" if "mediatype:" not in q else q
    q_norm = _limpiar(q)
    if "no-do" in q_norm or "nodo" in q_norm:
        return (
            '("NO-DO" OR NODO) AND '
            '("Semana Santa" OR procesion OR procesiones OR Salzillo OR cofradia OR nazareno OR coloraos) '
            'AND Murcia AND mediatype:movies'
        )
    if "salzillo" in q_norm:
        return '(Salzillo OR "Museo Salzillo" OR "Los Salzillos") AND mediatype:movies'
    return (
        '("Semana Santa" OR procesion OR procesiones OR cofradia OR cofradias '
        'OR nazareno OR nazarenos OR coloraos OR "Los Coloraos" OR salzillos) '
        'AND Murcia AND mediatype:movies'
    )


def _dominio(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _sin_fragmento_url(url: str) -> str:
    try:
        parts = urllib.parse.urlsplit(url)
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))
    except ValueError:
        return url


def _fetch_html_seguro(url: str, timeout_s: float = 12.0) -> str:
    if not url_publica_segura(url, verificar_dns=True):
        return ""
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={
            "User-Agent": DEFAULT_HTTP_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "es-ES,es;q=0.9",
        },
        method="GET",
    )
    try:
        with abrir_url_segura(req, timeout_s=timeout_s, verificar_dns=True, permitir_redirects=True) as resp:
            raw = resp.read(2_000_000)
            hdrs = getattr(resp, "headers", None)
            ctype = str(hdrs.get("Content-Type") or "").lower() if hdrs is not None else ""
            charset = "iso-8859-1" if "iso-8859-1" in ctype else "utf-8"
            txt = raw.decode(charset, errors="replace")
            if charset == "utf-8" and "\ufffd" in txt[:4000]:
                txt = raw.decode("iso-8859-1", errors="replace")
            return txt
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return ""


def consultar_tamano_remoto_bytes(url: str, timeout_s: float = 10.0) -> tuple[int | None, bool]:
    if not url_publica_segura(url, verificar_dns=True):
        return None, False
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={"User-Agent": DEFAULT_HTTP_USER_AGENT},
        method="HEAD",
    )
    try:
        with abrir_url_segura(
            req,
            timeout_s=timeout_s,
            verificar_dns=True,
            permitir_redirects=True,
        ) as resp:
            hdrs = getattr(resp, "headers", None)
            cl = str(hdrs.get("Content-Length") or "").strip() if hdrs is not None else ""
            ar = str(hdrs.get("Accept-Ranges") or "").lower() if hdrs is not None else ""
            size = int(cl) if cl.isdigit() else None
            return size, ("bytes" in ar)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None, False


def es_descarga_segura_runner(url: str, max_bytes: int = _MAX_TAMANO_SEGURO_BYTES) -> tuple[bool, int | None, bool]:
    size, rangos = consultar_tamano_remoto_bytes(url)
    if size is not None and size > max_bytes:
        return False, size, rangos
    return True, size, rangos


def _verificar_licencia_youtube_ytdlp(ytdlp_bin: str, yurl: str) -> tuple[str, str, str, int]:
    """Consulta metadatos individuales reales de YouTube para detectar Creative Commons."""
    if not url_publica_segura(yurl, verificar_dns=False):
        return "", "", "", 0
    cmd = [
        ytdlp_bin,
        "--dump-single-json",
        "--no-playlist",
        "--no-warnings",
        "--skip-download",
        "--extractor-args", "youtube:player_client=android_vr,web",
        "--socket-timeout", "8",
        "--",
        yurl,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=14)
    except (subprocess.TimeoutExpired, OSError):
        return "", "", "", 0
    if proc.returncode != 0 or not proc.stdout.strip().startswith("{"):
        return "", "", "", 0
    try:
        dec: object = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return "", "", "", 0
    if not isinstance(dec, dict):
        return "", "", "", 0
    lic = _extraer_str(dec.get("license"))
    desc = _extraer_str(dec.get("description"))
    udate = _extraer_str(dec.get("upload_date"))
    dur = _extraer_duracion_s(dec.get("duration"))
    return lic, desc, udate, dur


class BuscadorVideotecas:
    """Buscador determinista estricto multi-fuente (Semana Santa de Murcia / Salzillo)."""

    def __init__(
        self,
        transport: HttpTransportProtocol | None = None,
        *,
        incluir_region_murcia: bool = False,
        europeana_api_key: str = "",
        db_conn: sqlite3.Connection | None = None,
    ) -> None:
        self._transport: HttpTransportProtocol = transport or UrllibJsonTransport()
        self._incluir_region = incluir_region_murcia
        self._europeana_key = europeana_api_key.strip()
        self._conn = db_conn
        self._existing_keys: set[str] = set()
        self._existing_with_dl: set[str] = set()
        self._tombstones: set[str] = set()
        if self._conn is not None:
            self._cargar_claves_existentes()
        self._rtve_program_ids: list[tuple[str, str]] | None = None
        self._rtve_videos_cache: list[HallazgoVideo] | None = None
        self._motores_extra_cache: list[HallazgoVideo] | None = None
        self._ia_queries_ejecutadas: set[str] = set()
        self._wmc_cats_ejecutadas: bool = False
        self._muestras_descarte: list[str] = []
        self.diagnostico: dict[str, object] = {
            "rtve_hits": 0,
            "ia_hits": 0,
            "wmc_hits": 0,
            "europeana_hits": 0,
            "cine_patrimonio_hits": 0,
            "regmurcia_hits": 0,
            "youtube_ytdlp_hits": 0,
            "youtube_cc_ok": 0,
            "yt_lic_saltadas_cache": 0,
            "ia_meta_saltadas_cache": 0,
            "omitidos_tombstone": 0,
            "descartados_ruido": 0,
            "descartados_municipio": 0,
            "errores": [],
        }

    def _cargar_claves_existentes(self) -> None:
        if self._conn is None:
            return
        try:
            rows = self._conn.execute(
                "SELECT video_key, url_descarga_directa FROM videoteca_indice"
            ).fetchall()
            for r in rows:
                vk = str(r["video_key"] or "")
                if not vk:
                    continue
                self._existing_keys.add(vk)
                if str(r["url_descarga_directa"] or "").startswith("https://"):
                    self._existing_with_dl.add(vk)
            t_rows = self._conn.execute(
                "SELECT item_key FROM videoteca_tombstones"
            ).fetchall()
            for tr in t_rows:
                tk = str(tr["item_key"] or "")
                if tk:
                    self._tombstones.add(tk)
        except sqlite3.Error as exc_db:
            print(f"   [Videoteca Cache SQLite] {redactar_secretos(str(exc_db))[:120]}")

    def _registrar_diag_error(self, msg: str) -> None:
        errs = self.diagnostico.get("errores")
        if isinstance(errs, list) and len(errs) < 25:
            errs.append(redactar_secretos(msg)[:180])

    def _sumar_diag(self, clave: str, n: int) -> None:
        actual = self.diagnostico.get(clave)
        base = int(actual) if isinstance(actual, int) else 0
        self.diagnostico[clave] = base + n

    def _en_cooldown(self, url: str) -> bool:
        dom = _dominio(url)
        if not dom:
            return False
        if self._conn is not None:
            return cb_en_cooldown(self._conn, dom)
        return time.time() < _DOMAIN_COOLDOWN_MEM.get(dom, 0.0)

    def _registrar_fallo(self, url: str, status: int) -> None:
        dom = _dominio(url)
        if not dom:
            return
        if self._conn is not None:
            cb_registrar_fallo(
                self._conn,
                dom,
                status,
                umbral_fallos=_DOMAIN_UMBRAL_FALLOS,
                cooldown_s=_DOMAIN_COOLDOWN_S,
                bloquear_en_403=False,
            )
            return
        n = _DOMAIN_FAILS_MEM.get(dom, 0) + 1
        _DOMAIN_FAILS_MEM[dom] = n
        if n >= _DOMAIN_UMBRAL_FALLOS:
            _DOMAIN_COOLDOWN_MEM[dom] = time.time() + _DOMAIN_COOLDOWN_S

    def _registrar_ok(self, url: str) -> None:
        dom = _dominio(url)
        if not dom:
            return
        if self._conn is not None:
            cb_registrar_ok(self._conn, dom)
        else:
            _DOMAIN_FAILS_MEM.pop(dom, None)

    def _get(self, url: str, params: dict[str, str]) -> dict[str, object] | None:
        dom = _dominio(url)
        if self._en_cooldown(url):
            msg = f"CB cooldown activo en {dom}"
            print(f"   [Videoteca CB] {msg}")
            self._registrar_diag_error(msg)
            return None
        resp = self._transport.get_json(url, params)
        st = int(resp.get("status", 0))
        body = resp.get("body")
        if st >= 400 or st == 0 or not isinstance(body, dict):
            err_det = redactar_secretos(str(body.get("error") if isinstance(body, dict) else body))[:140]
            msg = f"HTTP {st} en {dom} ({urllib.parse.urlsplit(url).path}): {err_det}"
            print(f"   [Videoteca ERROR] {msg}")
            self._registrar_diag_error(msg)
            self._registrar_fallo(url, st)
            return None
        self._registrar_ok(url)
        return body

    def _aceptar_ambito_y_tema(
        self,
        titulo: str,
        descripcion: str,
        *,
        extra_geo: str = "",
        etiqueta_fuente: str = "",
    ) -> bool:
        todo_geo = f"{descripcion} {extra_geo}".strip()
        if self._incluir_region:
            geo_n = _limpiar(f"{titulo} {todo_geo}")
            if "murcia" not in geo_n and "salzillo" not in geo_n:
                return False
        else:
            if not _es_murcia_capital_relevante(titulo, todo_geo):
                if _es_de_otro_municipio(titulo, todo_geo):
                    self._sumar_diag("descartados_municipio", 1)
                return False
        motivo = _motivo_rechazo_tematico(titulo, descripcion)
        if motivo:
            self._sumar_diag("descartados_ruido", 1)
            if len(self._muestras_descarte) < 8 and etiqueta_fuente:
                self._muestras_descarte.append(f"[{etiqueta_fuente}] {titulo[:48]!r} -> {motivo}")
            return False
        return True

    def obtener_subtitulos_vtt_url_rtve(self, video_id: str) -> str:
        vid = str(video_id or "").strip()
        if not vid.isdigit():
            return ""
        body = self._get(f"https://www.rtve.es/api/videos/{vid}/subtitulos.json", {})
        if body is None:
            return ""
        pg = body.get("page")
        items = pg.get("items") if isinstance(pg, dict) else None
        if not isinstance(items, list):
            return ""
        for item in items:
            if not isinstance(item, dict):
                continue
            src = _extraer_url_segura(item.get("src"))
            if src and src.lower().endswith(".vtt"):
                return src
        return ""

    # -------------------------------------------------------------------------
    # MOTOR 1: cine.patrimonio.digital (WordPress REST API JSON paginado)
    # -------------------------------------------------------------------------
    def _buscar_cine_patrimonio_digital(self) -> list[HallazgoVideo]:
        salida: dict[str, HallazgoVideo] = {}
        brutos = 0
        per_page = 50
        for q_wp, eje in _CINE_PATRIMONIO_QUERIES:
            for num_pag in range(1, 4):
                body = self._get(
                    "https://cine.patrimonio.digital/wp-json/wp/v2/posts",
                    {
                        "search": q_wp,
                        "per_page": str(per_page),
                        "page": str(num_pag),
                        "_fields": "id,date,link,title,excerpt,content",
                    },
                )
                raw_posts = body.get("data") if body is not None else None
                if not isinstance(raw_posts, list) or not raw_posts:
                    break
                brutos += len(raw_posts)
                for post in raw_posts:
                    if not isinstance(post, dict):
                        continue
                    pid = _extraer_str(post.get("id"))
                    if not pid:
                        continue
                    vkey = hash_estable(f"CINEPD::{pid}", 20)
                    if vkey in self._tombstones:
                        self._sumar_diag("omitidos_tombstone", 1)
                        continue
                    link = _extraer_url_segura(post.get("link"))
                    tit_obj = post.get("title")
                    tit_raw = _limpiar_html_texto(tit_obj.get("rendered") if isinstance(tit_obj, dict) else tit_obj)
                    exc_obj = post.get("excerpt")
                    cnt_obj = post.get("content")
                    exc_txt = _limpiar_html_texto(exc_obj.get("rendered") if isinstance(exc_obj, dict) else exc_obj)
                    cnt_html = str(cnt_obj.get("rendered") if isinstance(cnt_obj, dict) else (cnt_obj or ""))
                    cnt_txt = _limpiar_html_texto(cnt_html)
                    desc = exc_txt if len(exc_txt) >= 60 else cnt_txt[:580]

                    if not tit_raw:
                        continue
                    if not self._aceptar_ambito_y_tema(
                        tit_raw, desc, extra_geo="Murcia", etiqueta_fuente="CINEPD"
                    ):
                        continue

                    m_yt = re.search(
                        r"(?:youtube(?:-nocookie)?\.com/(?:embed/|watch\?v=|v/)|youtu\.be/|i\.ytimg\.com/vi/)([A-Za-z0-9_-]{11})",
                        cnt_html,
                    )
                    yt_id = m_yt.group(1) if m_yt is not None else ""
                    fecha_raw = _extraer_str(post.get("date"))
                    anio_hist = _extraer_anio(f"{tit_raw} {desc}", fallback=9999)
                    if anio_hist == 9999:
                        anio_hist = _extraer_anio(fecha_raw, fallback=9999)
                    tipo_s, sc_s = _puntuar_suceso_video(tit_raw, desc, eje)
                    if "cine domestico" in _limpiar(f"{tit_raw} {desc}"):
                        sc_s = min(100, sc_s + 14)

                    ext_id = f"{pid}:{yt_id}" if yt_id else pid
                    hv = HallazgoVideo(
                        video_key=vkey,
                        fuente="mediateca_regmurcia",
                        id_externo=ext_id,
                        anio=anio_hist,
                        fecha_doc=fecha_raw[:10],
                        titulo=tit_raw[:220],
                        descripcion=desc[:600],
                        cofradia_key=_clasificar_cofradia_video(f"{tit_raw} {desc}"),
                        tipo_suceso=tipo_s,
                        score_suceso=sc_s,
                        url_ficha=link or (f"https://www.youtube.com/watch?v={yt_id}" if yt_id else ""),
                        url_descarga_directa="",
                        licencia_raw="Fundación Integra / Cine Patrimonio Digital (solicitar autorización)",
                        derechos_video=ld.clasificar_derechos_video("mediateca_regmurcia", "Fundación Integra"),
                        duracion_s=0,
                        resolucion="",
                        es_murcia_capital=_es_murcia_capital_relevante(tit_raw, f"{desc} Murcia"),
                    )
                    salida[hv.video_key] = hv
                if len(raw_posts) < per_page:
                    break

        res = list(salida.values())
        print(f"   [Videoteca CINEPD] posts_brutos={brutos} -> aceptados={len(res)}")
        self._sumar_diag("cine_patrimonio_hits", len(res))
        return res

    # -------------------------------------------------------------------------
    # MOTOR 2: regmurcia.com (captura directa de enlace MediatecaCRM/ServletLink)
    # -------------------------------------------------------------------------
    def _parsear_pagina_regmurcia_videos(
        self, html_txt: str, url_base: str, eje_origen: str
    ) -> tuple[list[HallazgoVideo], list[str]]:
        if not html_txt:
            return [], []
        salida: list[HallazgoVideo] = []
        vistos_ids: set[str] = set()
        pat = re.compile(
            r"href=[\"']([^\"']*MediatecaCRM/ServletLink\?[^\"']*?\bid=(\d+)[^\"']*)[\"'][^>]*>"
            r"([\s\S]{0,1600}?)"
            r"(?:Duraci[oó]n\s*:\s*([0-9hms:]+)|(?=MediatecaCRM/ServletLink)|$)",
            re.I,
        )
        for m in pat.finditer(html_txt):
            raw_href = html.unescape(m.group(1) or "").strip()
            mid = m.group(2)
            if mid in vistos_ids:
                continue
            vkey = hash_estable(f"REGMURCIA::{mid}", 20)
            if vkey in self._tombstones:
                self._sumar_diag("omitidos_tombstone", 1)
                continue
            bloque_raw = m.group(3) or ""
            dur_raw = m.group(4) or ""
            txt_limpio = _limpiar_html_texto(bloque_raw)
            if len(txt_limpio) < 8:
                continue
            partes = txt_limpio.split(".", 1)
            tit = partes[0].strip()[:200]
            desc = (partes[1].strip() if len(partes) > 1 else txt_limpio)[:550]
            if not self._aceptar_ambito_y_tema(
                tit, desc, extra_geo="Murcia", etiqueta_fuente="REGMURCIA"
            ):
                continue
            vistos_ids.add(mid)
            url_media = urllib.parse.urljoin(url_base, raw_href)
            if not url_publica_segura(url_media, verificar_dns=False):
                url_media = ""
            anio = _extraer_anio(f"{tit} {desc}")
            tipo_suc, sc_suc = _puntuar_suceso_video(tit, desc, eje_origen)
            derechos = ld.clasificar_derechos_video(
                "mediateca_regmurcia",
                "Fundación Integra - Región de Murcia Digital",
            )
            salida.append(
                HallazgoVideo(
                    video_key=vkey,
                    fuente="mediateca_regmurcia",
                    id_externo=mid,
                    anio=anio,
                    fecha_doc=str(anio) if anio < 9999 else "",
                    titulo=tit,
                    descripcion=desc,
                    cofradia_key=_clasificar_cofradia_video(f"{tit} {desc}"),
                    tipo_suceso=tipo_suc,
                    score_suceso=sc_suc,
                    url_ficha=url_media or url_base,
                    url_descarga_directa=url_media if url_media.startswith("https://") else "",
                    licencia_raw="Fundación Integra / Región de Murcia Digital (solicitar autorización)",
                    derechos_video=derechos,
                    duracion_s=_extraer_duracion_s(dur_raw),
                    resolucion="",
                    es_murcia_capital=_es_murcia_capital_relevante(tit, f"{desc} Murcia"),
                )
            )

        enlaces_nav: list[str] = []
        for href, texto in re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>([\s\S]{0,160}?)</a>', html_txt, re.I):
            t_nav = _limpiar(_limpiar_html_texto(texto))
            if any(k in t_nav for k in ("video", "siguiente", "salzillo", "semana santa")) or (
                t_nav.isdigit() and int(t_nav) <= 6
            ):
                full_u = _sin_fragmento_url(urllib.parse.urljoin(url_base, html.unescape(href.strip())))
                if "regmurcia.com/" in full_u.lower() and full_u not in enlaces_nav:
                    enlaces_nav.append(full_u)
        return salida, enlaces_nav[:10]

    def _buscar_regmurcia_directo(self) -> list[HallazgoVideo]:
        hallados: dict[str, HallazgoVideo] = {}
        cola: list[str] = [_sin_fragmento_url(u) for u in _REGMURCIA_SEED_URLS]
        visitadas: set[str] = set()
        max_fetches = 12
        bytes_tot = 0

        while cola and len(visitadas) < max_fetches:
            u = cola.pop(0)
            if u in visitadas:
                continue
            visitadas.add(u)
            html_txt = _fetch_html_seguro(u, timeout_s=12.0)
            if not html_txt:
                continue
            bytes_tot += len(html_txt)
            videos, nav_urls = self._parsear_pagina_regmurcia_videos(html_txt, u, "curiosidades_costumbres")
            for hv in videos:
                hallados[hv.video_key] = hv
            for nu in nav_urls:
                if nu not in visitadas and nu not in cola:
                    cola.append(nu)

        res = list(hallados.values())
        print(f"   [Videoteca RegMurcia] pags={len(visitadas)} bytes={bytes_tot} -> aceptados={len(res)}")
        self._sumar_diag("regmurcia_hits", len(res))
        return res

    # -------------------------------------------------------------------------
    # MOTOR 3: YouTube vía yt-dlp (16 búsquedas rotativas + licencia CC en nuevos)
    # -------------------------------------------------------------------------
    def _seleccionar_queries_ytdlp(self) -> list[tuple[str, str, str]]:
        total = len(_YTDLP_QUERIES)
        if total <= _YTDLP_LOTES_POR_TURNO:
            return list(_YTDLP_QUERIES)
        raw_cur = kv_get(self._conn, "yt_query_cursor", "0") if self._conn is not None else "0"
        idx = int(raw_cur) % total if raw_cur.isdigit() else 0
        if self._conn is not None:
            kv_set(self._conn, "yt_query_cursor", str((idx + _YTDLP_LOTES_POR_TURNO) % total), namespace="videoteca")
        rot = _YTDLP_QUERIES[idx:] + _YTDLP_QUERIES[:idx]
        return list(rot[:_YTDLP_LOTES_POR_TURNO])

    def _buscar_youtube_ytdlp(self) -> list[HallazgoVideo]:
        ytdlp_bin = shutil.which("yt-dlp")
        if not ytdlp_bin:
            return []

        salida: dict[str, HallazgoVideo] = {}
        brutos = 0
        licencias_verificadas = 0
        for _, eje, q_yt in self._seleccionar_queries_ytdlp():
            cmd = [
                ytdlp_bin,
                "--flat-playlist",
                "--dump-single-json",
                "--no-warnings",
                "--ignore-errors",
                "--socket-timeout",
                "10",
                f"ytsearch15:{q_yt}",
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
            except (subprocess.TimeoutExpired, OSError):
                self._registrar_diag_error(f"yt-dlp timeout/error en '{q_yt[:30]}'")
                continue
            if not proc.stdout.strip().startswith("{"):
                err_s = redactar_secretos((proc.stderr or "").replace("\n", " "))[:110]
                if err_s:
                    self._registrar_diag_error(f"yt-dlp: {err_s}")
                continue
            try:
                dec: object = json.loads(proc.stdout)
            except json.JSONDecodeError:
                continue
            entries = dec.get("entries") if isinstance(dec, dict) else None
            if not isinstance(entries, list):
                continue
            brutos += len(entries)

            for ent in entries:
                if not isinstance(ent, dict):
                    continue
                yid = _extraer_str(ent.get("id"))
                tit = _extraer_str(ent.get("title"))
                desc = _extraer_str(ent.get("description"))
                uploader = _extraer_str(ent.get("uploader") or ent.get("channel"))
                wurl = _extraer_url_segura(ent.get("url") or ent.get("webpage_url")) or (
                    f"https://www.youtube.com/watch?v={yid}" if yid else ""
                )
                if not yid or not tit or not wurl:
                    continue
                vkey = hash_estable(f"YT::{yid}", 20)
                if vkey in self._tombstones:
                    self._sumar_diag("omitidos_tombstone", 1)
                    continue
                if not self._aceptar_ambito_y_tema(
                    tit, desc, extra_geo=uploader, etiqueta_fuente="YTDLP"
                ):
                    continue

                lic_real = _extraer_str(ent.get("license"))
                udate = _extraer_str(ent.get("upload_date"))
                dur_s = _extraer_duracion_s(ent.get("duration"))
                if vkey in self._existing_keys:
                    self._sumar_diag("yt_lic_saltadas_cache", 1)
                elif not lic_real and licencias_verificadas < 16:
                    licencias_verificadas += 1
                    l2, d2, u2, dur2 = _verificar_licencia_youtube_ytdlp(ytdlp_bin, wurl)
                    if l2:
                        lic_real = l2
                    if d2 and len(d2) > len(desc):
                        desc = d2
                    if u2 and not udate:
                        udate = u2
                    if dur2 > 0 and dur_s == 0:
                        dur_s = dur2

                derechos = ld.clasificar_derechos_video("youtube_archivo", lic_real)
                if derechos == "CC_BY_OK":
                    self._sumar_diag("youtube_cc_ok", 1)

                anio = _extraer_anio(f"{tit} {desc}")
                if anio == 9999:
                    anio = _extraer_anio(udate, fallback=9999)
                tipo_s, sc_s = _puntuar_suceso_video(tit, desc, eje)
                if "no-do" in _limpiar(tit) or "1948" in tit or "1945" in tit or "cine domestico" in _limpiar(tit):
                    sc_s = min(100, sc_s + 16)

                hv = HallazgoVideo(
                    video_key=vkey,
                    fuente="youtube_archivo",
                    id_externo=yid,
                    anio=anio,
                    fecha_doc=udate[:8],
                    titulo=tit[:220],
                    descripcion=(f"[{uploader}] {desc}" if uploader else desc)[:600],
                    cofradia_key=_clasificar_cofradia_video(f"{tit} {desc}"),
                    tipo_suceso=tipo_s,
                    score_suceso=sc_s,
                    url_ficha=wurl,
                    url_descarga_directa="",
                    licencia_raw=lic_real or f"YouTube / {uploader or 'Canal'} (verificar/solicitar cesión)",
                    derechos_video=derechos,
                    duracion_s=dur_s,
                    resolucion="",
                    es_murcia_capital=_es_murcia_capital_relevante(tit, f"{desc} {uploader}"),
                )
                salida[hv.video_key] = hv

        res = list(salida.values())
        print(
            f"   [Videoteca YT-DLP] brutos={brutos} -> aceptados={len(res)} "
            f"(lic_verificadas={licencias_verificadas}, saltadas_cache={self.diagnostico['yt_lic_saltadas_cache']})"
        )
        self._sumar_diag("youtube_ytdlp_hits", len(res))
        return res

    # -------------------------------------------------------------------------
    # MOTOR 4: RTVE Play API
    # -------------------------------------------------------------------------
    def _parsear_item_rtve(
        self,
        item: dict[str, object],
        eje_origen: str,
        prog_fallback: str = "",
    ) -> HallazgoVideo | None:
        vid = _extraer_str(item.get("id"))
        if not vid:
            return None
        vkey = hash_estable(f"RTVE::{vid}", 20)
        if vkey in self._tombstones:
            self._sumar_diag("omitidos_tombstone", 1)
            return None
        titulo = _extraer_str(item.get("longTitle")) or _extraer_str(item.get("title"))
        desc = _extraer_str(item.get("shortDescription")) or _extraer_str(item.get("description"))
        prog_obj = item.get("programInfo")
        prog_title = (
            _extraer_str(prog_obj.get("title")) if isinstance(prog_obj, dict) else prog_fallback
        )
        if not self._aceptar_ambito_y_tema(
            titulo, desc, extra_geo=prog_title, etiqueta_fuente=f"RTVE-{prog_fallback[:8]}"
        ):
            return None

        contexto = f"{prog_title} {desc}".strip()
        fecha_raw = _extraer_str(item.get("broadcastDate")) or _extraer_str(item.get("publicationDate"))
        anio = _extraer_anio(f"{fecha_raw} {titulo}")
        dur_raw = _extraer_duracion_s(item.get("duration"))
        dur_s = dur_raw // 1000 if dur_raw > 10000 else dur_raw
        url_html = _extraer_url_segura(item.get("htmlUrl")) or f"https://www.rtve.es/v/{urllib.parse.quote(vid, safe='')}"

        p_norm = _limpiar(f"{prog_title} {titulo}")
        fuente_tag = (
            "rtve_noticias_murcia"
            if ("noticias" in p_norm or "informativo" in p_norm) and "murcia" in p_norm
            else ("rtve_nodo_archivo" if ("no-do" in p_norm or "nodo" in p_norm) else "rtve_archivo")
        )
        tipo_suc, sc_suc = _puntuar_suceso_video(titulo, desc, eje_origen)
        derechos = ld.clasificar_derechos_video(fuente_tag, "RTVE / Filmoteca Española")
        return HallazgoVideo(
            video_key=vkey,
            fuente=fuente_tag,
            id_externo=vid,
            anio=anio,
            fecha_doc=fecha_raw[:20],
            titulo=titulo[:220],
            descripcion=(f"[{prog_title}] {desc}" if prog_title else desc)[:600],
            cofradia_key=_clasificar_cofradia_video(f"{titulo} {contexto}"),
            tipo_suceso=tipo_suc,
            score_suceso=sc_suc,
            url_ficha=url_html,
            url_descarga_directa="",
            licencia_raw="RTVE / Filmoteca Española (solicitar autorización)",
            derechos_video=derechos,
            duracion_s=dur_s,
            resolucion="",
            es_murcia_capital=_es_murcia_capital_relevante(titulo, contexto),
        )

    def _descubrir_programas_rtve(self) -> list[tuple[str, str]]:
        if self._rtve_program_ids is not None:
            return self._rtve_program_ids

        if self._conn is not None:
            raw_cache = kv_get(self._conn, _RTVE_PROG_CACHE_KV, "")
            if raw_cache:
                try:
                    dec: object = json.loads(raw_cache)
                    if isinstance(dec, list) and dec:
                        pares: list[tuple[str, str]] = []
                        for el in dec:
                            if isinstance(el, list) and len(el) == 2:
                                pares.append((str(el[0]), str(el[1])))
                        if pares:
                            self._rtve_program_ids = pares
                            return pares
                except json.JSONDecodeError as exc_j:
                    self._registrar_diag_error(f"Cache RTVE inválida: {exc_j}")

        encontrados: dict[str, str] = {pid: nom for pid, nom in RTVE_PROGRAMAS_SEED}
        for letra in _RTVE_LETRAS_ARCHIVO:
            body = self._get(
                "https://www.rtve.es/api/programas.json",
                {"startWithLetter": letra, "size": "100", "page": "1"},
            )
            if body is None:
                continue
            page = body.get("page")
            items = page.get("items") if isinstance(page, dict) else None
            if not isinstance(items, list):
                continue
            for it in items:
                if not isinstance(it, dict):
                    continue
                pid = _extraer_str(it.get("id"))
                nom = _extraer_str(it.get("name")) or _extraer_str(it.get("title"))
                nom_n = _limpiar(nom)
                if not pid or not pid.isdigit():
                    continue
                es_murcia = "murcia" in nom_n and any(
                    k in nom_n for k in ("noticia", "informativ", "tele", "archivo", "seman")
                )
                es_archivo_nac = any(exacto in nom_n for exacto in _RTVE_NOMBRES_ARCHIVO_EXACTOS)
                if es_murcia or es_archivo_nac:
                    encontrados[pid] = nom

        lista = sorted(encontrados.items(), key=lambda x: x[0])
        self._rtve_program_ids = lista
        print(f"   [Videoteca RTVE] Programas monitorizados ({len(lista)}): {lista}")
        if self._conn is not None:
            kv_set(self._conn, _RTVE_PROG_CACHE_KV, json.dumps(lista, ensure_ascii=False), namespace="videoteca")
        return lista

    def buscar_rtve_noticias_y_nodo(
        self, query: str, eje_origen: str = "curiosidades_costumbres", size: int = 25
    ) -> list[HallazgoVideo]:
        if self._rtve_videos_cache is None:
            hallados_prog: list[HallazgoVideo] = []
            if isinstance(self._transport, UrllibJsonTransport):
                page_size = 60
                for pid, pnom in self._descubrir_programas_rtve()[:9]:
                    kv_k = f"rtve_cursor_pag_{pid}"
                    raw_p = kv_get(self._conn, kv_k, "1") if self._conn is not None else "1"
                    pag_ini = int(raw_p) if raw_p.isdigit() and int(raw_p) >= 1 else 1
                    pags_lote = 8
                    total_pags = 0
                    ultima_ok = pag_ini
                    alcanzo_fin = False

                    for num_pag in range(pag_ini, pag_ini + pags_lote):
                        body_p = self._get(
                            f"https://www.rtve.es/api/programas/{pid}/videos.json",
                            {"size": str(page_size), "page": str(num_pag)},
                        )
                        if body_p is None:
                            break
                        pg_p = body_p.get("page")
                        items_p = pg_p.get("items") if isinstance(pg_p, dict) else None
                        if not isinstance(items_p, list) or not items_p:
                            alcanzo_fin = True
                            break
                        for it_p in items_p:
                            if not isinstance(it_p, dict):
                                continue
                            hv_p = self._parsear_item_rtve(it_p, eje_origen, prog_fallback=pnom)
                            if hv_p is not None:
                                hallados_prog.append(hv_p)
                        total_pags = _extraer_int(
                            pg_p.get("totalPages") if isinstance(pg_p, dict) else 0,
                            default=0,
                        )
                        ultima_ok = num_pag
                        if (total_pags > 0 and num_pag >= total_pags) or (total_pags == 0 and len(items_p) < page_size):
                            alcanzo_fin = True
                            break
                    if self._conn is not None:
                        sig_pag = 1 if alcanzo_fin else (ultima_ok + 1)
                        kv_set(self._conn, kv_k, str(sig_pag), namespace="videoteca")
            else:
                body_direct = self._get(
                    "https://www.rtve.es/api/videos.json",
                    {"q": query, "size": str(max(1, min(size, 60))), "lang": "es"},
                )
                if body_direct is not None:
                    pg_d = body_direct.get("page")
                    items_d = pg_d.get("items") if isinstance(pg_d, dict) else None
                    if isinstance(items_d, list):
                        for it_d in items_d:
                            if isinstance(it_d, dict):
                                hv = self._parsear_item_rtve(it_d, eje_origen)
                                if hv is not None:
                                    hallados_prog.append(hv)
            dedup_rtve = {h.video_key: h for h in hallados_prog}
            self._rtve_videos_cache = list(dedup_rtve.values())
            self._sumar_diag("rtve_hits", len(self._rtve_videos_cache))

        return list(self._rtve_videos_cache)

    # -------------------------------------------------------------------------
    # MOTOR 5 y 6: Internet Archive + Wikimedia Commons
    # -------------------------------------------------------------------------
    def _parsear_doc_ia(
        self, doc: dict[str, object], eje_origen: str, resolver_mp4: bool = True
    ) -> HallazgoVideo | None:
        ident = _extraer_str(doc.get("identifier"))
        if not ident:
            return None
        vkey = hash_estable(f"IA::{ident}", 20)
        if vkey in self._tombstones:
            self._sumar_diag("omitidos_tombstone", 1)
            return None
        titulo = _extraer_str(doc.get("title"), ident)
        desc = _extraer_str(doc.get("description"))
        if not self._aceptar_ambito_y_tema(titulo, desc, etiqueta_fuente="IA"):
            return None
        fecha_raw = _extraer_str(doc.get("date")) or _extraer_str(doc.get("year"))
        anio = _extraer_int(doc.get("year"), default=_extraer_anio(f"{fecha_raw} {titulo}"))
        lic = _extraer_str(doc.get("licenseurl"))
        derechos = ld.clasificar_derechos_video("internet_archive", lic)
        tipo_suc, sc_suc = _puntuar_suceso_video(titulo, desc, eje_origen)

        dl_url = ""
        dur_s = 0
        res_str = ""
        if resolver_mp4 and ld.permite_monetizacion_video(derechos):
            if vkey in self._existing_with_dl:
                self._sumar_diag("ia_meta_saltadas_cache", 1)
            else:
                dl_url, dur_s, res_str = self.resolver_mp4_internet_archive(ident)

        return HallazgoVideo(
            video_key=vkey,
            fuente="internet_archive",
            id_externo=ident,
            anio=anio,
            fecha_doc=fecha_raw[:20],
            titulo=titulo[:220],
            descripcion=desc[:600],
            cofradia_key=_clasificar_cofradia_video(f"{titulo} {desc}"),
            tipo_suceso=tipo_suc,
            score_suceso=sc_suc,
            url_ficha=f"https://archive.org/details/{urllib.parse.quote(ident, safe='')}",
            url_descarga_directa=dl_url,
            licencia_raw=lic or "sin_especificar",
            derechos_video=derechos,
            duracion_s=dur_s,
            resolucion=res_str,
            es_murcia_capital=_es_murcia_capital_relevante(titulo, desc),
        )

    def buscar_internet_archive(
        self, query: str, eje_origen: str = "curiosidades_costumbres", rows: int = 35
    ) -> list[HallazgoVideo]:
        q_ia = _construir_query_lucene_ia(query)
        if isinstance(self._transport, UrllibJsonTransport) and q_ia in self._ia_queries_ejecutadas:
            return []
        self._ia_queries_ejecutadas.add(q_ia)

        campos = ("identifier", "title", "year", "date", "description", "licenseurl")
        qs_parts = [f"q={urllib.parse.quote(q_ia)}"]
        qs_parts.extend(f"fl[]={urllib.parse.quote(c)}" for c in campos)
        qs_parts.extend(["sort[]=year%20asc", f"rows={max(1, min(rows, 50))}", "output=json"])
        url = f"https://archive.org/advancedsearch.php?{'&'.join(qs_parts)}"
        body = self._get(url, {})
        docs: list[object] = []
        if body is not None:
            resp_obj = body.get("response")
            raw_docs = resp_obj.get("docs") if isinstance(resp_obj, dict) else None
            if isinstance(raw_docs, list):
                docs = list(raw_docs)

        if not docs and isinstance(self._transport, UrllibJsonTransport):
            body_sc = self._get(
                "https://archive.org/services/search/v1/scrape",
                {"q": q_ia, "fields": ",".join(campos), "count": "100"},
            )
            raw_items_sc = body_sc.get("items") if body_sc is not None else None
            if isinstance(raw_items_sc, list):
                docs = list(raw_items_sc)

        salida: list[HallazgoVideo] = []
        for doc in docs:
            if not isinstance(doc, dict):
                continue
            hv = self._parsear_doc_ia(doc, eje_origen, resolver_mp4=True)
            if hv is not None:
                salida.append(hv)

        self._sumar_diag("ia_hits", len(salida))
        return salida

    def resolver_mp4_internet_archive(self, identifier: str) -> tuple[str, int, str]:
        id_enc = urllib.parse.quote(identifier, safe="")
        body = self._get(f"https://archive.org/metadata/{id_enc}", {})
        if body is None:
            return "", 0, ""
        files = body.get("files")
        if not isinstance(files, list):
            return "", 0, ""
        cands: list[tuple[int, str, int, str]] = []
        for fobj in files:
            if not isinstance(fobj, dict):
                continue
            name = _extraer_str(fobj.get("name"))
            if not name.lower().endswith((".mp4", ".webm", ".ogv")):
                continue
            w = _extraer_int(fobj.get("width"))
            h = _extraer_int(fobj.get("height"))
            dur = _extraer_duracion_s(fobj.get("length"))
            peso = 3 if name.lower().endswith(".mp4") else 1
            dl_url = f"https://archive.org/download/{id_enc}/{urllib.parse.quote(name, safe='/')}"
            if not url_publica_segura(dl_url, verificar_dns=False):
                continue
            cands.append((peso * 10000 + w, dl_url, dur, f"{w}x{h}" if (w > 0 and h > 0) else ""))
        if not cands:
            return "", 0, ""
        cands.sort(key=lambda x: x[0], reverse=True)
        _, best_u, best_d, best_r = cands[0]
        return best_u, best_d, best_r

    def _parsear_pages_wikimedia(
        self,
        pages: dict[object, object],
        eje_origen: str,
        *,
        extra_geo: str = "",
    ) -> list[HallazgoVideo]:
        salida: list[HallazgoVideo] = []
        for pv in pages.values():
            if not isinstance(pv, dict):
                continue
            titulo_raw = _extraer_str(pv.get("title")).replace("File:", "")
            vkey = hash_estable(f"WMC::{titulo_raw}", 20)
            if vkey in self._tombstones:
                self._sumar_diag("omitidos_tombstone", 1)
                continue
            info_l = pv.get("imageinfo")
            if not isinstance(info_l, list) or not info_l or not isinstance(info_l[0], dict):
                continue
            ii = info_l[0]
            mime = _extraer_str(ii.get("mime")).lower()
            if "video" not in mime and not titulo_raw.lower().endswith((".webm", ".ogv", ".mp4")):
                continue
            extmeta = ii.get("extmetadata")
            ext_d = extmeta if isinstance(extmeta, dict) else {}

            def _mv(k: str, _ext: dict[str, object] = ext_d) -> str:
                entry = _ext.get(k)
                return _extraer_str(entry.get("value")) if isinstance(entry, dict) else ""

            desc = _limpiar_html_texto(_mv("ImageDescription"))
            cats = _limpiar_html_texto(_mv("Categories"))
            desc_full = f"{desc} {cats}".strip()
            if not self._aceptar_ambito_y_tema(
                titulo_raw, desc_full, extra_geo=extra_geo, etiqueta_fuente="WMC"
            ):
                continue
            lic = _mv("LicenseShortName") or _mv("LicenseUrl")
            fecha_raw = _mv("DateTimeOriginal") or _mv("DateTime")
            anio = _extraer_anio(f"{fecha_raw} {titulo_raw}")
            w = _extraer_int(ii.get("width"))
            h = _extraer_int(ii.get("height"))
            dur = _extraer_duracion_s(ii.get("duration"))
            u_dir = _extraer_url_segura(ii.get("url"))
            u_desc = _extraer_url_segura(ii.get("descriptionurl"))
            derechos = ld.clasificar_derechos_video("wikimedia_commons", lic)
            tipo_suc, sc_suc = _puntuar_suceso_video(titulo_raw, desc_full, eje_origen)
            salida.append(
                HallazgoVideo(
                    video_key=vkey,
                    fuente="wikimedia_commons",
                    id_externo=titulo_raw[:120],
                    anio=anio,
                    fecha_doc=fecha_raw[:20],
                    titulo=titulo_raw[:220],
                    descripcion=desc[:600],
                    cofradia_key=_clasificar_cofradia_video(f"{titulo_raw} {desc_full}"),
                    tipo_suceso=tipo_suc,
                    score_suceso=sc_suc,
                    url_ficha=u_desc or u_dir,
                    url_descarga_directa=u_dir if ld.permite_monetizacion_video(derechos) else "",
                    licencia_raw=lic or "sin_especificar",
                    derechos_video=derechos,
                    duracion_s=dur,
                    resolucion=f"{w}x{h}" if (w > 0 and h > 0) else "",
                    es_murcia_capital=_es_murcia_capital_relevante(titulo_raw, f"{desc_full} {extra_geo}"),
                )
            )
        return salida

    def _descubrir_subcategorias_wmc(self, categoria_raiz: str, limite: int = 3) -> list[str]:
        b_sub = self._get(
            "https://commons.wikimedia.org/w/api.php",
            {
                "action": "query",
                "list": "categorymembers",
                "cmtitle": categoria_raiz,
                "cmtype": "subcat",
                "cmlimit": str(max(1, min(limite * 2, 12))),
                "format": "json",
            },
        )
        if b_sub is None:
            return []
        q_obj = b_sub.get("query")
        cm = q_obj.get("categorymembers") if isinstance(q_obj, dict) else None
        if not isinstance(cm, list):
            return []
        subcats: list[str] = []
        for item in cm:
            if not isinstance(item, dict):
                continue
            tit = _extraer_str(item.get("title"))
            if tit.startswith("Category:"):
                subcats.append(tit)
            if len(subcats) >= limite:
                break
        return subcats

    def _recorrer_categoria_wmc(
        self,
        categoria: str,
        eje_origen: str,
        salida: dict[str, HallazgoVideo],
        max_paginas: int = 2,
    ) -> None:
        gcmcontinue = ""
        for _ in range(max_paginas):
            params: dict[str, str] = {
                "action": "query",
                "generator": "categorymembers",
                "gcmtitle": categoria,
                "gcmtype": "file",
                "gcmlimit": "50",
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "format": "json",
            }
            if gcmcontinue:
                params["gcmcontinue"] = gcmcontinue
            b_cat = self._get("https://commons.wikimedia.org/w/api.php", params)
            if b_cat is None:
                break
            qc = b_cat.get("query")
            pc = qc.get("pages") if isinstance(qc, dict) else None
            if isinstance(pc, dict):
                for hv in self._parsear_pages_wikimedia(pc, eje_origen, extra_geo="Murcia"):
                    salida[hv.video_key] = hv
            cont = b_cat.get("continue")
            gcmcontinue = _extraer_str(cont.get("gcmcontinue")) if isinstance(cont, dict) else ""
            if not gcmcontinue:
                break

    def buscar_wikimedia_commons(
        self, query: str, eje_origen: str = "curiosidades_costumbres", limit: int = 30
    ) -> list[HallazgoVideo]:
        salida: dict[str, HallazgoVideo] = {}

        body = self._get(
            "https://commons.wikimedia.org/w/api.php",
            {
                "action": "query",
                "generator": "search",
                "gsrnamespace": "6",
                "gsrsearch": f"filetype:video {query}",
                "gsrlimit": str(max(1, min(limit, 40))),
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "format": "json",
            },
        )
        if body is not None:
            q_obj = body.get("query")
            pages = q_obj.get("pages") if isinstance(q_obj, dict) else None
            if isinstance(pages, dict):
                for hv in self._parsear_pages_wikimedia(pages, eje_origen):
                    salida[hv.video_key] = hv

        if isinstance(self._transport, UrllibJsonTransport) and not self._wmc_cats_ejecutadas:
            self._wmc_cats_ejecutadas = True
            categorias_objetivo: list[str] = list(_WMC_CATEGORIAS)
            subcats_extra: list[str] = []
            for cat in _WMC_CATEGORIAS:
                for sc in self._descubrir_subcategorias_wmc(cat, limite=2):
                    if sc not in categorias_objetivo and sc not in subcats_extra:
                        subcats_extra.append(sc)
            categorias_objetivo.extend(subcats_extra[:6])
            for cat in categorias_objetivo:
                self._recorrer_categoria_wmc(cat, eje_origen, salida, max_paginas=2)

        res = list(salida.values())
        self._sumar_diag("wmc_hits", len(res))
        return res

    def buscar_europeana(
        self, query: str, eje_origen: str = "curiosidades_costumbres", rows: int = 20
    ) -> list[HallazgoVideo]:
        if not self._europeana_key:
            return []
        body = self._get(
            "https://api.europeana.eu/record/v2/search.json",
            {
                "wskey": self._europeana_key,
                "query": query,
                "qf": "TYPE:VIDEO",
                "reusability": "open",
                "rows": str(max(1, min(rows, 50))),
                "profile": "standard",
            },
        )
        if body is None:
            return []
        items = body.get("items")
        if not isinstance(items, list):
            return []

        salida: list[HallazgoVideo] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            eid = _extraer_str(item.get("id"))
            if not eid:
                continue
            vkey = hash_estable(f"EUR::{eid}", 20)
            if vkey in self._tombstones:
                self._sumar_diag("omitidos_tombstone", 1)
                continue
            titulo = _extraer_str(item.get("title"), eid)
            desc = _extraer_str(item.get("dcDescription"))
            if not self._aceptar_ambito_y_tema(titulo, desc, etiqueta_fuente="EUR"):
                continue
            fecha_raw = _extraer_str(item.get("year"))
            anio = _extraer_anio(f"{fecha_raw} {titulo}")
            rights = _extraer_str(item.get("rights"))
            u_ficha = _extraer_url_segura(item.get("guid")) or f"https://www.europeana.eu/item{eid}"
            shown = _extraer_url_segura(item.get("edmIsShownBy"))
            try:
                shown_path = urllib.parse.urlsplit(shown).path.lower() if shown else ""
            except ValueError:
                shown_path = ""
            derechos = ld.clasificar_derechos_video("europeana", rights)
            tipo_suc, sc_suc = _puntuar_suceso_video(titulo, desc, eje_origen)
            salida.append(
                HallazgoVideo(
                    video_key=vkey,
                    fuente="europeana",
                    id_externo=eid,
                    anio=anio,
                    fecha_doc=fecha_raw[:20],
                    titulo=titulo[:220],
                    descripcion=desc[:600],
                    cofradia_key=_clasificar_cofradia_video(f"{titulo} {desc}"),
                    tipo_suceso=tipo_suc,
                    score_suceso=sc_suc,
                    url_ficha=u_ficha,
                    url_descarga_directa=(
                        shown if (ld.permite_monetizacion_video(derechos) and shown_path.endswith((".mp4", ".webm"))) else ""
                    ),
                    licencia_raw=rights or "sin_especificar",
                    derechos_video=derechos,
                    duracion_s=0,
                    resolucion="",
                    es_murcia_capital=_es_murcia_capital_relevante(titulo, desc),
                )
            )
        self._sumar_diag("europeana_hits", len(salida))
        return salida

    def cargar_catalogo_json(
        self, ruta_json: Path, fuente_nombre: str, licencia_defecto: str
    ) -> list[HallazgoVideo]:
        if not ruta_json.is_file():
            return []
        try:
            decoded: object = json.loads(ruta_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        lista = decoded.get("items") if isinstance(decoded, dict) else decoded
        if not isinstance(lista, list):
            return []

        salida: list[HallazgoVideo] = []
        for idx, item in enumerate(lista, start=1):
            if not isinstance(item, dict):
                continue
            ext_id = _extraer_str(item.get("id"), f"item_{idx}")
            vkey = hash_estable(f"{fuente_nombre}::{ext_id}", 20)
            if vkey in self._tombstones:
                self._sumar_diag("omitidos_tombstone", 1)
                continue
            titulo = _extraer_str(item.get("titulo"))
            desc = _extraer_str(item.get("descripcion"))
            if not titulo or not self._aceptar_ambito_y_tema(titulo, desc, etiqueta_fuente="JSON"):
                continue
            fecha_raw = _extraer_str(item.get("fecha"))
            anio = _extraer_int(item.get("anio"), default=_extraer_anio(f"{fecha_raw} {titulo}"))
            lic = _extraer_str(item.get("licencia"), licencia_defecto)
            derechos = ld.clasificar_derechos_video(fuente_nombre, lic)
            tipo_suc, sc_suc = _puntuar_suceso_video(titulo, desc, _extraer_str(item.get("tipo_suceso"), "general"))
            u_dl = _extraer_url_segura(item.get("url_descarga_directa"))
            salida.append(
                HallazgoVideo(
                    video_key=vkey,
                    fuente=fuente_nombre,
                    id_externo=ext_id,
                    anio=anio,
                    fecha_doc=fecha_raw[:20],
                    titulo=titulo[:220],
                    descripcion=desc[:600],
                    cofradia_key=_clasificar_cofradia_video(f"{titulo} {desc}"),
                    tipo_suceso=tipo_suc,
                    score_suceso=sc_suc,
                    url_ficha=_extraer_url_segura(item.get("url_ficha")),
                    url_descarga_directa=u_dl if ld.permite_monetizacion_video(derechos) else "",
                    licencia_raw=lic,
                    derechos_video=derechos,
                    duracion_s=_extraer_duracion_s(item.get("duracion_s")),
                    resolucion=_extraer_str(item.get("resolucion")),
                    es_murcia_capital=_es_murcia_capital_relevante(titulo, desc),
                )
            )
        return salida

    def _ejecutar_motores_directos_vivos(self) -> list[HallazgoVideo]:
        if self._motores_extra_cache is not None:
            return self._motores_extra_cache
        if not isinstance(self._transport, UrllibJsonTransport):
            self._motores_extra_cache = []
            return []

        combinados = (
            self._buscar_cine_patrimonio_digital()
            + self._buscar_regmurcia_directo()
            + self._buscar_youtube_ytdlp()
        )
        self._motores_extra_cache = combinados
        return combinados

    def ejecutar_barrido(
        self,
        misiones: tuple[tuple[str, tuple[str, ...]], ...] = MISIONES_CAZA_VIDEO,
        *,
        catalogo_videorepo_json: Path | None = None,
        catalogo_mediateca_json: Path | None = None,
        catalogo_filmoteca_json: Path | None = None,
        max_queries_por_eje: int = 0,
    ) -> list[HallazgoVideo]:
        mapa: dict[str, HallazgoVideo] = {}
        queries_vistas: set[str] = set()

        for eje, queries in misiones:
            lote_q = queries[:max_queries_por_eje] if max_queries_por_eje > 0 else queries
            for q in lote_q:
                q_norm = _limpiar(q)
                if q_norm in queries_vistas:
                    continue
                queries_vistas.add(q_norm)
                for item in (
                    self.buscar_rtve_noticias_y_nodo(q, eje_origen=eje)
                    + self.buscar_internet_archive(q, eje_origen=eje)
                    + self.buscar_wikimedia_commons(q, eje_origen=eje)
                    + self.buscar_europeana(q, eje_origen=eje)
                ):
                    prev = mapa.get(item.video_key)
                    if prev is None or item.score_suceso > prev.score_suceso:
                        mapa[item.video_key] = item

        for item in self._ejecutar_motores_directos_vivos():
            prev = mapa.get(item.video_key)
            if prev is None or item.score_suceso > prev.score_suceso:
                mapa[item.video_key] = item

        if catalogo_videorepo_json is not None:
            for item in self.cargar_catalogo_json(
                catalogo_videorepo_json, "videorepositorio_murcia_4k", "CC0 / Public Domain Mark 1.0"
            ):
                mapa.setdefault(item.video_key, item)
        if catalogo_mediateca_json is not None:
            for item in self.cargar_catalogo_json(
                catalogo_mediateca_json, "mediateca_regmurcia", "Fundación Integra - verificar licencia"
            ):
                mapa.setdefault(item.video_key, item)
        if catalogo_filmoteca_json is not None:
            for item in self.cargar_catalogo_json(
                catalogo_filmoteca_json, "filmoteca_regional_murcia", "Filmoteca Regional - solicitar cesión"
            ):
                mapa.setdefault(item.video_key, item)

        if self._muestras_descarte:
            print(f"   [Videoteca Muestras Descarte] {self._muestras_descarte}")

        return sorted(
            mapa.values(),
            key=lambda h: (
                h.anio,
                0 if h.es_murcia_capital else 1,
                -h.score_suceso,
                0 if h.apto_descarga_auto() else 1,
                h.titulo.lower(),
            ),
        )


def purgar_ruido_no_ss_sqlite(
    conn: sqlite3.Connection, *, incluir_region: bool = False
) -> int:
    rows = conn.execute(
        """
        SELECT video_key, titulo, descripcion
        FROM videoteca_indice
        WHERE estado = 'INDEXADO' AND drive_clip_count = 0
        """
    ).fetchall()
    ahora = utc_now_iso()
    marcados = 0
    muestras: list[str] = []
    for r in rows:
        vk = str(r["video_key"])
        tit = str(r["titulo"] or "")
        desc = str(r["descripcion"] or "")
        ambito_ok = (
            ("murcia" in _limpiar(f"{tit} {desc}") or "salzillo" in _limpiar(f"{tit} {desc}"))
            if incluir_region
            else _es_murcia_capital_relevante(tit, desc)
        )
        if not ambito_ok or not _es_semana_santa_o_salzillo_estricto(tit, desc):
            conn.execute(
                """
                UPDATE videoteca_indice
                SET estado = 'IGNORAR', score_suceso = 0, actualizado_en = ?
                WHERE video_key = ? AND estado = 'INDEXADO'
                """,
                (ahora, vk),
            )
            marcados += 1
            if len(muestras) < 5:
                muestras.append(tit[:70])
    if marcados:
        conn.commit()
        print(f"   [Videoteca Limpieza] {marcados} vídeo(s) fuera de SS/Salzillo marcados como IGNORAR: {muestras}")
    return marcados


def persistir_hallazgos_sqlite(conn: sqlite3.Connection, hallazgos: list[HallazgoVideo]) -> int:
    ahora = utc_now_iso()
    nuevos = 0
    for h in hallazgos:
        if es_tombstone_videoteca(conn, h.video_key):
            continue
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO videoteca_indice (
                video_key, fuente, id_externo, anio, fecha_doc, titulo, descripcion,
                cofradia_key, tipo_suceso, score_suceso, url_ficha, url_descarga_directa,
                licencia_raw, derechos_video, duracion_s, resolucion, es_murcia_capital,
                drive_clip_count, estado, actualizado_en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'INDEXADO', ?)
            """,
            (
                h.video_key,
                h.fuente,
                h.id_externo,
                h.anio,
                h.fecha_doc,
                h.titulo,
                h.descripcion,
                h.cofradia_key,
                h.tipo_suceso,
                int(h.score_suceso),
                h.url_ficha,
                h.url_descarga_directa,
                h.licencia_raw,
                h.derechos_video,
                h.duracion_s,
                h.resolucion,
                1 if h.es_murcia_capital else 0,
                ahora,
            ),
        )
        if cur.rowcount > 0:
            nuevos += 1
        else:
            conn.execute(
                """
                UPDATE videoteca_indice
                SET score_suceso = MAX(score_suceso, ?),
                    derechos_video = CASE
                        WHEN derechos_video IN ('SOLICITAR_CESION', 'REFERENCIA_EXTERNA') AND ? IN ('DOMINIO_PUBLICO_OK', 'CC_BY_OK')
                        THEN ? ELSE derechos_video END,
                    url_ficha = CASE WHEN url_ficha = '' THEN ? ELSE url_ficha END,
                    url_descarga_directa = CASE WHEN url_descarga_directa = '' THEN ? ELSE url_descarga_directa END,
                    duracion_s = CASE WHEN duracion_s = 0 THEN ? ELSE duracion_s END,
                    resolucion = CASE WHEN resolucion = '' THEN ? ELSE resolucion END
                WHERE video_key = ?
                """,
                (
                    int(h.score_suceso),
                    h.derechos_video,
                    h.derechos_video,
                    h.url_ficha,
                    h.url_descarga_directa,
                    h.duracion_s,
                    h.resolucion,
                    h.video_key,
                ),
            )
    conn.commit()
    return nuevos


def obtener_cola_cronologica(
    conn: sqlite3.Connection,
    *,
    solo_descargables: bool = True,
    limite: int = 10,
) -> list[dict[str, object]]:
    """Prioriza AUTORIZADO y URL directa HTTPS real antes que páginas HTML/yt-dlp."""
    lim_ok = max(1, min(limite, 100))
    if solo_descargables:
        rows = conn.execute(
            """
            SELECT * FROM videoteca_indice
            WHERE (
                estado = 'AUTORIZADO'
                OR (
                    estado IN ('INDEXADO', 'PRIORIZAR')
                    AND derechos_video IN ('DOMINIO_PUBLICO_OK', 'CC_BY_OK', 'AUTORIZADO_ARCHIVO', 'PROPIO_CEDIDO')
                )
            )
              AND (url_descarga_directa LIKE 'https://%' OR url_ficha LIKE 'https://%')
            ORDER BY
                CASE WHEN estado = 'AUTORIZADO' THEN 0 WHEN estado = 'PRIORIZAR' THEN 1 ELSE 2 END ASC,
                CASE WHEN url_descarga_directa LIKE 'https://%' THEN 0 ELSE 1 END ASC,
                anio ASC,
                es_murcia_capital DESC,
                score_suceso DESC,
                video_key ASC
            LIMIT ?
            """,
            (lim_ok,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT * FROM videoteca_indice
            WHERE estado IN ('INDEXADO', 'PRIORIZAR', 'AUTORIZADO')
              AND (url_descarga_directa LIKE 'https://%' OR url_ficha LIKE 'https://%')
            ORDER BY
                CASE WHEN estado = 'AUTORIZADO' THEN 0 WHEN estado = 'PRIORIZAR' THEN 1 ELSE 2 END ASC,
                CASE WHEN url_descarga_directa LIKE 'https://%' THEN 0 ELSE 1 END ASC,
                anio ASC,
                es_murcia_capital DESC,
                score_suceso DESC,
                video_key ASC
            LIMIT ?
            """,
            (lim_ok,),
        ).fetchall()
    return [{k: row[k] for k in row.keys()} for row in rows]


def eliminar_video_cascada(
    conn: sqlite3.Connection,
    video_key: str,
    *,
    cliente_sheets: SheetsClienteSeguro | None = None,
    motivo: str = "borrado_editor",
) -> dict[str, int]:
    """Borra definitivamente un vídeo y sus clips en SQLite, Drive y Sheets + deja lápida."""
    vk = str(video_key or "").strip()
    stats = {"clips_borrados_db": 0, "clips_drive_trash": 0, "filas_sheets_borradas": 0}
    if not vk:
        return stats

    clips_rows = conn.execute(
        "SELECT clip_id, ruta_mp4, drive_file_id FROM videoteca_clips WHERE video_key = ?",
        (vk,),
    ).fetchall()
    clip_ids_borrar: set[str] = set()
    for cr in clips_rows:
        cid = str(cr["clip_id"] or "").strip()
        if cid:
            clip_ids_borrar.add(cid)
            registrar_tombstone_videoteca(conn, cid, "clip", motivo=motivo)
        ruta_raw = str(cr["ruta_mp4"] or "").strip()
        drive_id = str(cr["drive_file_id"] or "").strip() or ruta_raw
        if drive_id and ("drive.google.com" in drive_id or re.fullmatch(r"[A-Za-z0-9_-]{15,120}", drive_id)):
            ok_tr, _ = eliminar_archivo_drive_seguro(drive_id)
            if ok_tr:
                stats["clips_drive_trash"] += 1
        elif ruta_raw and "://" not in ruta_raw:
            p_loc = Path(ruta_raw)
            if p_loc.is_file() and ".." not in p_loc.parts:
                p_loc.unlink(missing_ok=True)

    cur_c = conn.execute("DELETE FROM videoteca_clips WHERE video_key = ?", (vk,))
    stats["clips_borrados_db"] = max(0, cur_c.rowcount)
    conn.execute("DELETE FROM videoteca_indice WHERE video_key = ?", (vk,))
    registrar_tombstone_videoteca(conn, vk, "video", motivo=motivo)
    conn.commit()

    if cliente_sheets is not None:
        stats["filas_sheets_borradas"] += cliente_sheets.eliminar_filas_por_clave(
            TABS_REALES["videoteca_indice"],
            {vk},
            col_clave=0,
        )
        if clip_ids_borrar:
            stats["filas_sheets_borradas"] += cliente_sheets.eliminar_filas_por_clave(
                TABS_REALES["videoteca_clips"],
                clip_ids_borrar,
                col_clave=0,
            )
    return stats


def _importar_cambios_humanos_sheets(conn: sqlite3.Connection, cliente: SheetsClienteSeguro) -> int:
    tab_idx = TABS_REALES["videoteca_indice"]
    if tab_idx not in cliente.listar_pestanas():
        return 0
    rows = cliente.leer_rango(tab_idx, "A2:K5000")
    aplicados = 0
    ahora = utc_now_iso()
    col_key = IDX_VIDEOTECA_INDICE["video_key"]
    col_est = IDX_VIDEOTECA_INDICE["estado"]
    claves_borrar: list[str] = []

    for row in rows:
        if len(row) <= max(col_key, col_est):
            continue
        vk = row[col_key].strip()
        est = row[col_est].strip().upper()
        if not vk:
            continue
        if est in _ESTADOS_BORRADO_INDICE:
            claves_borrar.append(vk)
            continue
        if est not in _ESTADOS_HUMANOS_INDICE:
            continue
        est_db = "INDEXADO" if est == "REPROCESAR" else est
        if est_db == "AUTORIZADO":
            cur = conn.execute(
                """
                UPDATE videoteca_indice
                SET estado = 'AUTORIZADO', derechos_video = 'AUTORIZADO_ARCHIVO', actualizado_en = ?
                WHERE video_key = ? AND (estado != 'AUTORIZADO' OR derechos_video != 'AUTORIZADO_ARCHIVO')
                """,
                (ahora, vk),
            )
        else:
            cur = conn.execute(
                "UPDATE videoteca_indice SET estado = ?, actualizado_en = ? WHERE video_key = ? AND estado != ?",
                (est_db, ahora, vk, est_db),
            )
        if cur.rowcount > 0:
            aplicados += 1
    if aplicados:
        conn.commit()

    for vk_del in claves_borrar:
        eliminar_video_cascada(
            conn,
            vk_del,
            cliente_sheets=cliente,
            motivo="borrado_desde_sheets_suite",
        )
        aplicados += 1
    return aplicados


def sincronizar_videoteca_indice_y_permisos_sheets(
    conn: sqlite3.Connection,
    solicitudes_perm: list[dict[str, object]],
    *,
    cliente: SheetsClienteSeguro | None = None,
    importar_humanos: bool = True,
) -> tuple[bool, dict[str, int]]:
    cli = cliente if cliente is not None else SheetsClienteSeguro.desde_entorno()
    resumen = {"humanos_importados": 0, "indice_ins": 0, "indice_upd": 0, "perm_ins": 0, "perm_upd": 0}
    if cli is None:
        return False, resumen

    try:
        if importar_humanos:
            resumen["humanos_importados"] = _importar_cambios_humanos_sheets(conn, cli)

        all_rows = conn.execute(
            """
            SELECT * FROM videoteca_indice
            WHERE video_key NOT IN (SELECT item_key FROM videoteca_tombstones WHERE tipo = 'video')
            ORDER BY anio ASC, es_murcia_capital DESC, score_suceso DESC, titulo ASC
            LIMIT 2500
            """
        ).fetchall()

        filas_indice: list[list[object]] = []
        for r in all_rows:
            der = str(r["derechos_video"] or "")
            u_dl = str(r["url_descarga_directa"] or "")
            u_fi = str(r["url_ficha"] or "")
            apto = (
                "SI"
                if (ld.permite_monetizacion_video(der) and (u_dl.startswith("https://") or u_fi.startswith("https://")))
                else "NO"
            )
            filas_indice.append(
                [
                    r["video_key"],
                    r["anio"],
                    r["fecha_doc"],
                    r["fuente"],
                    r["cofradia_key"],
                    r["tipo_suceso"],
                    r["score_suceso"],
                    r["titulo"],
                    der,
                    apto,
                    r["estado"],
                    r["duracion_s"],
                    r["resolucion"],
                    "SI" if int(r["es_murcia_capital"] or 0) == 1 else "NO",
                    u_fi,
                    u_dl,
                    r["licencia_raw"],
                    r["descripcion"],
                    r["actualizado_en"],
                ]
            )
        st_idx = cli.upsert_por_clave(
            TABS_REALES["videoteca_indice"],
            CABECERAS_VIDEOTECA_INDICE,
            filas_indice,
            col_clave=0,
            preservar_estado_cols=(),
        )
        resumen["indice_ins"] = st_idx["insertadas"]
        resumen["indice_upd"] = st_idx["actualizadas"]

        filas_perm: list[list[object]] = [
            [
                s.get("id_solicitud", ""),
                s.get("titular_key", ""),
                s.get("titular_nombre", ""),
                s.get("tipo_tramite", ""),
                s.get("email_o_portal", ""),
                s.get("num_documentos", 0),
                s.get("cofradias", ""),
                s.get("estado", "BORRADOR_REVISAR"),
                s.get("asunto", ""),
                s.get("signaturas_resumen", ""),
                str(s.get("cuerpo_carta", ""))[:35000],
                s.get("actualizado_es", ""),
            ]
            for s in solicitudes_perm
        ]
        st_perm = cli.upsert_por_clave(
            TABS_REALES["videoteca_permisos"],
            CABECERAS_VIDEOTECA_PERMISOS,
            filas_perm,
            col_clave=0,
            preservar_estado_cols=(7,),
        )
        resumen["perm_ins"] = st_perm["insertadas"]
        resumen["perm_upd"] = st_perm["actualizadas"]
        return True, resumen
    except Exception as exc:
        print(f"   [Videoteca Sheets] Error sincronizando: {redactar_secretos(str(exc))[:160]}")
        return False, resumen


def _rotar_misiones(conn: sqlite3.Connection, rotar: bool) -> tuple[tuple[str, tuple[str, ...]], ...]:
    if not rotar:
        return MISIONES_CAZA_VIDEO
    raw = kv_get(self_conn := conn, "videoteca_ultimo_eje", "0")
    idx = int(raw) % len(MISIONES_CAZA_VIDEO) if raw.isdigit() else 0
    kv_set(self_conn, "videoteca_ultimo_eje", str((idx + 1) % len(MISIONES_CAZA_VIDEO)), namespace="videoteca")
    return MISIONES_CAZA_VIDEO[idx:] + MISIONES_CAZA_VIDEO[:idx]


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Buscador multi-mecanismo Semana Santa de Murcia / Salzillo (0 tokens IA)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-json", type=Path, default=Path("estado/videoteca_indice.json"))
    parser.add_argument("--salida-permisos-md", type=Path, default=Path("estado/videoteca_permisos_audiovisuales.md"))
    parser.add_argument("--incluir-region", action="store_true")
    parser.add_argument("--catalogo-videorepo", type=Path, default=None)
    parser.add_argument("--catalogo-mediateca", type=Path, default=None)
    parser.add_argument("--catalogo-filmoteca", type=Path, default=None)
    parser.add_argument("--max-queries-eje", type=int, default=0)
    parser.add_argument("--rotar-ejes", action="store_true")
    parser.add_argument("--reintentar-errores", action="store_true")
    parser.add_argument("--no-sheets", action="store_true")
    parser.add_argument("--no-telegram", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    conn = inicializar_db_ecosistema(Path(args.db))
    sync_ok = False
    stats_sheets: dict[str, int] = {}
    humanos_pre = 0
    nuevos = 0
    ruido_purgado = 0
    cola_libre: list[dict[str, object]] = []
    cola_archivo: list[dict[str, object]] = []
    hallazgos: list[HallazgoVideo] = []
    solicitudes_perm: list[dict[str, object]] = []
    diagnostico: dict[str, object] = {}
    cb_abiertos: list[dict[str, object]] = []
    try:
        cli_sheets = None
        if not args.no_sheets and not args.dry_run:
            cli_sheets = SheetsClienteSeguro.desde_entorno()
            if cli_sheets is not None:
                humanos_pre = _importar_cambios_humanos_sheets(conn, cli_sheets)

        if args.reintentar_errores and not args.dry_run:
            conn.execute(
                """
                UPDATE videoteca_indice
                SET estado = 'INDEXADO', actualizado_en = ?
                WHERE estado IN ('ERROR_DESCARGA', 'SIN_URL_DESCARGA', 'SIN_CLIPS_UTILES')
                """,
                (utc_now_iso(),),
            )
            conn.commit()

        ruido_purgado = purgar_ruido_no_ss_sqlite(conn, incluir_region=bool(args.incluir_region))
        misiones = _rotar_misiones(conn, bool(args.rotar_ejes))
        buscador = BuscadorVideotecas(
            incluir_region_murcia=bool(args.incluir_region),
            europeana_api_key=os.environ.get("EUROPEANA_API_KEY", ""),
            db_conn=conn,
        )
        hallazgos = buscador.ejecutar_barrido(
            misiones=misiones,
            catalogo_videorepo_json=args.catalogo_videorepo,
            catalogo_mediateca_json=args.catalogo_mediateca,
            catalogo_filmoteca_json=args.catalogo_filmoteca,
            max_queries_por_eje=max(0, int(args.max_queries_eje)),
        )
        diagnostico = buscador.diagnostico
        cb_abiertos = cb_listar_abiertos(conn)
        nuevos = persistir_hallazgos_sqlite(conn, hallazgos)
        cola_libre = obtener_cola_cronologica(conn, solo_descargables=True, limite=15)
        cola_archivo = obtener_cola_cronologica(conn, solo_descargables=False, limite=15)

        protegidos_rows = conn.execute(
            """
            SELECT video_key, fuente, id_externo, anio, fecha_doc, titulo,
                   cofradia_key, url_ficha, derechos_video
            FROM videoteca_indice
            WHERE estado NOT IN ('IGNORAR', 'AUTORIZADO', 'PROCESADO')
              AND derechos_video NOT IN ('DOMINIO_PUBLICO_OK', 'CC_BY_OK', 'AUTORIZADO_ARCHIVO', 'PROPIO_CEDIDO', 'REFERENCIA_EXTERNA')
            ORDER BY anio ASC
            """
        ).fetchall()
        videos_perm = [{k: r[k] for k in r.keys()} for r in protegidos_rows]
        solicitudes_perm = ld.generar_solicitudes_permiso_videos(videos_perm)
        if solicitudes_perm:
            ld.exportar_dossier_permisos_md(solicitudes_perm, str(args.salida_permisos_md))

        if cli_sheets is not None:
            sync_ok, stats_sheets = sincronizar_videoteca_indice_y_permisos_sheets(
                conn,
                solicitudes_perm,
                cliente=cli_sheets,
                importar_humanos=False,
            )
            stats_sheets["humanos_importados"] = humanos_pre
    finally:
        conn.close()

    top_joyas = [
        h.to_dict() for h in sorted(hallazgos, key=lambda x: (-x.score_suceso, x.anio))[:20]
    ]
    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "total_encontrados": len(hallazgos),
        "nuevos_indexados": nuevos,
        "ruido_auto_ignorado": ruido_purgado,
        "aptos_descarga_auto": sum(1 for h in hallazgos if h.apto_descarga_auto()),
        "titulares_permiso_audiovisual": len(solicitudes_perm),
        "sync_sheets_ok": sync_ok,
        "sheets_stats": stats_sheets,
        "diagnostico_fuentes": diagnostico,
        "circuit_breakers_abiertos": cb_abiertos,
        "proximos_antiguo_a_nuevo": cola_libre,
        "proximos_archivo_privado": cola_archivo,
        "top_sucesos_detectados": top_joyas,
    }
    escribir_json_atomico(Path(args.salida_json), resumen)

    if nuevos > 0 and not args.no_telegram and not args.dry_run:
        notificador.enviar_alerta_videoteca(
            total_encontrados=len(hallazgos),
            nuevos_indexados=nuevos,
            aptos_descarga=int(sum(1 for h in hallazgos if h.apto_descarga_auto())),
            titulares_licencia=len(solicitudes_perm),
            joyas=top_joyas[:5],
            sync_sheets_ok=sync_ok,
        )

    print(
        redactar_secretos(
            json.dumps(
                {
                    "ok": True,
                    "encontrados": len(hallazgos),
                    "nuevos": nuevos,
                    "ruido_ignorado": ruido_purgado,
                    "descarga_auto": resumen["aptos_descarga_auto"],
                    "cola_archivo_privado": len(cola_archivo),
                    "titulares_licencia": len(solicitudes_perm),
                    "sheets_ok": sync_ok,
                    "diagnostico": diagnostico,
                    "cb_abiertos": len(cb_abiertos),
                },
                ensure_ascii=False,
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
