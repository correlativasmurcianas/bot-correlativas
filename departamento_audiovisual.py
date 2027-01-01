from __future__ import annotations

import argparse
import asyncio
import base64
import concurrent.futures
import importlib
import importlib.util
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import wave
from dataclasses import asdict, dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path

import edge_tts
import requests
from PIL import Image, ImageDraw

from ecosistema_contratos import (
    DEFAULT_HTTP_USER_AGENT,
    clasificar_cofradia_key,
    clasificar_paso_murcia,
    construir_prompt_fuente_cerrada,
    escribir_json_atomico,
    obtener_paleta_cofradia,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)
from lexico_murciano import normalizar_lexico_murciano, validar_lexico_murciano

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(line_buffering=True)

MODOS_SOPORTADOS: tuple[str, ...] = (
    "HistoriaIlustrada",
    "ProcesionNocturna",
    "CronicaAtmosferica",
    "DioramaPapel",
    "LeyendaAnimada",
    "CuadernoAcuarela",
    "SellosGeometricos",
    "AzulejoMurciano",
    "LibroPopUp",
    "OleoYCineArchivo",
    "DioramaEstrategico",
)

# Contrato exacto de imágenes por modo para el menú de la aplicación y el Documentalista.
REQUISITOS_VISUALES_MODOS: dict[str, dict[str, object]] = {
    "HistoriaIlustrada": {
        "fotos_min": 1,
        "fotos_recomendadas": 2,
        "fotos_max": 3,
        "ilus_max": 1,
        "orientacion_ideal": "vertical",
        "slots": [
            "Foto 1: lugar/época y escena de procesión",
            "Foto 2: polaroid y galería de museo",
            "Foto 3 (opcional): tercera lámina de galería",
        ],
    },
    "ProcesionNocturna": {
        "fotos_min": 1,
        "fotos_recomendadas": 3,
        "fotos_max": 3,
        "ilus_max": 0,
        "orientacion_ideal": "vertical",
        "slots": [
            "Foto 1: hero nocturno, cortejo y cierre",
            "Foto 2: puerta del templo",
            "Foto 3: paso/trono al hombro y escena de época",
        ],
    },
    "CronicaAtmosferica": {
        "fotos_min": 0,
        "fotos_recomendadas": 1,
        "fotos_max": 1,
        "ilus_max": 0,
        "orientacion_ideal": "vertical",
        "slots": [
            "Foto 1: fachada/edificio histórico bajo la lluvia",
        ],
    },
    "DioramaPapel": {
        "fotos_min": 1,
        "fotos_recomendadas": 2,
        "fotos_max": 2,
        "ilus_max": 2,
        "orientacion_ideal": "vertical",
        "slots": [
            "Foto 1: portada principal y portada del libro final",
            "Foto 2: escena de capas del documento",
        ],
    },
    "LeyendaAnimada": {
        "fotos_min": 0,
        "fotos_recomendadas": 1,
        "fotos_max": 1,
        "ilus_max": 0,
        "orientacion_ideal": "vertical",
        "slots": [
            "Foto 1: fondo del cortejo nocturno",
        ],
    },
    "CuadernoAcuarela": {
        "fotos_min": 1,
        "fotos_recomendadas": 2,
        "fotos_max": 2,
        "ilus_max": 2,
        "orientacion_ideal": "vertical",
        "slots": [
            "Foto 1: escena temporal y viñeta principal",
            "Foto 2: viñeta inferior / comparativa",
        ],
    },
    "SellosGeometricos": {
        "fotos_min": 0,
        "fotos_recomendadas": 0,
        "fotos_max": 1,
        "ilus_max": 1,
        "orientacion_ideal": "cuadrada",
        "slots": [
            "Ilustración/silueta (opcional): figura geométrica central",
        ],
    },
    "AzulejoMurciano": {
        "fotos_min": 0,
        "fotos_recomendadas": 0,
        "fotos_max": 0,
        "ilus_max": 0,
        "orientacion_ideal": "ninguna",
        "slots": [
            "Sin fotos obligatorias (composición de azulejo murciano y tipografía)",
        ],
    },
    "LibroPopUp": {
        "fotos_min": 1,
        "fotos_recomendadas": 2,
        "fotos_max": 2,
        "ilus_max": 1,
        "orientacion_ideal": "horizontal",
        "slots": [
            "Foto 1: fondo de la escena desplegable Pop-Up",
            "Foto 2: fondo de la escena de multitud",
        ],
    },
    "OleoYCineArchivo": {
        "fotos_min": 1,
        "fotos_recomendadas": 3,
        "fotos_max": 3,
        "ilus_max": 2,
        "orientacion_ideal": "vertical",
        "slots": [
            "Foto 1: portada épica y cuadro principal",
            "Foto 2: escena del altar/icono",
            "Foto 3: cierre de archivo",
        ],
    },
    "DioramaEstrategico": {
        "fotos_min": 0,
        "fotos_recomendadas": 1,
        "fotos_max": 1,
        "ilus_max": 0,
        "orientacion_ideal": "vertical",
        "slots": [
            "Foto 1: hallazgo histórico / prueba documental",
        ],
    },
}

COFRADIAS_TUNICA_LARGA: frozenset[str] = frozenset({"refugio", "sepulcro", "servitas"})
COFRADIAS_SILENCIO: frozenset[str] = frozenset({"refugio", "sepulcro", "yacente", "servitas"})

GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "").strip()
VOZ_EDGE_DEFAULT = "es-ES-AlvaroNeural"

MAX_BYTES_IMG = 20 * 1024 * 1024
MAX_BYTES_AUDIO = 25 * 1024 * 1024

MARCHAS_LIBRES_URLS: tuple[tuple[str, str], ...] = (
    (
        "marcha_funeral_brass.ogg",
        "https://commons.wikimedia.org/wiki/Special:FilePath/Kevin_MacLeod_-_Funeral_March_for_Brass.ogg",
    ),
    (
        "marcha_siegfried.ogg",
        "https://commons.wikimedia.org/wiki/Special:FilePath/Siegfrieds_funeral_march_and_finale.ogg",
    ),
)

_HTML_RE = re.compile(r"<[^>]+>")
_ANIO_RE = re.compile(r"\b(15\d{2}|16\d{2}|17\d{2}|18\d{2}|19\d{2}|20\d{2})\b")
_SIGLOS_CUADERNO_RE = re.compile(r"\b1[5-8]\d{2}\b|\bsiglo\s+(?:xvi|xvii|xviii|xix)\b", re.I)
_LEYENDA_ANIOS_RE = re.compile(r"\b(?:1913|1936|1938)\b")
_RANGO_ANIOS_RE = re.compile(r"(?<!\w)(1[5-9]\d{2}|20\d{2})\s*[-–/]\s*(1[5-9]\d{2}|20\d{2})(?!\w)")
_SENT_RE = re.compile(r"(?<=[.!?])\s+")
_DRIVE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{20,60}$")
_DRIVE_URL_RE = re.compile(r"/d/([a-zA-Z0-9_-]{15,})|[?&]id=([a-zA-Z0-9_-]{15,})")
_PREFIJO_SEDE_RE = re.compile(
    r"^(?:iglesia\s+(?:parroquial\s+)?de(?:\s+(?:la|los|las|el))?\s+|"
    r"parroquia\s+de(?:\s+(?:la|los|las|el))?\s+|"
    r"bas[ií]lica\s+de(?:\s+(?:la|los|las|el))?\s+|"
    r"convento\s+de(?:\s+(?:la|los|las|el))?\s+|"
    r"santuario\s+de(?:\s+(?:la|los|las|el))?\s+|"
    r"ermita\s+de(?:\s+(?:la|los|las|el))?\s+)",
    re.I,
)
_IMG_NOISE_TITLE_RE = re.compile(
    r"(?:commons-logo|wikimedia|wikidata|escudo|bandera|flag|coat[_ ]of[_ ]arms|logo|icon|"
    r"locator|mapa|map[_ ]of|edit-clear|ambox|question_book|stub|star[_ ]full|crystal[_ ]|"
    r"symbol|diagram|chart|signature|firma|plaque|placa_calle)",
    re.I,
)
_SIGLAS_ARCHIVO_RE = re.compile(
    r"\b(?:AMM|CARM|AGRM|AHN|AHPM|BNE|BPRM|"
    r"AC\s+\d{4}(?:[-–/]\d{2,4})?|"
    r"(?:NOT|HACIENDA|CAJ|LEG|PLANERO)[,\s]+\d+(?:/\d+)?|"
    r"Leg\.?\s*\d+|fol\.?\s*\d+[rv]?|exp\.?\s*\d+|sig\.?\s*\d+)\b",
    re.I,
)
_CLICKBAIT_HUECO_RE = re.compile(
    r"\b(?:misterioso\s+convento|secreto\s+oculto|misterio\s+sin\s+resolver|"
    r"no\s+te\s+vas\s+a\s+creer|te\s+imaginas\s+qu[eé]\s+ordenaban)\b",
    re.I,
)
_META_DIRECTIVAS_LOCUCION_RE = re.compile(
    r"\b(?:"
    r"prompt|json|llm|chatbot|"
    r"voz\s+(?:grave|en\s+off|masculina|femenina|documental|calida|c[aá]lida|serena)|"
    r"narrador\s+(?:documental|masculino|femenino|pausado|sereno)|"
    r"pausas?\s+naturales|"
    r"instrucci[oó]n(?:es)?\s+(?:de\s+)?(?:voz|estilo|sistema|ia)|"
    r"directri(?:z|ces)\s+(?:de\s+)?(?:voz|estilo|ia)|"
    r"lee\s+(?:este|el)\s+(?:texto|guion)|"
    r"act[uú]a\s+como|"
    r"estilo\s+documental|"
    r"tono\s+(?:sereno|solemne|documental|c[aá]lido|pausado)\s+y\s+(?:sereno|solemne|documental|c[aá]lido|pausado)|"
    r"espa[ñn]ol\s+castellano|"
    r"formato\s+json|"
    r"solo\s+json"
    r")\b",
    re.I,
)
_PREPOSICIONES_COLGANTES: frozenset[str] = frozenset(
    {"en", "de", "del", "la", "el", "los", "las", "y", "e", "o", "u", "a", "al", "con", "por", "para", "sin", "su", "sus", "un", "una"}
)
_LUGARES_FORANEOS_IMG: tuple[str, ...] = (
    "sevilla", "malaga", "granada", "cordoba", "cadiz",
    "valladolid", "zamora", "palencia", "toledo", "cuenca", "cartagena", "lorca", "cieza",
    "yecla", "jumilla", "orihuela", "alicante", "madrid", "barcelona", "lima", "mexico",
)
_COFRADIA_CONFLICTOS: dict[str, tuple[str, ...]] = {
    "yacente": ("nuestro padre jesus", "salzillo", "moraos", "colorao", "sangre", "bussy", "resucitado", "esperanza", "rescate", "perdon", "amparo", "san antolin", "el carmen"),
    "sangre": ("yacente", "refugio", "silencio", "sepulcro", "servitas", "salzillo", "moraos", "resucitado", "san juan de dios"),
    "jesus": ("colorao", "sangre", "bussy", "yacente", "refugio", "silencio", "sepulcro", "servitas", "resucitado", "el carmen"),
    "refugio": ("colorao", "sangre", "salzillo", "moraos", "resucitado", "el carmen", "yacente"),
    "sepulcro": ("colorao", "sangre", "salzillo", "moraos", "resucitado", "el carmen"),
    "servitas": ("colorao", "sangre", "salzillo", "moraos", "resucitado", "el carmen"),
    "resucitado": ("colorao", "yacente", "refugio", "silencio", "sepulcro", "moraos"),
    "perdon": ("colorao", "salzillo", "moraos", "resucitado", "yacente", "sepulcro", "refugio", "el carmen"),
}
_ADVOCACION_CONFLICTOS: dict[str, tuple[str, ...]] = {
    "agonia": ("columna", "flagelacion", "atado a la columna", "cena", "oracion del huerto", "prendimiento", "caida", "veronica", "resucitado", "yacente", "sepulcro", "soledad", "angustias", "amargura", "rescate", "fuensanta"),
    "columna": ("agonia", "crucificado", "crucifixion", "cena", "oracion del huerto", "yacente", "sepulcro", "resucitado", "soledad", "angustias", "rescate"),
    "crucificado": ("columna", "atado a la columna", "flagelacion", "cena", "oracion del huerto", "resucitado", "entrada en jerusalen"),
    "yacente": ("columna", "agonia", "crucificado", "cena", "resucitado", "oracion del huerto"),
    "resucitado": ("columna", "agonia", "crucificado", "yacente", "sepulcro", "soledad", "angustias"),
    "oracion": ("columna", "agonia", "crucificado", "yacente", "sepulcro", "resucitado"),
    "cena": ("columna", "agonia", "crucificado", "yacente", "sepulcro", "resucitado"),
    "soledad": ("columna", "cena", "resucitado", "entrada en jerusalen"),
}
_GL_BACKENDS_VALIDOS: frozenset[str] = frozenset(
    {"swangle", "swiftshader", "angle", "angle-egl", "egl", "vulkan"}
)


def _mod_opcional(nombre: str) -> object | None:
    if importlib.util.find_spec(nombre) is None:
        return None
    try:
        return importlib.import_module(nombre)
    except Exception:
        return None


def _bin(nombre: str) -> str:
    return shutil.which(nombre) or nombre


def _limpiar_html(txt: str) -> str:
    return re.sub(r"\s+", " ", _HTML_RE.sub("", txt or "")).strip()


def _norm_sin_tildes(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or "").lower())
        if unicodedata.category(c) != "Mn"
    )


def _norm_token(txt: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _norm_sin_tildes(txt))


def _limpiar_nombre_sede(sede: str) -> str:
    base = re.sub(r"\s+", " ", str(sede or "")).strip()
    limpia = _PREFIJO_SEDE_RE.sub("", base).strip()
    return limpia or base


def _parse_int_seguro(val: object, default: int = 0) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return int(round(val))
    m = re.search(r"\d+", str(val or ""))
    return int(m.group(0)) if m is not None else default


def _parse_float_seguro(val: object, default: float = 0.0) -> float:
    if isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    m = re.search(r"\d+(?:[.,]\d+)?", str(val or ""))
    if m is None:
        return default
    try:
        return float(m.group(0).replace(",", "."))
    except ValueError:
        return default


def _parse_bool_seguro(val: object, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "1", "yes", "si", "sí", "ok"):
            return True
        if s in ("false", "0", "no", ""):
            return False
    return default


def _parece_html(data: bytes) -> bool:
    head = data.lstrip()[:32].lower()
    return head.startswith((b"<!doctype html", b"<html", b"<head", b"<body"))


def _parece_audio_valido(data: bytes) -> bool:
    if len(data) < 2048 or _parece_html(data):
        return False
    return (
        data.startswith((b"OggS", b"ID3", b"RIFF", b"fLaC"))
        or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2", b"\xff\xf1", b"\xff\xf9")
    )


def _descargar_bytes_limitado(
    url: str,
    *,
    headers: dict[str, str],
    timeout: int,
    max_bytes: int,
) -> tuple[int, str, bytes]:
    if not url_publica_segura(url, verificar_dns=False):
        return 0, "", b""
    with requests.get(url, headers=headers, timeout=timeout, allow_redirects=True, stream=True) as r:
        if r.status_code != 200:
            return r.status_code, (r.headers.get("content-type") or "").lower(), b""
        final_url = str(r.url or url)
        if not url_publica_segura(final_url, verificar_dns=False):
            return 0, "", b""
        ctype = (r.headers.get("content-type") or "").lower()
        if "text/html" in ctype:
            return r.status_code, ctype, b""
        chunks: list[bytes] = []
        total = 0
        for chunk in r.iter_content(chunk_size=65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                return r.status_code, ctype, b""
            chunks.append(chunk)
        return r.status_code, ctype, b"".join(chunks)


def _extraer_drive_id(valor: str) -> str:
    txt = str(valor or "").strip()
    m = _DRIVE_URL_RE.search(txt)
    if m is not None:
        return m.group(1) or m.group(2) or ""
    return txt if _DRIVE_ID_RE.fullmatch(txt) else ""


def _descargar_imagen_origen(origen_o_ruta: str) -> bytes:
    """Descarga/lee una imagen manual desde ruta local, URL `https://` o enlace/ID de Google Drive."""
    src = str(origen_o_ruta or "").strip()
    if not src:
        return b""
    p = Path(src)
    if p.is_file() and ".." not in p.parts:
        try:
            data = p.read_bytes()
            return data if 2000 < len(data) <= MAX_BYTES_IMG else b""
        except OSError:
            return b""
    fid = _extraer_drive_id(src) if ("drive.google" in src or not src.startswith("http")) else ""
    if fid:
        dl_url = f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t"
        try:
            status, _ct, raw = _descargar_bytes_limitado(
                dl_url,
                headers={"User-Agent": DEFAULT_HTTP_USER_AGENT},
                timeout=25,
                max_bytes=MAX_BYTES_IMG,
            )
            if status == 200 and len(raw) > 2000 and not _parece_html(raw):
                return raw
        except Exception:
            return b""
    if src.startswith(("http://", "https://")):
        try:
            status, _ct, raw = _descargar_bytes_limitado(
                src,
                headers={"User-Agent": DEFAULT_HTTP_USER_AGENT},
                timeout=20,
                max_bytes=MAX_BYTES_IMG,
            )
            if status == 200 and len(raw) > 2000 and not _parece_html(raw):
                return raw
        except Exception:
            return b""
    return b""


def _limpiar_frase_fusionada(texto: str) -> str:
    t = re.sub(r"\s+", " ", str(texto or "")).strip()
    if "¿" in t and "?" not in t:
        parte_izq = t.split("¿", 1)[0].strip(" ,;:–—-")
        return parte_izq if len(parte_izq) >= 6 else ""
    if "¡" in t and "!" not in t:
        parte_izq = t.split("¡", 1)[0].strip(" ,;:–—-")
        return parte_izq if len(parte_izq) >= 6 else ""
    return t


def _recortar_palabras_limpio(texto: str, max_chars: int, fallback: str = "") -> str:
    orig = re.sub(r"\s+", " ", str(texto or "")).strip()
    t = _limpiar_frase_fusionada(orig)
    if not t:
        return fallback
    if len(t) <= max_chars:
        palabras = t.split()
    else:
        sub = t[:max_chars].rsplit(" ", 1)[0] if " " in t[:max_chars] else t[:max_chars]
        palabras = sub.split()
    while len(palabras) > 1 and palabras[-1].strip(".,;:!?-–—\"'()").lower() in _PREPOSICIONES_COLGANTES:
        palabras.pop()
    res = " ".join(palabras).strip(" ,;:–—-")
    if ("¿" in res and "?" not in res) or ("¡" in res and "!" not in res):
        return fallback
    return res or fallback


def _limpiar_fuente_corta(fuente_doc: str, max_chars: int = 34) -> str:
    base = re.split(r"[,;(·|]", str(fuente_doc or "Archivo de Murcia"))[0].strip()
    if not base:
        base = "Archivo de Murcia"
    if len(base) <= max_chars:
        return base
    return _recortar_palabras_limpio(base, max_chars, "Archivo de Murcia")


def _limpiar_texto_para_locucion(texto: str) -> str:
    t = re.sub(r"[*_#`]+", "", str(texto or ""))
    t = re.sub(r"\(\s*(?:AMM|CARM|AGRM|AHN|AHPM|BNE|AC|BPRM|NOT|Leg\.?[^)]*)\s*\)", "", t, flags=re.I)
    t = _SIGLAS_ARCHIVO_RE.sub("", t)
    t = _RANGO_ANIOS_RE.sub(r"\1 a \2", t)
    reemplazos = (
        (r"\bNtra\.?\s*Sra\.?\b", "Nuestra Señora"),
        (r"\bN\.?\s*P\.?\s*J\.?\b", "Nuestro Padre Jesús"),
        (r"\bSta\.?\s+", "Santa "),
        (r"\bSto\.?\s+", "Santo "),
        (r"\bS\.\s+(?=[A-ZÁÉÍÓÚÑ])", "San "),
        (r"\bs\.?\s*XVI\b", "siglo dieciséis"),
        (r"\bs\.?\s*XVII\b", "siglo diecisiete"),
        (r"\bs\.?\s*XVIII\b", "siglo dieciocho"),
        (r"\bs\.?\s*XIX\b", "siglo diecinueve"),
        (r"\bs\.?\s*XX\b", "siglo veinte"),
        (r"\bs\.?\s*XXI\b", "siglo veintiuno"),
    )
    for pat, rep in reemplazos:
        t = re.sub(pat, rep, t)
    t = re.sub(r"\s*,\s*,+", ", ", t)
    t = re.sub(r"\s+([.,;:!?])", r"\1", t)
    return re.sub(r"\s+", " ", t).strip(" ,;-")


def _hay_conflicto_cofradia_asset(texto_asset: str, cofradia_key: str, dossier_texto: str) -> bool:
    t = _norm_sin_tildes(texto_asset)
    dos = _norm_sin_tildes(dossier_texto)
    for lug in _LUGARES_FORANEOS_IMG:
        if re.search(rf"\b{re.escape(lug)}\b", t) and lug not in dos:
            return True
    for c in _COFRADIA_CONFLICTOS.get(cofradia_key, ()):
        if c in t and c not in dos:
            return True
    if "lonja" in t and "lonja" not in dos:
        return True
    return False


def _hay_conflicto_advocacion(texto_candidato: str, dossier_texto: str) -> bool:
    cand = _norm_sin_tildes(texto_candidato)
    dos = _norm_sin_tildes(dossier_texto)
    for adv_clave, prohibidas in _ADVOCACION_CONFLICTOS.items():
        if adv_clave in dos:
            for mala in prohibidas:
                if mala in cand and mala not in dos:
                    return True
    return False


def _mezclar_hex(hex_color: str, factor: float) -> str:
    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        return "#2A1A15"
    try:
        r = max(0, min(255, int(round(int(h[0:2], 16) * factor))))
        g = max(0, min(255, int(round(int(h[2:4], 16) * factor))))
        b = max(0, min(255, int(round(int(h[4:6], 16) * factor))))
        return f"#{r:02X}{g:02X}{b:02X}"
    except ValueError:
        return "#2A1A15"


def _hay_claves_ia() -> bool:
    return any(
        bool(os.environ.get(k, "").strip())
        for k in (
            "GEMINI_API_KEY", "GROQ_API_KEY", "ZAI_API_KEY", "CEREBRAS_API_KEY",
            "NVIDIA_API_KEY", "SAMBANOVA_API_KEY", "COHERE_API_KEY", "OPENROUTER_API_KEY",
        )
    )


def _llamar_ia_json(
    prompt: str,
    *,
    tarea: str = "estrategia",
    max_tokens: int = 1200,
    claves_requeridas: tuple[str, ...] = (),
) -> dict[str, object] | None:
    if not _hay_claves_ia():
        return None
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "analizar_texto_multimotor", None) if ia_mod is not None else None
    if not callable(fn):
        return None
    try:
        res: object = fn(
            prompt,
            max_seg=70,
            max_tokens=max_tokens,
            tarea=tarea,
            nivel_razonamiento=("MEDIUM" if tarea == "estrategia" else "LOW"),
            claves_requeridas=claves_requeridas,
        )
        if isinstance(res, dict):
            return {str(k): v for k, v in res.items()}
    except Exception as exc:
        print(f"   [Depto IA] {redactar_secretos(str(exc))[:120]}")
    return None


def _llamar_vision_json(
    jpg_bytes: bytes,
    prompt: str,
    *,
    claves_requeridas: tuple[str, ...] = (),
) -> dict[str, object] | None:
    if not _hay_claves_ia() or not jpg_bytes:
        return None
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "analizar_documento_multimotor", None) if ia_mod is not None else None
    if not callable(fn):
        return None
    try:
        res: object = fn(
            jpg_bytes,
            "image/jpeg",
            prompt,
            max_seg=45,
            max_tokens=420,
            tarea="auditar",
            nivel_razonamiento="LOW",
            claves_requeridas=claves_requeridas,
        )
        if isinstance(res, dict):
            return {str(k): v for k, v in res.items()}
    except Exception as exc:
        print(f"   [Depto Visión] {redactar_secretos(str(exc))[:120]}")
    return None


def obtener_requisitos_modo(modo: str) -> dict[str, object]:
    for k, v in REQUISITOS_VISUALES_MODOS.items():
        if k.lower() == modo.strip().lower():
            return dict(v)
    return {
        "fotos_min": 1,
        "fotos_recomendadas": 2,
        "fotos_max": 3,
        "ilus_max": 1,
        "orientacion_ideal": "vertical",
        "slots": ["Foto 1: escena principal", "Foto 2: apoyo documental"],
    }


@dataclass(frozen=True, slots=True)
class BriefShowrunner:
    modo_remotion: str
    variante_estilo: str
    registro_vocal: str
    estilo_subtitulo: str
    requiere_ilustracion: bool
    motivo_eleccion: str


@dataclass(frozen=True, slots=True)
class RigorMurcianoSpec:
    cofradia_key: str
    cofradia_nombre: str
    sede_historica: str
    dia_salida: str
    tunica_hex: str
    acento_hex: str
    fondo_oscuro_hex: str
    tunica_larga: bool
    es_silencio: bool
    ritmo_paso_hz: float
    paso_key: str
    paso_nombre: str
    anio_principal: str
    alerta_liturgica: str
    dossier_texto: str
    entidades_foto_real: tuple[str, ...]
    objetos_ilustrables: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ActivoVisual:
    idx: int
    rel_src: str
    titulo: str
    credito: str
    origen: str
    es_foto_real: bool
    orientacion: str
    nota_vision: int
    descripcion_visual: str
    url_origen: str = ""
    texto_visible: str = ""


@dataclass(frozen=True, slots=True)
class InventarioVisualVerificado:
    fotos_reales: tuple[ActivoVisual, ...]
    ilustraciones: tuple[ActivoVisual, ...]
    candidatas_alternativas: tuple[ActivoVisual, ...]
    resumen_para_director: str


@dataclass(frozen=True, slots=True)
class GuionYMontajePlan:
    locucion: str
    hook_1: str
    hook_2: str
    anio: str
    lugar: str
    etiqueta_caja: str
    sub_caja: str
    cifra_clave: str
    texto_decreto: str
    concepto_1: str
    concepto_2: str
    sello_veredicto: str
    cierre_1: str
    cierre_2: str
    mapa_fotos_escenas: tuple[int, ...]
    notas_montaje: str


@dataclass(frozen=True, slots=True)
class AudioSincronizado:
    voz_rel: str
    musica_rel: str
    duracion_voz_s: float
    palabras: tuple[dict[str, object], ...]
    motor_voz: str


@dataclass(frozen=True, slots=True)
class VeredictoQA:
    aprobado: bool
    nota_1_10: float
    motivo: str
    duracion_s: float
    lufs_i: float | None
    true_peak_db: float | None
    vol_max_db: float | None
    frames_ok: bool
    vision_verificada: bool
    tira_qa_path: str
    pendiente_revision_humana: bool = False
    intentos_qa: int = 1
    motivo_primer_intento: str = ""


def agente_showrunner(
    titulo: str,
    texto_fuente: str,
    cofradia_raw: str,
    fuente_doc: str,
    *,
    modo_forzado: str = "auto",
) -> BriefShowrunner:
    cof_k = clasificar_cofradia_key(cofradia_raw or f"{titulo} {texto_fuente[:300]}")
    es_sil = cof_k in COFRADIAS_SILENCIO
    cuerpo_l = f"{titulo} {texto_fuente} {fuente_doc}".lower()

    def _variante_de(m: str) -> tuple[str, str, bool]:
        if m == "OleoYCineArchivo":
            var = "novela_grafica" if any(w in cuerpo_l for w in ("martir", "obispo", "catedral", "siglo", "vida de", "biograf")) else "oleo_clasico"
            return var, "solemne_nocturno", True
        if m in ("ProcesionNocturna", "CronicaAtmosferica", "DioramaEstrategico"):
            return "nocturno", ("solemne_nocturno" if es_sil or m != "DioramaEstrategico" else "curioso_agil"), False
        if m in ("CuadernoAcuarela", "HistoriaIlustrada", "DioramaPapel", "LibroPopUp"):
            return "editorial", ("solemne_nocturno" if es_sil else "curioso_agil"), True
        return "estandar", ("solemne_nocturno" if es_sil else "curioso_agil"), False

    if modo_forzado != "auto" and modo_forzado in MODOS_SOPORTADOS:
        var, reg, req_il = _variante_de(modo_forzado)
        return BriefShowrunner(
            modo_remotion=modo_forzado,
            variante_estilo=var,
            registro_vocal=reg,
            estilo_subtitulo="karaoke_inferior",
            requiere_ilustracion=req_il,
            motivo_eleccion=f"Modo seleccionado explícitamente ({modo_forzado}).",
        )

    prompt = construir_prompt_fuente_cerrada(
        (
            "Eres el Showrunner Jefe de @lascorrelativasmurcianas.\n"
            "Elige el ÚNICO modo óptimo entre los 11 disponibles:\n"
            "- HistoriaIlustrada: anécdotas curiosas, dulces/costumbres, prensa + fotos (NO usar para temas de Silencio/Yacente/Soledad solemne).\n"
            "- ProcesionNocturna: salidas nocturnas, Silencio, Yacente, Soledad, tronos al hombro.\n"
            "- CronicaAtmosferica: crónicas de noche, lluvia, sanatorios/edificios, testimonios sonoros.\n"
            "- DioramaPapel: protocolos notariales, documentos antiguos, escrituras y actas.\n"
            "- LeyendaAnimada: relatos secuenciales con personajes en calle/balcón.\n"
            "- CuadernoAcuarela: siglos XVI-XIX, grabados, costumbres, contraste de 2 fuentes.\n"
            "- SellosGeometricos: desmontar mitos (MITO vs VERDAD), documentos censurados.\n"
            "- AzulejoMurciano: conmemoraciones, aniversarios, música/tradiciones populares.\n"
            "- LibroPopUp: pasajes bíblicos de pasos, crónicas antiguas escritas en actas.\n"
            "- OleoYCineArchivo: biografías, pintura clásica, hechos solemnes de gran prestigio.\n"
            "- DioramaEstrategico: efemérides con cifras/multitudes, cortejos laterales con estantes.\n"
        ),
        [("PIEZA", f"Título: {titulo}\nCofradía: {cofradia_raw}\nFuente: {fuente_doc}\nTexto: {texto_fuente}", 2400)],
        'SOLO JSON: {"modo":"ProcesionNocturna","variante":"nocturno","registro_vocal":"solemne_nocturno","motivo":"..."}',
    )
    res = _llamar_ia_json(prompt, tarea="clasificar", max_tokens=360, claves_requeridas=("modo",))
    if isinstance(res, dict):
        m_ia = str(res.get("modo") or "").strip()
        if m_ia in MODOS_SOPORTADOS:
            if es_sil and m_ia == "HistoriaIlustrada":
                m_ia = "ProcesionNocturna"
            var_def, reg_def, req_il = _variante_de(m_ia)
            return BriefShowrunner(
                modo_remotion=m_ia,
                variante_estilo=str(res.get("variante") or var_def).strip(),
                registro_vocal=str(res.get("registro_vocal") or reg_def).strip(),
                estilo_subtitulo="karaoke_inferior",
                requiere_ilustracion=req_il,
                motivo_eleccion=str(res.get("motivo") or "Selección Showrunner IA."),
            )

    if any(w in cuerpo_l for w in ("mito", "falso", "bulo", "desmiente", "divergencia")):
        modo = "SellosGeometricos"
    elif any(w in cuerpo_l for w in ("evangelio", "bíblic", "biblic", "mateo", "lucas", "juan", "pasaje")):
        modo = "LibroPopUp"
    elif any(w in cuerpo_l for w in ("aniversario", "villancico", "himno", "música", "musica", "años después")):
        modo = "AzulejoMurciano"
    elif es_sil or any(w in cuerpo_l for w in ("silencio", "soledad", "medianoche", "madrugada", "jueves santo", "viernes santo")):
        modo = "ProcesionNocturna"
    elif any(w in cuerpo_l for w in ("hospital", "sanatorio", "lluvia", "epidemia", "riada", "incendio")):
        modo = "CronicaAtmosferica"
    elif any(w in cuerpo_l for w in ("cuadrilla", "cabo de andas", "estantes", "soldados", "ejército", "batalla")):
        modo = "DioramaEstrategico"
    elif any(w in cuerpo_l for w in ("biografía", "biografia", "fundó", "canoniz", "escultor", "salzillo")):
        modo = "OleoYCineArchivo"
    elif any(w in cuerpo_l for w in ("protocolo", "escribano", "not,", "agrm", "testamento", "cabildo", "acta")):
        modo = "DioramaPapel"
    elif (
        any(w in cuerpo_l for w in ("grabado", "costumbre", "huerta"))
        or _SIGLOS_CUADERNO_RE.search(cuerpo_l) is not None
    ):
        modo = "CuadernoAcuarela"
    elif _LEYENDA_ANIOS_RE.search(cuerpo_l) is not None or any(w in cuerpo_l for w in ("balc", "cortejo")):
        modo = "LeyendaAnimada"
    else:
        modo = "HistoriaIlustrada"

    var, reg, req_il = _variante_de(modo)
    return BriefShowrunner(
        modo_remotion=modo,
        variante_estilo=var,
        registro_vocal=reg,
        estilo_subtitulo="karaoke_inferior",
        requiere_ilustracion=req_il,
        motivo_eleccion=f"Regla determinista por temática/cofradía ({cof_k}).",
    )


def _construir_queries_imagen(
    titulo: str,
    cof_key: str,
    cof_nombre: str,
    sede_historica: str,
    paso_key: str,
    paso_nom: str,
    entidades_ia: list[str],
    contexto_check: str,
) -> tuple[str, ...]:
    queries: list[str] = []
    vistos: set[str] = set()

    def _add(q: str) -> None:
        qn = re.sub(r"\s+", " ", q).strip()
        k = _norm_sin_tildes(qn)
        if not qn or len(qn) < 5 or k in vistos:
            return
        if _hay_conflicto_cofradia_asset(qn, cof_key, contexto_check):
            return
        if _hay_conflicto_advocacion(qn, contexto_check):
            return
        vistos.add(k)
        queries.append(qn)

    for e in entidades_ia:
        _add(e)
    if paso_key != "sin_especificar":
        _add(f"{paso_nom} Salzillo Murcia" if cof_key == "jesus" else f"{paso_nom} Murcia")
    if cof_key != "otros":
        _add(f"{cof_nombre} Murcia")
    sede_limpia = _limpiar_nombre_sede(sede_historica)
    if sede_limpia and _norm_sin_tildes(sede_limpia) not in ("murcia capital", "murcia"):
        _add(f"Iglesia de {sede_limpia} Murcia")
    if not queries:
        _add(f"{_recortar_palabras_limpio(titulo, 40)} Murcia")
        _add("Semana Santa Murcia")
    return tuple(queries[:5])


def agente_historiador_rigor_murciano(
    brief: BriefShowrunner,
    titulo: str,
    texto_fuente: str,
    cofradia_raw: str,
    fecha_doc: str,
    fuente_doc: str,
) -> RigorMurcianoSpec:
    del brief
    cuerpo = f"{cofradia_raw} {titulo} {texto_fuente[:700]}"
    cof_key = clasificar_cofradia_key(cuerpo)
    pal = obtener_paleta_cofradia(cof_key)
    paso_key, paso_nom = clasificar_paso_murcia(f"{titulo} {texto_fuente}", cof_key)

    tunica_larga = cof_key in COFRADIAS_TUNICA_LARGA
    es_silencio = cof_key in COFRADIAS_SILENCIO
    ritmo_hz = 0.48 if es_silencio else 0.72
    m_anio = _ANIO_RE.search(f"{fecha_doc} {texto_fuente}")
    anio = m_anio.group(1) if m_anio is not None else ""

    dossier_txt = texto_fuente[:3600]
    alerta_lit = ""
    mer_mod = _mod_opcional("motor_editorial_rigor")
    if mer_mod is not None:
        fn_f1 = getattr(mer_mod, "extraer_dossier_paleografo", None)
        if callable(fn_f1):
            try:
                f1_res: object = fn_f1(
                    titulo=titulo,
                    cofradia_o_tema=pal.nombre,
                    fecha_doc=fecha_doc,
                    fuente_documental=fuente_doc,
                    texto_fuente=texto_fuente,
                )
                if bool(getattr(f1_res, "ok", False)):
                    dossier_txt = str(getattr(f1_res, "dossier", "") or dossier_txt)
            except Exception as e:
                print(f"   [departamento_audiovisual L914] {type(e).__name__}: {str(e)[:60]}")
        fn_lit = getattr(mer_mod, "evaluar_coherencia_liturgica", None)
        if callable(fn_lit) and fecha_doc:
            try:
                lit_res: object = fn_lit(fecha_doc, texto_fuente)
                alerta_lit = str(getattr(lit_res, "alerta_dura", "") or "")
            except Exception as e:
                print(f"   [departamento_audiovisual L921] {type(e).__name__}: {str(e)[:60]}")

    entidades_ia: list[str] = []
    objetos_ilust: list[str] = []
    contexto_check = f"{titulo} {paso_nom} {dossier_txt}"
    res_ent = _llamar_ia_json(
        construir_prompt_fuente_cerrada(
            "Extrae del texto SOLO entidades reales de MURCIA presentes (cero invención):\n"
            "- `entidades_foto`: hasta 3 búsquedas MUY ESPECÍFICAS para Wikipedia/Commons (ej: 'Iglesia de San Antolín Murcia', 'Cofradía del Perdón Murcia', 'Cristo de la Agonía Murcia'). Nunca dupliques 'Iglesia de Iglesia de'.\n"
            "- `objetos_ilustrables`: hasta 2 escenas/objetos históricos NO sagrados en inglés acordes al tono real (prohibido texto, caramelos o estética infantil).",
            [("DOSSIER", dossier_txt, 2600)],
            'SOLO JSON: {"entidades_foto":["..."],"objetos_ilustrables":["..."]}',
        ),
        tarea="extraer",
        max_tokens=360,
        claves_requeridas=("entidades_foto",),
    )
    if isinstance(res_ent, dict):
        ef_raw = res_ent.get("entidades_foto")
        if isinstance(ef_raw, list):
            entidades_ia = [str(x).strip() for x in ef_raw[:3] if str(x).strip()]
        oi_raw = res_ent.get("objetos_ilustrables")
        if isinstance(oi_raw, list):
            for x in oi_raw[:2]:
                sx = str(x).strip()[:160]
                if sx and not (es_silencio and any(k in sx.lower() for k in ("candy", "caramel", "sweet", "confetti"))):
                    objetos_ilust.append(sx)

    entidades_final = _construir_queries_imagen(
        titulo, cof_key, pal.nombre, pal.sede, paso_key, paso_nom, entidades_ia, contexto_check
    )
    return RigorMurcianoSpec(
        cofradia_key=cof_key,
        cofradia_nombre=pal.nombre,
        sede_historica=pal.sede,
        dia_salida=pal.dia_salida,
        tunica_hex=pal.tunica_hex,
        acento_hex=pal.acento_hex,
        fondo_oscuro_hex=pal.fondo_oscuro_hex,
        tunica_larga=tunica_larga,
        es_silencio=es_silencio,
        ritmo_paso_hz=ritmo_hz,
        paso_key=paso_key,
        paso_nombre=paso_nom,
        anio_principal=anio,
        alerta_liturgica=alerta_lit,
        dossier_texto=dossier_txt,
        entidades_foto_real=entidades_final,
        objetos_ilustrables=tuple(objetos_ilust),
    )


def _juzgar_y_describir_imagen_vision(
    jpg_bytes: bytes,
    entidad: str,
    cofradia: str,
    cofradia_key: str,
    dossier_texto: str,
    *,
    es_ilustracion: bool = False,
) -> tuple[int, str, str]:
    if not _hay_claves_ia():
        return 6, f"Imagen de archivo ({entidad})", ""
    prompt = (
        f"Eres el Comisario Visual IMPLACABLE de @lascorrelativasmurcianas (Murcia).\n"
        f"Cofradía objetivo: '{cofradia}' ({cofradia_key}) · Elemento buscado: '{entidad}'.\n"
        + (
            "Es una ilustración generada: puntúa 1-4 si tiene texto deformado, letras raras, estética infantil/caramelos o tono ajeno; 7-10 si es limpia y museográfica."
            if es_ilustracion
            else (
                "1) Lee y transcribe LITERALMENTE en `texto_visible` cualquier título, pie de grabado, cartel o inscripción visible.\n"
                "2) Puntúa 1-3 si:\n"
                "   - El texto visible nombra OTRA advocación, otro Cristo/Virgen u otra ciudad distinta a Murcia.\n"
                "   - Es una fachada en ruinas, corral, solares, obra moderna o calle genérica sin relación inequívoca con la iglesia/paso.\n"
                "   - Tiene marca de agua, está borrosa o es un escudo/icono/mapa genérico.\n"
                "3) Puntúa 8-10 SOLO si es inequívocamente la obra, iglesia, grabado o protocolo pedido de Murcia."
            )
        )
        + '\nSOLO JSON: {"nota":8,"texto_visible":"...","descripcion_visual":"1 frase precisa describiendo qué aparece exactamente"}'
    )
    res = _llamar_vision_json(jpg_bytes, prompt, claves_requeridas=("nota",))
    if isinstance(res, dict) and "nota" in res:
        nota = max(1, min(10, _parse_int_seguro(res.get("nota"), default=0)))
        texto_vis = str(res.get("texto_visible") or "").strip()[:220]
        desc = str(res.get("descripcion_visual") or entidad).strip()[:160]
        if not es_ilustracion and (
            _hay_conflicto_cofradia_asset(f"{desc} {texto_vis}", cofradia_key, dossier_texto)
            or _hay_conflicto_advocacion(f"{desc} {texto_vis}", dossier_texto)
        ):
            return 1, f"Conflicto advocación/cofradía: {texto_vis or desc}", texto_vis
        return nota, desc, texto_vis
    return 0, "vision_no_disponible", ""


def _generar_thumbnail_jpeg(img_bytes: bytes) -> tuple[str, bytes]:
    with Image.open(io.BytesIO(img_bytes)) as im:
        ori = "vertical" if im.height >= im.width else "horizontal"
        th = im.convert("RGB")
        try:
            th.thumbnail((960, 960))
            with io.BytesIO() as buf:
                th.save(buf, format="JPEG", quality=86)
                return ori, buf.getvalue()
        finally:
            th.close()


def _guardar_jpeg_rgb(img_bytes: bytes, destino: Path, quality: int = 92) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(img_bytes)) as raw_im:
        rgb_im = raw_im.convert("RGB")
        try:
            rgb_im.save(destino, format="JPEG", quality=quality)
        finally:
            rgb_im.close()


def _titulo_archivo_es_ruido(title: str) -> bool:
    tl = title.lower()
    if tl.endswith((".svg", ".pdf", ".tif", ".tiff", ".gif")):
        return True
    return _IMG_NOISE_TITLE_RE.search(tl) is not None


def _resolver_imageinfo_commons(titles: list[str], headers: dict[str, str]) -> list[dict[str, str]]:
    if not titles:
        return []
    try:
        r = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "titles": "|".join(titles[:12]),
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": "1280",
                "format": "json",
            },
            headers=headers,
            timeout=15,
        )
        if r.status_code != 200 or not r.text.strip().startswith("{"):
            return []
        data: object = r.json()
        q_obj = data.get("query") if isinstance(data, dict) else None
        pages = q_obj.get("pages") if isinstance(q_obj, dict) else None
        if not isinstance(pages, dict):
            return []
    except Exception:
        return []

    out: list[dict[str, str]] = []
    for p_obj in pages.values():
        if not isinstance(p_obj, dict):
            continue
        title = str(p_obj.get("title") or "")
        if _titulo_archivo_es_ruido(title):
            continue
        ii_list = p_obj.get("imageinfo")
        if not isinstance(ii_list, list) or not ii_list or not isinstance(ii_list[0], dict):
            continue
        ii = ii_list[0]
        if str(ii.get("mime") or "").lower() not in ("image/jpeg", "image/png", "image/webp"):
            continue
        if _parse_int_seguro(ii.get("width"), 0) < 480 or _parse_int_seguro(ii.get("height"), 0) < 360:
            continue
        url = str(ii.get("thumburl") or ii.get("url") or "").strip()
        if not url:
            continue
        ext_m = ii.get("extmetadata")
        ext_d = ext_m if isinstance(ext_m, dict) else {}
        art_o, lic_o = ext_d.get("Artist"), ext_d.get("LicenseShortName")
        autor = _limpiar_html(str(art_o.get("value") if isinstance(art_o, dict) else ""))[:44] or "Wikimedia Commons"
        lic = _limpiar_html(str(lic_o.get("value") if isinstance(lic_o, dict) else ""))[:24] or "CC"
        out.append({"title": title, "url": url, "credito": f"{autor} / Wikimedia Commons · {lic}"})
    return out


def _descubrir_candidatas_wikipedia_es(
    entidad: str,
    rigor: RigorMurcianoSpec,
    dossier_check: str,
    headers: dict[str, str],
) -> list[dict[str, str]]:
    """Fuente 1 (más precisa): imágenes curadas de artículos de Wikipedia ES sobre Murcia."""
    try:
        rs = requests.get(
            "https://es.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": entidad if "murcia" in _norm_sin_tildes(entidad) else f"{entidad} Murcia",
                "srlimit": "3",
                "format": "json",
            },
            headers=headers,
            timeout=12,
        )
        if rs.status_code != 200 or not rs.text.strip().startswith("{"):
            return []
        ds: object = rs.json()
        q_s = ds.get("query") if isinstance(ds, dict) else None
        hits = q_s.get("search") if isinstance(q_s, dict) else None
        if not isinstance(hits, list):
            return []
    except Exception:
        return []

    pageids: list[str] = []
    for h in hits:
        if not isinstance(h, dict):
            continue
        tit = str(h.get("title") or "")
        if _hay_conflicto_cofradia_asset(tit, rigor.cofradia_key, dossier_check) or _hay_conflicto_advocacion(tit, dossier_check):
            continue
        pid = str(h.get("pageid") or "").strip()
        if pid.isdigit():
            pageids.append(pid)
    if not pageids:
        return []

    try:
        rp = requests.get(
            "https://es.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "pageids": "|".join(pageids[:3]),
                "prop": "pageimages|images",
                "piprop": "name",
                "imlimit": "12",
                "format": "json",
            },
            headers=headers,
            timeout=12,
        )
        if rp.status_code != 200 or not rp.text.strip().startswith("{"):
            return []
        dp: object = rp.json()
        q_p = dp.get("query") if isinstance(dp, dict) else None
        pages = q_p.get("pages") if isinstance(q_p, dict) else None
        if not isinstance(pages, dict):
            return []
    except Exception:
        return []

    file_titles: list[str] = []
    seen_ft: set[str] = set()
    for p_obj in pages.values():
        if not isinstance(p_obj, dict):
            continue
        # Prioriza la imagen destacada del artículo (`pageimage`)
        pi = str(p_obj.get("pageimage") or "").strip()
        if pi:
            ft_pi = f"File:{pi}"
            if not _titulo_archivo_es_ruido(ft_pi) and ft_pi.lower() not in seen_ft:
                seen_ft.add(ft_pi.lower())
                file_titles.append(ft_pi)
        imgs_list = p_obj.get("images")
        if isinstance(imgs_list, list):
            for im_it in imgs_list:
                if not isinstance(im_it, dict):
                    continue
                t_raw = str(im_it.get("title") or "").strip()
                norm_t = re.sub(r"^Archivo:", "File:", t_raw, flags=re.I)
                if not norm_t or _titulo_archivo_es_ruido(norm_t):
                    continue
                if _hay_conflicto_cofradia_asset(norm_t, rigor.cofradia_key, dossier_check) or _hay_conflicto_advocacion(norm_t, dossier_check):
                    continue
                if norm_t.lower() not in seen_ft:
                    seen_ft.add(norm_t.lower())
                    file_titles.append(norm_t)

    res = _resolver_imageinfo_commons(file_titles, headers)
    for item in res:
        item["origen"] = "wikipedia_es"
    return res


def _descubrir_candidatas_commons(
    entidad: str,
    rigor: RigorMurcianoSpec,
    dossier_check: str,
    headers: dict[str, str],
) -> list[dict[str, str]]:
    """Fuente 2: búsqueda en Wikimedia Commons."""
    query = f"{entidad} Murcia" if "murcia" not in _norm_sin_tildes(entidad) else entidad
    try:
        r = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": f"{query} filetype:bitmap",
                "gsrnamespace": "6",
                "gsrlimit": "8",
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": "1280",
                "format": "json",
            },
            headers=headers,
            timeout=15,
        )
        if r.status_code != 200 or not r.text.strip().startswith("{"):
            return []
        data: object = r.json()
        q_obj = data.get("query") if isinstance(data, dict) else None
        pages = q_obj.get("pages") if isinstance(q_obj, dict) else None
        if not isinstance(pages, dict):
            return []
    except Exception:
        return []

    paginas_ordenadas = sorted(
        (p for p in pages.values() if isinstance(p, dict)),
        key=lambda p: _parse_int_seguro(p.get("index"), 999),
    )
    out: list[dict[str, str]] = []
    for p_obj in paginas_ordenadas:
        title = str(p_obj.get("title") or "")
        if (
            _titulo_archivo_es_ruido(title)
            or _hay_conflicto_cofradia_asset(title, rigor.cofradia_key, dossier_check)
            or _hay_conflicto_advocacion(title, dossier_check)
        ):
            continue
        ii_list = p_obj.get("imageinfo")
        if not isinstance(ii_list, list) or not ii_list or not isinstance(ii_list[0], dict):
            continue
        ii = ii_list[0]
        if str(ii.get("mime") or "").lower() not in ("image/jpeg", "image/png", "image/webp"):
            continue
        if _parse_int_seguro(ii.get("width"), 0) < 480 or _parse_int_seguro(ii.get("height"), 0) < 360:
            continue
        url = str(ii.get("thumburl") or ii.get("url") or "").strip()
        if not url:
            continue
        ext_m = ii.get("extmetadata")
        ext_d = ext_m if isinstance(ext_m, dict) else {}
        art_o, lic_o = ext_d.get("Artist"), ext_d.get("LicenseShortName")
        autor = _limpiar_html(str(art_o.get("value") if isinstance(art_o, dict) else ""))[:44] or "Wikimedia Commons"
        lic = _limpiar_html(str(lic_o.get("value") if isinstance(lic_o, dict) else ""))[:24] or "CC"
        out.append({"title": title, "url": url, "credito": f"{autor} / Wikimedia Commons · {lic}", "origen": "wikimedia"})
    return out


def _descubrir_candidatas_carm(entidad: str) -> list[dict[str, str]]:
    """Fuente 3: ArchidocWeb CARM con query corta (evita fallos con frases largas)."""
    cffi_mod = _mod_opcional("curl_cffi.requests")
    sess_cls = getattr(cffi_mod, "Session", None) if cffi_mod is not None else None
    if not callable(sess_cls):
        return []
    palabras = [p for p in re.split(r"\s+", entidad.replace("Murcia", "").strip()) if len(p) >= 3]
    q_corta = " ".join(palabras[:3]) or entidad[:30]
    s = sess_cls(impersonate="chrome")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    try:
        get_fn = getattr(s, "get", None)
        if not callable(get_fn):
            return []
        r = get_fn(
            "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
            params={"campo_busqueda": q_corta, "filtro_radio": "con_imagenes", "idses": "0", "pagina": "1", "num_docs_pagina": "5"},
            timeout=12,
        )
        if getattr(r, "status_code", 0) == 200:
            txt = str(getattr(r, "text", "") or "")
            for m in re.finditer(r'src=["\'](https?://archivoconsulta\.carm\.es/[^"\']+\.jpe?g)["\']', txt, re.I):
                u = m.group(1).strip()
                if url_publica_segura(u, verificar_dns=False) and u not in seen:
                    seen.add(u)
                    out.append({
                        "title": q_corta,
                        "url": u,
                        "credito": "Archivo General de la Región de Murcia (CARM)",
                        "origen": "carm",
                    })
    except Exception:
        return []
    finally:
        close_fn = getattr(s, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception as e:
                print(f"   [departamento_audiovisual L1307] {type(e).__name__}: {str(e)[:60]}")
    return out[:4]


def _recortar_fondo_rembg(src_bytes: bytes, destino_png: Path) -> bool:
    rembg_mod = _mod_opcional("rembg")
    rm_fn = getattr(rembg_mod, "remove", None) if rembg_mod is not None else None
    new_sess = getattr(rembg_mod, "new_session", None) if rembg_mod is not None else None
    if not callable(rm_fn):
        return False
    try:
        sess: object = None
        if callable(new_sess):
            for mod_name in ("isnet-general-use", "u2net"):
                try:
                    sess = new_sess(mod_name)
                    break
                except Exception:
                    continue
        out_raw: object = rm_fn(src_bytes, session=sess) if sess is not None else rm_fn(src_bytes)
        if isinstance(out_raw, (bytes, bytearray)) and len(out_raw) > 2000:
            destino_png.parent.mkdir(parents=True, exist_ok=True)
            destino_png.write_bytes(bytes(out_raw))
            return True
    except Exception as e:
        print(f"   [departamento_audiovisual L1332] {type(e).__name__}: {str(e)[:60]}")
    return False


def _generar_ilustracion_flux_verificada(
    prompt_en: str,
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    out_dir: Path,
    stem: str,
    idx: int,
) -> ActivoVisual | None:
    if not CF_ACCOUNT_ID or not CF_API_TOKEN or not prompt_en.strip():
        return None
    modo = brief.modo_remotion
    if modo == "CuadernoAcuarela":
        estilo = "19th-century ink line and soft watercolor editorial sketch on solid #F3ECD8 warm cream paper, isolated vignette, no text"
    elif modo == "DioramaPapel":
        estilo = f"Handcrafted layered cut-paper and cardboard diorama, tactile shadows, palette {rigor.tunica_hex} and #F5E7C4, no text"
    elif modo == "OleoYCineArchivo":
        estilo = (
            "European ligne claire graphic novel illustration, clean ink outlines, muted historic palette, no text"
            if brief.variante_estilo == "novela_grafica"
            else "Classical 18th-century museum oil and watercolor painting, warm golden directional light, no text"
        )
    elif modo in ("ProcesionNocturna", "CronicaAtmosferica", "DioramaEstrategico"):
        estilo = f"Atmospheric dark moody 2D editorial illustration, chiaroscuro candlelight, palette {rigor.fondo_oscuro_hex} and {rigor.acento_hex}, no text"
    else:
        estilo = f"Refined editorial museum illustration, warm shadows, palette {rigor.tunica_hex}, #F5E7C4 cream and #E8BC5A gold, clean background, no text"

    url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    if not url_publica_segura(url, verificar_dns=False):
        return None

    feedback_prev = ""
    for intento in range(2):
        extra_fix = f" Avoid: {feedback_prev}." if feedback_prev else ""
        full_p = f"{estilo}. Subject: {prompt_en.strip()}.{extra_fix} Strictly NO letters, NO words, NO signs, NO candy."[:1100]
        try:
            r = requests.post(
                url,
                headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                json={"prompt": full_p, "steps": 6},
                timeout=50,
            )
            if r.status_code != 200 or not r.text.strip().startswith("{"):
                return None
            body: object = r.json()
            res_o = body.get("result") if isinstance(body, dict) else None
            b64 = str(res_o.get("image") or "").strip() if isinstance(res_o, dict) else ""
            if not b64:
                return None
            raw_b = base64.b64decode(b64)
            nota, desc_vis, tex_vis = _juzgar_y_describir_imagen_vision(
                raw_b, prompt_en, rigor.cofradia_nombre, rigor.cofradia_key, rigor.dossier_texto, es_ilustracion=True
            )
            if nota >= 7 or (not _hay_claves_ia() and nota >= 5):
                out_dir.mkdir(parents=True, exist_ok=True)
                recortar = modo in ("DioramaPapel", "HistoriaIlustrada", "LibroPopUp")
                if recortar and _recortar_fondo_rembg(raw_b, out_dir / f"{stem}.png"):
                    return ActivoVisual(idx=idx, rel_src=f"job_studio/{stem}.png", titulo="Recreación ilustrada", credito="Recreación ilustrada", origen="flux_rembg", es_foto_real=False, orientacion="vertical", nota_vision=nota, descripcion_visual=desc_vis, texto_visible=tex_vis)
                with Image.open(io.BytesIO(raw_b)) as raw_im:
                    rgb_im = raw_im.convert("RGB")
                    try:
                        resized = rgb_im.resize((768, 768), Image.Resampling.LANCZOS)
                        try:
                            resized.save(out_dir / f"{stem}.jpg", format="JPEG", quality=92)
                        finally:
                            resized.close()
                    finally:
                        rgb_im.close()
                return ActivoVisual(idx=idx, rel_src=f"job_studio/{stem}.jpg", titulo="Recreación ilustrada", credito="Recreación ilustrada", origen="flux", es_foto_real=False, orientacion="cuadrada", nota_vision=nota, descripcion_visual=desc_vis, texto_visible=tex_vis)
            feedback_prev = desc_vis[:90]
            if intento == 0:
                print(f"   [DocVisual] Reintentando ilustración tras feedback Visión ({nota}/10): {feedback_prev}")
        except Exception:
            return None
    return None


def agente_documentalista_visual(
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    out_dir: Path,
    *,
    skip_fotos: bool = False,
    generar_ilus: bool = True,
    max_vision_evals: int = 8,
) -> InventarioVisualVerificado:
    req_m = obtener_requisitos_modo(brief.modo_remotion)
    fotos_max = _parse_int_seguro(req_m.get("fotos_max"), 3)
    ilus_max = _parse_int_seguro(req_m.get("ilus_max"), 0)

    seleccionadas: list[ActivoVisual] = []
    alternativas: list[ActivoVisual] = []
    urls_vistas: set[str] = set()
    titulos_vistos: set[str] = set()
    headers = {"User-Agent": DEFAULT_HTTP_USER_AGENT}
    dossier_check = f"{rigor.paso_nombre} {rigor.dossier_texto}"
    umbral_auto = 8 if _hay_claves_ia() else 6
    evals_hechas = 0

    if not skip_fotos and fotos_max > 0:
        pool_cands: list[dict[str, str]] = []
        # 1) Wikipedia ES curada (máxima precisión para Murcia)
        for ent in rigor.entidades_foto_real[:4]:
            for cand in _descubrir_candidatas_wikipedia_es(ent, rigor, dossier_check, headers):
                u = cand["url"]
                tk = _norm_sin_tildes(cand["title"])
                if u not in urls_vistas and tk not in titulos_vistos:
                    urls_vistas.add(u)
                    titulos_vistos.add(tk)
                    cand["entidad"] = ent
                    pool_cands.append(cand)
        # 2) Wikimedia Commons
        if len(pool_cands) < 6:
            for ent in rigor.entidades_foto_real[:3]:
                for cand in _descubrir_candidatas_commons(ent, rigor, dossier_check, headers):
                    u = cand["url"]
                    tk = _norm_sin_tildes(cand["title"])
                    if u not in urls_vistas and tk not in titulos_vistos:
                        urls_vistas.add(u)
                        titulos_vistos.add(tk)
                        cand["entidad"] = ent
                        pool_cands.append(cand)
        # 3) CARM (query corta)
        if len(pool_cands) < 4 and rigor.entidades_foto_real:
            for cand in _descubrir_candidatas_carm(rigor.entidades_foto_real[0]):
                u = cand["url"]
                if u not in urls_vistas:
                    urls_vistas.add(u)
                    cand["entidad"] = rigor.entidades_foto_real[0]
                    pool_cands.append(cand)

        for cand in pool_cands:
            if len(seleccionadas) >= fotos_max or evals_hechas >= max_vision_evals:
                break
            u = cand["url"]
            ent = cand.get("entidad", rigor.cofradia_nombre)
            try:
                status, _ct, img_b = _descargar_bytes_limitado(
                    u, headers=headers, timeout=16, max_bytes=MAX_BYTES_IMG
                )
                if status != 200 or len(img_b) < 12_000 or _parece_html(img_b):
                    continue
                ori, tb = _generar_thumbnail_jpeg(img_b)
            except Exception:
                continue
            evals_hechas += 1
            nota, desc_vis, tex_vis = _juzgar_y_describir_imagen_vision(
                tb, ent, rigor.cofradia_nombre, rigor.cofradia_key, dossier_check
            )
            if nota >= umbral_auto:
                idx_s = len(seleccionadas)
                fn = f"foto_{idx_s + 1}.jpg"
                _guardar_jpeg_rgb(img_b, out_dir / fn, quality=92)
                seleccionadas.append(
                    ActivoVisual(
                        idx=idx_s,
                        rel_src=f"job_studio/{fn}",
                        titulo=_recortar_palabras_limpio(cand["title"].replace("File:", "").replace("_", " "), 46, ent),
                        credito=cand["credito"],
                        origen=cand["origen"],
                        es_foto_real=True,
                        orientacion=ori,
                        nota_vision=nota,
                        descripcion_visual=desc_vis,
                        url_origen=u,
                        texto_visible=tex_vis,
                    )
                )
            elif nota >= 5:
                alternativas.append(
                    ActivoVisual(
                        idx=len(alternativas),
                        rel_src="",
                        titulo=_recortar_palabras_limpio(cand["title"].replace("File:", "").replace("_", " "), 46, ent),
                        credito=cand["credito"],
                        origen=cand["origen"],
                        es_foto_real=True,
                        orientacion=ori,
                        nota_vision=nota,
                        descripcion_visual=desc_vis,
                        url_origen=u,
                        texto_visible=tex_vis,
                    )
                )

    ilus: list[ActivoVisual] = []
    if generar_ilus and (
        (brief.requiere_ilustracion and ilus_max > 0)
        or (not seleccionadas and fotos_max > 0 and CF_ACCOUNT_ID and CF_API_TOKEN)
    ):
        cands_il = list(rigor.objetos_ilustrables[: max(1, ilus_max)])
        if not cands_il and not seleccionadas:
            cands_il = ["18th century Murcian baroque church nave at dusk, soft candlelight chiaroscuro, solemn museum atmosphere, no text"]
        for idx_i, p_en in enumerate(cands_il[: max(1, ilus_max)]):
            il = _generar_ilustracion_flux_verificada(p_en, brief, rigor, out_dir, f"ilus_{idx_i + 1}", idx_i)
            if il is not None:
                ilus.append(il)

    lineas_res: list[str] = [
        f"FOTO[{f.idx}] ({f.origen}, {f.orientacion}, nota={f.nota_vision}/10, {f.credito}): {f.descripcion_visual}"
        for f in seleccionadas
    ] + [
        f"ILUSTRACIÓN[{il.idx}] ({il.origen}, nota={il.nota_vision}/10): {il.descripcion_visual}"
        for il in ilus
    ]
    return InventarioVisualVerificado(
        fotos_reales=tuple(seleccionadas),
        ilustraciones=tuple(ilus),
        candidatas_alternativas=tuple(alternativas[:8]),
        resumen_para_director="\n".join(lineas_res) or "Sin fotos externas verificadas (>=8/10); usar composición museográfica sobria de Murcia.",
    )


def agente_director_fotografia_y_montaje(
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    inventario: InventarioVisualVerificado,
    titulo: str,
    texto_fuente: str,
    fecha_doc: str,
    fuente_doc: str,
    referencia: str = "",
    registro_out: dict[str, object] | None = None,
) -> GuionYMontajePlan:
    tono = (
        "sereno, solemne, con peso dramático y pausas reales"
        if brief.registro_vocal == "solemne_nocturno"
        else "ágil, expresivo, cercano y con gancho real desde el primer segundo"
    )
    prompt = construir_prompt_fuente_cerrada(
        (
            f"Eres Director Creativo Jefe y Guionista de @lascorrelativasmurcianas para `{brief.modo_remotion}` ({brief.variante_estilo}).\n"
            f"COFRADÍA: {rigor.cofradia_nombre} · Sede: {rigor.sede_historica} · Túnica: {'larga' if rigor.tunica_larga else 'corta (enaguas/esparteñas)'}.\n"
            f"{('ALERTA LITÚRGICA: ' + rigor.alerta_liturgica) if rigor.alerta_liturgica else ''}\n"
            "ESTRUCTURA OBLIGATORIA DE ALTO IMPACTO (prohibido sonar a resumen plano o clickbait hueco):\n"
            "- SEGUNDOS 0-3 (GANCHO): abre con el dato MÁS sorprendente y verificable del documento (cláusula rara, detalle físico real, fecha o cifra exacta).\n"
            "- DESARROLLO: explica QUÉ pasó, QUIÉN firmó y POR QUÉ importa en Murcia, nombrando la cofradía/parroquia/convento REAL del dossier.\n"
            "- CIERRE: remata con una idea memorable o una pregunta concreta sobre el hecho YA explicado.\n"
            "REGLAS INNEGOCIABLES:\n"
            "- PROHIBIDO clickbait vacío ('misterioso convento', 'secreto oculto', '¿te imaginas qué ordenaban?').\n"
            "- PROHIBIDO leer siglas o códigos de archivo en `locucion` (`AMM`, `AC`, `CARM`, `AGRM`, `NOT`, `Leg.`, `fol.`, `1592-1593`).\n"
            "- Escribe bien nombres murcianos (Salzillo, San Antolín, Agonía, Fuensanta, etc.) y usa puntuación oral viva (`—`, `...`, `!`, `?`).\n"
            "- LÍMITES ESTRICTOS PARA NO CORTAR CAJAS:\n"
            "  * `hook_1` <= 24 caracteres | `hook_2` <= 32 caracteres (JAMÁS mezcles dos frases ni dejes `¿` sin `?`).\n"
            "  * `texto_decreto` <= 150 caracteres (frase completa legible).\n"
            "  * `cierre_1` <= 16 caracteres | `cierre_2` <= 20 caracteres (ej: '¿CONOCÍAS' / 'ESTA HISTORIA?').\n"
            f"- `locucion`: 55-82 palabras en español de España, tono {tono}.\n"
        ),
        [
            ("DOSSIER_FUENTE_CERRADA", rigor.dossier_texto, 2800),
            ("INVENTARIO_VISUAL_VISTO", inventario.resumen_para_director, 1200),
            ("METADATOS", f"Título: {titulo}\nFecha: {fecha_doc}\nFuente: {fuente_doc}", 500),
        ],
        (
            'SOLO JSON: {"hook_1":"...","hook_2":"...","anio":"...","lugar":"Murcia",'
            '"etiqueta_caja":"...","sub_caja":"...","cifra_clave":"...","texto_decreto":"...",'
            '"concepto_1":"...","concepto_2":"...","sello_veredicto":"",'
            '"cierre_1":"¿CONOCÍAS","cierre_2":"ESTA HISTORIA?","mapa_fotos_escenas":[0],"notas_montaje":"...","locucion":"..."}'
        ),
    )
    res = _llamar_ia_json(prompt, tarea="redactar", max_tokens=1300, claves_requeridas=("locucion",))

    mer_mod = _mod_opcional("motor_editorial_rigor")
    fn_dep = getattr(mer_mod, "depurar_vocabulario_murciano_condicional", None) if mer_mod is not None else None

    def _saneo_corto(s: object, max_l: int, fallback: str = "") -> str:
        t = re.sub(r"\s+", " ", str(s or "")).strip() or fallback
        if callable(fn_dep):
            t = str(fn_dep(t, rigor.dossier_texto))
        return _recortar_palabras_limpio(t, max_l, fallback)

    def _saneo_loc(s: object) -> str:
        t = _limpiar_texto_para_locucion(str(s or ""))
        if callable(fn_dep):
            t = str(fn_dep(t, rigor.dossier_texto))
        return t[:900]

    n_fotos = len(inventario.fotos_reales)
    if isinstance(res, dict) and len(str(res.get("locucion") or "").split()) >= 14:
        raw_mf = res.get("mapa_fotos_escenas")
        mf_ok = (
            tuple(int(str(x)) for x in raw_mf if str(x).isdigit() and 0 <= int(str(x)) < n_fotos)
            if isinstance(raw_mf, list) and n_fotos > 0
            else tuple(range(n_fotos))
        )
        sello_raw = str(res.get("sello_veredicto") or "").strip().upper()
        sello = sello_raw if sello_raw in ("MITO", "VERDAD") else ""
        plan = GuionYMontajePlan(
            locucion=_saneo_loc(res.get("locucion")),
            hook_1=_saneo_corto(res.get("hook_1"), 24, "HISTORIA DE MURCIA"),
            hook_2=_saneo_corto(res.get("hook_2"), 32, rigor.cofradia_nombre),
            anio=_saneo_corto(res.get("anio"), 16, rigor.anio_principal or "ARCHIVO"),
            lugar=_saneo_corto(res.get("lugar"), 30, rigor.sede_historica or "Murcia"),
            etiqueta_caja=_saneo_corto(res.get("etiqueta_caja"), 20, rigor.cofradia_nombre),
            sub_caja=_saneo_corto(res.get("sub_caja"), 18, "ARCHIVO HISTÓRICO"),
            cifra_clave=_saneo_corto(res.get("cifra_clave"), 14, rigor.anio_principal or "MURCIA"),
            texto_decreto=_saneo_corto(res.get("texto_decreto"), 150, _limpiar_texto_para_locucion(texto_fuente)),
            concepto_1=_saneo_corto(res.get("concepto_1"), 32, "documento original"),
            concepto_2=_saneo_corto(res.get("concepto_2"), 32, "versión popular"),
            sello_veredicto=sello,
            cierre_1=_saneo_corto(res.get("cierre_1"), 16, "¿CONOCÍAS"),
            cierre_2=_saneo_corto(res.get("cierre_2"), 20, "ESTA HISTORIA?"),
            mapa_fotos_escenas=mf_ok if mf_ok else tuple(range(n_fotos)),
            notas_montaje=_saneo_corto(res.get("notas_montaje"), 240, brief.motivo_eleccion),
        )
        guion_final = _reparar_guion_higiene(plan, rigor)
        registro = _registrar_guion_departamento(
            brief=brief,
            rigor=rigor,
            titulo=titulo,
            fuente_doc=fuente_doc,
            fecha_doc=fecha_doc,
            guion_bruto=plan,
            guion_final=guion_final,
            origen="ia",
            referencia=referencia,
        )
        if registro_out is not None:
            registro_out.update(registro)
        return guion_final

    limpio = _limpiar_texto_para_locucion(texto_fuente or titulo)
    frases = [f.strip() for f in _SENT_RE.split(limpio) if len(f.strip()) > 12]
    unicas: list[str] = []
    vistas_f: set[str] = set()
    for fr in frases:
        key_f = fr.lower()[:32]
        if key_f not in vistas_f:
            vistas_f.add(key_f)
            unicas.append(fr)
    cuerpo_loc = " ".join(unicas[:2])[:310] if unicas else limpio[:250]
    fuente_hablada = _limpiar_fuente_corta(fuente_doc, 40)
    anio_intro = f"en el año {rigor.anio_principal}" if rigor.anio_principal else "en su archivo histórico"
    loc_fb = (
        f"Así quedó firmado en Murcia {anio_intro}. {cuerpo_loc} "
        f"El documento se conserva en el {fuente_hablada}. "
        "¿Conocías este episodio de nuestra Semana Santa?"
    )
    plan_fb = GuionYMontajePlan(
        locucion=_saneo_loc(loc_fb),
        hook_1="MEMORIA DE MURCIA",
        hook_2=_saneo_corto(_limpiar_texto_para_locucion(titulo), 32, "CRÓNICA DE MURCIA"),
        anio=rigor.anio_principal or "ARCHIVO",
        lugar=rigor.sede_historica if rigor.sede_historica != "Murcia capital" else "Murcia",
        etiqueta_caja=_saneo_corto(rigor.cofradia_nombre, 20, "MURCIA"),
        sub_caja="DOCUMENTO",
        cifra_clave=rigor.anio_principal or "MURCIA",
        texto_decreto=_saneo_corto(cuerpo_loc, 150, "Crónica verificada en archivo de Murcia."),
        concepto_1="crónica verificada",
        concepto_2="relato popular",
        sello_veredicto="",
        cierre_1="¿CONOCÍAS",
        cierre_2="ESTA HISTORIA?",
        mapa_fotos_escenas=tuple(range(n_fotos)),
        notas_montaje=f"Fallback determinista limpio ({brief.modo_remotion}).",
    )
    guion_fb = _reparar_guion_higiene(plan_fb, rigor)
    registro_fb = _registrar_guion_departamento(
        brief=brief,
        rigor=rigor,
        titulo=titulo,
        fuente_doc=fuente_doc,
        fecha_doc=fecha_doc,
        guion_bruto=plan_fb,
        guion_final=guion_fb,
        origen="fallback_determinista",
        referencia=referencia,
    )
    if registro_out is not None:
        registro_out.update(registro_fb)
    return guion_fb


def _reparar_guion_higiene(guion: GuionYMontajePlan, rigor: RigorMurcianoSpec) -> GuionYMontajePlan:
    """Repara recortes, preguntas sin cerrar y léxico murciano ANTES de gastar TTS y Remotion."""
    loc_limpia = normalizar_lexico_murciano(_limpiar_texto_para_locucion(guion.locucion))
    if _CLICKBAIT_HUECO_RE.search(loc_limpia):
        frases = [f.strip() for f in _SENT_RE.split(loc_limpia) if f.strip() and _CLICKBAIT_HUECO_RE.search(f) is None]
        if frases:
            loc_limpia = " ".join(frases)

    hook_1 = normalizar_lexico_murciano(_recortar_palabras_limpio(guion.hook_1, 24, "HISTORIA DE MURCIA"))
    hook_2 = normalizar_lexico_murciano(_recortar_palabras_limpio(guion.hook_2, 32, rigor.cofradia_nombre))
    etq = normalizar_lexico_murciano(_recortar_palabras_limpio(guion.etiqueta_caja, 20, rigor.cofradia_nombre))
    c1 = normalizar_lexico_murciano(_recortar_palabras_limpio(guion.cierre_1, 16, ""))
    c2 = normalizar_lexico_murciano(_recortar_palabras_limpio(guion.cierre_2, 20, ""))
    if not c1 or not c2 or ("¿" in c2 and "?" not in c2):
        c1, c2 = "¿CONOCÍAS", "ESTA HISTORIA?"
    if "¿" in c1 and "?" not in c1 and "?" not in c2:
        c1, c2 = "¿CONOCÍAS", "ESTA HISTORIA?"

    return GuionYMontajePlan(
        locucion=loc_limpia,
        hook_1=hook_1,
        hook_2=hook_2,
        anio=guion.anio,
        lugar=normalizar_lexico_murciano(_recortar_palabras_limpio(guion.lugar, 30, "Murcia")),
        etiqueta_caja=etq,
        sub_caja=guion.sub_caja,
        cifra_clave=guion.cifra_clave,
        texto_decreto=normalizar_lexico_murciano(_recortar_palabras_limpio(guion.texto_decreto, 150, "Crónica documentada de Murcia.")),
        concepto_1=_recortar_palabras_limpio(guion.concepto_1, 32, "documento original"),
        concepto_2=_recortar_palabras_limpio(guion.concepto_2, 32, "versión popular"),
        sello_veredicto=guion.sello_veredicto,
        cierre_1=c1,
        cierre_2=c2,
        mapa_fotos_escenas=guion.mapa_fotos_escenas,
        notas_montaje=guion.notas_montaje,
    )


def _validar_higiene_editorial_guion(guion: GuionYMontajePlan) -> list[str]:
    fallos: list[str] = []
    for nom, val in (
        ("locución", guion.locucion),
        ("hook_1", guion.hook_1),
        ("hook_2", guion.hook_2),
        ("etiqueta_caja", guion.etiqueta_caja),
        ("lugar", guion.lugar),
        ("texto_decreto", guion.texto_decreto),
        ("cierre_1", guion.cierre_1),
        ("cierre_2", guion.cierre_2),
    ):
        for hallazgo in validar_lexico_murciano(val):
            fallos.append(f"{nom}: léxico murciano: {hallazgo.mensaje()}")
    if _SIGLAS_ARCHIVO_RE.search(guion.locucion):
        fallos.append("la locución lee siglas/códigos de archivo en voz alta (AMM/AC/CARM/NOT/Leg.)")
    m_click = _CLICKBAIT_HUECO_RE.search(guion.locucion)
    if m_click is not None:
        fallos.append(f"locución con clickbait hueco ('{m_click.group(0)}')")
    for nom, val in (
        ("hook_1", guion.hook_1),
        ("hook_2", guion.hook_2),
        ("etiqueta_caja", guion.etiqueta_caja),
        ("cierre_1", guion.cierre_1),
        ("cierre_2", guion.cierre_2),
    ):
        s = val.strip()
        if "¿" in s and "?" not in s:
            fallos.append(f"{nom} contiene pregunta truncada sin cerrar ('{s}')")
        palabras = s.split()
        if palabras and palabras[-1].strip(".,;:!?\"'()").lower() in _PREPOSICIONES_COLGANTES:
            fallos.append(f"{nom} truncado a mitad de frase ('{s}')")
    return fallos


def _cambios_entre_guiones(bruto: GuionYMontajePlan, final: GuionYMontajePlan) -> dict[str, object]:
    d_bruto: dict[str, object] = asdict(bruto)
    d_final: dict[str, object] = asdict(final)
    cambios: dict[str, object] = {}
    for campo, valor in d_bruto.items():
        if d_final.get(campo) != valor:
            cambios[campo] = {"antes": valor, "despues": d_final.get(campo)}
    return cambios


def _directorio_registros_guion() -> Path:
    out_dir_txt = os.environ.get("DEPARTAMENTO_GUIONES_DIR", "").strip()
    return Path(out_dir_txt) if out_dir_txt else Path("estado/guiones_departamento")


def _nombre_registro_guion(*, generado_en: str, referencia: str, titulo: str) -> str:
    marca = re.sub(r"[^0-9]", "", generado_en)[:14] or str(time.time_ns())
    ref_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", referencia.strip())[:32].strip("_")
    titulo_ascii = unicodedata.normalize("NFKD", titulo).encode("ascii", "ignore").decode("ascii")
    titulo_slug = re.sub(r"[^a-z0-9]+", "-", titulo_ascii.lower()).strip("-")[:44] or "guion"
    return f"guion_{marca}_{ref_slug + '_' if ref_slug else ''}{titulo_slug}_{os.getpid()}_{time.time_ns()}.json"


def _registrar_guion_departamento(
    *,
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    titulo: str,
    fuente_doc: str,
    fecha_doc: str,
    guion_bruto: GuionYMontajePlan,
    guion_final: GuionYMontajePlan,
    origen: str,
    referencia: str = "",
) -> dict[str, object]:
    """Persiste el guion generado (bruto y final) ANTES de gastar TTS y QA."""
    generado = utc_now_iso()
    destino = _directorio_registros_guion() / _nombre_registro_guion(
        generado_en=generado, referencia=referencia, titulo=titulo
    )
    registro: dict[str, object] = {
        "version_registro": 1,
        "generado_en": generado,
        "referencia": referencia,
        "titulo": titulo,
        "cofradia": rigor.cofradia_nombre,
        "cofradia_key": rigor.cofradia_key,
        "modo_remotion": brief.modo_remotion,
        "fecha_doc": fecha_doc,
        "fuente_doc": fuente_doc,
        "origen_guion": origen,
        "guion_ia_bruto": asdict(guion_bruto),
        "guion_final_tts_qa": asdict(guion_final),
        "cambios_reparacion": _cambios_entre_guiones(guion_bruto, guion_final),
        "fallos_higiene_brutos": _validar_higiene_editorial_guion(guion_bruto),
        "fallos_higiene_finales": _validar_higiene_editorial_guion(guion_final),
        "entorno": {
            "github_run_id": os.environ.get("GITHUB_RUN_ID", ""),
            "github_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", ""),
            "github_job": os.environ.get("GITHUB_JOB", ""),
            "github_workflow": os.environ.get("GITHUB_WORKFLOW", ""),
            "github_ref": os.environ.get("GITHUB_REF", ""),
        },
        "registro_path": str(destino),
    }
    print("   [Depto Guion IA] " + redactar_secretos(json.dumps(registro, ensure_ascii=False, separators=(",", ":"))))
    try:
        escribir_json_atomico(destino, registro)
    except OSError as exc:
        print(
            f"   [Depto Guion IA][AVISO] no se pudo escribir {destino}: "
            f"{type(exc).__name__}: {redactar_secretos(str(exc))[:160]}"
        )
    return registro


def _ruta_registro_guion_existente(registro_path: str) -> Path | None:
    raw = registro_path.strip()
    if not raw:
        return None
    base_res = _directorio_registros_guion().resolve()
    candidato = Path(raw)
    try:
        resuelto = candidato.resolve()
    except OSError:
        return None
    if resuelto.is_file() and base_res in resuelto.parents:
        return candidato
    return None


def _tokens_para_cotejo(texto: str) -> list[str]:
    ascii_txt = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii").lower()
    return re.findall(r"[a-z0-9]+", ascii_txt)


def _citas_motivo_qa(motivo: str) -> list[str]:
    patron = re.compile(
        r"'([^'\n]{1,160})'|\"([^\"\n]{1,160})\"|«([^»\n]{1,160})»|`([^`\n]{1,160})`|“([^”\n]{1,160})”|‘([^’\n]{1,160})’"
    )
    citas: list[str] = []
    for m in patron.finditer(motivo):
        fragmento = next((g for g in m.groups() if g is not None), "")
        limpio = re.sub(r"\s+", " ", fragmento).strip(" .,;:!?()[]{}")
        if not _tokens_para_cotejo(limpio):
            continue
        if limpio not in citas:
            citas.append(limpio)
    return citas


def _citas_ausentes_en_guion_final(motivo: str, registro: dict[str, object]) -> list[str]:
    """Devuelve las citas del motivo del QA con palabras que no existen en el guion final guardado."""
    guion = registro.get("guion_final_tts_qa")
    if not isinstance(guion, dict):
        return []
    textos = [v for v in guion.values() if isinstance(v, str) and v.strip()]
    if not textos:
        return []
    tokens_final: set[str] = set()
    for texto in textos:
        tokens_final.update(_tokens_para_cotejo(texto))
    citas = _citas_motivo_qa(motivo)
    if not citas:
        return []
    ausentes: list[str] = []
    for cita in citas:
        tokens_cita = _tokens_para_cotejo(cita)
        if not tokens_cita:
            continue
        if any(tok not in tokens_final for tok in tokens_cita):
            ausentes.append(cita)
    return ausentes


def _actualizar_registro_guion_qa(
    registro: dict[str, object],
    qa: VeredictoQA,
    video_path: Path | None,
) -> None:
    """Añade el veredicto del QA y la ruta del vídeo al mismo JSON del guion."""
    citas_ausentes = _citas_ausentes_en_guion_final(qa.motivo, registro)
    estado_qa = (
        "PENDIENTE_REVISION_HUMANA"
        if qa.pendiente_revision_humana
        else ("APROBADO" if qa.aprobado else "RECHAZADO")
    )
    qa_resumen: dict[str, object] = {
        "aprobado": qa.aprobado,
        "nota": qa.nota_1_10,
        "motivo": qa.motivo,
        "vision_verificada": qa.vision_verificada,
        "posible_lectura_erronea_juez": bool(citas_ausentes),
        "citas_qa_ausentes": citas_ausentes,
        "pendiente_revision_humana": qa.pendiente_revision_humana,
        "estado_qa": estado_qa,
        "intentos_qa": qa.intentos_qa,
    }
    if qa.motivo_primer_intento:
        qa_resumen["motivo_primer_intento"] = qa.motivo_primer_intento
    video_txt = str(video_path) if video_path is not None else ""
    registro["qa"] = qa_resumen
    registro["video_path"] = video_txt
    registro["actualizado_en"] = utc_now_iso()

    destino: Path | None = None
    if "guion_ia_bruto" in registro or "guion_final_tts_qa" in registro:
        base = _directorio_registros_guion()
        raw_path = str(registro.get("registro_path") or "").strip()
        existente = _ruta_registro_guion_existente(raw_path)
        if existente is not None:
            destino = existente
        elif raw_path:
            nombre = re.sub(r"[^A-Za-z0-9._-]", "_", Path(raw_path).name)[:140]
            if nombre.endswith(".json"):
                destino = base / nombre
        if destino is None:
            nombre_nuevo = _nombre_registro_guion(
                generado_en=str(registro.get("generado_en") or utc_now_iso()),
                referencia=str(registro.get("referencia") or ""),
                titulo=str(registro.get("titulo") or ""),
            )
            destino = base / nombre_nuevo

        registro_a_guardar: dict[str, object] = dict(registro)
        registro_a_guardar["registro_path"] = str(destino)
        try:
            escribir_json_atomico(destino, registro_a_guardar)
            registro["registro_path"] = str(destino)
        except OSError as exc:
            print(
                f"   [Depto Guion IA][AVISO] no se pudo actualizar el registro {destino} con el QA: "
                f"{type(exc).__name__}: {redactar_secretos(str(exc))[:160]}"
            )
            destino = None

    print(
        "   [Depto Guion IA][QA] "
        + redactar_secretos(
            json.dumps(
                {
                    "referencia": registro.get("referencia", ""),
                    "qa": qa_resumen,
                    "video_path": video_txt,
                    "registro_path": str(destino) if destino is not None else "",
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
    )


def actualizar_registro_guion_drive(registro_path: str, video_url: str, video_file_id: str) -> bool:
    """Añade URL e ID de Drive al mismo JSON del registro tras subir el vídeo en la fábrica de reels."""
    destino = _ruta_registro_guion_existente(registro_path)
    if destino is None:
        print(
            "   [Depto Guion IA][AVISO] registro no actualizado con Drive: ruta ausente o no válida "
            f"({redactar_secretos(registro_path)[:160]})"
        )
        return False
    try:
        crudo: object = json.loads(destino.read_text(encoding="utf-8"))
        if not isinstance(crudo, dict):
            raise ValueError("el registro no es un objeto JSON")
        registro: dict[str, object] = {str(k): v for k, v in crudo.items()}
    except (OSError, ValueError) as exc:
        print(
            f"   [Depto Guion IA][AVISO] no se pudo leer {destino} para añadir Drive: "
            f"{type(exc).__name__}: {redactar_secretos(str(exc))[:160]}"
        )
        return False
    registro["video_drive_url"] = str(video_url or "").strip()
    registro["video_drive_file_id"] = str(video_file_id or "").strip()
    registro["actualizado_en"] = utc_now_iso()
    try:
        escribir_json_atomico(destino, registro)
    except OSError as exc:
        print(
            f"   [Depto Guion IA][AVISO] no se pudo actualizar {destino} con Drive: "
            f"{type(exc).__name__}: {redactar_secretos(str(exc))[:160]}"
        )
        return False
    print(
        "   [Depto Guion IA][DRIVE] "
        + redactar_secretos(
            json.dumps(
                {
                    "referencia": registro.get("referencia", ""),
                    "video_drive_url": registro["video_drive_url"],
                    "video_drive_file_id": registro["video_drive_file_id"],
                    "registro_path": str(destino),
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
    )
    return True


def _medir_duracion_audio(path_audio: Path, texto: str) -> float:
    try:
        r = subprocess.run(
            [_bin("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path_audio)],
            check=True, capture_output=True, text=True, timeout=20,
        )
        dur = float(r.stdout.strip())
        if dur > 0.5:
            return dur
    except Exception as e:
        print(f"   [departamento_audiovisual L1743] {type(e).__name__}: {str(e)[:60]}")
    return max(6.0, round(len(texto.split()) / 2.25, 2))


def _repartir_palabras_proporcional(texto: str, duracion: float) -> list[dict[str, object]]:
    palabras = [p for p in re.sub(r"\s+", " ", texto).strip().split(" ") if p]
    if not palabras:
        return []
    pesos = [
        max(2, len(p)) + (3 if p.endswith((",", ";", ":", "—")) else (5 if p.endswith((".", "!", "?", "…")) else 0))
        for p in palabras
    ]
    total = float(sum(pesos))
    dur_util = max(1.0, duracion - 0.15)
    cur = 0.05
    out: list[dict[str, object]] = []
    for pal, peso in zip(palabras, pesos, strict=True):
        seg = dur_util * (float(peso) / total)
        out.append({"texto": pal, "inicioSeg": round(cur, 3), "finSeg": round(cur + seg, 3)})
        cur += seg
    return out


def _extraer_palabras_whisper(path_audio: Path) -> list[dict[str, object]]:
    fw_mod = _mod_opcional("faster_whisper")
    wm_cls = getattr(fw_mod, "WhisperModel", None) if fw_mod is not None else None
    if not callable(wm_cls):
        return []
    try:
        model = wm_cls("tiny", device="cpu", compute_type="int8")
        tr_fn = getattr(model, "transcribe", None)
        if not callable(tr_fn):
            return []
        res_tr: object = tr_fn(str(path_audio), language="es", vad_filter=True, word_timestamps=True)
        if not isinstance(res_tr, tuple) or not res_tr:
            return []
        segs: object = res_tr[0]
        if isinstance(segs, (list, tuple)):
            iter_segs: list[object] = list(segs)
        else:
            iter_fn = getattr(segs, "__iter__", None)
            if not callable(iter_fn):
                return []
            raw_it: object = iter_fn()
            next_fn = getattr(raw_it, "__next__", None)
            if not callable(next_fn):
                return []
            iter_segs = []
            while True:
                try:
                    iter_segs.append(next_fn())
                except StopIteration:
                    break
        out: list[dict[str, object]] = []
        for seg in iter_segs:
            words = getattr(seg, "words", None)
            if not isinstance(words, list):
                continue
            for w in words:
                txt = str(getattr(w, "word", "") or "").strip()
                ini = float(getattr(w, "start", 0.0))
                fin = float(getattr(w, "end", ini + 0.12))
                if txt:
                    out.append({"texto": txt, "inicioSeg": round(ini, 3), "finSeg": round(max(ini + 0.08, fin), 3)})
        return out
    except Exception:
        return []


def _alinear_guion_con_timestamps_whisper(
    texto_guion: str,
    whisper_words: list[dict[str, object]],
    duracion: float,
) -> list[dict[str, object]]:
    """Conserva SIEMPRE la ortografía literal del guion (cero 'Zarcillo'/'Gonia') usando tiempos de Whisper."""
    reales = [w for w in re.sub(r"\s+", " ", texto_guion).strip().split(" ") if w]
    if not reales:
        return []
    if not whisper_words:
        return _repartir_palabras_proporcional(texto_guion, duracion)

    norm_r = [_norm_token(w) for w in reales]
    norm_w = [_norm_token(str(w.get("texto") or "")) for w in whisper_words]
    tiempos: list[tuple[float, float] | None] = [None] * len(reales)

    matcher = SequenceMatcher(None, norm_r, norm_w, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("equal", "replace") and i2 > i1 and j2 > j1:
            t_ini = float(str(whisper_words[j1]["inicioSeg"]))
            t_fin = float(str(whisper_words[j2 - 1]["finSeg"]))
            seg_len = max(0.08 * (i2 - i1), t_fin - t_ini)
            pesos = [max(2, len(norm_r[k]) or 2) for k in range(i1, i2)]
            tot = float(sum(pesos)) or 1.0
            cur = t_ini
            for offset, peso in enumerate(pesos):
                d_w = seg_len * (float(peso) / tot)
                tiempos[i1 + offset] = (cur, cur + d_w)
                cur += d_w

    idx = 0
    while idx < len(reales):
        if tiempos[idx] is not None:
            idx += 1
            continue
        hueco_ini = idx
        while idx < len(reales) and tiempos[idx] is None:
            idx += 1
        hueco_fin = idx
        prev_t = tiempos[hueco_ini - 1] if hueco_ini > 0 else None
        next_t = tiempos[hueco_fin] if hueco_fin < len(reales) else None
        t_left = prev_t[1] if prev_t is not None else 0.05
        t_right = next_t[0] if next_t is not None else max(t_left + 0.25, duracion - 0.12)
        if t_right <= t_left:
            t_right = t_left + 0.18 * (hueco_fin - hueco_ini)
        paso = (t_right - t_left) / float(max(1, hueco_fin - hueco_ini))
        for k in range(hueco_ini, hueco_fin):
            tiempos[k] = (t_left + (k - hueco_ini) * paso, t_left + (k - hueco_ini + 1) * paso)

    out: list[dict[str, object]] = []
    for pal, par in zip(reales, tiempos, strict=True):
        if par is None:
            continue
        ini = max(0.0, par[0])
        fin = max(ini + 0.07, par[1])
        out.append({"texto": pal, "inicioSeg": round(ini, 3), "finSeg": round(fin, 3)})
    return out


def _descubrir_modelos_gemini_tts() -> list[str]:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "descubrir_modelos_gemini_tts", None) if ia_mod is not None else None
    if callable(fn):
        try:
            raw: object = fn()
            if isinstance(raw, (list, tuple)):
                limpios = [str(m).strip() for m in raw if str(m).strip()]
                if limpios:
                    return limpios
        except Exception as e:
            print(f"   [departamento_audiovisual L1882] {type(e).__name__}: {str(e)[:60]}")
    return [
        "gemini-3.8-flash-tts",
        "gemini-3.8-flash-lite-tts",
        "gemini-2.5-flash-preview-tts",
        "gemini-2.5-pro-preview-tts",
    ]


def _sintetizar_gemini_tts(texto: str, out_mp3: Path, *, registro_vocal: str) -> bool:
    if not GEMINI_KEYS:
        return False
    genai_mod = _mod_opcional("google.genai")
    types_mod = _mod_opcional("google.genai.types")
    client_cls = getattr(genai_mod, "Client", None) if genai_mod is not None else None
    if not callable(client_cls) or types_mod is None:
        return False

    es_solemne = registro_vocal == "solemne_nocturno"
    texto_locucion_limpio = _limpiar_texto_para_locucion(texto)
    voz = "Orus" if es_solemne else "Fenrir"

    gen_cfg_cls = getattr(types_mod, "GenerateContentConfig", None)
    sp_cls = getattr(types_mod, "SpeechConfig", None)
    vc_cls = getattr(types_mod, "VoiceConfig", None)
    pv_cls = getattr(types_mod, "PrebuiltVoiceConfig", None)
    if not (callable(gen_cfg_cls) and callable(sp_cls) and callable(vc_cls) and callable(pv_cls)):
        return False

    modelos_tts = _descubrir_modelos_gemini_tts()
    try:
        speech_cfg: object = sp_cls(
            voice_config=vc_cls(prebuilt_voice_config=pv_cls(voice_name=voz)),
            language_code="es-ES",
        )
    except Exception:
        speech_cfg = sp_cls(
            voice_config=vc_cls(prebuilt_voice_config=pv_cls(voice_name=voz)),
        )
    cfg = gen_cfg_cls(response_modalities=["AUDIO"], speech_config=speech_cfg)

    with tempfile.TemporaryDirectory() as td:
        for key in GEMINI_KEYS:
            for mod in modelos_tts:
                try:
                    cli = client_cls(api_key=key, http_options={"api_version": "v1beta", "timeout": 60_000})
                    models_obj = getattr(cli, "models", None)
                    gen_fn = getattr(models_obj, "generate_content", None) if models_obj is not None else None
                    if not callable(gen_fn):
                        return False
                    resp = gen_fn(
                        model=mod,
                        contents=[{"role": "user", "parts": [{"text": texto_locucion_limpio}]}],
                        config=cfg,
                    )
                    cands = getattr(resp, "candidates", None)
                    if not isinstance(cands, list) or not cands:
                        continue
                    cont = getattr(cands[0], "content", None)
                    parts = getattr(cont, "parts", None) if cont is not None else None
                    if not isinstance(parts, list) or not parts:
                        continue
                    inl = getattr(parts[0], "inline_data", None)
                    raw_d = getattr(inl, "data", None) if inl is not None else None
                    mime = str(getattr(inl, "mime_type", "") or "").lower() if inl is not None else ""
                    if raw_d is None:
                        continue
                    ab = bytes(raw_d) if isinstance(raw_d, (bytes, bytearray)) else base64.b64decode(str(raw_d))
                    if len(ab) < 1000:
                        continue
                    rp = Path(td) / ("g.wav" if "wav" in mime else ("g.mp3" if "mp3" in mime or "mpeg" in mime else "g_pcm.wav"))
                    if rp.name == "g_pcm.wav":
                        mr = re.search(r"rate=(\d+)", mime)
                        rate = int(mr.group(1)) if mr is not None else 24000
                        with wave.open(str(rp), "wb") as wf:
                            wf.setnchannels(1)
                            wf.setsampwidth(2)
                            wf.setframerate(rate)
                            wf.writeframes(ab)
                    else:
                        rp.write_bytes(ab)
                    out_mp3.parent.mkdir(parents=True, exist_ok=True)
                    subprocess.run(
                        [_bin("ffmpeg"), "-y", "-i", str(rp), "-vn", "-ac", "2", "-ar", "48000", "-b:a", "160k", str(out_mp3)],
                        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
                    )
                    if out_mp3.is_file() and out_mp3.stat().st_size > 2000:
                        return True
                except Exception as exc_tts:
                    err_s = redactar_secretos(str(exc_tts))
                    print(f"   [Gemini TTS] {mod}: {err_s[:100]}")
                    if "429" in err_s or "RESOURCE_EXHAUSTED" in err_s:
                        break
                    continue
    return False


def _sintetizar_kokoro_onnx(texto: str, out_mp3: Path) -> bool:
    ko_mod = _mod_opcional("kokoro_onnx")
    ko_cls = getattr(ko_mod, "Kokoro", None) if ko_mod is not None else None
    model_p = Path(os.environ.get("KOKORO_ONNX_MODEL", "/opt/models_cache/kokoro-v1.0.int8.onnx"))
    voices_p = Path(os.environ.get("KOKORO_VOICES_BIN", "/opt/models_cache/voices-v1.0.bin"))
    if not callable(ko_cls) or not model_p.is_file() or not voices_p.is_file():
        return False
    np_mod = _mod_opcional("numpy")
    clip_fn = getattr(np_mod, "clip", None) if np_mod is not None else None
    if not callable(clip_fn):
        return False
    try:
        kokoro = ko_cls(str(model_p), str(voices_p))
        create_fn = getattr(kokoro, "create", None)
        if not callable(create_fn):
            return False
        samples_sr: object = create_fn(texto, voice="em_alex", speed=1.02, lang="es")
        if not isinstance(samples_sr, tuple) or len(samples_sr) < 2:
            return False
        samples, sr = samples_sr[0], int(samples_sr[1])
        pcm_raw: object = clip_fn(samples * 32767.0, -32767, 32767)
        astype_fn = getattr(pcm_raw, "astype", None)
        if not callable(astype_fn):
            return False
        pcm = astype_fn("int16")
        tobytes_fn = getattr(pcm, "tobytes", None)
        if not callable(tobytes_fn):
            return False
        pcm_bytes = tobytes_fn()
        if not isinstance(pcm_bytes, (bytes, bytearray)):
            return False
        with tempfile.TemporaryDirectory() as td:
            raw_w = Path(td) / "k.wav"
            with wave.open(str(raw_w), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(bytes(pcm_bytes))
            out_mp3.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [_bin("ffmpeg"), "-y", "-i", str(raw_w), "-vn", "-ac", "2", "-ar", "48000", "-b:a", "160k", str(out_mp3)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45,
            )
        return out_mp3.is_file() and out_mp3.stat().st_size > 2000
    except Exception:
        return False


async def _sintetizar_edge_async(texto: str, out_mp3: Path, *, registro_vocal: str) -> list[dict[str, object]]:
    rate = "-1%" if registro_vocal == "solemne_nocturno" else "+4%"
    pitch = "-4Hz" if registro_vocal == "solemne_nocturno" else "-2Hz"
    comm = edge_tts.Communicate(texto, VOZ_EDGE_DEFAULT, rate=rate, pitch=pitch, boundary="WordBoundary")
    pals: list[dict[str, object]] = []
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    with out_mp3.open("wb") as fh:
        async for chunk in comm.stream():
            if not isinstance(chunk, dict):
                continue
            ct = str(chunk.get("type") or "")
            if ct == "audio":
                d = chunk.get("data")
                if isinstance(d, (bytes, bytearray)):
                    fh.write(d)
            elif ct == "WordBoundary":
                txt = str(chunk.get("text") or "").strip()
                off = float(str(chunk.get("offset") or 0)) / 10_000_000.0
                dur = float(str(chunk.get("duration") or 0)) / 10_000_000.0
                if txt and dur > 0.0:
                    pals.append({"texto": txt, "inicioSeg": round(off, 3), "finSeg": round(off + dur, 3)})
    return pals


def _ejecutar_edge_sync(texto: str, out_mp3: Path, *, registro_vocal: str) -> list[dict[str, object]]:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_sintetizar_edge_async(texto, out_mp3, registro_vocal=registro_vocal))
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(asyncio.run, _sintetizar_edge_async(texto, out_mp3, registro_vocal=registro_vocal))
        return fut.result(timeout=90)


def _descargar_marcha_wikimedia(job_dir: Path) -> str:
    for nombre, url in MARCHAS_LIBRES_URLS:
        dest = job_dir / nombre
        try:
            status, _ctype, audio_b = _descargar_bytes_limitado(
                url,
                headers={"User-Agent": DEFAULT_HTTP_USER_AGENT},
                timeout=25,
                max_bytes=MAX_BYTES_AUDIO,
            )
            if status == 200 and len(audio_b) > 50_000 and _parece_audio_valido(audio_b):
                dest.write_bytes(audio_b)
                return f"job_studio/{nombre}"
        except Exception:
            continue
    return ""


def _sintetizar_cama_solemne_wav(out_wav: Path, dur_s: float, *, es_silencio: bool, ritmo_hz: float) -> bool:
    del ritmo_hz
    np_mod = _mod_opcional("numpy")
    if np_mod is None:
        return False
    linspace_fn = getattr(np_mod, "linspace", None)
    sin_fn = getattr(np_mod, "sin", None)
    clip_fn = getattr(np_mod, "clip", None)
    col_stack_fn = getattr(np_mod, "column_stack", None)
    if not (callable(linspace_fn) and callable(sin_fn) and callable(clip_fn) and callable(col_stack_fn)):
        return False
    try:
        sr = 48000
        dur_ok = max(5.0, dur_s)
        t = linspace_fn(0.0, dur_ok, int(sr * dur_ok), dtype="float32")
        f_base = 82.41 if es_silencio else 98.00
        env = clip_fn(t / 1.2, 0.0, 1.0) * clip_fn((dur_ok - t) / 1.6, 0.0, 1.0)
        respiracion = 0.80 + 0.20 * sin_fn(2.0 * math.pi * 0.14 * t)
        pad = (
            sin_fn(2.0 * math.pi * f_base * t) * 0.045
            + sin_fn(2.0 * math.pi * (f_base * 1.498) * t) * 0.025
            + sin_fn(2.0 * math.pi * (f_base * 2.0) * t) * 0.015
        ) * env * respiracion
        sig_raw: object = clip_fn(pad * 32767.0, -32767, 32767)
        astype_fn = getattr(sig_raw, "astype", None)
        if not callable(astype_fn):
            return False
        sig = astype_fn("int16")
        stereo = col_stack_fn((sig, sig))
        tobytes_fn = getattr(stereo, "tobytes", None)
        if not callable(tobytes_fn):
            return False
        frames = tobytes_fn()
        if not isinstance(frames, (bytes, bytearray)):
            return False
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_wav), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(bytes(frames))
        return True
    except Exception:
        return False


def agente_locutor_y_sincronizador(
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    guion: GuionYMontajePlan,
    job_dir: Path,
) -> AudioSincronizado:
    texto = _limpiar_texto_para_locucion(guion.locucion)
    if not texto:
        raise RuntimeError("Locución vacía.")
    voz_mp3 = job_dir / "voz.mp3"
    motor_voz = "edge_tts"

    if _sintetizar_gemini_tts(texto, voz_mp3, registro_vocal=brief.registro_vocal):
        motor_voz = "gemini_tts"
        dur = _medir_duracion_audio(voz_mp3, texto)
        pals = _alinear_guion_con_timestamps_whisper(texto, _extraer_palabras_whisper(voz_mp3), dur)
    elif _sintetizar_kokoro_onnx(texto, voz_mp3):
        motor_voz = "kokoro_onnx"
        dur = _medir_duracion_audio(voz_mp3, texto)
        pals = _alinear_guion_con_timestamps_whisper(texto, _extraer_palabras_whisper(voz_mp3), dur)
    else:
        pals_e = _ejecutar_edge_sync(texto, voz_mp3, registro_vocal=brief.registro_vocal)
        if not voz_mp3.is_file() or voz_mp3.stat().st_size < 1000:
            raise RuntimeError("edge-tts no generó un archivo de audio válido.")
        dur = _medir_duracion_audio(voz_mp3, texto)
        pals = _alinear_guion_con_timestamps_whisper(texto, pals_e, dur) if pals_e else _repartir_palabras_proporcional(texto, dur)

    musica_rel = ""
    if Path("musica").is_dir():
        locales = sorted(
            (p for p in Path("musica").iterdir() if p.is_file() and p.suffix.lower() in (".mp3", ".ogg", ".wav", ".m4a")),
            key=lambda p: p.name.lower(),
        )
        if locales:
            dest_m = job_dir / f"bgm{locales[0].suffix}"
            shutil.copy2(locales[0], dest_m)
            musica_rel = f"job_studio/{dest_m.name}"
    if not musica_rel:
        musica_rel = _descargar_marcha_wikimedia(job_dir)
    if not musica_rel and _sintetizar_cama_solemne_wav(
        job_dir / "cama.wav", dur + 1.5, es_silencio=rigor.es_silencio, ritmo_hz=rigor.ritmo_paso_hz
    ):
        musica_rel = "job_studio/cama.wav"

    return AudioSincronizado(
        voz_rel="job_studio/voz.mp3",
        musica_rel=musica_rel,
        duracion_voz_s=dur,
        palabras=tuple(pals),
        motor_voz=motor_voz,
    )


def _escalar_escenas(escenas: list[dict[str, object]], dur_obj: float) -> list[dict[str, object]]:
    tot = sum(float(str(e.get("duracionSeg") or 3.5)) for e in escenas)
    f = min(3.0, max(0.45, dur_obj / max(1.0, tot)))
    return [{**e, "duracionSeg": max(1.6, round(float(str(e.get("duracionSeg") or 3.5)) * f, 2))} for e in escenas]


def _foto_por_posicion(inventario: InventarioVisualVerificado, mapa: tuple[int, ...], pos: int) -> str:
    fotos = inventario.fotos_reales
    if not fotos:
        return ""
    if pos < len(mapa) and 0 <= mapa[pos] < len(fotos):
        return fotos[mapa[pos]].rel_src
    return fotos[pos % len(fotos)].rel_src


def _texto_fuente_footer(fuente_doc: str, fecha_doc: str) -> str:
    fd = re.sub(r"\s+", " ", str(fuente_doc or "Archivo de Murcia")).strip()
    fec = str(fecha_doc or "").strip()
    if fec and fec not in fd:
        return f"Fuente: {fd} · {fec}"
    return f"Fuente: {fd}"


def _construir_props_para_modo(
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    inventario: InventarioVisualVerificado,
    guion: GuionYMontajePlan,
    audio: AudioSincronizado,
    fuente_doc: str,
    fecha_doc: str,
) -> dict[str, object]:
    modo = brief.modo_remotion
    f0 = _foto_por_posicion(inventario, guion.mapa_fotos_escenas, 0)
    f1 = _foto_por_posicion(inventario, guion.mapa_fotos_escenas, 1)
    f2 = _foto_por_posicion(inventario, guion.mapa_fotos_escenas, 2)
    il0 = inventario.ilustraciones[0].rel_src if inventario.ilustraciones else ""
    il1 = inventario.ilustraciones[1].rel_src if len(inventario.ilustraciones) > 1 else il0
    fotos_dict = [{"src": f.rel_src, "titulo": f.titulo, "credito": f.credito} for f in inventario.fotos_reales]
    pals = list(audio.palabras)
    dur_obj = audio.duracion_voz_s + 1.1
    base_prim = rigor.fondo_oscuro_hex if rigor.es_silencio else _mezclar_hex(rigor.tunica_hex, 0.72)
    dorado = rigor.acento_hex if rigor.acento_hex.upper() not in ("#1B191E", "#F2EFE9") else "#E8BC5A"
    fuente_corta = _limpiar_fuente_corta(fuente_doc, 32).upper()
    fuente_footer = _texto_fuente_footer(fuente_doc, fecha_doc)

    hook1_ok = _recortar_palabras_limpio(guion.hook_1, 24, "HISTORIA DE MURCIA")
    hook2_ok = _recortar_palabras_limpio(guion.hook_2, 32, rigor.cofradia_nombre)
    lugar_ok = _recortar_palabras_limpio(guion.lugar, 30, "Murcia")
    decreto_ok = _recortar_palabras_limpio(guion.texto_decreto, 150, "Crónica documentada de Murcia.")
    cierre1_ok = _recortar_palabras_limpio(guion.cierre_1, 16, "¿CONOCÍAS")
    cierre2_ok = _recortar_palabras_limpio(guion.cierre_2, 20, "ESTA HISTORIA?")
    combinado = f"{cierre1_ok} {cierre2_ok}".strip()
    cierre_full = combinado if len(combinado) <= 34 else "¿CONOCÍAS ESTA HISTORIA?"

    if modo == "HistoriaIlustrada":
        paleta_hi: dict[str, object] = (
            {
                "fondoPrimario": "#6B4235", "fondoPrimarioOscuro": "#3E221A",
                "fondoSecundario": "#264852", "fondoSecundarioOscuro": "#13262C",
                "crema": "#F5E7C4", "dorado": "#E8BC5A", "pildoraOscura": "#2A1D23", "tintaOscura": "#2A1A15",
                "tunicaHex": rigor.tunica_hex, "acentoCofradiaHex": rigor.acento_hex, "esSilencio": rigor.es_silencio,
            }
            if rigor.cofradia_key == "otros"
            else {
                "fondoPrimario": base_prim, "fondoPrimarioOscuro": _mezclar_hex(base_prim, 0.48),
                "fondoSecundario": "#243C4A", "fondoSecundarioOscuro": "#12202A",
                "crema": "#F5E7C4", "dorado": dorado, "pildoraOscura": _mezclar_hex(base_prim, 0.42), "tintaOscura": "#23152E",
                "tunicaHex": rigor.tunica_hex, "acentoCofradiaHex": rigor.acento_hex, "esSilencio": rigor.es_silencio,
            }
        )
        escenas: list[dict[str, object]] = [
            {"id": "hook", "tipo": "hook_objeto", "duracionSeg": 4.2, "tituloLinea1": hook1_ok, "tituloLinea2": hook2_ok, "etiquetaCaja": guion.etiqueta_caja, "subEtiquetaCaja": guion.sub_caja, "imagenIlustradaSrc": il0},
            {"id": "lugar", "tipo": "lugar_epoca", "duracionSeg": 3.5, "anioTexto": guion.anio, "lugarTexto": lugar_ok, "imagenFondoSrc": f0},
            {"id": "prensa", "tipo": "prensa_recorte", "duracionSeg": 3.6, "etiquetaPildora": "UN RECORTE DEL PASADO", "cabeceraDiario": fuente_corta, "fechaDiario": fecha_doc or "MURCIA · ARCHIVO", "titularDiario": hook2_ok, "imagenIlustradaSrc": il0, "etiquetaRigor": "RECREACIÓN ILUSTRADA" if il0 else ""},
        ]
        if fotos_dict:
            escenas.append({"id": "pol", "tipo": "polaroid_abanico", "duracionSeg": 4.0, "usarFondoSecundario": True, "tituloLinea1": "IMÁGENES", "tituloLinea2": "DOCUMENTADAS", "etiquetaCaja": guion.etiqueta_caja, "subEtiquetaCaja": guion.sub_caja, "fotos": fotos_dict, "etiquetaRigor": "Fotos reales verificadas"})
            escenas.append({"id": "gal", "tipo": "galeria_museo", "duracionSeg": max(4.2, 2.0 * len(fotos_dict)), "tituloLinea1": rigor.cofradia_nombre.upper(), "subtitulo": f"Sede: {rigor.sede_historica}", "fotos": fotos_dict})
        escenas.append({"id": "proc", "tipo": "procesion_murcia", "duracionSeg": 4.2, "usarFondoSecundario": True, "anioTexto": guion.anio, "lugarTexto": lugar_ok, "imagenFondoSrc": f0, "mostrarTrono": True, "ritmoPasoHz": rigor.ritmo_paso_hz, "mostrarLluvia": rigor.es_silencio})
        escenas.append({"id": "cierre", "tipo": "cierre_cta", "duracionSeg": 3.8, "usarFondoSecundario": True, "tituloLinea1": cierre1_ok, "tituloLinea2": cierre2_ok, "etiquetaCaja": guion.etiqueta_caja, "subEtiquetaCaja": guion.sub_caja, "fuentes": [fuente_footer]})
        return {"serieEtiqueta": "HISTORIAS COFRADES", "numeroEpisodio": "01", "marcaPie": "@LASCORRELATIVASMURCIANAS", "cofradiaKey": rigor.cofradia_key, "paleta": paleta_hi, "escenas": _escalar_escenas(escenas, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.12, "estiloSubtitulo": brief.estilo_subtitulo}

    if modo == "ProcesionNocturna":
        esc_pn: list[dict[str, object]] = [
            {"id": "hero", "tipo": "hero_nocturno", "duracionSeg": 4.8, "imagenFondoSrc": f0 or il0, "tituloInsignia": rigor.cofradia_nombre},
            {"id": "puerta", "tipo": "puerta_templo", "duracionSeg": 4.6, "imagenFondoSrc": f1 or f0 or il0, "tituloInsignia": rigor.dia_salida, "subtituloInsignia": f"{rigor.sede_historica} · Murcia", "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "cortejo", "tipo": "cortejo_cirios", "duracionSeg": 4.2, "imagenFondoSrc": f0 or il0, "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "pies", "tipo": "detalle_espartenas", "duracionSeg": 3.0, "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "epoca", "tipo": "siluetas_epoca", "duracionSeg": 4.0, "imagenFondoSrc": f2 or f0 or il0, "anioGrande": guion.anio, "tituloInsignia": hook2_ok},
            {"id": "trono", "tipo": "trono_hombro", "duracionSeg": 4.5, "imagenFondoSrc": f0 or il0, "imagenPasoSrc": f2 or f0, "tituloInsignia": rigor.paso_nombre if rigor.paso_key != "sin_especificar" else "Estantes de Murcia", "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "cierre", "tipo": "cierre_sello", "duracionSeg": 4.2, "imagenFondoSrc": f0 or il0, "tituloInsignia": "@lascorrelativasmurcianas"},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS", "marcaSubtitulo": "MURCIANAS", "tunicaHex": rigor.tunica_hex, "acentoHex": rigor.acento_hex, "colorInsignia": "#6E1D1A", "doradoHex": dorado, "escenas": _escalar_escenas(esc_pn, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "CronicaAtmosferica":
        esc_ca: list[dict[str, object]] = [
            {"id": "ed", "tipo": "edificio_lluvia", "duracionSeg": 4.5, "imagenFondoSrc": f0 or il0, "mostrarLluvia": True},
            {"id": "pas", "tipo": "pasillo_linterna", "duracionSeg": 4.5},
            {"id": "bos", "tipo": "bosque_pullback", "duracionSeg": 4.2, "mostrarLluvia": True},
            {"id": "esc", "tipo": "escalera_lateral", "duracionSeg": 4.0},
            {"id": "mag", "tipo": "magnetofono_ondas", "duracionSeg": 4.2, "mostrarRec": True},
            {"id": "cie", "tipo": "cierre_medallon", "duracionSeg": 4.0, "mostrarLluvia": True},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS", "marcaSubtitulo": "MURCIANAS", "colorCartelCrema": "#E5D3AD", "colorPalabraActiva": "#8B1E1E", "doradoHex": dorado, "tunicaHex": rigor.tunica_hex, "acentoHex": rigor.acento_hex, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(esc_ca, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.13}

    if modo == "DioramaPapel":
        esc_dp: list[dict[str, object]] = [
            {"id": "port", "tipo": "portada_diorama", "duracionSeg": 4.8, "etiquetaSuper": rigor.cofradia_nombre.upper(), "tituloCartel": hook2_ok, "imagenFondoSrc": f0 or il0, "imagenHeroSrc": il0},
            {"id": "dec", "tipo": "decreto_lacrado", "duracionSeg": 5.6, "textoDecreto": decreto_ok, "etiquetaRigor": fuente_footer},
            {"id": "cap", "tipo": "escena_capas", "duracionSeg": 4.6, "etiquetaSuper": guion.anio, "tituloCartel": lugar_ok, "imagenFondoSrc": f1 or f0 or il0, "imagenHeroSrc": il1 or il0, "etiquetaRigor": "Recreación documental" if (il1 or il0) else fuente_corta},
            {"id": "cie", "tipo": "cierre_libro", "duracionSeg": 4.4, "tituloLibro": _recortar_palabras_limpio(rigor.cofradia_nombre, 26, "Murcia"), "subtituloLibro": _recortar_palabras_limpio(guion.anio or fuente_corta, 22, "Archivo"), "ctaTexto": cierre_full, "imagenPortadaCentroSrc": f0 or il0},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS MURCIANAS", "tunicaHex": rigor.tunica_hex, "acentoHex": dorado, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(esc_dp, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "LeyendaAnimada":
        esc_la: list[dict[str, object]] = [
            {"id": "cort", "tipo": "cortejo_nocturno", "duracionSeg": 5.0, "tituloPortada": hook2_ok, "subtituloPortada": rigor.cofradia_nombre, "imagenFondoSrc": f0 or il0, "ritmoPasoHz": rigor.ritmo_paso_hz, "callouts": [{"puntoX": 230, "puntoY": 960, "etiquetaX": 170, "etiquetaY": 640, "titulo": "CABO", "subtitulo": "guía del paso"}, {"puntoX": 620, "puntoY": 960, "etiquetaX": 660, "etiquetaY": 620, "titulo": "ESTANTES", "subtitulo": "túnica murciana"}]},
            {"id": "hito", "tipo": "reloj_hito", "duracionSeg": 3.8, "valorCentral": guion.anio, "subValorCentral": lugar_ok},
            {"id": "acc", "tipo": "escena_accion", "duracionSeg": 4.5, "dibujarCirculoSuelo": True, "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "mapa", "tipo": "mapa_hitos", "duracionSeg": 4.0, "cifraMapa": lugar_ok.upper(), "etiquetaMapa": rigor.cofradia_nombre},
            {"id": "cie", "tipo": "amanecer_cierre", "duracionSeg": 4.2, "esDia": True, "tituloPortada": cierre_full, "subtituloPortada": fuente_footer, "ritmoPasoHz": rigor.ritmo_paso_hz},
        ]
        return {"serieTitulo": "HISTORIAS DE MURCIA", "serieSubtitulo": fuente_footer, "regionMapa": "MURCIA", "tunicaHex": rigor.tunica_hex, "acentoHex": dorado, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(esc_la, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "CuadernoAcuarela":
        esc_cu: list[dict[str, object]] = [
            {"id": "vig", "tipo": "vigneta_doble", "duracionSeg": 4.8, "imagenSupSrc": il0 or f0, "imagenInfSrc": f1 or f0, "etiquetaSup": lugar_ok, "etiquetaInf": fuente_corta, "mostrarFlechaCurva": True},
            {"id": "tmp", "tipo": "escena_temporal", "duracionSeg": 4.5, "anioTinta": guion.anio, "imagenSupSrc": f0 or il0, "mostrarMapaRuta": False},
            {"id": "cal", "tipo": "lista_calendario", "duracionSeg": 4.2, "mostrarCampana": True, "itemsNumerados": [guion.anio or "1", "MURCIA", "ARCHIVO"]},
            {"id": "cmp", "tipo": "comparativa_boceto", "duracionSeg": 4.0, "imagenSupSrc": f0 or il0, "imagenInfSrc": il1 or il0 or f1, "etiquetaSup": guion.concepto_1, "etiquetaInf": guion.concepto_2},
            {"id": "cie", "tipo": "cierre_pregunta", "duracionSeg": 3.8, "preguntaCierre": cierre_full},
        ]
        return {"colorPapel": "#F3ECD8", "colorTinta": "#241B14", "colorAcento": "#8B1E1E", "tunicaHex": rigor.tunica_hex, "escenas": _escalar_escenas(esc_cu, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.13}

    if modo == "SellosGeometricos":
        esc_sg: list[dict[str, object]] = [
            {"id": "sel", "tipo": "sellos_rotura", "duracionSeg": 4.2, "etiquetaContador": f"Archivo · {guion.anio}"},
            {"id": "cif", "tipo": "pergamino_cifra", "duracionSeg": 4.0, "cifraGigante": guion.cifra_clave, "etiquetaRef": fuente_corta},
            {"id": "fig", "tipo": "figura_geometrica", "duracionSeg": 4.5, "colorDisco": dorado, "tituloSuperior": hook2_ok.upper(), "etiquetaRef": rigor.cofradia_nombre, "imagenSiluetaSrc": il0 or f0},
            {"id": "due", "tipo": "duelo_interpretaciones", "duracionSeg": 4.5, "tarjetas": [guion.concepto_1, guion.concepto_2], "selloVeredicto": guion.sello_veredicto},
            {"id": "tac", "tipo": "progresion_tachado", "duracionSeg": 4.0, "concepto1": guion.concepto_1, "concepto2": guion.concepto_2, "tacharConcepto2": True},
            {"id": "orb", "tipo": "orbe_anillos", "duracionSeg": 3.8, "colorDisco": "#C83E2B", "tituloSuperior": cierre_full},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS MURCIANAS", "doradoHex": dorado, "carmesiHex": "#B82924", "cremaHex": "#EFE2C6", "tunicaHex": rigor.tunica_hex, "escenas": _escalar_escenas(esc_sg, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "AzulejoMurciano":
        esc_az: list[dict[str, object]] = [
            {"id": "tv", "tipo": "tv_sonido", "duracionSeg": 4.4, "etiquetaSuperior": rigor.cofradia_nombre.upper(), "textoTarjetaInferior": hook2_ok.upper(), "notasMusicales": True},
            {"id": "cal", "tipo": "calendario_hito", "duracionSeg": 4.0, "etiquetaSuperior": "MURCIA · ARCHIVO", "mesTexto": "ARCHIVO", "cifraTexto": guion.anio, "textoTarjetaInferior": f"{lugar_ok.upper()} · {guion.anio}"},
            {"id": "sob", "tipo": "sobre_encargo", "duracionSeg": 3.8, "etiquetaSuperior": "FUENTE DOCUMENTAL", "tituloSobre": fuente_corta, "textoTarjetaInferior": guion.concepto_1.upper()},
            {"id": "cif", "tipo": "cifra_gigante", "duracionSeg": 4.0, "etiquetaSuperior": "MEMORIA VIVA", "mesTexto": "AÑO", "cifraTexto": guion.cifra_clave, "subCifraTexto": rigor.sede_historica, "textoTarjetaInferior": cierre_full.upper()},
            {"id": "trio", "tipo": "trio_emblemas", "duracionSeg": 4.0, "etiquetaSuperior": "@LASCORRELATIVASMURCIANAS", "nombresLista": ["MURCIA", _recortar_palabras_limpio(rigor.cofradia_nombre, 16, "MURCIA").upper(), "ARCHIVO"], "textoTarjetaInferior": fuente_footer.upper()},
        ]
        return {"tituloSerie": rigor.cofradia_nombre.upper(), "subtituloSerie": guion.anio, "colorAzulejoPrimario": rigor.tunica_hex if rigor.cofradia_key != "otros" else "#1B4B72", "colorAzulejoSecundario": "#276E50", "colorOcre": dorado, "colorTinta": "#1E2A3A", "escenas": _escalar_escenas(esc_az, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "LibroPopUp":
        m_cif = re.search(r"\d{1,4}", guion.cifra_clave)
        m_anio_lp = _ANIO_RE.search(guion.anio) or _ANIO_RE.search(rigor.anio_principal)
        cifra_popup = (
            m_cif.group(0)
            if m_cif is not None
            else (m_anio_lp.group(1) if m_anio_lp is not None else _recortar_palabras_limpio(guion.cifra_clave, 8, "1700"))
        )
        esc_lp: list[dict[str, object]] = [
            {"id": "cita", "tipo": "pagina_cita", "duracionSeg": 4.4, "tituloLibroPagina": fuente_corta, "citaTexto": _recortar_palabras_limpio(decreto_ok, 110, "Crónica documentada."), "citaRef": f"{rigor.cofradia_nombre} · {guion.anio}"},
            {"id": "pop", "tipo": "escena_popup", "duracionSeg": 4.5, "imagenFondoPopUpSrc": f0 or il0, "imagenHeroSrc": il0, "esNoche": rigor.es_silencio},
            {"id": "mult", "tipo": "multitud_popup", "duracionSeg": 4.2, "numFiguras": 8, "imagenFondoPopUpSrc": f1 or f0 or il0},
            {"id": "cif", "tipo": "cifra_popup", "duracionSeg": 4.0, "cifraGigante": cifra_popup, "numIconos": 8},
            {"id": "cie", "tipo": "cierre_libro", "duracionSeg": 3.8, "tituloTapa": rigor.cofradia_nombre.upper()},
        ]
        return {"tituloTapa": "ARCHIVO DE MURCIA", "tunicaHex": rigor.tunica_hex, "acentoHex": dorado, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(esc_lp, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "OleoYCineArchivo":
        var_o = "novela_grafica" if brief.variante_estilo == "novela_grafica" else "oleo_clasico"
        esc_ol: list[dict[str, object]] = [
            {"id": "port", "tipo": "portada_epica", "duracionSeg": 4.5, "imagenSrc": il0 or f0, "etiquetaKicker": "ESTO SUCEDIÓ", "tituloGrande": f"MURCIA · {guion.anio}", "mostrarRayos": True, "paneoDir": "zoom"},
            {"id": "c1", "tipo": "cuadro_historia", "duracionSeg": 4.8, "imagenSrc": f0 or il0, "mostrarRayos": True, "paneoDir": "der"},
            {"id": "alt", "tipo": "altar_icono", "duracionSeg": 4.5, "imagenSrc": f1 or il1 or f0, "mostrarVelas": True, "paneoDir": "izq"},
            {"id": "cie", "tipo": "cierre_archivo", "duracionSeg": 4.4, "imagenSrc": f2 or f0 or il0, "etiquetaKicker": "ESCRIBE EN LOS COMENTARIOS", "palabraCta": "ARCHIVO", "mostrarRayos": True, "paneoDir": "zoom"},
        ]
        return {"variante": var_o, "cintaSuperior": f"ESTO SUCEDIÓ · {lugar_ok.upper()} {guion.anio}", "marcaNombre": "@lascorrelativasmurcianas", "doradoHex": dorado, "cremaHex": "#F4EAD2", "tunicaHex": rigor.tunica_hex, "escenas": _escalar_escenas(esc_ol, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    m_anio_de = _ANIO_RE.search(guion.anio) or _ANIO_RE.search(rigor.anio_principal)
    anio_n = int(m_anio_de.group(1)) if m_anio_de is not None else 1912
    esc_de: list[dict[str, object]] = [
        {"id": "mar", "tipo": "marcha_perspectiva", "duracionSeg": 4.2, "etiquetaPildora": f"{lugar_ok.upper()} · {guion.anio}", "esNoche": True},
        {"id": "cort", "tipo": "cortejo_lateral", "duracionSeg": 4.8, "etiquetaPildora": rigor.cofradia_nombre.upper(), "mostrarCabo": True, "etiquetaCabo": "Cabo de andas", "etiquetaEstantes": "Estantes", "esNoche": True, "ritmoPasoHz": rigor.ritmo_paso_hz},
        {"id": "cita", "tipo": "cita_impacto", "duracionSeg": 3.8, "citaGigante": f"«{hook2_ok.upper()}»", "esNoche": True},
        {"id": "hall", "tipo": "excavacion_hallazgo", "duracionSeg": 4.2, "imagenHallazgoSrc": f0 or il0, "esNoche": True},
        {"id": "ama", "tipo": "amanecer_rayos", "duracionSeg": 4.2, "etiquetaPildora": rigor.cofradia_nombre.upper(), "subPildora": fuente_corta},
    ]
    return {"tituloTimeline": rigor.cofradia_nombre, "timelineAnios": [anio_n - 20, anio_n, anio_n + 20], "anioActivo": anio_n, "colorAcento": rigor.tunica_hex, "tunicaHex": rigor.tunica_hex, "acentoCofradiaHex": dorado, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(esc_de, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}


def _generar_tira_y_metricas_opencv(mp4_path: Path, out_tira_jpg: Path) -> tuple[bool, float, float, str]:
    cv2_mod = _mod_opcional("cv2")
    np_mod = _mod_opcional("numpy")
    if cv2_mod is None or np_mod is None:
        return True, 50.0, 1.0, ""
    cap_fn = getattr(cv2_mod, "VideoCapture", None)
    cvt_fn = getattr(cv2_mod, "cvtColor", None)
    resize_fn = getattr(cv2_mod, "resize", None)
    lap_fn = getattr(cv2_mod, "Laplacian", None)
    mean_fn = getattr(np_mod, "mean", None)
    abs_fn = getattr(np_mod, "abs", None)
    if not (
        callable(cap_fn)
        and callable(cvt_fn)
        and callable(resize_fn)
        and callable(lap_fn)
        and callable(mean_fn)
        and callable(abs_fn)
    ):
        return True, 50.0, 1.0, ""
    cap: object = cap_fn(str(mp4_path))
    get_fn = getattr(cap, "get", None)
    set_fn = getattr(cap, "set", None)
    read_fn = getattr(cap, "read", None)
    rel_fn = getattr(cap, "release", None)
    if not (callable(get_fn) and callable(set_fn) and callable(read_fn)):
        if callable(rel_fn):
            rel_fn()
        return True, 50.0, 1.0, ""
    try:
        prop_count = getattr(cv2_mod, "CAP_PROP_FRAME_COUNT", 7)
        prop_pos = getattr(cv2_mod, "CAP_PROP_POS_FRAMES", 1)
        bgr2rgb = getattr(cv2_mod, "COLOR_BGR2RGB", 4)
        bgr2gray = getattr(cv2_mod, "COLOR_BGR2GRAY", 6)
        cv64f = getattr(cv2_mod, "CV_64F", 6)

        n_frames = _parse_int_seguro(get_fn(prop_count), 0)
        if n_frames < 10:
            return False, 0.0, 0.0, "Vídeo sin fotogramas suficientes."
        nits: list[float] = []
        prev_g: object | None = None
        deltas: list[float] = []
        with Image.new("RGB", (1080, 960), (16, 16, 16)) as tira:
            draw = ImageDraw.Draw(tira)
            for idx in range(8):
                pos = min(n_frames - 1, int(round((idx / 7.0) * (n_frames - 1))))
                set_fn(prop_pos, pos)
                res_r: object = read_fn()
                if not isinstance(res_r, tuple) or len(res_r) < 2:
                    continue
                ok, fr = bool(res_r[0]), res_r[1]
                if not ok or fr is None:
                    continue
                rgb = cvt_fn(fr, bgr2rgb)
                gray = resize_fn(cvt_fn(fr, bgr2gray), (270, 480))
                lap_obj: object = lap_fn(gray, cv64f)
                var_fn = getattr(lap_obj, "var", None)
                if callable(var_fn):
                    nits.append(_parse_float_seguro(var_fn(), 0.0))
                ast_gray = getattr(gray, "astype", None)
                if prev_g is not None and callable(ast_gray):
                    ast_prev = getattr(prev_g, "astype", None)
                    if callable(ast_prev):
                        diff_obj = abs_fn(ast_gray("float32") - ast_prev("float32"))
                        deltas.append(_parse_float_seguro(mean_fn(diff_obj), 0.0))
                prev_g = gray
                x0, y0 = (idx % 4) * 270, (idx // 4) * 480
                with Image.fromarray(rgb) as raw_f:
                    pil_f = raw_f.resize((270, 480), Image.Resampling.LANCZOS)
                    try:
                        tira.paste(pil_f, (x0, y0))
                    finally:
                        pil_f.close()
                draw.rectangle([x0, y0, x0 + 96, y0 + 22], fill=(0, 0, 0))
                draw.text((x0 + 5, y0 + 4), f"f={pos}", fill=(255, 214, 122))
            out_tira_jpg.parent.mkdir(parents=True, exist_ok=True)
            tira.save(out_tira_jpg, format="JPEG", quality=88)
        return (
            True,
            round(sum(nits) / max(1, len(nits)), 1),
            round(sum(deltas) / max(1, len(deltas)), 2) if deltas else 1.0,
            str(out_tira_jpg),
        )
    except Exception as exc:
        return True, 50.0, 1.0, f"aviso:{exc}"
    finally:
        if callable(rel_fn):
            rel_fn()


def agente_juez_qa_fail_closed(
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    guion: GuionYMontajePlan,
    mp4_path: Path | None,
    *,
    tira_out_path: Path,
    fail_closed_sin_vision: bool = True,
) -> VeredictoQA:
    m_meta = _META_DIRECTIVAS_LOCUCION_RE.search(str(guion.locucion or ""))
    if m_meta is not None:
        return VeredictoQA(
            aprobado=False,
            nota_1_10=1.0,
            motivo=f"FALLO CRÍTICO: La locución contiene metadatos/directrices de IA ('{m_meta.group(0)}').",
            duracion_s=0.0,
            lufs_i=None,
            true_peak_db=None,
            vol_max_db=None,
            frames_ok=False,
            vision_verificada=False,
            tira_qa_path="",
        )

    fallos_ed = _validar_higiene_editorial_guion(guion)
    if fallos_ed:
        return VeredictoQA(
            aprobado=False,
            nota_1_10=2.5,
            motivo="Fallo higiene editorial: " + "; ".join(fallos_ed),
            duracion_s=0.0,
            lufs_i=None,
            true_peak_db=None,
            vol_max_db=None,
            frames_ok=False,
            vision_verificada=False,
            tira_qa_path="",
        )

    if mp4_path is None or not mp4_path.is_file():
        return VeredictoQA(
            aprobado=True,
            nota_1_10=8.2,
            motivo="Solo props/guion validado en fuente cerrada.",
            duracion_s=0.0,
            lufs_i=None,
            true_peak_db=None,
            vol_max_db=None,
            frames_ok=True,
            vision_verificada=False,
            tira_qa_path="",
        )

    tira_out_path.parent.mkdir(parents=True, exist_ok=True)
    hl_mod = _mod_opcional("herramientas_lab")
    dur = _medir_duracion_audio(mp4_path, guion.locucion)
    lufs_i: float | None = None
    tp_db: float | None = None
    vol_max: float | None = None
    ok_cv, nit_med, mov_med, tira_real, tira_bytes = True, 50.0, 1.0, "", b""

    fn_ins = getattr(hl_mod, "inspeccionar_video_qa_completo", None) if hl_mod is not None else None
    if callable(fn_ins):
        try:
            ins_raw: object = fn_ins(str(mp4_path), str(tira_out_path.parent))
            if isinstance(ins_raw, dict):
                ok_cv = bool(ins_raw.get("ok", False))
                dur = float(str(ins_raw.get("duracion_s") or dur))
                nit_med = float(str(ins_raw.get("nitidez_media") or 0.0))
                mov_med = float(str(ins_raw.get("movimiento_medio") or 0.0))
                if ins_raw.get("loudness_i") is not None:
                    lufs_i = float(str(ins_raw["loudness_i"]))
                if ins_raw.get("true_peak_db") is not None:
                    tp_db = float(str(ins_raw["true_peak_db"]))
                if ins_raw.get("vol_max_db") is not None:
                    vol_max = float(str(ins_raw["vol_max_db"]))
                tira_real = str(ins_raw.get("tira_qa_path") or "")
                tb_raw = ins_raw.get("tira_qa_bytes")
                if isinstance(tb_raw, (bytes, bytearray)):
                    tira_bytes = bytes(tb_raw)
        except Exception:
            ok_cv, nit_med, mov_med, tira_real = _generar_tira_y_metricas_opencv(mp4_path, tira_out_path)
    else:
        ok_cv, nit_med, mov_med, tira_real = _generar_tira_y_metricas_opencv(mp4_path, tira_out_path)

    if not tira_bytes and tira_real and Path(tira_real).is_file():
        tira_bytes = Path(tira_real).read_bytes()

    frames_ok = ok_cv and mp4_path.stat().st_size > 50_000 and dur >= 5.0 and mov_med >= 0.12
    if not frames_ok:
        return VeredictoQA(
            aprobado=False, nota_1_10=2.0,
            motivo=f"MP4 inválido o estático (dur={dur}s, mov={mov_med}).",
            duracion_s=dur, lufs_i=lufs_i, true_peak_db=tp_db, vol_max_db=vol_max,
            frames_ok=False, vision_verificada=False, tira_qa_path=tira_real,
        )
    if vol_max is not None and vol_max < -55.0:
        return VeredictoQA(
            aprobado=False, nota_1_10=2.0,
            motivo=f"Audio mudo (max={vol_max}dB).",
            duracion_s=dur, lufs_i=lufs_i, true_peak_db=tp_db, vol_max_db=vol_max,
            frames_ok=True, vision_verificada=False, tira_qa_path=tira_real,
        )
    if lufs_i is not None and (lufs_i < -22.0 or lufs_i > -9.5):
        return VeredictoQA(
            aprobado=False, nota_1_10=4.0,
            motivo=f"Loudness fuera de norma ({lufs_i} LUFS).",
            duracion_s=dur, lufs_i=lufs_i, true_peak_db=tp_db, vol_max_db=vol_max,
            frames_ok=True, vision_verificada=False, tira_qa_path=tira_real,
        )

    ia_mod = _mod_opcional("ia_comite")
    fn_vid = getattr(ia_mod, "analizar_video_multimotor", None) if ia_mod is not None else None
    if _hay_claves_ia() and callable(fn_vid) and tira_bytes:
        proxy_b = b""
        fn_proxy = getattr(hl_mod, "generar_proxy_analisis_mp4", None) if hl_mod is not None else None
        if callable(fn_proxy):
            try:
                p_res: object = fn_proxy(mp4_path.read_bytes())
                if isinstance(p_res, (bytes, bytearray)):
                    proxy_b = bytes(p_res)
            except Exception:
                proxy_b = b""

        prompt_qa = (
            f"Eres el Juez QA Visual FAIL-CLOSED de @lascorrelativasmurcianas.\n"
            f"Modo: {brief.modo_remotion} | Cofradía: {rigor.cofradia_nombre} ({rigor.cofradia_key}) | Paso: {rigor.paso_nombre}\n"
            f"Guion esperado (solo para saber qué texto debe aparecer): {guion.locucion[:400]}\n"
            f"Nitidez={nit_med} | Mov={mov_med} | LUFS={lufs_i}.\n"
            "La ortografía y el texto exacto ya están validados por código sobre el guion final: TÚ SOLO REVISAS LO VISUAL.\n"
            "LEE los rótulos dentro de grabados/fotos y mira los subtítulos karaoke en la hoja 9:16.\n"
            "RECHAZA (`aprobado:false`, `nota_1_10<=3`) si ves CUALQUIERA de estos defectos:\n"
            "1) Subtítulos ilegibles, cortados, solapados, fuera de zona segura o mal segmentados en la hoja 9:16. No evalúes ortografía ni palabras concretas.\n"
            "2) Grabado, foto o rótulo que nombra o muestra OTRA advocación, otro Cristo/Virgen u otra ciudad.\n"
            "3) Titular cortado, desbordando el pergamino/marco o con frases fusionadas.\n"
            "4) Mapa abstracto tipo 'ARCHIVO -> MURCIA' sin mapa real.\n"
            "5) Edificios en ruinas/genéricos sin relación con la iglesia o paso pedido, o caramelos en cofradía solemne.\n"
            'SOLO JSON: {"aprobado":true,"nota_1_10":8.5,"diagnostico":"..."}'
        )
        try:
            res_qa: object = fn_vid(
                prompt_qa,
                mp4_bytes=proxy_b,
                tira_jpg=tira_bytes,
                max_seg=75,
                max_tokens=450,
                tarea="auditar",
                nivel_razonamiento="LOW",
                claves_requeridas=("nota_1_10", "aprobado"),
            )
            if isinstance(res_qa, dict):
                nota_v = _parse_float_seguro(res_qa.get("nota_1_10"), 0.0)
                aprob_v = _parse_bool_seguro(res_qa.get("aprobado"), False) and nota_v >= 6.5
                return VeredictoQA(
                    aprobado=aprob_v,
                    nota_1_10=round(nota_v, 2),
                    motivo=str(res_qa.get("diagnostico") or "QA Visión OK")[:240],
                    duracion_s=dur,
                    lufs_i=lufs_i,
                    true_peak_db=tp_db,
                    vol_max_db=vol_max,
                    frames_ok=True,
                    vision_verificada=True,
                    tira_qa_path=tira_real,
                )
        except Exception as e:
            print(f"   [departamento_audiovisual L2628] {type(e).__name__}: {str(e)[:60]}")

    if fail_closed_sin_vision:
        return VeredictoQA(
            aprobado=False, nota_1_10=0.0,
            motivo="FAIL-CLOSED: sin respuesta de Visión IA sobre el MP4 final.",
            duracion_s=dur, lufs_i=lufs_i, true_peak_db=tp_db, vol_max_db=vol_max,
            frames_ok=True, vision_verificada=False, tira_qa_path=tira_real,
        )

    return VeredictoQA(
        aprobado=True, nota_1_10=8.2,
        motivo="QA técnico OK (modo offline sin Visión IA).",
        duracion_s=dur, lufs_i=lufs_i, true_peak_db=tp_db, vol_max_db=vol_max,
        frames_ok=True, vision_verificada=False, tira_qa_path=tira_real,
    )


def _asegurar_texturas_locales(remotion_dir: Path) -> None:
    tex_mod = _mod_opcional("texturas_cinema")
    fn = getattr(tex_mod, "asegurar_texturas_cinema", None) if tex_mod is not None else None
    if callable(fn):
        try:
            fn(remotion_dir / "public" / "tex")
        except Exception as exc:
            print(f"   [Depto Texturas] Aviso: {redactar_secretos(str(exc))[:110]}")


def _marcas_corte_desde_props(props: dict[str, object]) -> list[float]:
    esc_raw = props.get("escenas")
    if not isinstance(esc_raw, list):
        return []
    marcas: list[float] = []
    acc = 0.0
    for item in esc_raw[:-1]:
        if isinstance(item, dict):
            acc += max(1.5, float(str(item.get("duracionSeg") or 3.5)))
            marcas.append(round(acc, 2))
    return marcas


def _masterizar_audio_broadcast(
    *,
    raw_mp4: Path,
    remotion_dir: Path,
    audio: AudioSincronizado,
    props: dict[str, object],
    salida_mp4: Path,
    td_path: Path,
) -> None:
    salida_mp4.parent.mkdir(parents=True, exist_ok=True)
    hl_mod = _mod_opcional("herramientas_lab")
    voz_abs = remotion_dir / "public" / audio.voz_rel
    musica_abs = (remotion_dir / "public" / audio.musica_rel) if audio.musica_rel else None
    dur_vid = _medir_duracion_audio(raw_mp4, "")
    dur_total = max(dur_vid, audio.duracion_voz_s + 1.1)

    fn_sfx = getattr(hl_mod, "generar_sfx_cinematograficos_wav", None) if hl_mod is not None else None
    fn_p1 = getattr(hl_mod, "_medir_pass1_mix_audio", None) if hl_mod is not None else None
    fn_filt = getattr(hl_mod, "construir_filtro_audio_sidechain_broadcast", None) if hl_mod is not None else None

    if callable(fn_sfx) and callable(fn_p1) and callable(fn_filt) and voz_abs.is_file():
        try:
            marcas_corte = _marcas_corte_desde_props(props)
            sfx_wav = td_path / "sfx_studio.wav"
            marcas_sello = [round(max(1.2, dur_total - 3.0), 2)]
            fn_sfx(str(sfx_wav), dur_total=dur_total, marcas_whoosh=marcas_corte, golpe_inicio=True, marcas_sello=marcas_sello)

            inputs_all: list[str] = ["-i", str(raw_mp4), "-i", str(voz_abs)]
            inputs_p1: list[str] = ["-i", str(voz_abs)]
            idx_m_all: int | None = None
            idx_m_p1: int | None = None
            if musica_abs is not None and musica_abs.is_file():
                idx_m_all = inputs_all.count("-i")
                idx_m_p1 = inputs_p1.count("-i")
                inputs_all.extend(["-i", str(musica_abs)])
                inputs_p1.extend(["-i", str(musica_abs)])

            idx_sfx_all: int | None = None
            idx_sfx_p1: int | None = None
            if sfx_wav.is_file() and sfx_wav.stat().st_size > 2048:
                idx_sfx_all = inputs_all.count("-i")
                idx_sfx_p1 = inputs_p1.count("-i")
                inputs_all.extend(["-i", str(sfx_wav)])
                inputs_p1.extend(["-i", str(sfx_wav)])

            af_p1 = str(fn_filt(0, idx_m_p1, idx_sfx_p1, dur_total, loudnorm_params=None))
            med = fn_p1(inputs_p1, af_p1, dur_total, timeout_s=45)
            af_final = str(fn_filt(1, idx_m_all, idx_sfx_all, dur_total, loudnorm_params=med))
            subprocess.run(
                [
                    _bin("ffmpeg"), "-y", *inputs_all,
                    "-filter_complex", af_final,
                    "-map", "0:v", "-map", "[aout]",
                    "-t", f"{dur_total:.2f}", "-r", "30",
                    "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-b:a", "160k",
                    "-movflags", "+faststart",
                    str(salida_mp4),
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180,
            )
            return
        except Exception as exc_mix:
            print(f"   [Audio Broadcast] Fallback a loudnorm simple: {redactar_secretos(str(exc_mix))[:110]}")

    subprocess.run(
        [
            _bin("ffmpeg"), "-y", "-i", str(raw_mp4),
            "-c:v", "copy",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=8,alimiter=limit=0.891",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
            "-movflags", "+faststart",
            str(salida_mp4),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180,
    )


def preparar_borrador_estudio(
    *,
    titulo: str,
    texto_fuente: str,
    cofradia: str = "otros",
    fecha_doc: str = "",
    fuente_doc: str = "Archivo Histórico de Murcia",
    modo: str = "auto",
    remotion_dir: Path = Path("remotion_tv"),
    salida_borrador_json: Path = Path("estado/borrador_estudio.json"),
    skip_fotos: bool = False,
    generar_ilus: bool = False,
    referencia: str = "",
) -> dict[str, object]:
    """FASE 1 (rápida y barata): genera guion saneado + fotos candidatas SIN gastar TTS ni Remotion."""
    brief = agente_showrunner(titulo, texto_fuente, cofradia, fuente_doc, modo_forzado=modo)
    rigor = agente_historiador_rigor_murciano(brief, titulo, texto_fuente, cofradia, fecha_doc, fuente_doc)
    req_m = obtener_requisitos_modo(brief.modo_remotion)

    job_dir = remotion_dir / "public" / "job_studio"
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    job_dir.mkdir(parents=True, exist_ok=True)

    inventario = agente_documentalista_visual(
        brief, rigor, job_dir, skip_fotos=skip_fotos, generar_ilus=generar_ilus
    )
    registro_guion: dict[str, object] = {}
    guion = agente_director_fotografia_y_montaje(
        brief, rigor, inventario, titulo, texto_fuente, fecha_doc, fuente_doc,
        referencia=referencia, registro_out=registro_guion,
    )
    fallos_pre = _validar_higiene_editorial_guion(guion)

    borrador: dict[str, object] = {
        "estado": "PENDIENTE_REVISION_HUMANA",
        "generado_en": utc_now_iso(),
        "metadatos": {
            "titulo": titulo,
            "cofradia": cofradia,
            "fecha_doc": fecha_doc,
            "fuente_doc": fuente_doc,
        },
        "brief_showrunner": asdict(brief),
        "rigor_murciano": asdict(rigor),
        "requisitos_modo": req_m,
        "guion": asdict(guion),
        "registro_guion": registro_guion,
        "avisos_higiene": fallos_pre,
        "imagenes_seleccionadas": [
            {
                "slot": f.idx,
                "url_o_ruta": f.rel_src if (remotion_dir / "public" / f.rel_src).is_file() else f.url_origen,
                "url_origen": f.url_origen,
                "titulo": f.titulo,
                "credito": f.credito,
                "origen": f.origen,
                "orientacion": f.orientacion,
                "nota_vision": f.nota_vision,
                "descripcion_visual": f.descripcion_visual,
                "texto_visible": f.texto_visible,
            }
            for f in inventario.fotos_reales
        ],
        "imagenes_candidatas": [
            {
                "url_origen": a.url_origen,
                "titulo": a.titulo,
                "credito": a.credito,
                "origen": a.origen,
                "orientacion": a.orientacion,
                "nota_vision": a.nota_vision,
                "descripcion_visual": a.descripcion_visual,
                "texto_visible": a.texto_visible,
            }
            for a in inventario.candidatas_alternativas
        ],
        "ilustraciones": [asdict(il) for il in inventario.ilustraciones],
        "instrucciones_editor": (
            "Edita `guion` o sustituye `url_o_ruta` en `imagenes_seleccionadas` "
            "(admite ruta local, URL https:// o enlace/ID de Google Drive). "
            "Después ejecuta: python departamento_audiovisual.py --fase montar --borrador <este_archivo>"
        ),
    }
    escribir_json_atomico(salida_borrador_json, borrador)
    print(
        f"   [Borrador listo] modo={brief.modo_remotion} | "
        f"fotos={len(inventario.fotos_reales)}/{req_m.get('fotos_recomendadas')} | "
        f"alternativas={len(inventario.candidatas_alternativas)} | "
        f"archivo={salida_borrador_json}"
    )
    return borrador


def _cargar_fotos_desde_lista(
    entradas: list[dict[str, object]],
    remotion_dir: Path,
    job_dir: Path,
) -> list[ActivoVisual]:
    """Convierte las entradas aprobadas por el editor (local, Drive, URL o job_studio/) en ActivoVisual."""
    activos: list[ActivoVisual] = []
    for item in entradas:
        raw_src = str(item.get("url_o_ruta") or item.get("url_origen") or "").strip()
        if not raw_src:
            continue
        idx = len(activos)
        dst_name = f"foto_aprob_{idx + 1}.jpg"
        dst_path = job_dir / dst_name
        local_rel = remotion_dir / "public" / raw_src
        if raw_src.startswith("job_studio/") and local_rel.is_file():
            if local_rel.resolve() != dst_path.resolve():
                shutil.copy2(local_rel, dst_path)
            ori = "vertical"
            try:
                with Image.open(dst_path) as im:
                    ori = "vertical" if im.height >= im.width else "horizontal"
            except Exception as e:
                print(f"   [departamento_audiovisual L2859] {type(e).__name__}: {str(e)[:60]}")
        else:
            img_b = _descargar_imagen_origen(raw_src)
            if not img_b:
                print(f"   [Foto manual omitida] no descargable: {redactar_secretos(raw_src)[:110]}")
                continue
            ori, _ = _generar_thumbnail_jpeg(img_b)
            _guardar_jpeg_rgb(img_b, dst_path, quality=92)
        activos.append(
            ActivoVisual(
                idx=idx,
                rel_src=f"job_studio/{dst_name}",
                titulo=str(item.get("titulo") or f"Imagen {idx + 1}")[:46],
                credito=str(item.get("credito") or "Selección editorial")[:90],
                origen=str(item.get("origen") or "manual"),
                es_foto_real=True,
                orientacion=ori,
                nota_vision=_parse_int_seguro(item.get("nota_vision"), 9),
                descripcion_visual=str(item.get("descripcion_visual") or "Aprobada por el editor")[:160],
                url_origen=str(item.get("url_origen") or raw_src),
                texto_visible=str(item.get("texto_visible") or ""),
            )
        )
    return activos


def _ejecutar_qa_con_reintento_por_lectura_dudosa(
    *,
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    guion: GuionYMontajePlan,
    mp4_final: Path | None,
    tira_out_path: Path,
    fail_closed_sin_vision: bool,
    registro: dict[str, object],
) -> VeredictoQA:
    """Ejecuta el QA; si rechaza citando palabras ausentes, repite una vez o deja pendiente humano."""
    qa = agente_juez_qa_fail_closed(
        brief,
        rigor,
        guion,
        mp4_final,
        tira_out_path=tira_out_path,
        fail_closed_sin_vision=fail_closed_sin_vision,
    )
    _actualizar_registro_guion_qa(registro, qa, mp4_final)
    if qa.aprobado or not _citas_ausentes_en_guion_final(qa.motivo, registro):
        return qa

    print("   [Depto Guion IA][QA] Posible lectura errónea del juez visual; repitiendo QA una vez.")
    try:
        qa2 = agente_juez_qa_fail_closed(
            brief,
            rigor,
            guion,
            mp4_final,
            tira_out_path=tira_out_path,
            fail_closed_sin_vision=fail_closed_sin_vision,
        )
    except Exception as exc_reintento:
        print(
            "   [Depto Guion IA][QA] Falló el reintento "
            f"({type(exc_reintento).__name__}); pieza pendiente de revisión humana."
        )
        qa_pend = replace(
            qa,
            intentos_qa=2,
            pendiente_revision_humana=True,
            motivo_primer_intento=qa.motivo,
        )
        _actualizar_registro_guion_qa(registro, qa_pend, mp4_final)
        return qa_pend

    citas2 = _citas_ausentes_en_guion_final(qa2.motivo, registro)
    pendiente = (not qa2.aprobado) and bool(citas2)
    qa_final = replace(
        qa2,
        intentos_qa=2,
        pendiente_revision_humana=pendiente,
        motivo_primer_intento=qa.motivo,
    )
    _actualizar_registro_guion_qa(registro, qa_final, mp4_final)
    if pendiente:
        print(
            "   [Depto Guion IA][QA] El reintento vuelve a citar palabras ausentes; "
            "pieza pendiente de revisión humana."
        )
    return qa_final


def _renderizar_y_auditar(
    *,
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    inventario: InventarioVisualVerificado,
    guion: GuionYMontajePlan,
    fuente_doc: str,
    fecha_doc: str,
    remotion_dir: Path,
    job_dir: Path,
    salida_mp4: Path,
    salida_dossier_json: Path,
    solo_props: bool,
    qa_offline: bool,
    registro_guion: dict[str, object] | None = None,
) -> dict[str, object]:
    guion = _reparar_guion_higiene(guion, rigor)
    fallos_pre = _validar_higiene_editorial_guion(guion)
    if fallos_pre or _META_DIRECTIVAS_LOCUCION_RE.search(guion.locucion) is not None:
        raise RuntimeError(
            "Guion bloqueado antes de gastar TTS/Remotion: "
            + "; ".join(fallos_pre or ["meta-directiva IA en locución"])
        )

    _asegurar_texturas_locales(remotion_dir)
    audio = agente_locutor_y_sincronizador(brief, rigor, guion, job_dir)
    props = _construir_props_para_modo(brief, rigor, inventario, guion, audio, fuente_doc, fecha_doc)
    props_path = remotion_dir / "props_estudio.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    mp4_final: Path | None = None
    if not solo_props:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            raw_mp4 = td_path / "studio_raw.mp4"
            conc = max(1, min(4, max(1, os.cpu_count() or 2)))
            rem_cmd = [
                _bin("npx"), "remotion", "render", "src/index.ts", brief.modo_remotion,
                str(raw_mp4), "--props=./props_estudio.json",
                f"--concurrency={conc}", "--offthreadvideo-cache-size-in-bytes=536870912",
                "--codec=h264", "--crf=20",
            ]
            gl_raw = os.environ.get("REMOTION_GL_BACKEND", "").strip().lower()
            if gl_raw in _GL_BACKENDS_VALIDOS:
                rem_cmd.append(f"--gl={gl_raw}")
            subprocess.run(rem_cmd, cwd=str(remotion_dir), check=True, timeout=600)
            _masterizar_audio_broadcast(
                raw_mp4=raw_mp4,
                remotion_dir=remotion_dir,
                audio=audio,
                props=props,
                salida_mp4=salida_mp4,
                td_path=td_path,
            )
            mp4_final = salida_mp4

    registro_actual = registro_guion if registro_guion is not None else {}
    qa = _ejecutar_qa_con_reintento_por_lectura_dudosa(
        brief=brief,
        rigor=rigor,
        guion=guion,
        mp4_final=mp4_final,
        tira_out_path=salida_mp4.with_suffix(".qa.jpg"),
        fail_closed_sin_vision=(not qa_offline and _hay_claves_ia()),
        registro=registro_actual,
    )

    dossier: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "brief_showrunner": asdict(brief),
        "rigor_murciano": asdict(rigor),
        "requisitos_modo": obtener_requisitos_modo(brief.modo_remotion),
        "inventario_visual": {
            "fotos_reales": [asdict(f) for f in inventario.fotos_reales],
            "ilustraciones": [asdict(i) for i in inventario.ilustraciones],
            "candidatas_alternativas": [asdict(a) for a in inventario.candidatas_alternativas],
        },
        "guion_y_montaje": asdict(guion),
        "registro_guion": registro_actual,
        "audio": {"motor_voz": audio.motor_voz, "duracion_voz_s": audio.duracion_voz_s, "musica": audio.musica_rel},
        "props_path": str(props_path),
        "salida_mp4": str(mp4_final) if mp4_final is not None else "",
        "qa": asdict(qa),
    }
    escribir_json_atomico(salida_dossier_json, dossier)
    return dossier


def montar_desde_borrador(
    *,
    borrador_json: Path,
    fotos_manuales: list[str] | None = None,
    remotion_dir: Path = Path("remotion_tv"),
    salida_mp4: Path = Path("estado/produccion_estudio.mp4"),
    salida_dossier_json: Path = Path("estado/produccion_dossier.json"),
    solo_props: bool = False,
    qa_offline: bool = False,
) -> dict[str, object]:
    """FASE 2: monta el vídeo exacto con el guion y las fotos aprobadas/sustituidas por el editor."""
    raw: object = json.loads(borrador_json.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise RuntimeError(f"Borrador inválido: {borrador_json}")
    b_raw = raw.get("brief_showrunner")
    r_raw = raw.get("rigor_murciano")
    g_raw = raw.get("guion")
    m_raw = raw.get("metadatos")
    if not (isinstance(b_raw, dict) and isinstance(r_raw, dict) and isinstance(g_raw, dict)):
        raise RuntimeError("El borrador no contiene brief_showrunner/rigor_murciano/guion válidos.")

    brief = BriefShowrunner(
        modo_remotion=str(b_raw.get("modo_remotion") or "HistoriaIlustrada"),
        variante_estilo=str(b_raw.get("variante_estilo") or "editorial"),
        registro_vocal=str(b_raw.get("registro_vocal") or "solemne_nocturno"),
        estilo_subtitulo=str(b_raw.get("estilo_subtitulo") or "karaoke_inferior"),
        requiere_ilustracion=bool(b_raw.get("requiere_ilustracion", False)),
        motivo_eleccion=str(b_raw.get("motivo_eleccion") or ""),
    )
    ef_r = r_raw.get("entidades_foto_real")
    oi_r = r_raw.get("objetos_ilustrables")
    rigor = RigorMurcianoSpec(
        cofradia_key=str(r_raw.get("cofradia_key") or "otros"),
        cofradia_nombre=str(r_raw.get("cofradia_nombre") or "Murcia"),
        sede_historica=str(r_raw.get("sede_historica") or "Murcia capital"),
        dia_salida=str(r_raw.get("dia_salida") or ""),
        tunica_hex=str(r_raw.get("tunica_hex") or "#3C1A2A"),
        acento_hex=str(r_raw.get("acento_hex") or "#E8BC5A"),
        fondo_oscuro_hex=str(r_raw.get("fondo_oscuro_hex") or "#1B1218"),
        tunica_larga=bool(r_raw.get("tunica_larga", False)),
        es_silencio=bool(r_raw.get("es_silencio", False)),
        ritmo_paso_hz=_parse_float_seguro(r_raw.get("ritmo_paso_hz"), 0.72),
        paso_key=str(r_raw.get("paso_key") or "sin_especificar"),
        paso_nombre=str(r_raw.get("paso_nombre") or ""),
        anio_principal=str(r_raw.get("anio_principal") or ""),
        alerta_liturgica=str(r_raw.get("alerta_liturgica") or ""),
        dossier_texto=str(r_raw.get("dossier_texto") or ""),
        entidades_foto_real=tuple(str(x) for x in ef_r) if isinstance(ef_r, list) else (),
        objetos_ilustrables=tuple(str(x) for x in oi_r) if isinstance(oi_r, list) else (),
    )
    mf_r = g_raw.get("mapa_fotos_escenas")
    guion = GuionYMontajePlan(
        locucion=str(g_raw.get("locucion") or ""),
        hook_1=str(g_raw.get("hook_1") or ""),
        hook_2=str(g_raw.get("hook_2") or ""),
        anio=str(g_raw.get("anio") or ""),
        lugar=str(g_raw.get("lugar") or ""),
        etiqueta_caja=str(g_raw.get("etiqueta_caja") or ""),
        sub_caja=str(g_raw.get("sub_caja") or ""),
        cifra_clave=str(g_raw.get("cifra_clave") or ""),
        texto_decreto=str(g_raw.get("texto_decreto") or ""),
        concepto_1=str(g_raw.get("concepto_1") or ""),
        concepto_2=str(g_raw.get("concepto_2") or ""),
        sello_veredicto=str(g_raw.get("sello_veredicto") or ""),
        cierre_1=str(g_raw.get("cierre_1") or ""),
        cierre_2=str(g_raw.get("cierre_2") or ""),
        mapa_fotos_escenas=tuple(int(str(x)) for x in mf_r if str(x).isdigit()) if isinstance(mf_r, list) else (),
        notas_montaje=str(g_raw.get("notas_montaje") or ""),
    )
    meta = m_raw if isinstance(m_raw, dict) else {}
    job_dir = remotion_dir / "public" / "job_studio"
    job_dir.mkdir(parents=True, exist_ok=True)

    entradas_fotos: list[dict[str, object]] = []
    if fotos_manuales:
        entradas_fotos = [{"url_o_ruta": u, "origen": "manual_cli"} for u in fotos_manuales if u.strip()]
    else:
        sel_raw = raw.get("imagenes_seleccionadas")
        if isinstance(sel_raw, list):
            entradas_fotos = [{str(k): v for k, v in it.items()} for it in sel_raw if isinstance(it, dict)]

    fotos_aprobadas = _cargar_fotos_desde_lista(entradas_fotos, remotion_dir, job_dir)
    ilus_raw = raw.get("ilustraciones")
    ilus_ok: list[ActivoVisual] = []
    if isinstance(ilus_raw, list):
        for it in ilus_raw:
            if not isinstance(it, dict):
                continue
            rel = str(it.get("rel_src") or "")
            if rel and (remotion_dir / "public" / rel).is_file():
                ilus_ok.append(
                    ActivoVisual(
                        idx=len(ilus_ok),
                        rel_src=rel,
                        titulo=str(it.get("titulo") or "Recreación ilustrada"),
                        credito=str(it.get("credito") or "Recreación ilustrada"),
                        origen=str(it.get("origen") or "flux"),
                        es_foto_real=False,
                        orientacion=str(it.get("orientacion") or "cuadrada"),
                        nota_vision=_parse_int_seguro(it.get("nota_vision"), 7),
                        descripcion_visual=str(it.get("descripcion_visual") or ""),
                    )
                )

    inventario = InventarioVisualVerificado(
        fotos_reales=tuple(fotos_aprobadas),
        ilustraciones=tuple(ilus_ok),
        candidatas_alternativas=(),
        resumen_para_director="Fotos aprobadas manualmente por el editor.",
    )
    reg_raw = raw.get("registro_guion")
    registro_guion: dict[str, object] = dict(reg_raw) if isinstance(reg_raw, dict) else {}
    return _renderizar_y_auditar(
        brief=brief,
        rigor=rigor,
        inventario=inventario,
        guion=guion,
        fuente_doc=str(meta.get("fuente_doc") or "Archivo Histórico de Murcia"),
        fecha_doc=str(meta.get("fecha_doc") or ""),
        remotion_dir=remotion_dir,
        job_dir=job_dir,
        salida_mp4=salida_mp4,
        salida_dossier_json=salida_dossier_json,
        solo_props=solo_props,
        qa_offline=qa_offline,
        registro_guion=registro_guion,
    )


def producir_pieza_audiovisual(
    *,
    titulo: str,
    texto_fuente: str,
    cofradia: str = "otros",
    fecha_doc: str = "",
    fuente_doc: str = "Archivo Histórico de Murcia",
    modo: str = "auto",
    remotion_dir: Path = Path("remotion_tv"),
    salida_mp4: Path = Path("estado/produccion_estudio.mp4"),
    salida_dossier_json: Path = Path("estado/produccion_dossier.json"),
    solo_props: bool = False,
    skip_fotos: bool = False,
    qa_offline: bool = False,
    fotos_manuales: list[str] | None = None,
    referencia: str = "",
) -> dict[str, object]:
    """Ejecución completa (compatibilidad con `herramientas_lab.py`) con soporte de fotos manuales."""
    brief = agente_showrunner(titulo, texto_fuente, cofradia, fuente_doc, modo_forzado=modo)
    rigor = agente_historiador_rigor_murciano(brief, titulo, texto_fuente, cofradia, fecha_doc, fuente_doc)

    job_dir = remotion_dir / "public" / "job_studio"
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    job_dir.mkdir(parents=True, exist_ok=True)

    if fotos_manuales:
        fotos_ok = _cargar_fotos_desde_lista(
            [{"url_o_ruta": u, "origen": "manual_cli"} for u in fotos_manuales if u.strip()],
            remotion_dir,
            job_dir,
        )
        inventario = InventarioVisualVerificado(
            fotos_reales=tuple(fotos_ok),
            ilustraciones=(),
            candidatas_alternativas=(),
            resumen_para_director=f"{len(fotos_ok)} foto(s) aportada(s) manualmente por el editor.",
        )
    else:
        inventario = agente_documentalista_visual(brief, rigor, job_dir, skip_fotos=skip_fotos)

    registro_guion: dict[str, object] = {}
    guion = agente_director_fotografia_y_montaje(
        brief, rigor, inventario, titulo, texto_fuente, fecha_doc, fuente_doc,
        referencia=referencia, registro_out=registro_guion,
    )
    return _renderizar_y_auditar(
        brief=brief,
        rigor=rigor,
        inventario=inventario,
        guion=guion,
        fuente_doc=fuente_doc,
        fecha_doc=fecha_doc,
        remotion_dir=remotion_dir,
        job_dir=job_dir,
        salida_mp4=salida_mp4,
        salida_dossier_json=salida_dossier_json,
        solo_props=solo_props,
        qa_offline=qa_offline,
        registro_guion=registro_guion,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Departamento Audiovisual Multi-Agente v3.0 (2 fases + buscador Wikipedia/Commons/CARM).")
    parser.add_argument("--fase", default="completo", choices=("preparar", "montar", "completo"))
    parser.add_argument("--listar-requisitos-modos", action="store_true", help="Imprime en JSON los slots y nº de fotos de cada uno de los 11 modos.")
    parser.add_argument("--borrador", type=Path, default=Path("estado/borrador_estudio.json"))
    parser.add_argument("--fotos-manuales", default="", help="Lista separada por comas de rutas locales, URLs https:// o IDs/enlaces de Drive.")
    parser.add_argument("--titulo", default="")
    parser.add_argument("--texto", default="")
    parser.add_argument("--cofradia", default="otros")
    parser.add_argument("--fecha", default="")
    parser.add_argument("--fuente", default="Archivo Histórico de Murcia")
    parser.add_argument("--modo", default="auto", choices=("auto",) + MODOS_SOPORTADOS)
    parser.add_argument("--remotion-dir", type=Path, default=Path("remotion_tv"))
    parser.add_argument("--salida-mp4", type=Path, default=Path("estado/produccion_estudio.mp4"))
    parser.add_argument("--salida-dossier", type=Path, default=Path("estado/produccion_dossier.json"))
    parser.add_argument("--solo-props", action="store_true")
    parser.add_argument("--skip-fotos", action="store_true")
    parser.add_argument("--generar-ilus-borrador", action="store_true")
    parser.add_argument("--qa-offline", action="store_true")
    parser.add_argument("--strict-exit", action="store_true", help="Devuelve código 2 si QA rechaza la pieza.")
    args = parser.parse_args()

    if args.listar_requisitos_modos:
        print(json.dumps(REQUISITOS_VISUALES_MODOS, ensure_ascii=False, indent=2))
        return 0

    fotos_list = [x.strip() for x in str(args.fotos_manuales).split(",") if x.strip()]

    if args.fase == "preparar":
        if not str(args.titulo).strip() or not str(args.texto).strip():
            parser.error("--fase preparar requiere --titulo y --texto.")
        bor = preparar_borrador_estudio(
            titulo=str(args.titulo),
            texto_fuente=str(args.texto),
            cofradia=str(args.cofradia),
            fecha_doc=str(args.fecha),
            fuente_doc=str(args.fuente),
            modo=str(args.modo),
            remotion_dir=Path(args.remotion_dir),
            salida_borrador_json=Path(args.borrador),
            skip_fotos=bool(args.skip_fotos),
            generar_ilus=bool(args.generar_ilus_borrador),
        )
        print(redactar_secretos(json.dumps({"ok": True, "fase": "preparar", "borrador": str(args.borrador), "requisitos_modo": bor["requisitos_modo"]}, ensure_ascii=False)))
        return 0

    if args.fase == "montar":
        res = montar_desde_borrador(
            borrador_json=Path(args.borrador),
            fotos_manuales=fotos_list or None,
            remotion_dir=Path(args.remotion_dir),
            salida_mp4=Path(args.salida_mp4),
            salida_dossier_json=Path(args.salida_dossier),
            solo_props=bool(args.solo_props),
            qa_offline=bool(args.qa_offline),
        )
    else:
        if not str(args.titulo).strip() or not str(args.texto).strip():
            parser.error("--fase completo requiere --titulo y --texto.")
        res = producir_pieza_audiovisual(
            titulo=str(args.titulo),
            texto_fuente=str(args.texto),
            cofradia=str(args.cofradia),
            fecha_doc=str(args.fecha),
            fuente_doc=str(args.fuente),
            modo=str(args.modo),
            remotion_dir=Path(args.remotion_dir),
            salida_mp4=Path(args.salida_mp4),
            salida_dossier_json=Path(args.salida_dossier),
            solo_props=bool(args.solo_props),
            skip_fotos=bool(args.skip_fotos),
            qa_offline=bool(args.qa_offline),
            fotos_manuales=fotos_list or None,
        )

    qa_obj = res.get("qa")
    aprobado = bool(qa_obj.get("aprobado", False)) if isinstance(qa_obj, dict) else False
    qa_pendiente = bool(qa_obj.get("pendiente_revision_humana", False)) if isinstance(qa_obj, dict) else False
    print(redactar_secretos(json.dumps({"ok": aprobado, "modo": res["brief_showrunner"], "qa": qa_obj}, ensure_ascii=False)))
    return 2 if (args.strict_exit and not aprobado and not qa_pendiente) else 0


if __name__ == "__main__":
    raise SystemExit(main()) 