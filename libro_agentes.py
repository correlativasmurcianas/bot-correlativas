"""Agentes editoriales del Libro 1 — Semana Santa de Murcia (v2 Techo Técnico).

Roles estrictamente delimitados:
1. AgenteArchiveroRecortador: descarga segura (SSRF/60MB), recorte inteligente +
   limpieza LAB preservando medios tonos, y subida doble vía (`sheets_drive_seguro`).
2. AgenteDocumentalistaFotos: indexado Drive MD5 sin duplicados + visión de confianza.
3. AgenteCronistaLibro: redacción en fuente cerrada con visión real del original.
4. AgenteJuezLibro: cotejo adversarial usando un proveedor distinto al Cronista.
5. AgenteEditorCapitulo: estudio preliminar/prólogo en fuente cerrada.
6. AgenteMarketingEditorial: naming, sinopsis, nota de prensa y guiones preventa.
7. AgenteBuscadorLagunasSemanaSanta: detector de lagunas por cofradía/década con
   búsqueda abierta segura (BVPH, Hemeroteca Digital BNE, AMM Pandora4, Digitum UM
   y OpenAlex etiquetado como `BIBLIOGRAFIA_SECUNDARIA_CITADA`).
8. AgenteReconciliadorFuentesParalelas: agrupa y contrasta crónicas paralelas
   (*La Verdad* vs *El Tiempo* vs *Línea* y otras cabeceras), preservando
   discrepancias verificadas sin promediar ni inventar jamás.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import io
import json
import os
import re
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pymupdf
from bs4 import BeautifulSoup
from PIL import Image, ImageOps

from ecosistema_contratos import (
    abrir_url_segura,
    construir_prompt_fuente_cerrada,
    redactar_secretos,
    url_publica_segura,
)
from sheets_drive_seguro import subir_archivo_drive_seguro

_MAX_DOWNLOAD_BYTES = 60_000_000
_MAX_API_BYTES = 2_000_000
_DRIVE_DL_HOSTS: frozenset[str] = frozenset(
    {"drive.usercontent.google.com", "lh3.googleusercontent.com", "drive.google.com"}
)
_UA_ACADEMICA = (
    "LasCorrelativasLibro1/2.0 "
    "(+https://github.com/correlativasmurcianas/bot-correlativas)"
)
ETQ_BIBLIO_SECUNDARIA = "BIBLIOGRAFIA_SECUNDARIA_CITADA"


def _mod_opcional(nombre: str) -> object | None:
    if importlib.util.find_spec(nombre) is None:
        return None
    try:
        return importlib.import_module(nombre)
    except Exception:
        return None


def _extraer_texto_docling_con_aviso(raw_bytes: bytes) -> str:
    """Extrae texto de un PDF con Docling; devuelve '' y avisa si falla."""
    try:
        from herramientas_respaldo import extraer_texto_pdf_docling

        return extraer_texto_pdf_docling(raw_bytes)
    except Exception as exc:
        print(
            f"   ⚠️ [libro_agentes] Docling falló al extraer texto del PDF: "
            f"{type(exc).__name__}: {redactar_secretos(str(exc))[:140]}"
        )
        return ""


FOTOTECA_FOLDER_ID_DEFAULT = (
    os.environ.get("FOTOTECA_FOLDER_ID", "").strip()
    or "1iBxk5BPYGZdSQ9ne_HTAxX7lKKS4y-1E"
)

ORDEN_COFRADIAS: list[tuple[str, str]] = [
    ("amparo", "Cristo del Amparo (San Nicolás)"),
    ("fe", "Cofradía de la Fe (Capuchinos)"),
    ("caridad", "Cristo de la Caridad"),
    ("esperanza", "Cristo de la Esperanza (San Pedro)"),
    ("perdon", "Cofradía del Perdón (San Antolín)"),
    ("salud", "Cristo de la Salud"),
    ("rescate", "Cristo del Rescate (San Juan)"),
    ("sangre", "Archicofradía de la Sangre (Coloraos)"),
    ("refugio", "Cristo del Refugio (El Silencio)"),
    ("jesus", "Cofradía de Jesús (Salzillos)"),
    ("misericordia", "Cofradía de la Misericordia (San Esteban)"),
    ("servitas", "Servitas (Angustias)"),
    ("sepulcro", "Santo Sepulcro (Santo Entierro)"),
    ("yacente", "Cristo Yacente (San Juan de Dios)"),
    ("resucitado", "Jesucristo Resucitado"),
    ("otros", "OTRAS (Cabildo, Pregones, crónicas generales)"),
]
ORDEN_COF_MAP: dict[str, int] = {k: idx for idx, (k, _) in enumerate(ORDEN_COFRADIAS)}
NOMBRES_COF_MAP: dict[str, str] = dict(ORDEN_COFRADIAS)

LEXICO_MURCIANO_POSITIVO = (
    "LÉXICO NAZARENO AUTÉNTICO DE MURCIA CAPITAL (USAR SOLO SI EL DOCUMENTO TRATA ESE ELEMENTO):\n"
    "- 'estante' / 'estantes': (1) nazareno que carga el trono al hombro; (2) vara con horqueta para calzar el trono.\n"
    "- 'cabo de andas': quien dirige a los estantes del paso.\n"
    "- 'capuz': capirote cónico de tela.\n"
    "- 'enaguas': prenda blanca almidonada bajo la túnica corta.\n"
    "- 'sená': buche de la túnica sujeta en la cintura con el 'cíngulo'.\n"
    "- 'medias de repizco', 'ligas', 'esparteñas', 'mayordomo', 'burlas', 'trono' / 'paso', 'tarima'."
)

GLOSARIO_MURCIANO: list[tuple[str, str, str]] = [
    ("estante", "Estante", "Nazareno que porta el trono sobre el hombro y, por extensión, vara con horqueta metálica empleada para descansar el trono durante las paradas."),
    ("cabo de andas", "Cabo de andas", "Nazareno que dirige a los estantes de un paso golpeando la placa del trono para marcar el inicio y alto de la marcha."),
    ("capuz", "Capuz", "Prenda cónica de tela que cubre la cabeza del nazareno; corto y romo con la cara descubierta en los estantes tradicionales o alto de penitente."),
    ("enaguas", "Enaguas", "Prenda interior blanca y almidonada que visten los estantes bajo la túnica corta para darle vuelo."),
    ("sená", "Sená", "Pliegue o buche amplio de la túnica ceñida a la cintura con el cíngulo, donde los nazarenos llevan caramelos, habas o monas."),
    ("cíngulo", "Cíngulo", "Cordón anudado a la cintura que sujeta la túnica y sostiene la sená."),
    ("medias de repizco", "Medias de repizco", "Medias blancas caladas tradicionales de la vestimenta nazarena huertana."),
    ("esparteñas", "Esparteñas", "Calzado tradicional de esparto atado con cintas utilizado por los estantes murcianos."),
    ("burlas", "Burlas", "Brazos o varales salientes del trono sobre los que apoyan los estantes el hombro para cargarlo."),
    ("mayordomo", "Mayordomo", "Miembro de la junta o cargo directivo encargado del gobierno, orden y protocolo de la cofradía o paso."),
    ("trono", "Trono / Paso", "Andas procesionales sobre las que se disponen las imágenes escultóricas durante el desfile."),
    ("tarima", "Tarima", "Base estructural del trono donde descansan las peanas de las imágenes."),
]

_TERMINOS_BUSQUEDA_COFRADIA: dict[str, str] = {
    "amparo": "Cristo del Amparo",
    "fe": "Cofradía de la Fe",
    "caridad": "Cristo de la Caridad",
    "esperanza": "Cristo de la Esperanza",
    "perdon": "Cofradía del Perdón",
    "salud": "Cristo de la Salud",
    "rescate": "Cristo del Rescate",
    "sangre": "Archicofradía de la Sangre",
    "refugio": "Cristo del Refugio",
    "jesus": "Cofradía de Jesús",
    "misericordia": "Cofradía de la Misericordia",
    "servitas": "Virgen de las Angustias Servitas",
    "sepulcro": "Santo Sepulcro",
    "yacente": "Cristo Yacente",
    "resucitado": "Jesucristo Resucitado",
}

_MESES_ES: dict[str, int] = {
    "enero": 1, "ene": 1, "febrero": 2, "feb": 2, "marzo": 3, "mar": 3, "abril": 4, "abr": 4,
    "mayo": 5, "may": 5, "junio": 6, "jun": 6, "julio": 7, "jul": 7, "agosto": 8, "ago": 8,
    "septiembre": 9, "setiembre": 9, "sep": 9, "sept": 9, "set": 9,
    "octubre": 10, "oct": 10, "noviembre": 11, "nov": 11, "diciembre": 12, "dic": 12,
}
_ROMANOS: dict[str, int] = {"i": 1, "v": 5, "x": 10, "l": 50}

try:
    TZ_ES: timezone | ZoneInfo = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


def limpiar_texto(txt: object) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _safe_int(valor: object, default: int = 0) -> int:
    if isinstance(valor, bool):
        return default
    if isinstance(valor, (int, float)):
        return int(valor)
    m = re.search(r"-?\d+", str(valor or ""))
    return int(m.group(0)) if m is not None else default


def _romano_a_int(s: str) -> int:
    total, prev = 0, 0
    for ch in reversed(s.lower().strip()):
        val = _ROMANOS.get(ch, 0)
        if not val:
            return 0
        total += -val if val < prev else val
        prev = val
    return total


def _validar_ymd(y: int, mo: int, d: int) -> str:
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return ""


def _parsear_una_fecha(s: str) -> tuple[str, int, int]:
    raw = str(s or "").strip()
    if not raw:
        return "9999-12-31", 0, 0
    norm = limpiar_texto(raw)

    m = re.search(r"\b(1[4-9]\d{2}|20\d{2})[./-](\d{1,2})[./-](\d{1,2})\b", norm)
    if m:
        iso = _validar_ymd(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if iso:
            return iso, int(m.group(1)), 3
    m = re.search(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](1[4-9]\d{2}|20\d{2})(?!\d)", norm)
    if m:
        iso = _validar_ymd(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if iso:
            return iso, int(m.group(3)), 3
    m = re.search(r"(?<!\d)(1[8-9]\d{2}|20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)", norm)
    if m:
        iso = _validar_ymd(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if iso:
            return iso, int(m.group(1)), 3

    meses_pat = "|".join(sorted(_MESES_ES.keys(), key=len, reverse=True))
    m = re.search(rf"\b(\d{{1,2}})\s+(?:de\s+)?({meses_pat})\.?\s+(?:de[l]?\s+)?(1[4-9]\d{{2}}|20\d{{2}})\b", norm)
    if m:
        iso = _validar_ymd(int(m.group(3)), _MESES_ES.get(m.group(2), 0), int(m.group(1)))
        if iso:
            return iso, int(m.group(3)), 3

    m = re.search(rf"\b({meses_pat})\.?\s+(?:de[l]?\s+)?(1[4-9]\d{{2}}|20\d{{2}})\b", norm)
    if m:
        iso = _validar_ymd(int(m.group(2)), _MESES_ES.get(m.group(1), 0), 1)
        if iso:
            return iso, int(m.group(2)), 2

    m = re.search(r"(?<!\d)(\d{1,2})[./-](1[4-9]\d{2}|20\d{2})(?!\d)", norm)
    if m:
        iso = _validar_ymd(int(m.group(2)), int(m.group(1)), 1)
        if iso:
            return iso, int(m.group(2)), 2

    m = re.search(r"(?<!\d)(1[4-9]\d{2}|20\d{2})(?!\d)", norm)
    if m:
        y = int(m.group(1))
        return f"{y:04d}-01-01", y, 1

    m = re.search(r"\b(?:siglo|s\.?)\s*([ivxl]{1,6})\b", norm)
    if m:
        sig = _romano_a_int(m.group(1))
        if 14 <= sig <= 21:
            y_ini = (sig - 1) * 100 + 1
            return f"{y_ini:04d}-01-01", y_ini, 1

    return "9999-12-31", 0, 0


def parsear_fecha_iso(fecha_str: str, fallback_archivo: str = "") -> tuple[str, int]:
    f1, y1, p1 = _parsear_una_fecha(fecha_str)
    if p1 >= 3 or not fallback_archivo:
        return f1, y1
    f2, y2, p2 = _parsear_una_fecha(fallback_archivo)
    if (p2 > p1 and (y1 == 0 or y2 == y1)) or (p1 == 0 and p2 > 0):
        return f2, y2
    return f1, y1


def clave_orden_cronologico(entrada: dict[str, object]) -> tuple[int, int, str, str, str, str]:
    ck = str(entrada.get("cofradia_key") or "otros").strip().lower()
    f_iso = str(entrada.get("fecha_iso") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", f_iso):
        f_iso, _ = parsear_fecha_iso(str(entrada.get("fecha_doc") or ""), str(entrada.get("archivo") or ""))
    sin_fecha = 1 if (not f_iso or f_iso >= "9999-01-01") else 0
    return (
        ORDEN_COF_MAP.get(ck, 99),
        sin_fecha,
        f_iso or "9999-12-31",
        limpiar_texto(entrada.get("archivo") or ""),
        limpiar_texto(entrada.get("titulo_pagina") or ""),
        str(entrada.get("id_entrada") or ""),
    )


def clasificar_cofradia(txt: str) -> tuple[str, str]:
    raw = str(txt or "").strip()
    if raw.lower() in NOMBRES_COF_MAP:
        return raw.lower(), NOMBRES_COF_MAP[raw.lower()]
    t = limpiar_texto(re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY)\s*:\s*", "", raw, flags=re.I))
    if not t:
        return "otros", NOMBRES_COF_MAP["otros"]

    t_fe = re.sub(r"\b(?:dar|buena|mala|de|acto\s+de|publica)\s+fe\b|\bfe\s+(?:publica|notarial|de\s+vida|de\s+erratas|ciega)\b", " ", t)
    t_sal = re.sub(r"\b(?:estado\s+de|buena|mala|problemas?\s+de|por|en)\s+salud\b|\bsalud\s+(?:publica|del|de\s+su|del\s+enfermo|quebrantada)\b", " ", t)
    reglas = (
        ("yacente", ("yacente", "soledad", "san juan de dios")),
        ("sepulcro", ("sepulcro", "santo entierro", "entierro")),
        ("servitas", ("servitas", "angustias")),
        ("misericordia", ("misericordia", "san esteban")),
        ("resucitado", ("resucitado", "resurreccion")),
        ("amparo", ("amparo", "san nicolas")),
        ("fe", ("capuchino", "cofradia de la fe", "hermandad de la fe", "santisimo cristo de la fe", "de la fe")),
        ("caridad", ("caridad",)),
        ("esperanza", ("esperanza", "san pedro")),
        ("perdon", ("perdon", "antolin", "malva")),
        ("salud", ("cristo de la salud", "cofradia de la salud", "hermandad de la salud", "santisimo de la salud")),
        ("rescate", ("rescate", "san juan")),
        ("sangre", ("sangre", "colorao", "colorados")),
        ("refugio", ("refugio", "silencio")),
        ("jesus", ("cofradia de jesus", "nuestro padre jesus", "los salzillos", "nazareno", "paso de jesus")),
    )
    for key, pats in reglas:
        if any(p in t for p in pats):
            return key, NOMBRES_COF_MAP[key]
    if re.search(r"\b(?:jesus|salzillo|salzillos)\b", t):
        return "jesus", NOMBRES_COF_MAP["jesus"]
    if re.search(r"\bfe\b", t_fe) and ("cofrad" in t or "capuch" in t or "proces" in t or len(t.split()) <= 2):
        return "fe", NOMBRES_COF_MAP["fe"]
    if re.search(r"\bsalud\b", t_sal) and ("cristo" in t or "cofrad" in t or "paso" in t or "trono" in t or len(t.split()) <= 2):
        return "salud", NOMBRES_COF_MAP["salud"]
    if re.search(r"\bnicolas\b", t):
        return "amparo", NOMBRES_COF_MAP["amparo"]
    return "otros", NOMBRES_COF_MAP["otros"]


def calcular_domingo_resurreccion(anio: int) -> date:
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_val = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_val) // 451
    mes = (h + l_val - 7 * m + 114) // 31
    dia = ((h + l_val - 7 * m + 114) % 31) + 1
    return date(anio, mes, dia)


def contexto_liturgico(fecha_str: str) -> str:
    f_iso, y, prec = _parsear_una_fecha(fecha_str)
    if prec < 3 or y < 1800 or y > 2099:
        return ""
    try:
        f_doc = date.fromisoformat(f_iso)
        res = calcular_domingo_resurreccion(y)
        ramos = res - timedelta(days=7)
        if f_doc < ramos:
            est = f"ES {(ramos - f_doc).days} DÍAS ANTERIOR AL DOMINGO DE RAMOS DE {y} (CUARESMA): NO narres la procesión de {y} en pasado."
        elif f_doc <= res:
            est = f"PERTENECE A LA SEMANA SANTA DE {y} ({f_doc.strftime('%d/%m/%Y')})."
        else:
            est = f"ES POSTERIOR A LA SEMANA SANTA DE {y}."
        return f"CALENDARIO LITÚRGICO {y}: Ramos={ramos.strftime('%d/%m/%Y')}, Resurrección={res.strftime('%d/%m/%Y')}. {est}"
    except Exception:
        return ""


def extraer_drive_id(txt: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", str(txt or "")) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", str(txt or ""))
    return m.group(1) if m else (txt.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", str(txt or "").strip()) else "")


def llamar_ia_cascada_meta(
    prompt: str,
    img_bytes: bytes = b"",
    img_mime: str = "image/jpeg",
    temperatura: float = 0.05,
    preferir_distinto_de: str = "",
    max_segundos: int = 120,
) -> tuple[dict[str, object] | None, str]:
    """Router unificado sobre `ia_comite.py` (con telemetría, caché y diversidad Juez)."""
    del temperatura
    ia_mod = _mod_opcional("ia_comite")
    if ia_mod is None:
        return None, ""
    fn_prov = getattr(ia_mod, "obtener_ultimo_proveedor", None)
    pref_ext = preferir_distinto_de.lower().startswith("gemini")

    res: object = None
    if img_bytes:
        fn_doc = getattr(ia_mod, "analizar_documento_multimotor", None)
        if callable(fn_doc):
            res = fn_doc(
                img_bytes,
                img_mime,
                prompt,
                max_seg=max(30, int(max_segundos)),
                preferir_texto_externo=pref_ext,
                max_tokens=2800,
                tarea="auditar" if preferir_distinto_de else "extraer",
                nivel_razonamiento="LOW",
            )
    else:
        fn_txt = getattr(ia_mod, "analizar_texto_multimotor", None)
        if callable(fn_txt):
            res = fn_txt(
                prompt,
                max_seg=max(25, int(max_segundos)),
                max_tokens=2800,
                tarea="auditar" if preferir_distinto_de else "general",
                nivel_razonamiento="LOW",
                preferir_gemini=not pref_ext,
            )

    if isinstance(res, dict):
        prov = str(fn_prov() if callable(fn_prov) else "ia_comite")
        return {str(k): v for k, v in res.items()}, prov
    return None, ""


def llamar_ia_cascada(
    prompt: str,
    img_bytes: bytes = b"",
    img_mime: str = "image/jpeg",
    temperatura: float = 0.05,
) -> dict[str, object] | None:
    d, _ = llamar_ia_cascada_meta(prompt, img_bytes=img_bytes, img_mime=img_mime, temperatura=temperatura)
    return d


# =====================================================================
# BARRERAS DE RIGOR: TÍTULOS, FIRMAS, METADISCURSO, CITAS Y LÉXICO
# =====================================================================
_RE_PROTEGIDAS_FIRMA = re.compile(
    r"\b(cofrad|iglesia|parroqui|plaza|calle|avenida|virgen|cristo|san|santa|santo|"
    r"nuestra\s+senora|hermandad|archicofrad|salzillo|gonzalez\s+moreno|domingo\s+beltran|"
    r"roque\s+lopez|bussy|sanchez\s+lozano|capuz|roses|hernandez\s+navarro|lizarza|dorado|"
    r"orfeon|archiduque|franciscan|capuchin|servita|viernes|lunes|martes|miercoles|jueves|"
    r"sabado|domingo|semana\s+santa|murcia|cartagena|lorca|cieza|linea|la\s+verdad|pagina|"
    r"itinerario|procesion|sepulcro|misericordia|soledad|amargura|angustias|glorieta|"
    r"traperia|plateria|belluga|veronicas|cabildo|ayuntamiento|obispado|catedral|convento)\b",
    re.I,
)
_RE_META_SLOP = re.compile(
    r"\b(sin precisar horarios|sin precisar recorridos|sin invenciones|conserva la voz del cronista|"
    r"cierra la exposicion|mantiene la carga espiritual|se alude a su presencia|tono del cronista|"
    r"tono literario|pulso del cronista|carga emotiva|clima devocional|pone de relieve la importancia|"
    r"refleja el sentir|testimonio de fe de la epoca|el articulo destaca|la cronica recuerda)\b",
    re.I,
)
_RE_ARTICULISTA = re.compile(
    r"\b(el articulista|la articulista|el columnista|la columnista|el firmante|la firmante|"
    r"el periodista|la periodista|firma el articulo|firma la cronica|firmado por|"
    r"el autor del articulo|el autor de la cronica|el autor senala|el autor destaca|"
    r"el cronista senala|el cronista destaca|el redactor del)\b",
    re.I,
)
_RE_LEXICO_FORANEO = (
    (r"\bcabos?\s+de\s+varas?\b", "cabo de andas"),
    (r"\bcapataces\b", "cabos de andas"),
    (r"\bcapataz\b", "cabo de andas"),
    (r"\bcontragu[ií]as?\b", "cabo de andas"),
    (r"\bcostaleros\b", "estantes"),
    (r"\bcostalero\b", "estante"),
    (r"\bcargadores\b", "estantes"),
    (r"\bcargador\b", "estante"),
    (r"\bhombres?\s+de\s+trono\b", "estantes"),
    (r"\bcapirotes\b", "capuces"),
    (r"\bcapirote\b", "capuz"),
    (r"\benag[uü]illas?\b", "enaguas"),
    (r"\bhorquillas?\b", "estante"),
    (r"\bsenojiles\b", "cíngulos"),
    (r"\bsenojil\b", "cíngulo"),
    (r"\bpasos?\s+de\s+misterio\b", "trono"),
    (r"\bmadrug[aá]\b", "noche procesional"),
    (r"\b(?:chicot[aá]|levant[aá]|arri[aá])\b", "marcha del trono"),
)


def _truncar_titulo_palabra(titulo: str, max_len: int = 115) -> str:
    s = re.sub(r"\s+", " ", str(titulo or "")).strip(" .,:;")
    if len(s) <= max_len:
        return s
    corte = s[:max_len].rsplit(" ", 1)[0]
    return (corte if len(corte) >= 25 else s[:max_len]).rstrip(" ,.;:")


def _regex_flexible_tildes(s: str) -> str:
    mapa = {"a": "[aá]", "e": "[eé]", "i": "[ií]", "o": "[oó]", "u": "[uúü]", "n": "[nñ]"}
    return "".join(mapa[c] if c in mapa else (r"\s+" if c.isspace() else re.escape(c)) for c in limpiar_texto(s))


def limpiar_firma_en_dossier(texto: str) -> tuple[str, list[str]]:
    t, t_norm, firmas = str(texto or ""), limpiar_texto(str(texto or "")), []

    def es_persona_del_hecho(f_low: str) -> bool:
        f_esc = re.escape(f_low).replace(r"\ ", r"\s+")
        rx = re.compile(
            rf"(?:obra\s+de|talla\s+de|tallad[oa]\s+por|esculpid[oa]\s+por|realizad[oa]\s+por|"
            rf"atribuid[oa]\s+a|escultor|imaginero|pintor|orfebre|bordad[oa]\s+por|imagen\s+de|"
            rf"trono\s+de|paso\s+de|hermano\s+mayor|mayordomo|cabo\s+de\s+andas|presidente|dono|presidio)\s+{f_esc}",
            re.I,
        )
        return bool(rx.search(t_norm))

    def registrar(raw: str, explicita: bool) -> None:
        firma = re.sub(r"\([^)]*\)|[\[\]]", "", str(raw or "")).strip(" .\"«»'")
        f_low = limpiar_texto(firma)
        if not f_low or f_low in ("ninguna", "ninguno", "no", "n/a", "sin firma", "desconocida", "-"):
            return
        if len(firma) < 6 or len(firma.split()) < 2 or _RE_PROTEGIDAS_FIRMA.search(f_low):
            return
        if not explicita and es_persona_del_hecho(f_low):
            return
        if firma not in firmas:
            firmas.append(firma)

    for m in re.finditer(r"^\s*FIRMA_ARTICULISTA_EXCLUIDA:\s*(.+)$", t, flags=re.I | re.M):
        for part in re.split(r"[,;|/]+", m.group(1)):
            registrar(part, True)
    t = re.sub(r"^\s*FIRMA_ARTICULISTA_EXCLUIDA:.*$", "", t, flags=re.I | re.M)

    for mp in re.finditer(
        r"(?:^|\n|[.!?][ \t]+)(?:fdo\.?|firma(?:do\s+por)?|autor|redactor|articulista|columnista)\s*:?[ \t]*"
        r"([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}(?:[ \t]+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}){1,2})\.?[ \t]*(?=\n|$)",
        t,
        flags=re.I,
    ):
        registrar(mp.group(1), True)
    for mc in re.finditer(
        r"[.!?][ \t]+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}(?:[ \t]+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}){1,2})\.?[ \t]*(?=\n(?:===|---|$)|$)",
        t,
    ):
        registrar(mc.group(1), False)

    for firma in firmas:
        rx = re.compile(
            r"[ \t]*(?:(?:fdo\.?|firma(?:do\s+por)?|autor|redactor)\s*:?\s*)?" + _regex_flexible_tildes(firma) + r"\.?",
            re.I,
        )
        t = rx.sub("", t)

    t = re.sub(r"^\s*[-*]?\s*(?:autor|firma(?:do\s+por)?|redactor|articulista|columnista)\s*:.*$", "", t, flags=re.I | re.M)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"\s+([.,;:])", r"\1", t)).strip(), firmas


def _sanear_datos_clave(dk: object, firmas_excl: list[str] | None = None) -> dict[str, list[str]]:
    if not isinstance(dk, dict):
        return {}
    f_low_set = {limpiar_texto(x) for x in (firmas_excl or []) if x}
    out: dict[str, list[str]] = {}
    for k in ("personajes", "templos_calles", "escultores_obras", "cifras"):
        raw_lst = dk.get(k)
        if not isinstance(raw_lst, list):
            continue
        vistos: set[str] = set()
        limpia: list[str] = []
        for x in raw_lst:
            s = re.sub(r"\s+", " ", str(x or "")).strip(" ,.;:")
            sl = limpiar_texto(s)
            if len(s) < 2 or sl in vistos or (k == "personajes" and sl in f_low_set):
                continue
            vistos.add(sl)
            limpia.append(s[:90])
            if len(limpia) >= 12:
                break
        if limpia:
            out[k] = limpia
    return out


def tiene_meta_slop(texto: str) -> bool:
    return bool(_RE_META_SLOP.search(limpiar_texto(texto)))


def tiene_contexto_articulista(texto: str) -> bool:
    return bool(_RE_ARTICULISTA.search(limpiar_texto(texto)))


def depurar_lexico_murciano(texto: str, fuente_ref: str = "") -> str:
    ref_low = limpiar_texto(fuente_ref)
    partes = re.split(r"(«[^»]+»)", str(texto or ""))
    for i, seg in enumerate(partes):
        if seg.startswith("«") and seg.endswith("»") and ref_low:
            frag = limpiar_texto(seg[1:-1])[:20]
            if len(frag) >= 6 and frag in ref_low:
                continue
        s = seg
        for pat, rep in _RE_LEXICO_FORANEO:
            s = re.sub(pat, rep, s, flags=re.I)
        partes[i] = s
    res = "".join(partes).strip()

    anti_slop = _mod_opcional("anti_slop_es")
    if anti_slop is not None:
        fn_clean = getattr(anti_slop, "limpiar_tics_seguros_es", None)
        if callable(fn_clean):
            try:
                res = str(fn_clean(res, depurar_murcia=True))
            except Exception as e:
                print(f"   [libro_agentes L576] {type(e).__name__}: {str(e)[:60]}")
    return res


def auditar_lexico_prohibido(texto: str) -> list[str]:
    sin_citas = re.sub(r"«[^»]*»", " ", str(texto or ""))
    hallados: list[str] = []
    for pat, _ in _RE_LEXICO_FORANEO:
        for m in re.finditer(pat, sin_citas, flags=re.I):
            tok = m.group(0).lower()
            if tok not in hallados:
                hallados.append(tok)
    return hallados


def _normalizar_para_citas(s: str) -> str:
    return re.sub(
        r"\s+",
        " ",
        re.sub(r"[^a-z0-9\s]", " ", limpiar_texto(re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(s or "")))),
    ).strip()


def _es_cita_completa(raw: str) -> bool:
    s = re.sub(r"\s+", " ", str(raw or "")).strip(" «»\"'\n")
    if len(s) < 42 or len(s.split()) < 7 or s[0].islower():
        return False
    if re.match(r"^(?:Y|Pero|Aunque|Porque|Pues|Que|Cuyo|Cuya|Quien|Donde|Cuando|Al\s+que|Del\s+que)\b", s):
        return False
    if re.search(r"(?:\b(?:de|del|y|o|que|en|con|por|para|el|la|los|las|un|una)|[,;:\-])$", s, re.I):
        return False
    return True


def verificar_citas_en_fuente(citas: list[object], fuente: str) -> list[str]:
    src = _normalizar_para_citas(fuente)
    if not src:
        return []
    rf_mod = _mod_opcional("rapidfuzz.fuzz")
    partial_fn = getattr(rf_mod, "partial_ratio", None) if rf_mod is not None else None

    out: list[str] = []
    vistos: set[str] = set()
    for c in citas:
        raw = re.sub(r"^[«»\"'\s]+|[«»\"'\s]+$", "", re.sub(r"\s+", " ", str(c or "")).strip()).strip()
        if raw.count("«") != raw.count("»"):
            raw = raw.replace("«", "'").replace("»", "'")
        if not _es_cita_completa(raw):
            continue
        cn = _normalizar_para_citas(raw)
        if not cn or cn in vistos:
            continue
        ok = cn in src
        if not ok and callable(partial_fn):
            try:
                ok = float(str(partial_fn(cn, src))) >= 88.0
            except Exception:
                ok = False
        if not ok:
            toks = [w for w in cn.split() if len(w) >= 4]
            ok = len(toks) >= 4 and (sum(1 for w in toks if w in src) / len(toks)) >= 0.85
        if ok:
            vistos.add(cn)
            out.append(f"«{raw}»")
    return out[:3]


def similitud_bigramas(a: str, b: str) -> float:
    def bg(s: str) -> set[tuple[str, str]]:
        ws = [w for w in re.sub(r"[^a-z0-9\s]", " ", limpiar_texto(s)).split() if len(w) > 1]
        return {(ws[i], ws[i + 1]) for i in range(len(ws) - 1)} if len(ws) >= 2 else set()

    ba, bb = bg(a), bg(b)
    return (len(ba & bb) / max(len(ba), len(bb))) if (ba and bb) else 0.0


def detectar_fuente_paralela(nueva: dict[str, object], existentes_cof: list[dict[str, object]]) -> dict[str, object] | None:
    f_n = str(nueva.get("fecha_iso") or "")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", f_n) or f_n >= "9999-01-01":
        return None
    try:
        d_n = date.fromisoformat(f_n)
    except ValueError:
        return None
    txt_n = f"{nueva.get('titulo_pagina', '')} {nueva.get('texto_libro', '')}"
    txt_n_low = limpiar_texto(txt_n)
    rf_mod = _mod_opcional("rapidfuzz.fuzz")
    tsr_fn = getattr(rf_mod, "token_sort_ratio", None) if rf_mod is not None else None

    for ex in existentes_cof:
        if ex.get("id_entrada") == nueva.get("id_entrada") or ex.get("estado_editorial") == "DESCARTADA_LIBRO":
            continue
        if limpiar_texto(ex.get("archivo", "")) == limpiar_texto(nueva.get("archivo", "")):
            continue
        f_e = str(ex.get("fecha_iso") or "")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", f_e) or f_e >= "9999-01-01":
            continue
        try:
            d_e = date.fromisoformat(f_e)
        except ValueError:
            continue
        if abs((d_n - d_e).days) > 3:
            continue
        txt_e = f"{ex.get('titulo_pagina', '')} {ex.get('texto_libro', '')}"
        if callable(tsr_fn):
            sim, umbral = float(str(tsr_fn(txt_n_low, limpiar_texto(txt_e)))) / 100.0, 0.62
        else:
            sim, umbral = similitud_bigramas(txt_n, txt_e), 0.38
        if sim >= umbral:
            return {
                "id_entrada": ex.get("id_entrada"),
                "periodico": ex.get("periodico"),
                "fecha_doc": ex.get("fecha_doc"),
                "archivo": ex.get("archivo"),
                "similitud": round(sim, 2),
            }
    return None


def _texto_ocr_parece_ruidoso(texto: str) -> bool:
    t = str(texto or "").strip()
    if len(t) < 200:
        return True
    raros = len(re.findall(r"[|~^`¤§¦¬_]{1}|[a-z][0-9][a-z]|\b[bcdfghjklmnpqrstvwxyz]{5,}\b", t, re.I))
    return (raros / max(1, len(t.split()))) > 0.06


def filtrar_memoria_humana(
    memoria_rows: list[dict[str, str]],
    cofradia: str,
    periodico: str = "",
    tipos: tuple[str, ...] = (),
) -> str:
    if not memoria_rows:
        return ""
    c_norm, p_norm = limpiar_texto(cofradia), limpiar_texto(periodico)
    puntuadas: list[tuple[float, str]] = []
    for idx, m in enumerate(memoria_rows):
        if tipos and m.get("tipo") not in tipos:
            continue
        sc = idx * 0.01
        if c_norm and m.get("cof_norm") and (c_norm in m["cof_norm"] or m["cof_norm"] in c_norm):
            sc += 10
        if p_norm and m.get("per_norm") and (p_norm in m["per_norm"] or m["per_norm"] in p_norm):
            sc += 8
        puntuadas.append((sc, f"- [{m.get('tipo')}] {m.get('leccion')}"))
    puntuadas.sort(key=lambda x: x[0], reverse=True)
    top = [txt for _, txt in puntuadas[:7]]
    return ("CRITERIO APRENDIDO DEL EDITOR HUMANO:\n" + "\n".join(top)) if top else ""


# =====================================================================
# AGENTE 1: ARCHIVERO Y RECORTADOR (SSRF + >32MB RESUMABLE DRIVE)
# =====================================================================
def _limpiar_recorte_texto_editorial(im: Image.Image) -> Image.Image:
    """Aclara papel amarillento manteniendo medios tonos de fotos impresas (55/45)."""
    try:
        cv2 = importlib.import_module("cv2")
        np = importlib.import_module("numpy")
        rgb = np.array(im.convert("RGB"))
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        bg = cv2.GaussianBlur(l_ch, (0, 0), sigmaX=25, sigmaY=25)
        l_norm = cv2.divide(l_ch, np.maximum(bg, 100), scale=242)
        l_blend = cv2.addWeighted(l_ch, 0.55, l_norm, 0.45, 0)
        p_lo, p_hi = np.percentile(l_blend, (1.0, 99.0))
        l_fin = (
            np.clip((l_blend.astype(np.float32) - p_lo) * (250.0 / (p_hi - p_lo)), 0, 255).astype(np.uint8)
            if p_hi > p_lo + 10
            else l_blend
        )
        return Image.fromarray(cv2.cvtColor(cv2.merge([l_fin, a_ch, b_ch]), cv2.COLOR_LAB2RGB))
    except Exception:
        return im.convert("RGB")


class AgenteArchiveroRecortador:
    def __init__(self, drive_svc: object | None = None, drive_upload_url: str = "", webapp_secret: str = "") -> None:
        self.drive_svc = drive_svc
        self.drive_upload_url = drive_upload_url
        self.webapp_secret = webapp_secret

    @staticmethod
    def _es_binario_valido(content: bytes, content_type: str = "") -> bool:
        if not content or len(content) < 500 or "text/html" in (content_type or "").lower():
            return False
        return not content[:64].lstrip().lower().startswith((b"<!doctype", b"<html"))

    def descargar_original_bytes(self, drive_url_or_id: str) -> bytes:
        fid = extraer_drive_id(drive_url_or_id)
        if not fid:
            return b""
        if self.drive_svc is not None:
            try:
                http_mod = _mod_opcional("googleapiclient.http")
                dl_cls = getattr(http_mod, "MediaIoBaseDownload", None) if http_mod is not None else None
                files_fn = getattr(self.drive_svc, "files", None)
                if callable(dl_cls) and callable(files_fn):
                    get_m = getattr(files_fn(), "get_media", None)
                    if callable(get_m):
                        with io.BytesIO() as fh:
                            dl = dl_cls(fh, get_m(fileId=fid, supportsAllDrives=True))
                            next_fn = getattr(dl, "next_chunk", None)
                            done = False
                            while not done and callable(next_fn):
                                _, done = next_fn()
                            val = fh.getvalue()
                            if self._es_binario_valido(val):
                                return val
            except Exception as e:
                print(f"   [libro_agentes L786] {type(e).__name__}: {str(e)[:60]}")

        urls = (
            f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
            f"https://lh3.googleusercontent.com/d/{fid}=s2200",
        )
        for u in urls:
            host = (urllib.parse.urlsplit(u).hostname or "").lower()
            if host not in _DRIVE_DL_HOSTS or not url_publica_segura(u, verificar_dns=True):
                continue
            req = urllib.request.Request(u, headers={"User-Agent": "LasCorrelativasLibro/2.0"}, method="GET")  # noqa: S310
            try:
                with abrir_url_segura(req, timeout_s=35.0, verificar_dns=True, permitir_redirects=True) as resp:
                    if int(getattr(resp, "status", 0)) != 200:
                        continue
                    hdrs = getattr(resp, "headers", None)
                    ctype = str(hdrs.get("Content-Type") or "") if hdrs is not None else ""
                    buf = bytearray()
                    while True:
                        chunk = resp.read(524_288)
                        if not chunk:
                            break
                        buf.extend(chunk)
                        if len(buf) > _MAX_DOWNLOAD_BYTES:
                            break
                    raw = bytes(buf)
                    if len(raw) <= _MAX_DOWNLOAD_BYTES and self._es_binario_valido(raw, ctype):
                        return raw
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
                continue
        return b""

    def procesar_recorte(
        self,
        raw_bytes: bytes,
        ubicacion: str = "",
        caja_norm: list[object] | None = None,
        citas_obj: list[str] | None = None,
    ) -> tuple[bytes, str]:
        if not raw_bytes:
            return b"", ""
        pag = 1
        mp = re.search(r"P[aá]g\.?\s*(\d+)", str(ubicacion or ""), re.I)
        if mp:
            pag = max(1, int(mp.group(1)))

        es_pdf = raw_bytes.startswith(b"%PDF-")
        texto_pdf, es_pdf_digital, im = "", False, None
        try:
            if es_pdf:
                doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
                try:
                    idx = max(0, min(len(doc) - 1, pag - 1))
                    texto_pdf = (doc[idx].get_text("text") or "").strip()
                    es_pdf_digital = len(texto_pdf) >= 600 and not _texto_ocr_parece_ruidoso(texto_pdf)
                    pix = doc[idx].get_pixmap(dpi=180, alpha=False)
                    im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                finally:
                    doc.close()
            else:
                with Image.open(io.BytesIO(raw_bytes)) as raw_im:
                    im = ImageOps.exif_transpose(raw_im).convert("RGB")
        except Exception:
            if im is not None:
                im.close()
            return b"", texto_pdf

        if es_pdf and not es_pdf_digital:
            _txt_docling = _extraer_texto_docling_con_aviso(raw_bytes)
            if _txt_docling and len(_txt_docling) >= 600 and not _texto_ocr_parece_ruidoso(_txt_docling):
                texto_pdf = _txt_docling
                es_pdf_digital = True
        try:
            if im.size[0] < 40 or im.size[1] < 40:
                return b"", texto_pdf
            caja: list[int] | None = None
            if isinstance(caja_norm, list) and len(caja_norm) == 4:
                try:
                    vals = [float(str(v)) for v in caja_norm]
                    esc = 1000.0 if max(vals) <= 1.0 else 1.0
                    y1, x1, y2, x2 = [max(0, min(1000, int(round(v * esc)))) for v in vals]
                    if y2 < y1:
                        y1, y2 = y2, y1
                    if x2 < x1:
                        x1, x2 = x2, x1
                    if (y2 - y1) >= 140 and (x2 - x1) >= 160:
                        caja = [y1, x1, y2, x2]
                except Exception:
                    caja = None

            hl_mod = _mod_opcional("herramientas_lab")
            loc_fn = getattr(hl_mod, "localizar_cajas_palabras_ocr", None) if hl_mod is not None else None
            if not caja and (es_pdf or max(im.size) >= 1800) and callable(loc_fn):
                try:
                    hits_raw: object = loc_fn(im, citas_obj or [])
                    if isinstance(hits_raw, list) and hits_raw:
                        hits_ocr = [x for x in hits_raw if isinstance(x, dict)]
                        if hits_ocr:
                            ymin = max(0, min(int(x["ymin"]) for x in hits_ocr) - 60)
                            xmin = max(0, min(int(x["xmin"]) for x in hits_ocr) - 40)
                            ymax = min(1000, max(int(x["ymax"]) for x in hits_ocr) + 95)
                            xmax = min(1000, max(int(x["xmax"]) for x in hits_ocr) + 40)
                            if ymax > ymin + 90 and xmax > xmin + 120:
                                caja = [ymin, xmin, ymax, xmax]
                except Exception as e:
                    print(f"   [libro_agentes L886] {type(e).__name__}: {str(e)[:60]}")

            if caja and caja[2] > caja[0] + 30 and caja[3] > caja[1] + 30:
                w, h = im.size
                px1, py1 = int(max(0, caja[1] - 12) * w / 1000), int(max(0, caja[0] - 12) * h / 1000)
                px2, py2 = int(min(1000, caja[3] + 12) * w / 1000), int(min(1000, caja[2] + 12) * h / 1000)
                if px2 - px1 >= 40 and py2 - py1 >= 40:
                    im_crop = im.crop((px1, py1, px2, py2))
                    im.close()
                    im = im_crop

            if not es_pdf_digital:
                im_clean = _limpiar_recorte_texto_editorial(im)
                if im_clean is not im:
                    im.close()
                    im = im_clean

            im.thumbnail((1700, 1700), Image.Resampling.LANCZOS)
            with io.BytesIO() as buf:
                im.save(buf, format="JPEG", quality=92, optimize=True)
                return buf.getvalue(), texto_pdf
        finally:
            if im is not None:
                try:
                    im.close()
                except Exception as e:
                    print(f"   [libro_agentes L912] {type(e).__name__}: {str(e)[:60]}")

    def eliminar_archivo_drive(self, file_id: str) -> bool:
        fid = extraer_drive_id(file_id)
        if not self.drive_upload_url or not fid:
            return False
        parsed = urllib.parse.urlsplit(self.drive_upload_url)
        if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() != "script.google.com":
            return False
        payload: dict[str, str] = {"accion": "eliminar_archivo", "fileId": fid}
        if self.webapp_secret:
            payload["secret"] = self.webapp_secret
        req = urllib.request.Request(  # noqa: S310
            self.drive_upload_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            from sheets_drive_seguro import _AppsScriptRedirectHandler

            opener = urllib.request.build_opener(_AppsScriptRedirectHandler())
            with opener.open(req, timeout=30.0) as resp:
                raw = resp.read(65536).decode("utf-8", errors="replace")
                return int(getattr(resp, "status", 0)) == 200 and '"ok":true' in raw.replace(" ", "").lower()
        except Exception:
            return False

    def subir_archivo_drive(
        self,
        data_bytes: bytes,
        nombre: str,
        mime: str,
        folder_id: str = "LIBRO_MURCIA",
        reemplazar_file_id: str = "",
    ) -> tuple[str, str]:
        """Sube archivos (incluso tomos >32 MB) vía `sheets_drive_seguro.subir_archivo_drive_seguro`."""
        if not data_bytes:
            return "", ""
        with tempfile.TemporaryDirectory(prefix="libro_up_") as tmp_d:
            safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", nombre) or "archivo_libro.bin"
            tmp_path = Path(tmp_d) / safe_name
            tmp_path.write_bytes(data_bytes)
            new_url, metodo = subir_archivo_drive_seguro(
                tmp_path,
                safe_name,
                mime_type=mime,
                folder_id=folder_id or "LIBRO_MURCIA",
                drive_upload_url=self.drive_upload_url,
                webapp_secret=self.webapp_secret,
            )
        if not new_url:
            return "", ""
        new_id = extraer_drive_id(new_url)
        if new_id:
            print(f"   [Libro Drive] {safe_name} subido vía {metodo}.")
            old_id = extraer_drive_id(reemplazar_file_id)
            if old_id and old_id != new_id:
                self.eliminar_archivo_drive(old_id)
        return new_id, new_url


# =====================================================================
# AGENTE 2: DOCUMENTALISTA DE FOTOGRAFÍAS
# =====================================================================
class AgenteDocumentalistaFotos:
    def __init__(self, drive_svc: object | None, archivero: AgenteArchiveroRecortador) -> None:
        self.drive_svc = drive_svc
        self.archivero = archivero

    @staticmethod
    def _sugerir_entrada_para_foto(cof_k: str, anio_dec: str, paginas: list[dict[str, object]]) -> str:
        if not paginas or cof_k == "otros":
            return ""
        _, anio_f, prec = _parsear_una_fecha(anio_dec)
        cands = [
            p for p in paginas
            if p.get("cofradia_key") == cof_k and p.get("estado_editorial") != "DESCARTADA_LIBRO"
        ]
        if not cands or prec < 1 or anio_f <= 0:
            return ""
        cands.sort(key=lambda p: abs(int(str(p.get("anio") or 9999)) - anio_f))
        best_anio = int(str(cands[0].get("anio") or 9999))
        return f"{cands[0]['id_entrada']} ({cands[0].get('anio') or 's/f'})" if abs(best_anio - anio_f) <= 12 else ""

    def listar_y_clasificar_nuevas(
        self,
        folder_id: str,
        ids_ya_indexados: set[str],
        md5_ya_indexados: set[str] | None = None,
        paginas_ref: list[dict[str, object]] | None = None,
        max_vision_nuevas: int = 4,
        max_nuevas_turno: int = 25,
    ) -> list[list[object]]:
        if self.drive_svc is None or not folder_id:
            return []
        files_fn = getattr(self.drive_svc, "files", None)
        if not callable(files_fn):
            return []
        files_res = files_fn()
        list_fn = getattr(files_res, "list", None)
        if not callable(list_fn):
            return []

        excl = ("logo", "escudo", "marca", "watermark", "lcm", "cover", "portada", "lamina_")
        vistos_md5: set[str] = set(md5_ya_indexados or set())
        nuevas_filas: list[list[object]] = []
        vis_usadas = 0
        cola_carpetas: list[tuple[str, str, int]] = [(folder_id, "", 0)]
        carpetas_vistas: set[str] = {folder_id}

        while cola_carpetas and len(nuevas_filas) < max_nuevas_turno:
            cur_fid, cur_ruta, prof = cola_carpetas.pop(0)
            pt: str | None = None
            while len(nuevas_filas) < max_nuevas_turno:
                req = list_fn(
                    q=f"'{cur_fid}' in parents and trashed = false",
                    pageSize=100,
                    pageToken=pt,
                    fields="nextPageToken, files(id, name, mimeType, description, md5Checksum)",
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                )
                exec_fn = getattr(req, "execute", None)
                if not callable(exec_fn):
                    break
                res_obj: object = exec_fn()
                res = res_obj if isinstance(res_obj, dict) else {}
                raw_files = res.get("files")
                if not isinstance(raw_files, list):
                    break

                for f in raw_files:
                    if not isinstance(f, dict) or len(nuevas_filas) >= max_nuevas_turno:
                        break
                    fid = str(f.get("id") or "").strip()
                    nom = str(f.get("name") or "").strip()
                    mime = str(f.get("mimeType") or "").lower()
                    nl = nom.lower()
                    if not fid:
                        continue
                    if mime == "application/vnd.google-apps.folder":
                        if prof < 3 and fid not in carpetas_vistas:
                            carpetas_vistas.add(fid)
                            cola_carpetas.append((fid, f"{cur_ruta} {nom}".strip(), prof + 1))
                        continue
                    if fid in ids_ya_indexados or any(p in nl for p in excl) or (
                        "image" not in mime and not nl.endswith((".jpg", ".jpeg", ".png", ".webp"))
                    ):
                        continue
                    md5 = str(f.get("md5Checksum") or "").strip()
                    ids_ya_indexados.add(fid)
                    if md5 and md5 in vistos_md5:
                        continue
                    if md5:
                        vistos_md5.add(md5)

                    url_dr = f"https://drive.google.com/file/d/{fid}/view"
                    txt_meta = f"{cur_ruta} {nom} {str(f.get('description') or '').strip()}"
                    cof_k, _ = clasificar_cofradia(txt_meta)
                    m_anio = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", txt_meta)
                    anio_dec = m_anio.group(1) if m_anio else ""
                    paso_img, fuente_atr, notas = "", (f"Drive/{cur_ruta}" if cur_ruta else "Nombre/Metadatos Drive"), ""

                    if cof_k != "otros" and anio_dec:
                        notas = "Atribución preliminar por nombre/carpeta; pendiente de validar en panel."
                    elif vis_usadas < max_vision_nuevas:
                        raw_b = self.archivero.descargar_original_bytes(fid)
                        if raw_b:
                            try:
                                with Image.open(io.BytesIO(raw_b)) as raw_im:
                                    im = ImageOps.exif_transpose(raw_im).convert("RGB")
                                try:
                                    if im.size[0] < 120 or im.size[1] < 120:
                                        continue
                                    im.thumbnail((640, 640), Image.Resampling.LANCZOS)
                                    with io.BytesIO() as buf:
                                        im.save(buf, format="JPEG", quality=80)
                                        jpg_b = buf.getvalue()
                                finally:
                                    im.close()
                                p_vis = construir_prompt_fuente_cerrada(
                                    (
                                        "Eres documentalista fotográfico de la Semana Santa de Murcia capital.\n"
                                        "Si NO puedes identificar con alta seguridad la cofradía o el paso, "
                                        "pon confianza='DUDOSA' y cofradia_texto='otros'."
                                    ),
                                    [("METADATOS_DRIVE", f"Archivo: {nom} | Carpeta: {cur_ruta or '-'}", 300)],
                                    'SOLO JSON: {"cofradia_texto":"...","paso_o_imagen":"...","anio_o_decada":"...","confianza":"ALTA|DUDOSA","observacion":"..."}',
                                )
                                d_vis = llamar_ia_cascada(p_vis, img_bytes=jpg_b, temperatura=0.0)
                                vis_usadas += 1
                                if d_vis:
                                    if str(d_vis.get("confianza") or "").upper() == "ALTA" and d_vis.get("cofradia_texto"):
                                        cof_k, _ = clasificar_cofradia(str(d_vis["cofradia_texto"]))
                                    paso_img = str(d_vis.get("paso_o_imagen") or "").strip()[:120]
                                    anio_dec = anio_dec or str(d_vis.get("anio_o_decada") or "").strip()[:40]
                                    fuente_atr = "Visión IA (Pendiente validar editor)"
                                    notas = str(d_vis.get("observacion") or "")[:220]
                            except Exception as e:
                                print(f"   [libro_agentes L1112] {type(e).__name__}: {str(e)[:60]}")

                    sug = self._sugerir_entrada_para_foto(cof_k, anio_dec, paginas_ref or [])
                    nuevas_filas.append(
                        [f"FOT_{fid[:12]}", fid, nom, url_dr, cof_k, paso_img, anio_dec, fuente_atr, "PENDIENTE_VALIDAR", "", notas, md5, sug]
                    )
                next_pt = res.get("nextPageToken")
                if not next_pt:
                    break
                pt = str(next_pt)
        return nuevas_filas


# =====================================================================
# AGENTE 3: CRONISTA DE CAPÍTULO (VISIÓN REAL + ANTI PROMPT-INJECTION)
# =====================================================================
class AgenteCronistaLibro:
    def redactar_pagina(
        self,
        doc: dict[str, object],
        texto_fuente: str,
        img_bytes: bytes = b"",
        memoria_humana: str = "",
    ) -> dict[str, object]:
        fecha_s = str(doc.get("fecha") or "")
        cof_nom = str(doc.get("cofradia_nombre") or "")
        lit_ctx = contexto_liturgico(fecha_s)
        foco_exc = str(doc.get("foco_exclusivo") or "").strip()
        fuente_limpia, firmas_excl = limpiar_firma_en_dossier(texto_fuente)
        es_pdf_dig = bool(doc.get("es_pdf_digital"))
        img_envio = img_bytes if (img_bytes and (not es_pdf_dig or _texto_ocr_parece_ruidoso(fuente_limpia) or foco_exc)) else b""

        bloques: list[tuple[str, str, int]] = []
        if memoria_humana.strip():
            bloques.append(("MEMORIA_EDITOR", memoria_humana, 900))
        if fuente_limpia.strip():
            bloques.append(("FUENTE_DOCUMENTAL", fuente_limpia, 8500))

        rol_reglas = "\n".join(filter(None, [
            "Eres el Historiador y Cronista Principal del 'Libro de la Historia de la Semana Santa de Murcia'.",
            f"Redacta UNA crónica histórica de libro para el capítulo '{cof_nom}' (Fecha documento: {fecha_s}).",
            f"FOCO EXCLUSIVO OBLIGATORIO: extrae y redacta ÚNICAMENTE lo relativo a '{foco_exc}'. Ignora noticias vecinas y otras cofradías." if foco_exc else "",
            lit_ctx,
            LEXICO_MURCIANO_POSITIVO,
            "REGLAS INQUEBRANTABLES DE FUENTE CERRADA:",
            "1. CERO INVENCIÓN: todo dato, fecha, hora, nombre, cargo, templo, calle, escultor, prenda, cifra y cita « » debe figurar literalmente en FUENTE_DOCUMENTAL (la imagen manda sobre el OCR).",
            "2. RIQUEZA DOCUMENTAL (260–390 palabras siempre que haya materia en 2 o 3 párrafos): extrae nombres, cargos, acuerdos, calles, horarios, imagineros, precios y anécdotas sin relleno.",
            "3. PROHIBIDO mencionar dentro del cuerpo el periódico, número de página, columna o firma del periodista.",
            "4. PROHIBIDO comentar el 'tono del cronista' o contexto externo no escrito.",
            "5. CITAS LITERALES COMPLETAS: 1 a 3 oraciones completas copiadas LITERALMENTE de la fuente, empezando en mayúscula y con sentido pleno.",
            "6. Si el documento pertenece realmente a OTRA cofradía, indícalo en 'cofradia_confirmada'.",
            f"7. FIRMAS EXCLUIDAS: {', '.join(firmas_excl)}" if firmas_excl else "",
            "Usa la imagen adjunta para contrastar horas, fechas, cifras y nombres propios." if img_envio else "",
        ]))

        prompt = construir_prompt_fuente_cerrada(
            rol_reglas,
            bloques,
            'SOLO JSON: {"titulo_pagina":"Título completo e impactante (máx 75 car., sin cortar palabras)","cofradia_confirmada":"Nombre exacto","texto_libro":"...","citas_literales":["..."],"datos_clave":{"personajes":[],"templos_calles":[],"escultores_obras":[],"cifras":[]}}',
        )

        res, modelo_usado = llamar_ia_cascada_meta(prompt, img_bytes=img_envio, temperatura=0.08)
        if not res or not res.get("texto_libro"):
            resumo, _ = limpiar_firma_en_dossier(
                " ".join(filter(None, [str(doc.get("resumen") or ""), str(doc.get("anecdota") or "")])).strip()
            )
            return {
                "titulo_pagina": _truncar_titulo_palabra(f"{cof_nom} ({fecha_s or 's/f'})", 115),
                "cofradia_confirmada": cof_nom,
                "texto_libro": depurar_lexico_murciano(resumo, fuente_limpia),
                "citas_literales": [],
                "datos_clave": {},
                "_modelo_usado": "",
                "_firmas_excluidas": firmas_excl,
            }

        cuerpo, _ = limpiar_firma_en_dossier(str(res.get("texto_libro") or "").strip())
        cuerpo = depurar_lexico_murciano(cuerpo, fuente_limpia)
        tit, _ = limpiar_firma_en_dossier(str(res.get("titulo_pagina") or cof_nom).strip())
        tit = _truncar_titulo_palabra(depurar_lexico_murciano(tit, fuente_limpia), 115)
        raw_citas = res.get("citas_literales")
        citas_raw = raw_citas if isinstance(raw_citas, list) else []
        citas_ok = (
            verificar_citas_en_fuente(citas_raw, fuente_limpia)
            if fuente_limpia
            else [f"«{str(c).strip(' «»')}»" for c in citas_raw if _es_cita_completa(str(c))][:3]
        )
        return {
            "titulo_pagina": tit,
            "cofradia_confirmada": str(res.get("cofradia_confirmada") or cof_nom).strip(),
            "texto_libro": cuerpo,
            "citas_literales": citas_ok,
            "datos_clave": _sanear_datos_clave(res.get("datos_clave"), firmas_excl),
            "_modelo_usado": modelo_usado,
            "_firmas_excluidas": firmas_excl,
        }


# =====================================================================
# AGENTE 4: JUEZ VERIFICADOR (VISIÓN OBLIGATORIA + DIVERSIDAD MODELO)
# =====================================================================
class AgenteJuezLibro:
    def auditar_pagina(
        self,
        doc: dict[str, object],
        borrador: dict[str, object],
        texto_fuente: str,
        img_bytes: bytes = b"",
        memoria_humana: str = "",
    ) -> dict[str, object]:
        fuente_limpia, _ = limpiar_firma_en_dossier(texto_fuente)
        if len((fuente_limpia or "").strip()) < 80 and not img_bytes:
            return {
                "dictamen": "OBSERVACIONES",
                "cofradia_clara": True,
                "notas": "Transcripción breve; revisar recorte.",
                "titulo_corregido": borrador["titulo_pagina"],
                "texto_corregido": borrador["texto_libro"],
                "citas_corregidas": borrador.get("citas_literales") or [],
            }

        cof_nom = str(doc.get("cofradia_nombre") or "")
        lit_ctx = contexto_liturgico(str(doc.get("fecha") or ""))
        foco_exc = str(doc.get("foco_exclusivo") or "").strip()
        modelo_cron = str(borrador.get("_modelo_usado") or "")
        raw_fx = borrador.get("_firmas_excluidas")
        firmas_excl = [str(x) for x in raw_fx] if isinstance(raw_fx, list) else []
        borrador_pub = {k: borrador.get(k) for k in ("titulo_pagina", "cofradia_confirmada", "texto_libro", "citas_literales")}

        bloques: list[tuple[str, str, int]] = [
            ("FUENTE_ORIGINAL", fuente_limpia, 8500),
            ("BORRADOR_A_AUDITAR", json.dumps(borrador_pub, ensure_ascii=False), 4800),
        ]
        if memoria_humana.strip():
            bloques.append(("MEMORIA_EDITOR", memoria_humana, 900))

        rol_reglas = "\n".join(filter(None, [
            "Eres el Juez Verificador Supremo del 'Libro de la Historia de la Semana Santa de Murcia' (MODO FUENTE CERRADA).",
            f"Audita esta página del capítulo '{cof_nom}' frente a la FUENTE_ORIGINAL.",
            f"FOCO EXCLUSIVO: verifica que trate ÚNICAMENTE de '{foco_exc}'." if foco_exc else "",
            "0. AUTORIDAD VISUAL: Si se adjunta imagen del documento, CONTRASTA OBLIGATORIAMENTE horas, fechas, cifras y nombres propios. La imagen manda sobre el OCR." if img_bytes else "",
            lit_ctx,
            "REGLAS:",
            "1. Corrige cualquier nombre, templo, escultor, prenda, fecha, hora o cifra que difiera de la FUENTE / IMAGEN.",
            "2. Mantén toda la riqueza documental fiel del borrador (no resumas).",
            "3. Cero mención a periódico, página o periodista dentro del texto/título.",
            "4. Léxico murciano auténtico y cero anacronismos litúrgicos.",
            "5. En 'citas_corregidas', conserva SOLO oraciones completas literales con sentido propio.",
            "6. 'cofradia_clara': false si el documento trata principalmente de otra cofradía.",
            f"7. Firmas prohibidas: {', '.join(firmas_excl)}" if firmas_excl else "",
        ]))

        prompt = construir_prompt_fuente_cerrada(
            rol_reglas,
            bloques,
            'SOLO JSON: {"dictamen":"OK"|"OBSERVACIONES"|"ALERTA","cofradia_clara":true,"notas":"...","titulo_corregido":"...","texto_corregido":"...","citas_corregidas":["..."]}',
        )

        res, modelo_juez = llamar_ia_cascada_meta(
            prompt,
            img_bytes=img_bytes,
            temperatura=0.0,
            preferir_distinto_de=modelo_cron,
        )
        if not res or not res.get("dictamen"):
            return {
                "dictamen": "OBSERVACIONES",
                "cofradia_clara": True,
                "notas": "Pendiente validación juez.",
                "titulo_corregido": borrador["titulo_pagina"],
                "texto_corregido": borrador["texto_libro"],
                "citas_corregidas": borrador.get("citas_literales") or [],
            }

        dictamen = str(res.get("dictamen") or "OBSERVACIONES").upper()
        if dictamen not in ("OK", "OBSERVACIONES", "ALERTA"):
            dictamen = "OBSERVACIONES"

        txt_fin, _ = limpiar_firma_en_dossier(str(res.get("texto_corregido") or borrador["texto_libro"]).strip())
        txt_fin = depurar_lexico_murciano(txt_fin, fuente_limpia)
        tit_fin, _ = limpiar_firma_en_dossier(str(res.get("titulo_corregido") or borrador["titulo_pagina"]).strip())
        tit_fin = _truncar_titulo_palabra(depurar_lexico_murciano(tit_fin, fuente_limpia), 115)

        raw_cand = res.get("citas_corregidas")
        raw_borr = borrador.get("citas_literales")
        citas_cand = raw_cand if isinstance(raw_cand, list) else (raw_borr if isinstance(raw_borr, list) else [])
        citas_fin = (
            verificar_citas_en_fuente(citas_cand, fuente_limpia)
            if fuente_limpia
            else [f"«{str(c).strip(' «»')}»" for c in citas_cand if _es_cita_completa(str(c))][:3]
        )

        cofradia_clara = bool(res.get("cofradia_clara", True))
        notas_txt = str(res.get("notas") or "").strip()
        cof_conf = str(borrador.get("cofradia_confirmada") or "").strip()
        if cof_conf and not foco_exc:
            ck_conf, _ = clasificar_cofradia(cof_conf)
            if ck_conf != "otros" and ck_conf != doc.get("cofradia_key"):
                cofradia_clara = False
                notas_txt += f" [Posible pertenencia real: {NOMBRES_COF_MAP.get(ck_conf, cof_conf)}]"

        alertas_loc = auditar_lexico_prohibido(txt_fin)
        if alertas_loc:
            if dictamen == "OK":
                dictamen = "OBSERVACIONES"
            notas_txt += f" [Léxico revisado: {', '.join(alertas_loc)}]"
        if tiene_meta_slop(txt_fin) or tiene_contexto_articulista(txt_fin):
            if dictamen == "OK":
                dictamen = "OBSERVACIONES"
            notas_txt += " [Posible metadiscurso/articulista]"
        if modelo_juez:
            notas_txt = f"{notas_txt} (Juez: {modelo_juez})".strip()

        return {
            "dictamen": dictamen,
            "cofradia_clara": cofradia_clara,
            "notas": redactar_secretos(notas_txt)[:450],
            "titulo_corregido": tit_fin,
            "texto_corregido": txt_fin,
            "citas_corregidas": citas_fin,
        }


# =====================================================================
# AGENTE 5: EDITOR DE CAPÍTULO (ESTUDIO PRELIMINAR / PRÓLOGO)
# =====================================================================
class AgenteEditorCapitulo:
    def redactar_prologo(self, cofradia_nombre: str, paginas_capitulo: list[dict[str, object]]) -> str:
        activas = [p for p in paginas_capitulo if str(p.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
        if len(activas) < 2:
            return ""
        activas.sort(key=clave_orden_cronologico)
        dossier = "\n".join(
            f"[{p.get('anio') or 's/f'}] {p.get('titulo_pagina') or ''}: {str(p.get('texto_libro') or '')[:240].replace(chr(10), ' ')}"
            for p in activas[:45]
        )
        prompt = construir_prompt_fuente_cerrada(
            (
                "Eres el Director Editorial e Historiador del 'Libro de la Historia de la Semana Santa de Murcia'.\n"
                f"Redacta el ESTUDIO PRELIMINAR / PRÓLOGO del capítulo '{cofradia_nombre}' (3–4 párrafos elegantes, 340–480 palabras).\n"
                f"{LEXICO_MURCIANO_POSITIVO}\n"
                "REGLAS: 1) CERO INVENCIÓN: menciona ÚNICAMENTE hechos, años, templos, escultores, personajes, tronos, cifras y sucesos en HITOS_VERIFICADOS.\n"
                "2) Construye una síntesis histórica fluida conectando sus etapas sin listarlos como tabla ni citar periódicos."
            ),
            [("HITOS_VERIFICADOS", dossier, 11000)],
            'SOLO JSON: {"prologo":"Texto completo en 3-4 párrafos separados por \\n\\n"}',
        )
        res = llamar_ia_cascada(prompt, temperatura=0.18)
        return depurar_lexico_murciano(str(res.get("prologo") or "").strip(), dossier) if (res and res.get("prologo")) else ""


# =====================================================================
# AGENTE 6: MARKETING EDITORIAL, NAMING Y LANZAMIENTO
# =====================================================================
class AgenteMarketingEditorial:
    def generar_kit_lanzamiento(
        self,
        titulo_obra: str,
        paginas: list[dict[str, object]],
        cofradia_nombre: str = "",
    ) -> dict[str, object]:
        del cofradia_nombre
        activas = [p for p in paginas if str(p.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
        activas.sort(key=clave_orden_cronologico)
        if not activas:
            return {}
        anios = [int(str(p["anio"])) for p in activas if str(p.get("anio") or "").isdigit() and int(str(p["anio"])) > 0]
        rango = f"{min(anios)}–{max(anios)}" if anios else "siglos pasados"
        muestra = "\n".join(
            f"- [{p.get('anio') or 's/f'}] ({p.get('cofradia_nombre')}) {p.get('titulo_pagina')}: {str(p.get('texto_libro') or '')[:200].replace(chr(10), ' ')}"
            for p in activas[:40]
        )
        prompt = construir_prompt_fuente_cerrada(
            (
                "Eres Director de Marketing Editorial y Naming de Colecciones en Murcia (@lascorrelativasmurcianas).\n"
                f"Prepara el KIT DE LANZAMIENTO COMERCIAL para la obra '{titulo_obra}' ({len(activas)} hitos verificados, arco temporal {rango}).\n"
                f"{LEXICO_MURCIANO_POSITIVO}\n"
                "REGLA: Basa cada ejemplo o gancho EXCLUSIVAMENTE en HITOS_REALES (cero invención)."
            ),
            [("HITOS_REALES", muestra, 11000)],
            'SOLO JSON: {"propuestas_titulo":[{"coleccion":"...","titulo":"...","subtitulo":"..."}],"subtitulo_sugerido":"Subtítulo breve elegante","sinopsis_contraportada":"130-165 palabras para contraportada y Amazon","bullets_venta":["3-4 puntos breves"],"nota_prensa":"Nota de prensa completa para La Verdad, La Opinión, Onda Regional y 7TV (~300 palabras)","propuesta_cofradias":"Mensaje comercial breve para cofradías y librerías de Murcia","guiones_ig_preventa":["3 ganchos teaser cortos para Reels/Stories invitando a reservar el libro"]}',
        )
        res = llamar_ia_cascada(prompt, temperatura=0.25)
        if not res or not res.get("sinopsis_contraportada"):
            return {
                "propuestas_titulo": [],
                "subtitulo_sugerido": f"{len(activas)} hitos verificados en prensa, actas y protocolos ({rango})",
                "sinopsis_contraportada": f"{titulo_obra} reúne {len(activas)} hitos documentales verificados ({rango}) de la Semana Santa de Murcia capital.",
                "bullets_venta": [f"{len(activas)} documentos históricos verificados", "Fuente cerrada en prensa y protocolos", "Edición 17 × 24 cm"],
                "nota_prensa": "",
                "propuesta_cofradias": "",
                "guiones_ig_preventa": [],
            }
        raw_bul = res.get("bullets_venta")
        raw_gui = res.get("guiones_ig_preventa")
        return {
            "propuestas_titulo": res.get("propuestas_titulo") if isinstance(res.get("propuestas_titulo"), list) else [],
            "subtitulo_sugerido": depurar_lexico_murciano(str(res.get("subtitulo_sugerido") or "").strip(), muestra),
            "sinopsis_contraportada": depurar_lexico_murciano(str(res.get("sinopsis_contraportada") or "").strip(), muestra),
            "bullets_venta": [depurar_lexico_murciano(str(b), muestra) for b in (raw_bul[:4] if isinstance(raw_bul, list) else [])],
            "nota_prensa": depurar_lexico_murciano(str(res.get("nota_prensa") or "").strip(), muestra),
            "propuesta_cofradias": depurar_lexico_murciano(str(res.get("propuesta_cofradias") or "").strip(), muestra),
            "guiones_ig_preventa": [depurar_lexico_murciano(str(g), muestra) for g in (raw_gui[:5] if isinstance(raw_gui, list) else [])],
        }


# =====================================================================
# AGENTE 7: BUSCADOR DE LAGUNAS POR COFRADÍA Y DÉCADA (0 TOKENS IA)
# =====================================================================
def _leer_url_texto_segura(url: str, *, accept: str = "application/json", timeout_s: float = 12.0) -> str:
    if not url_publica_segura(url, verificar_dns=False):
        return ""
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={"User-Agent": _UA_ACADEMICA, "Accept": accept},
        method="GET",
    )
    try:
        with abrir_url_segura(req, timeout_s=timeout_s, verificar_dns=False, permitir_redirects=False) as resp:
            if int(getattr(resp, "status", 0)) != 200:
                return ""
            buf = bytearray()
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > _MAX_API_BYTES:
                    break
            return buf.decode("utf-8", errors="ignore")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
        return ""


class AgenteBuscadorLagunasSemanaSanta:
    """Detecta huecos por cofradía/década y sondea BVPH, BNE, AMM Pandora4, Digitum UM y OpenAlex."""

    def detectar_lagunas_por_cofradia_decada(
        self,
        paginas: list[dict[str, object]],
        *,
        decadas_objetivo: tuple[int, ...] = (1890, 1900, 1910, 1920, 1930, 1940, 1950, 1960, 1970, 1980, 1990),
        umbral_min: int = 1,
        cofradia_filtro: str = "",
    ) -> list[dict[str, object]]:
        conteos: dict[tuple[str, int], int] = {}
        for p in paginas:
            if str(p.get("estado_editorial") or "").upper() == "DESCARTADA_LIBRO":
                continue
            ck = str(p.get("cofradia_key") or "otros")
            if ck == "otros":
                continue
            anio = _safe_int(p.get("anio"), 0)
            if anio < 1850 or anio > 2026:
                continue
            dec = (anio // 10) * 10
            conteos[(ck, dec)] = conteos.get((ck, dec), 0) + 1

        hoy = datetime.now(TZ_ES).strftime("%Y-%m-%d %H:%M")
        lagunas: list[dict[str, object]] = []
        filtro_k = clasificar_cofradia(cofradia_filtro)[0] if cofradia_filtro else ""

        for ck, cnom in ORDEN_COFRADIAS:
            if ck == "otros" or (filtro_k and ck != filtro_k):
                continue
            termino = _TERMINOS_BUSQUEDA_COFRADIA.get(ck, cnom)
            for dec in decadas_objetivo:
                n = conteos.get((ck, dec), 0)
                if n > umbral_min:
                    continue
                dec_fin = dec + 9
                q_base = f'"{termino}" Murcia {dec}'
                q_enc = urllib.parse.quote(f"{termino} Murcia")
                prio = "ALTA" if (n == 0 and 1900 <= dec <= 1980) else "MEDIA"
                lid = "L1LAG_" + hashlib.md5(f"{ck}|{dec}".encode("utf-8"), usedforsecurity=False).hexdigest()[:10].upper()
                lagunas.append(
                    {
                        "id_laguna": lid,
                        "cofradia_key": ck,
                        "cofradia_nombre": cnom,
                        "decada": f"{dec}-{dec_fin}",
                        "anio_ini": dec,
                        "anio_fin": dec_fin,
                        "docs_actuales": n,
                        "prioridad": prio,
                        "query": q_base,
                        "url_bvph": f"https://prensahistorica.mcu.es/es/consulta/busqueda.do?campo={q_enc}&fechaIni={dec}&fechaFin={dec_fin}",
                        "url_bne": f"https://hemerotecadigital.bne.es/hd/es/advanced?t={q_enc}",
                        "url_amm": f"https://www.archivodemurcia.es/p_pandora4/results.vm?w={q_enc}&view=hemeroteca",
                        "url_digitum": f"https://digitum.um.es/digitum/discover?query={q_enc}",
                        "url_openalex": f"https://api.openalex.org/works?search={q_enc}",
                        "hallazgos_json": "[]",
                        "estado": "PENDIENTE",
                        "actualizado_es": hoy,
                    }
                )
        lagunas.sort(key=lambda x: (0 if x["prioridad"] == "ALTA" else 1, _safe_int(x["anio_ini"]), str(x["cofradia_key"])))
        return lagunas

    def _sondear_digitum(self, termino: str, anio_ini: int, anio_fin: int) -> list[dict[str, str]]:
        q = urllib.parse.urlencode({"query": f"{termino} Murcia {anio_ini}", "size": "5"})
        raw = _leer_url_texto_segura(f"https://digitum.um.es/digitum_server/api/discover/search/objects?{q}")
        if not raw or not raw.lstrip().startswith("{"):
            return []
        try:
            data: object = json.loads(raw)
        except Exception:
            return []
        out: list[dict[str, str]] = []
        emb = data.get("_embedded") if isinstance(data, dict) else None
        sr = emb.get("searchResult") if isinstance(emb, dict) else None
        emb2 = sr.get("_embedded") if isinstance(sr, dict) else None
        objs = emb2.get("objects") if isinstance(emb2, dict) else None
        for obj in (objs if isinstance(objs, list) else []):
            if not isinstance(obj, dict):
                continue
            eo = obj.get("_embedded")
            it = eo.get("indexableObject") if isinstance(eo, dict) else None
            if not isinstance(it, dict):
                continue
            uuid = str(it.get("uuid") or "").strip()
            nom = str(it.get("name") or "").strip()
            if uuid and nom:
                out.append(
                    {
                        "fuente": "DIGITUM_UM",
                        "etiqueta_rigor": "PENDIENTE_VERIFICAR_ORIGINAL",
                        "titulo": f"{nom[:200]} ({anio_ini}-{anio_fin})",
                        "url": f"https://digitum.um.es/digitum/handle/10201/{uuid}",
                    }
                )
        return out

    def _sondear_openalex(self, termino: str, anio_ini: int, anio_fin: int) -> list[dict[str, str]]:
        q = urllib.parse.urlencode(
            {
                "search": f"{termino} Semana Santa Murcia",
                "per-page": "5",
                "select": "id,doi,title,publication_year,open_access",
            }
        )
        raw = _leer_url_texto_segura(f"https://api.openalex.org/works?{q}")
        if not raw or not raw.lstrip().startswith("{"):
            return []
        try:
            data: object = json.loads(raw)
        except Exception:
            return []
        results = data.get("results") if isinstance(data, dict) else None
        out: list[dict[str, str]] = []
        for wk in (results if isinstance(results, list) else []):
            if not isinstance(wk, dict):
                continue
            tit = str(wk.get("title") or "").strip()
            if not tit or "murcia" not in limpiar_texto(tit):
                continue
            doi = str(wk.get("doi") or "").strip()
            oa_obj = wk.get("open_access")
            oa_url = str(oa_obj.get("oa_url") or "") if isinstance(oa_obj, dict) else ""
            u = oa_url or doi or str(wk.get("id") or "")
            if not u or not url_publica_segura(u, verificar_dns=False):
                continue
            out.append(
                {
                    "fuente": "OPENALEX",
                    "etiqueta_rigor": ETQ_BIBLIO_SECUNDARIA,
                    "titulo": f"[{wk.get('publication_year') or 's/f'}] {tit[:190]} ({anio_ini}-{anio_fin})",
                    "url": u,
                }
            )
        return out

    def _sondear_amm_pandora(self, url_amm: str) -> list[dict[str, str]]:
        raw = _leer_url_texto_segura(url_amm, accept="text/html", timeout_s=12.0)
        if not raw or len(raw) < 400:
            return []
        out: list[dict[str, str]] = []
        for a in BeautifulSoup(raw, "html.parser").find_all("a", href=True):
            href = str(a["href"]).strip()
            txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
            if ("viewer.vm" not in href and "results.vm?q=" not in href) or len(txt) < 8:
                continue
            full_u = urllib.parse.urljoin(url_amm, href)
            if not url_publica_segura(full_u, verificar_dns=False):
                continue
            out.append(
                {
                    "fuente": "AMM_HEMEROTECA",
                    "etiqueta_rigor": "PENDIENTE_VERIFICAR_ORIGINAL",
                    "titulo": txt[:200],
                    "url": full_u,
                }
            )
            if len(out) >= 5:
                break
        return out

    def ejecutar_sondeo_lagunas(
        self,
        lagunas: list[dict[str, object]],
        *,
        max_lagunas: int = 12,
        max_segundos: float = 180.0,
    ) -> list[dict[str, object]]:
        """Consulta en vivo APIs abiertas (Digitum UM, OpenAlex, AMM Pandora4) con guardas SSRF."""
        t0 = time.time()
        sondeadas = 0
        for lag in lagunas:
            if sondeadas >= max_lagunas or (time.time() - t0) > max_segundos:
                break
            ck = str(lag.get("cofradia_key") or "")
            termino = _TERMINOS_BUSQUEDA_COFRADIA.get(ck, str(lag.get("cofradia_nombre") or ""))
            a_ini = _safe_int(lag.get("anio_ini"), 1900)
            a_fin = _safe_int(lag.get("anio_fin"), a_ini + 9)
            hallazgos: list[dict[str, str]] = []
            try:
                hallazgos.extend(self._sondear_digitum(termino, a_ini, a_fin))
                hallazgos.extend(self._sondear_openalex(termino, a_ini, a_fin))
                hallazgos.extend(self._sondear_amm_pandora(str(lag.get("url_amm") or "")))
            except Exception as exc:
                print(f"   [Lagunas L1 {ck} {a_ini}] {redactar_secretos(str(exc))[:120]}")
            lag["hallazgos_json"] = json.dumps(hallazgos[:15], ensure_ascii=False)
            lag["estado"] = "HALLAZGOS_PENDIENTES_VERIFICAR" if hallazgos else "REVISADO_SIN_HALLAZGOS_API"
            sondeadas += 1
        return lagunas


# =====================================================================
# AGENTE 8: RECONCILIADOR DE FUENTES PARALELAS (La Verdad / El Tiempo / Línea)
# =====================================================================
def _normalizar_periodico(raw: str) -> str:
    n = limpiar_texto(raw)
    if "verdad" in n:
        return "La Verdad"
    if "tiempo" in n:
        return "El Tiempo"
    if "linea" in n:
        return "Línea"
    if "liberal" in n:
        return "El Liberal"
    if "opinion" in n:
        return "La Opinión"
    if "hoja del lunes" in n:
        return "Hoja del Lunes"
    return str(raw or "Archivo").strip()[:60]


def _extraer_horas_y_cifras(texto: str) -> tuple[list[str], list[str]]:
    horas = sorted(
        set(
            m.group(0).lower().strip()
            for m in re.finditer(
                r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b|\b(?:[1-9]|1[0-2])\s*(?:y\s+media|y\s+cuarto|en\s+punto)?\s*(?:de\s+la\s+(?:tarde|noche|madrugada|manana)|horas)\b",
                limpiar_texto(texto),
            )
        )
    )[:10]
    cifras = sorted(
        set(
            m.group(0).lower().strip()
            for m in re.finditer(
                r"\b\d{1,3}(?:[.,]\d{3})*\s*(?:pesetas|reales|duros|estantes|nazarenos|pasos|tronos|penitentes|hermanos)\b",
                limpiar_texto(texto),
            )
        )
    )[:12]
    return horas, cifras


class AgenteReconciliadorFuentesParalelas:
    """Agrupa y reconcilia crónicas paralelas (*La Verdad* vs *El Tiempo* vs *Línea*)."""

    def agrupar_noticias_paralelas(
        self,
        paginas: list[dict[str, object]],
        *,
        max_dias: int = 3,
    ) -> list[list[dict[str, object]]]:
        activas = [
            p
            for p in paginas
            if str(p.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"
            and re.match(r"^\d{4}-\d{2}-\d{2}$", str(p.get("fecha_iso") or ""))
            and str(p.get("fecha_iso") or "") < "9999-01-01"
        ]
        usadas: set[str] = set()
        grupos: list[list[dict[str, object]]] = []
        rf_mod = _mod_opcional("rapidfuzz.fuzz")
        tsr_fn = getattr(rf_mod, "token_sort_ratio", None) if rf_mod is not None else None

        for i, base in enumerate(activas):
            id_b = str(base.get("id_entrada") or "")
            if not id_b or id_b in usadas:
                continue
            try:
                d_b = date.fromisoformat(str(base["fecha_iso"]))
            except ValueError:
                continue
            ck_b = str(base.get("cofradia_key") or "otros")
            per_b = _normalizar_periodico(str(base.get("periodico") or ""))
            txt_b = f"{base.get('titulo_pagina', '')} {base.get('texto_libro', '')}"
            txt_b_low = limpiar_texto(txt_b)

            grupo: list[dict[str, object]] = [base]
            pers_grupo: set[str] = {per_b}

            for cand in activas[i + 1 :]:
                id_c = str(cand.get("id_entrada") or "")
                if not id_c or id_c in usadas:
                    continue
                if str(cand.get("cofradia_key") or "otros") != ck_b:
                    continue
                per_c = _normalizar_periodico(str(cand.get("periodico") or ""))
                if per_c in pers_grupo:
                    continue
                try:
                    d_c = date.fromisoformat(str(cand["fecha_iso"]))
                except ValueError:
                    continue
                if abs((d_b - d_c).days) > max_dias:
                    continue
                txt_c = f"{cand.get('titulo_pagina', '')} {cand.get('texto_libro', '')}"
                if callable(tsr_fn):
                    sim = float(str(tsr_fn(txt_b_low, limpiar_texto(txt_c)))) / 100.0
                    umbral = 0.56
                else:
                    sim = similitud_bigramas(txt_b, txt_c)
                    umbral = 0.32
                if sim >= umbral or abs((d_b - d_c).days) <= 1:
                    grupo.append(cand)
                    pers_grupo.add(per_c)

            if len(grupo) >= 2:
                for it in grupo:
                    usadas.add(str(it.get("id_entrada") or ""))
                grupos.append(grupo)
        return grupos

    def reconciliar_grupo(
        self,
        grupo: list[dict[str, object]],
        *,
        usar_ia: bool = True,
    ) -> dict[str, object]:
        p0 = grupo[0]
        ck = str(p0.get("cofradia_key") or "otros")
        cnom = str(p0.get("cofradia_nombre") or NOMBRES_COF_MAP.get(ck, ck))
        f_ref = str(p0.get("fecha_iso") or "")
        periodicos = [_normalizar_periodico(str(p.get("periodico") or "")) for p in grupo]
        ids_ent = [str(p.get("id_entrada") or "") for p in grupo]
        id_grupo = "PAR_" + hashlib.md5("|".join(sorted(ids_ent)).encode("utf-8"), usedforsecurity=False).hexdigest()[:10].upper()

        # Contrastar horas y cifras entre cabeceras (0 tokens)
        horas_por_per: dict[str, list[str]] = {}
        cifras_por_per: dict[str, list[str]] = {}
        for p, per in zip(grupo, periodicos, strict=True):
            hs, cs = _extraer_horas_y_cifras(f"{p.get('titulo_pagina', '')} {p.get('texto_libro', '')}")
            horas_por_per[per] = hs
            cifras_por_per[per] = cs

        discrepancias: list[str] = []
        conj_horas = {tuple(v) for v in horas_por_per.values() if v}
        if len(conj_horas) > 1:
            det_h = "; ".join(f"{per}: {', '.join(hs)}" for per, hs in horas_por_per.items() if hs)
            discrepancias.append(f"Horas distintas entre cabeceras -> {det_h}")
        conj_cifras = {tuple(v) for v in cifras_por_per.values() if v}
        if len(conj_cifras) > 1:
            det_c = "; ".join(f"{per}: {', '.join(cs)}" for per, cs in cifras_por_per.items() if cs)
            discrepancias.append(f"Cifras distintas entre cabeceras -> {det_c}")

        consenso = ""
        divergencias_fin = list(discrepancias)
        dictamen = "DIVERGENCIA_REGISTRADA" if discrepancias else "CONSENSO"
        prov_used = "determinista"

        if usar_ia:
            bloques: list[tuple[str, str, int]] = [
                (
                    f"TESTIMONIO_{per.replace(' ', '_').upper()}",
                    f"Fecha: {p.get('fecha_doc') or p.get('fecha_iso')} | Título: {p.get('titulo_pagina')}\n"
                    f"{str(p.get('texto_libro') or '')}",
                    4200,
                )
                for p, per in zip(grupo, periodicos, strict=True)
            ]
            prompt = construir_prompt_fuente_cerrada(
                (
                    f"Eres el RECONCILIADOR EDITORIAL de fuentes paralelas ({' vs '.join(periodicos)}) "
                    f"para el capítulo '{cnom}' ({f_ref}).\n"
                    f"{LEXICO_MURCIANO_POSITIVO}\n"
                    "REGLAS INQUEBRANTABLES:\n"
                    "1. CERO INVENCIÓN: basa cada frase exclusivamente en los testimonios adjuntos.\n"
                    "2. Si dos periódicos se contradicen (hora, coste, número de estantes, recorrido, nombre), "
                    "NO promedies ni elijas uno en silencio: explica explícitamente qué dice cada cabecera.\n"
                    "3. Redacta 'consenso_editorial' (120–220 palabras) integrando datos coincidentes y atribuyendo "
                    "matices propios de cada diario («según *La Verdad*…; *El Tiempo* añade…; *Línea* señala…»)."
                ),
                bloques,
                'SOLO JSON: {"dictamen":"CONSENSO|DIVERGENCIA_REGISTRADA|REVISAR_HUMANO","consenso_editorial":"...","divergencias":["..."]}',
            )
            res, prov_ia = llamar_ia_cascada_meta(prompt, temperatura=0.05)
            if prov_ia:
                prov_used = f"determinista+{prov_ia}"
            if isinstance(res, dict):
                consenso = str(res.get("consenso_editorial") or "").strip()
                dic_ia = str(res.get("dictamen") or "").upper()
                if dic_ia in ("CONSENSO", "DIVERGENCIA_REGISTRADA", "REVISAR_HUMANO"):
                    if discrepancias and dic_ia == "CONSENSO":
                        dictamen = "DIVERGENCIA_REGISTRADA"
                    else:
                        dictamen = dic_ia
                div_raw = res.get("divergencias")
                if isinstance(div_raw, list):
                    for dv in div_raw:
                        dvs = str(dv or "").strip()
                        if dvs and dvs not in divergencias_fin:
                            divergencias_fin.append(dvs)

        return {
            "id_grupo": id_grupo,
            "cofradia_key": ck,
            "cofradia_nombre": cnom,
            "fecha_ref": f_ref,
            "periodicos": periodicos,
            "ids_entrada": ids_ent,
            "discrepancias_deterministas": discrepancias,
            "consenso_editorial": consenso,
            "divergencias": divergencias_fin[:15],
            "dictamen": dictamen,
            "proveedor": prov_used,
        }


def hash_entrada_hemeroteca(archivo: str, fecha: str, cofradia: str, resumen: str, literal: str) -> str:
    return hashlib.md5(f"{archivo}|{fecha}|{cofradia}|{resumen[:120]}|{len(literal)}".encode("utf-8"), usedforsecurity=False).hexdigest()[:12]
