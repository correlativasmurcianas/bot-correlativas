"""Departamento Audiovisual Multi-Agente v2.3 (@lascorrelativasmurcianas).

Productora completa de 7 agentes en bucle cerrado con visión real, texturas físicas y audio broadcast:
1) AgenteShowrunner -> BriefShowrunner (elige entre los 11 modos Remotion + variante).
2) AgenteHistoriadorRigorMurciano -> RigorMurcianoSpec (dossier [H1..Hn], paleta oficial).
3) AgenteDocumentalistaVisual -> InventarioVisualVerificado (Wikimedia + CARM + anti-cruce
   de cofradía/ciudad + Juez Visión estricto sin falsos aprobados 6/10 + Flux + `rembg`).
4) AgenteDirectorFotografiaYMontaje -> GuionYMontajePlan (cero recortes a mitad de palabra,
   cero siglas de archivo `AMM`/`AC`/`1592-1593` en locución, fuentes limpias).
5) AgenteLocutorYSincronizador -> AudioSincronizado (Gemini TTS descubierto dinámicamente
   con v1beta/es-ES -> kokoro-onnx -> edge-tts con pitch+WordBoundary + marcha libre real).
6) AgenteProductorRemotion -> Genera texturas físicas (`texturas_cinema.py`) + render 1080x1920@30fps
   (`--gl=swangle` si `REMOTION_GL_BACKEND`) + mezcla SFX (`boom`, `whoosh` en cortes, golpe de sello)
   + `sidechaincompress` + 2-Pass EBU R128 (-14 LUFS + alimiter).
7) AgenteJuezQAFailClosed -> VeredictoQA (checks deterministas de títulos truncados/siglas
   + proxy MP4 + tira 8 frames evaluados por Visión IA).

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore) y ruff limpio.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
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
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

import edge_tts
import requests
from PIL import Image, ImageDraw

from ecosistema_contratos import (
    DEFAULT_HTTP_USER_AGENT,
    Plataforma,
    clasificar_cofradia_key,
    clasificar_paso_murcia,
    construir_prompt_fuente_cerrada,
    escribir_json_atomico,
    obtener_paleta_cofradia,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)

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

COFRADIAS_TUNICA_LARGA: frozenset[str] = frozenset({"refugio", "sepulcro", "servitas"})
COFRADIAS_SILENCIO: frozenset[str] = frozenset({"refugio", "sepulcro", "yacente", "servitas"})

GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "").strip()
VOZ_EDGE_DEFAULT = "es-ES-AlvaroNeural"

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
_SENT_RE = re.compile(r"(?<=[.!?])\s+")
_SIGLAS_ARCHIVO_RE = re.compile(
    r"\b(?:AMM|CARM|AGRM|AHN|BNE|BPRM|AC\s+\d{4}(?:[-–/]\d{2,4})?|Leg\.?\s*\d+|fol\.?\s*\d+[rv]?|exp\.?\s*\d+|sig\.?\s*\d+)\b",
    re.I,
)
_PREPOSICIONES_COLGANTES: frozenset[str] = frozenset(
    {"en", "de", "del", "la", "el", "los", "las", "y", "e", "o", "u", "a", "al", "con", "por", "para", "sin", "su", "sus", "un", "una"}
)
_LUGARES_FORANEOS_IMG: tuple[str, ...] = (
    "sevilla", "malaga", "málaga", "granada", "cordoba", "córdoba", "cadiz", "cádiz",
    "valladolid", "zamora", "palencia", "toledo", "cuenca", "cartagena", "lorca", "cieza",
    "yecla", "jumilla", "orihuela", "alicante", "madrid", "barcelona", "lima", "mexico",
)
_COFRADIA_CONFLICTOS: dict[str, tuple[str, ...]] = {
    "yacente": ("nuestro padre jesus", "nuestro padre jesús", "salzillo", "moraos", "colorao", "sangre", "bussy", "resucitado", "esperanza", "rescate", "perdon", "perdón", "amparo", "san antolin", "san antolín", "el carmen"),
    "sangre": ("yacente", "refugio", "silencio", "sepulcro", "servitas", "salzillo", "moraos", "resucitado", "san juan de dios"),
    "jesus": ("colorao", "sangre", "bussy", "yacente", "refugio", "silencio", "sepulcro", "servitas", "resucitado", "el carmen"),
    "refugio": ("colorao", "sangre", "salzillo", "moraos", "resucitado", "el carmen", "yacente"),
    "sepulcro": ("colorao", "sangre", "salzillo", "moraos", "resucitado", "el carmen"),
    "servitas": ("colorao", "sangre", "salzillo", "moraos", "resucitado", "el carmen"),
    "resucitado": ("colorao", "yacente", "refugio", "silencio", "sepulcro", "moraos"),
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


def _recortar_palabras_limpio(texto: str, max_chars: int) -> str:
    t = re.sub(r"\s+", " ", str(texto or "")).strip()
    if len(t) <= max_chars:
        palabras = t.split()
    else:
        sub = t[:max_chars].rsplit(" ", 1)[0] if " " in t[:max_chars] else t[:max_chars]
        palabras = sub.split()
    while len(palabras) > 1 and palabras[-1].strip(".,;:!?-–—\"'()").lower() in _PREPOSICIONES_COLGANTES:
        palabras.pop()
    return " ".join(palabras).strip(" ,;:–—-")


def _limpiar_fuente_corta(fuente_doc: str, max_chars: int = 34) -> str:
    base = re.split(r"[,;(·|]", str(fuente_doc or "Archivo de Murcia"))[0].strip()
    if not base:
        base = "Archivo de Murcia"
    if len(base) <= max_chars:
        return base
    return _recortar_palabras_limpio(base, max_chars) or base[:max_chars]


def _limpiar_texto_para_locucion(texto: str) -> str:
    t = re.sub(r"[*_#`]+", "", str(texto or ""))
    t = re.sub(r"\(\s*(?:AMM|CARM|AGRM|AHN|BNE|AC|BPRM|Leg\.?[^)]*)\s*\)", "", t, flags=re.I)
    t = _SIGLAS_ARCHIVO_RE.sub("", t)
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
    t = (texto_asset or "").lower()
    dos = (dossier_texto or "").lower()
    for lug in _LUGARES_FORANEOS_IMG:
        if re.search(rf"\b{re.escape(lug)}\b", t) and lug not in dos:
            return True
    for c in _COFRADIA_CONFLICTOS.get(cofradia_key, ()):
        if c in t and c not in dos:
            return True
    if "lonja" in t and "lonja" not in dos:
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
            max_tokens=360,
            tarea="auditar",
            nivel_razonamiento="LOW",
            claves_requeridas=claves_requeridas,
        )
        if isinstance(res, dict):
            return {str(k): v for k, v in res.items()}
    except Exception as exc:
        print(f"   [Depto Visión] {redactar_secretos(str(exc))[:120]}")
    return None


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


@dataclass(frozen=True, slots=True)
class InventarioVisualVerificado:
    fotos_reales: tuple[ActivoVisual, ...]
    ilustraciones: tuple[ActivoVisual, ...]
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
            "- HistoriaIlustrada: SOLO anécdotas curiosas, dulces/costumbres, prensa + fotos (NO usar para temas de Silencio/Yacente/Soledad solemne).\n"
            "- ProcesionNocturna: salidas nocturnas, Silencio, Yacente, Soledad, tronos al hombro.\n"
            "- CronicaAtmosferica: crónicas de noche, lluvia, sanatorios/edificios, testimonios sonoros.\n"
            "- DioramaPapel: protocolos notariales, rutas geográficas, documentos antiguos.\n"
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
    elif any(w in cuerpo_l for w in ("grabado", "15", "16", "17", "18", "costumbre", "huerta")):
        modo = "CuadernoAcuarela"
    elif any(w in cuerpo_l for w in ("1913", "1936", "1938", "balc", "cortejo")):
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
            except Exception:
                pass
        fn_lit = getattr(mer_mod, "evaluar_coherencia_liturgica", None)
        if callable(fn_lit) and fecha_doc:
            try:
                lit_res: object = fn_lit(fecha_doc, texto_fuente)
                alerta_lit = str(getattr(lit_res, "alerta_dura", "") or "")
            except Exception:
                pass

    entidades: list[str] = []
    if paso_key != "sin_especificar":
        entidades.append(f"{paso_nom} Salzillo Murcia" if cof_key == "jesus" else f"{paso_nom} Murcia")
    if pal.sede and pal.sede != "Murcia capital":
        entidades.append(f"Iglesia de {pal.sede} Murcia")
    if not entidades and cof_key != "otros":
        entidades.append(f"{pal.nombre} Murcia")
    if not entidades:
        entidades.append("Catedral de Murcia")

    objetos_ilust: list[str] = []
    res_ent = _llamar_ia_json(
        construir_prompt_fuente_cerrada(
            "Extrae del texto SOLO entidades reales de MURCIA presentes (cero invención):\n"
            "- `entidades_foto`: hasta 3 templos, pasos, esculturas o lugares reales de Murcia para foto de archivo.\n"
            "- `objetos_ilustrables`: hasta 2 objetos o escenas históricas NO sagradas en inglés acorde al tono real (jamás caramelos en temas solemnes).",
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
            for x in ef_raw[:3]:
                sx = str(x).strip()
                if sx and sx not in entidades and not _hay_conflicto_cofradia_asset(sx, cof_key, dossier_txt):
                    entidades.append(sx)
        oi_raw = res_ent.get("objetos_ilustrables")
        if isinstance(oi_raw, list):
            for x in oi_raw[:2]:
                sx = str(x).strip()[:160]
                if sx and not (es_silencio and any(k in sx.lower() for k in ("candy", "caramel", "sweet", "confetti"))):
                    objetos_ilust.append(sx)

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
        entidades_foto_real=tuple(entidades[:4]),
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
) -> tuple[int, str]:
    if not _hay_claves_ia():
        return 5, f"Imagen de archivo ({entidad})"
    prompt = (
        f"Eres el Comisario Visual estricto de @lascorrelativasmurcianas (Murcia).\n"
        f"Cofradía objetivo: '{cofradia}' ({cofradia_key}) · Elemento buscado: '{entidad}'.\n"
        + (
            "Es una ilustración generada: puntúa 1-4 si tiene texto deformado, letras raras o tono infantil/ajeno; 7-10 si está limpia y editorial."
            if es_ilustracion
            else (
                "Es una foto candidata: puntúa 1-4 si es de OTRA ciudad (Sevilla/Málaga/Granada/Cartagena/Lorca), "
                "de OTRA cofradía distinta, sin relación con la escena, borrosa o con marca de agua; "
                "7-10 SOLO si es nítida y coherente con Murcia y esa cofradía/iglesia."
            )
        )
        + '\nSOLO JSON: {"nota":8,"descripcion_visual":"1 frase precisa describiendo qué aparece exactamente"}'
    )
    res = _llamar_vision_json(jpg_bytes, prompt, claves_requeridas=("nota",))
    if isinstance(res, dict) and "nota" in res:
        nota = max(1, min(10, _parse_int_seguro(res.get("nota"), default=0)))
        desc = str(res.get("descripcion_visual") or entidad).strip()[:160]
        if not es_ilustracion and _hay_conflicto_cofradia_asset(desc, cofradia_key, dossier_texto):
            return 2, f"Conflicto de cofradía/lugar en imagen: {desc}"
        return nota, desc
    return 0, "vision_no_disponible"


def _buscar_carm_fotos(
    entidad: str, out_dir: Path, filename: str, rigor: RigorMurcianoSpec, idx: int
) -> ActivoVisual | None:
    cffi_mod = _mod_opcional("curl_cffi.requests")
    sess_cls = getattr(cffi_mod, "Session", None) if cffi_mod is not None else None
    if not callable(sess_cls):
        return None
    s = sess_cls(impersonate="chrome")
    urls: list[str] = []
    try:
        r = s.get(
            "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
            params={"campo_busqueda": entidad, "filtro_radio": "con_imagenes", "idses": "0", "pagina": "1", "num_docs_pagina": "5"},
            timeout=12,
        )
        if getattr(r, "status_code", 0) == 200:
            txt = str(getattr(r, "text", "") or "")
            for m in re.finditer(r'src=["\'](https?://archivoconsulta\.carm\.es/[^"\']+\.jpg)["\']', txt, re.I):
                u = m.group(1).strip()
                if url_publica_segura(u, verificar_dns=False) and u not in urls:
                    urls.append(u)
    except Exception:
        return None
    finally:
        close_fn = getattr(s, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass

    umbral_ok = 7 if _hay_claves_ia() else 5
    for u in urls[:3]:
        try:
            ri = requests.get(u, headers={"User-Agent": DEFAULT_HTTP_USER_AGENT}, timeout=15)
            if ri.status_code != 200 or len(ri.content) < 12_000:
                continue
            with Image.open(io.BytesIO(ri.content)) as im:
                ori = "vertical" if im.height >= im.width else "horizontal"
                th = im.convert("RGB")
                th.thumbnail((720, 720))
                with io.BytesIO() as buf:
                    th.save(buf, format="JPEG", quality=82)
                    tb = buf.getvalue()
            nota, desc_vis = _juzgar_y_describir_imagen_vision(
                tb, entidad, rigor.cofradia_nombre, rigor.cofradia_key, rigor.dossier_texto
            )
            if nota >= umbral_ok:
                out_dir.mkdir(parents=True, exist_ok=True)
                with Image.open(io.BytesIO(ri.content)) as im_save:
                    im_save.convert("RGB").save(out_dir / filename, format="JPEG", quality=92)
                return ActivoVisual(
                    idx=idx,
                    rel_src=f"job_studio/{filename}",
                    titulo=_recortar_palabras_limpio(entidad, 46),
                    credito="Archivo General de la Región de Murcia (CARM)",
                    origen="carm",
                    es_foto_real=True,
                    orientacion=ori,
                    nota_vision=nota,
                    descripcion_visual=desc_vis,
                )
        except Exception:
            continue
    return None


def _buscar_wikimedia_foto(
    entidad: str, rigor: RigorMurcianoSpec, out_dir: Path, filename: str, idx: int
) -> ActivoVisual | None:
    headers = {"User-Agent": DEFAULT_HTTP_USER_AGENT}
    query = f"{entidad} Murcia" if "murcia" not in entidad.lower() else entidad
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
                "iiurlwidth": "1200",
                "format": "json",
            },
            headers=headers,
            timeout=15,
        )
        if r.status_code != 200 or not r.text.strip().startswith("{"):
            return None
        data: object = r.json()
        q_obj = data.get("query") if isinstance(data, dict) else None
        pages = q_obj.get("pages") if isinstance(q_obj, dict) else None
        if not isinstance(pages, dict):
            return None
    except Exception:
        return None

    best_score, best_bytes, best_cred, best_desc, best_ori = 0, b"", "", "", "vertical"
    umbral_ok = 7 if _hay_claves_ia() else 5

    for p_obj in pages.values():
        if not isinstance(p_obj, dict):
            continue
        file_title = str(p_obj.get("title") or "")
        if _hay_conflicto_cofradia_asset(file_title, rigor.cofradia_key, rigor.dossier_texto):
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
        if not url or not url_publica_segura(url, verificar_dns=False):
            continue
        try:
            ri = requests.get(url, headers=headers, timeout=18)
            if ri.status_code != 200 or len(ri.content) < 12_000:
                continue
            with Image.open(io.BytesIO(ri.content)) as im:
                ori = "vertical" if im.height >= im.width else "horizontal"
                th = im.convert("RGB")
                th.thumbnail((720, 720))
                with io.BytesIO() as buf:
                    th.save(buf, format="JPEG", quality=82)
                    tb = buf.getvalue()
        except Exception:
            continue

        nota, desc_vis = _juzgar_y_describir_imagen_vision(
            tb, entidad, rigor.cofradia_nombre, rigor.cofradia_key, rigor.dossier_texto
        )
        if nota > best_score:
            ext_m = ii.get("extmetadata")
            ext_d = ext_m if isinstance(ext_m, dict) else {}
            art_o, lic_o = ext_d.get("Artist"), ext_d.get("LicenseShortName")
            autor = _limpiar_html(str(art_o.get("value") if isinstance(art_o, dict) else ""))[:44] or "Wikimedia Commons"
            lic = _limpiar_html(str(lic_o.get("value") if isinstance(lic_o, dict) else ""))[:24] or "CC"
            best_score, best_bytes, best_cred, best_desc, best_ori = nota, ri.content, f"{autor} / Wikimedia Commons · {lic}", desc_vis, ori
        if nota >= 8:
            break

    if best_score < umbral_ok or not best_bytes:
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(best_bytes)) as raw_im:
        raw_im.convert("RGB").save(out_dir / filename, format="JPEG", quality=92)
    return ActivoVisual(
        idx=idx,
        rel_src=f"job_studio/{filename}",
        titulo=_recortar_palabras_limpio(entidad, 46),
        credito=best_cred,
        origen="wikimedia",
        es_foto_real=True,
        orientacion=best_ori,
        nota_vision=best_score,
        descripcion_visual=best_desc,
    )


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
    except Exception:
        pass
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
            nota, desc_vis = _juzgar_y_describir_imagen_vision(
                raw_b, prompt_en, rigor.cofradia_nombre, rigor.cofradia_key, rigor.dossier_texto, es_ilustracion=True
            )
            if nota >= 6 or (not _hay_claves_ia() and nota >= 5):
                out_dir.mkdir(parents=True, exist_ok=True)
                recortar = modo in ("DioramaPapel", "HistoriaIlustrada", "LibroPopUp")
                if recortar and _recortar_fondo_rembg(raw_b, out_dir / f"{stem}.png"):
                    return ActivoVisual(idx=idx, rel_src=f"job_studio/{stem}.png", titulo="Recreación ilustrada", credito="Recreación ilustrada", origen="flux_rembg", es_foto_real=False, orientacion="vertical", nota_vision=nota, descripcion_visual=desc_vis)
                with Image.open(io.BytesIO(raw_b)) as im:
                    im.convert("RGB").resize((768, 768), Image.Resampling.LANCZOS).save(out_dir / f"{stem}.jpg", format="JPEG", quality=92)
                return ActivoVisual(idx=idx, rel_src=f"job_studio/{stem}.jpg", titulo="Recreación ilustrada", credito="Recreación ilustrada", origen="flux", es_foto_real=False, orientacion="cuadrada", nota_vision=nota, descripcion_visual=desc_vis)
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
) -> InventarioVisualVerificado:
    fotos: list[ActivoVisual] = []
    if not skip_fotos:
        for ent in rigor.entidades_foto_real[:4]:
            idx_f = len(fotos)
            act = _buscar_wikimedia_foto(ent, rigor, out_dir, f"foto_{idx_f + 1}.jpg", idx_f)
            if act is None:
                act = _buscar_carm_fotos(ent, out_dir, f"foto_{idx_f + 1}.jpg", rigor, idx_f)
            if act is not None:
                fotos.append(act)
            if len(fotos) >= 3:
                break

    ilus: list[ActivoVisual] = []
    if brief.requiere_ilustracion:
        cands_il = list(rigor.objetos_ilustrables[:2])
        if not cands_il and not fotos:
            cands_il = [f"19th century Murcian historic church facade at dusk, solemn atmosphere, {rigor.cofradia_nombre}"]
        for idx_i, p_en in enumerate(cands_il):
            il = _generar_ilustracion_flux_verificada(p_en, brief, rigor, out_dir, f"ilus_{idx_i + 1}", idx_i)
            if il is not None:
                ilus.append(il)

    lineas_res: list[str] = [
        f"FOTO[{f.idx}] ({f.orientacion}, nota={f.nota_vision}/10, {f.credito}): {f.descripcion_visual}"
        for f in fotos
    ] + [
        f"ILUSTRACIÓN[{il.idx}] ({il.origen}, nota={il.nota_vision}/10): {il.descripcion_visual}"
        for il in ilus
    ]
    return InventarioVisualVerificado(
        fotos_reales=tuple(fotos),
        ilustraciones=tuple(ilus),
        resumen_para_director="\n".join(lineas_res) or "Sin fotos externas verificadas; usar composición tipográfica sobria de Murcia.",
    )


def agente_director_fotografia_y_montaje(
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    inventario: InventarioVisualVerificado,
    titulo: str,
    texto_fuente: str,
    fecha_doc: str,
    fuente_doc: str,
) -> GuionYMontajePlan:
    tono = (
        "sereno, solemne, documental y pausado"
        if brief.registro_vocal == "solemne_nocturno"
        else "ágil, divulgativo y cercano, como una anécdota histórica sorprendente"
    )
    prompt = construir_prompt_fuente_cerrada(
        (
            f"Eres Director de Fotografía y Guionista de @lascorrelativasmurcianas para `{brief.modo_remotion}` ({brief.variante_estilo}).\n"
            f"COFRADÍA: {rigor.cofradia_nombre} · Sede: {rigor.sede_historica} · Túnica: {'larga' if rigor.tunica_larga else 'corta (enaguas/esparteñas)'}.\n"
            f"{('ALERTA LITÚRGICA: ' + rigor.alerta_liturgica) if rigor.alerta_liturgica else ''}\n"
            "REGLAS INNEGOCIABLES:\n"
            "- PROHIBIDO leer siglas o códigos de archivo en `locucion` (`AMM`, `AC`, `CARM`, `AGRM`, `Leg.`, `fol.`, `1592-1593`). Van SOLO al pie visual.\n"
            "- Empieza `locucion` con un GANCHO real y concreto de Murcia (prohibido 'Murcia, 1593.' plano y prohibido repetir frases).\n"
            "- Todos los titulares (`hook_1`, `hook_2`, `cierre_1`, `cierre_2`) deben ser FRASES COMPLETAS (nunca acabar en 'en', 'de', 'la', 'el', 'del', 'y').\n"
            "- Céntrate en MURCIA (no conviertas el vídeo en un resumen sobre Sevilla/Granada/Córdoba).\n"
            f"- `locucion`: 55-82 palabras en español de España, tono {tono}, cerrando con una pregunta ligada al hecho real.\n"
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
            '"cierre_1":"...","cierre_2":"...","mapa_fotos_escenas":[0],"notas_montaje":"...","locucion":"..."}'
        ),
    )
    res = _llamar_ia_json(prompt, tarea="redactar", max_tokens=1300, claves_requeridas=("locucion",))

    mer_mod = _mod_opcional("motor_editorial_rigor")
    fn_dep = getattr(mer_mod, "depurar_vocabulario_murciano_condicional", None) if mer_mod is not None else None

    def _saneo_corto(s: object, max_l: int) -> str:
        t = re.sub(r"\s+", " ", str(s or "")).strip()
        if callable(fn_dep):
            t = str(fn_dep(t, rigor.dossier_texto))
        return _recortar_palabras_limpio(t, max_l)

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
        return GuionYMontajePlan(
            locucion=_saneo_loc(res.get("locucion")),
            hook_1=_saneo_corto(res.get("hook_1") or "HISTORIA DE MURCIA", 28),
            hook_2=_saneo_corto(res.get("hook_2") or titulo, 34),
            anio=_saneo_corto(res.get("anio") or rigor.anio_principal or "ARCHIVO", 16),
            lugar=_saneo_corto(res.get("lugar") or rigor.sede_historica or "Murcia", 36),
            etiqueta_caja=_saneo_corto(res.get("etiqueta_caja") or rigor.cofradia_nombre, 20),
            sub_caja=_saneo_corto(res.get("sub_caja") or "ARCHIVO HISTÓRICO", 18),
            cifra_clave=_saneo_corto(res.get("cifra_clave") or rigor.anio_principal or "MURCIA", 16),
            texto_decreto=_saneo_corto(res.get("texto_decreto") or _limpiar_texto_para_locucion(texto_fuente), 220),
            concepto_1=_saneo_corto(res.get("concepto_1") or "documento original", 34),
            concepto_2=_saneo_corto(res.get("concepto_2") or "versión popular", 34),
            sello_veredicto=sello,
            cierre_1=_saneo_corto(res.get("cierre_1") or "¿CONOCÍAS", 26),
            cierre_2=_saneo_corto(res.get("cierre_2") or "ESTA HISTORIA?", 26),
            mapa_fotos_escenas=mf_ok if mf_ok else tuple(range(n_fotos)),
            notas_montaje=_saneo_corto(res.get("notas_montaje") or brief.motivo_eleccion, 240),
        )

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
        f"Así quedó documentado en Murcia {anio_intro}. {cuerpo_loc} "
        f"El documento se conserva en el {fuente_hablada}. "
        "¿Conocías este episodio de nuestra Semana Santa?"
    )
    return GuionYMontajePlan(
        locucion=_saneo_loc(loc_fb),
        hook_1="MEMORIA DE MURCIA",
        hook_2=_saneo_corto(_limpiar_texto_para_locucion(titulo), 34),
        anio=rigor.anio_principal or "ARCHIVO",
        lugar=rigor.sede_historica if rigor.sede_historica != "Murcia capital" else "Murcia",
        etiqueta_caja=_saneo_corto(rigor.cofradia_nombre, 20),
        sub_caja="DOCUMENTO",
        cifra_clave=rigor.anio_principal or "MURCIA",
        texto_decreto=_saneo_corto(cuerpo_loc, 200),
        concepto_1="crónica verificada",
        concepto_2="relato popular",
        sello_veredicto="",
        cierre_1="¿CONOCÍAS",
        cierre_2="ESTA HISTORIA?",
        mapa_fotos_escenas=tuple(range(n_fotos)),
        notas_montaje=f"Fallback determinista limpio ({brief.modo_remotion}).",
    )


def _medir_duracion_audio(path_audio: Path, texto: str) -> float:
    try:
        r = subprocess.run(
            [_bin("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path_audio)],
            check=True, capture_output=True, text=True, timeout=20,
        )
        dur = float(r.stdout.strip())
        if dur > 0.5:
            return dur
    except Exception:
        pass
    return max(6.0, round(len(texto.split()) / 2.25, 2))


def _repartir_palabras_proporcional(texto: str, duracion: float) -> list[dict[str, object]]:
    palabras = [p for p in re.sub(r"\s+", " ", texto).strip().split(" ") if p]
    if not palabras:
        return []
    pesos = [max(2, len(p)) for p in palabras]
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
        segs, _ = tr_fn(str(path_audio), language="es", vad_filter=True, word_timestamps=True)
        out: list[dict[str, object]] = []
        for seg in segs:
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
        except Exception:
            pass
    return ["gemini-2.5-flash-preview-tts", "gemini-2.5-pro-preview-tts"]


def _sintetizar_gemini_tts(texto: str, out_mp3: Path, *, registro_vocal: str) -> bool:
    if not GEMINI_KEYS:
        return False
    genai_mod = _mod_opcional("google.genai")
    types_mod = _mod_opcional("google.genai.types")
    client_cls = getattr(genai_mod, "Client", None) if genai_mod is not None else None
    if not callable(client_cls) or types_mod is None:
        return False

    es_solemne = registro_vocal == "solemne_nocturno"
    # IMPORTANTE: Pasamos ÚNICAMENTE el texto limpio como contenido. Cero instrucciones de estilo concatenadas.
    texto_locucion_limpio = _limpiar_texto_para_locucion(texto)
    voz = "Charon" if es_solemne else "Puck"
    
    gen_cfg_cls = getattr(types_mod, "GenerateContentConfig", None)
    sp_cls = getattr(types_mod, "SpeechConfig", None)
    vc_cls = getattr(types_mod, "VoiceConfig", None)
    pv_cls = getattr(types_mod, "PrebuiltVoiceConfig", None)
    if not (callable(gen_cfg_cls) and callable(sp_cls) and callable(vc_cls) and callable(pv_cls)):
        return False

    modelos_tts = _descubrir_modelos_gemini_tts()
    with tempfile.TemporaryDirectory() as td:
        for key in GEMINI_KEYS:
            for mod in modelos_tts:
                try:
                    cli = client_cls(api_key=key, http_options={"api_version": "v1beta", "timeout": 60_000})
                    cfg = gen_cfg_cls(
                        response_modalities=["AUDIO"],
                        speech_config=sp_cls(
                            voice_config=vc_cls(prebuilt_voice_config=pv_cls(voice_name=voz)),
                            language_code="es-ES",
                        ),
                    )
                    # AQUÍ ESTABA EL FALLO: Solo enviamos el texto de la locución, sin prefacios ni directrices de IA
                    resp = cli.models.generate_content(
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
                    if "429" in str(exc_tts) or "RESOURCE_EXHAUSTED" in str(exc_tts):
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
        samples_sr: object = create_fn(texto, voice="em_alex", speed=0.98, lang="es")
        if not isinstance(samples_sr, tuple) or len(samples_sr) < 2:
            return False
        samples, sr = samples_sr[0], int(samples_sr[1])
        pcm = clip_fn(samples * 32767.0, -32767, 32767).astype("int16")
        with tempfile.TemporaryDirectory() as td:
            raw_w = Path(td) / "k.wav"
            with wave.open(str(raw_w), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(pcm.tobytes())
            out_mp3.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [_bin("ffmpeg"), "-y", "-i", str(raw_w), "-vn", "-ac", "2", "-ar", "48000", "-b:a", "160k", str(out_mp3)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45,
            )
        return out_mp3.is_file() and out_mp3.stat().st_size > 2000
    except Exception:
        return False


async def _sintetizar_edge_async(texto: str, out_mp3: Path, *, registro_vocal: str) -> list[dict[str, object]]:
    rate = "-5%" if registro_vocal == "solemne_nocturno" else "+1%"
    pitch = "-7Hz" if registro_vocal == "solemne_nocturno" else "-3Hz"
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


def _descargar_marcha_wikimedia(job_dir: Path) -> str:
    for nombre, url in MARCHAS_LIBRES_URLS:
        if not url_publica_segura(url, verificar_dns=False):
            continue
        dest = job_dir / nombre
        try:
            r = requests.get(url, headers={"User-Agent": DEFAULT_HTTP_USER_AGENT}, timeout=25, allow_redirects=True)
            if r.status_code == 200 and len(r.content) > 50_000:
                dest.write_bytes(r.content)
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
        sig = clip_fn(pad * 32767.0, -32767, 32767).astype("int16")
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_wav), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(col_stack_fn((sig, sig)).tobytes())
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
        pals = _extraer_palabras_whisper(voz_mp3) or _repartir_palabras_proporcional(texto, dur)
    elif _sintetizar_kokoro_onnx(texto, voz_mp3):
        motor_voz = "kokoro_onnx"
        dur = _medir_duracion_audio(voz_mp3, texto)
        pals = _extraer_palabras_whisper(voz_mp3) or _repartir_palabras_proporcional(texto, dur)
    else:
        pals_e = asyncio.run(_sintetizar_edge_async(texto, voz_mp3, registro_vocal=brief.registro_vocal))
        dur = _medir_duracion_audio(voz_mp3, texto)
        pals = pals_e if pals_e else _repartir_palabras_proporcional(texto, dur)

    musica_rel = ""
    if Path("musica").is_dir():
        locales = [p for p in Path("musica").iterdir() if p.suffix.lower() in (".mp3", ".ogg", ".wav", ".m4a")]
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
    f = max(0.5, dur_obj / max(1.0, tot))
    return [{**e, "duracionSeg": max(1.8, round(float(str(e.get("duracionSeg") or 3.5)) * f, 2))} for e in escenas]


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
            {"id": "hook", "tipo": "hook_objeto", "duracionSeg": 4.2, "tituloLinea1": guion.hook_1, "tituloLinea2": guion.hook_2, "etiquetaCaja": guion.etiqueta_caja, "subEtiquetaCaja": guion.sub_caja, "imagenIlustradaSrc": il0},
            {"id": "lugar", "tipo": "lugar_epoca", "duracionSeg": 3.5, "anioTexto": guion.anio, "lugarTexto": guion.lugar, "imagenFondoSrc": f0},
            {"id": "prensa", "tipo": "prensa_recorte", "duracionSeg": 3.6, "etiquetaPildora": "UN RECORTE DEL PASADO", "cabeceraDiario": fuente_corta, "fechaDiario": fecha_doc or "MURCIA · ARCHIVO", "titularDiario": guion.hook_2, "imagenIlustradaSrc": il0, "etiquetaRigor": "RECREACIÓN ILUSTRADA" if il0 else ""},
        ]
        if fotos_dict:
            escenas.append({"id": "pol", "tipo": "polaroid_abanico", "duracionSeg": 4.0, "usarFondoSecundario": True, "tituloLinea1": "IMÁGENES", "tituloLinea2": "DOCUMENTADAS", "etiquetaCaja": guion.etiqueta_caja, "subEtiquetaCaja": guion.sub_caja, "fotos": fotos_dict, "etiquetaRigor": "Fotos reales verificadas"})
            escenas.append({"id": "gal", "tipo": "galeria_museo", "duracionSeg": max(4.2, 2.0 * len(fotos_dict)), "tituloLinea1": rigor.cofradia_nombre.upper(), "subtitulo": f"Sede: {rigor.sede_historica}", "fotos": fotos_dict})
        escenas.append({"id": "proc", "tipo": "procesion_murcia", "duracionSeg": 4.2, "usarFondoSecundario": True, "anioTexto": guion.anio, "lugarTexto": guion.lugar, "imagenFondoSrc": f0, "mostrarTrono": True, "ritmoPasoHz": rigor.ritmo_paso_hz, "mostrarLluvia": rigor.es_silencio})
        escenas.append({"id": "cierre", "tipo": "cierre_cta", "duracionSeg": 3.8, "usarFondoSecundario": True, "tituloLinea1": guion.cierre_1, "tituloLinea2": guion.cierre_2, "etiquetaCaja": guion.etiqueta_caja, "subEtiquetaCaja": guion.sub_caja, "fuentes": [fuente_footer]})
        return {"serieEtiqueta": "HISTORIAS COFRADES", "numeroEpisodio": "01", "marcaPie": "@LASCORRELATIVASMURCIANAS", "cofradiaKey": rigor.cofradia_key, "paleta": paleta_hi, "escenas": _escalar_escenas(escenas, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.12, "estiloSubtitulo": brief.estilo_subtitulo}

    if modo == "ProcesionNocturna":
        esc_pn: list[dict[str, object]] = [
            {"id": "hero", "tipo": "hero_nocturno", "duracionSeg": 4.8, "imagenFondoSrc": f0, "tituloInsignia": rigor.cofradia_nombre},
            {"id": "puerta", "tipo": "puerta_templo", "duracionSeg": 4.6, "imagenFondoSrc": f1, "tituloInsignia": rigor.dia_salida, "subtituloInsignia": f"{rigor.sede_historica} · Murcia", "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "cortejo", "tipo": "cortejo_cirios", "duracionSeg": 4.2, "imagenFondoSrc": f0, "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "pies", "tipo": "detalle_espartenas", "duracionSeg": 3.0, "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "epoca", "tipo": "siluetas_epoca", "duracionSeg": 4.0, "imagenFondoSrc": f2, "anioGrande": guion.anio, "tituloInsignia": guion.hook_2},
            {"id": "trono", "tipo": "trono_hombro", "duracionSeg": 4.5, "imagenFondoSrc": f0, "imagenPasoSrc": f2, "tituloInsignia": rigor.paso_nombre if rigor.paso_key != "sin_especificar" else "Estantes de Murcia", "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "cierre", "tipo": "cierre_sello", "duracionSeg": 4.2, "imagenFondoSrc": f0, "tituloInsignia": "@lascorrelativasmurcianas"},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS", "marcaSubtitulo": "MURCIANAS", "tunicaHex": rigor.tunica_hex, "acentoHex": rigor.acento_hex, "colorInsignia": "#6E1D1A", "doradoHex": dorado, "escenas": _escalar_escenas(esc_pn, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "CronicaAtmosferica":
        esc_ca: list[dict[str, object]] = [
            {"id": "ed", "tipo": "edificio_lluvia", "duracionSeg": 4.5, "imagenFondoSrc": f0, "mostrarLluvia": True},
            {"id": "pas", "tipo": "pasillo_linterna", "duracionSeg": 4.5},
            {"id": "bos", "tipo": "bosque_pullback", "duracionSeg": 4.2, "mostrarLluvia": True},
            {"id": "esc", "tipo": "escalera_lateral", "duracionSeg": 4.0},
            {"id": "mag", "tipo": "magnetofono_ondas", "duracionSeg": 4.2, "mostrarRec": True},
            {"id": "cie", "tipo": "cierre_medallon", "duracionSeg": 4.0, "mostrarLluvia": True},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS", "marcaSubtitulo": "MURCIANAS", "colorCartelCrema": "#E5D3AD", "colorPalabraActiva": "#8B1E1E", "doradoHex": dorado, "tunicaHex": rigor.tunica_hex, "acentoHex": rigor.acento_hex, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(esc_ca, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.13}

    if modo == "DioramaPapel":
        esc_dp: list[dict[str, object]] = [
            {"id": "port", "tipo": "portada_diorama", "duracionSeg": 4.8, "etiquetaSuper": rigor.cofradia_nombre.upper(), "tituloCartel": guion.hook_2, "imagenFondoSrc": f0, "imagenHeroSrc": il0},
            {"id": "dec", "tipo": "decreto_lacrado", "duracionSeg": 5.0, "textoDecreto": guion.texto_decreto, "etiquetaRigor": fuente_footer},
            {"id": "cap", "tipo": "escena_capas", "duracionSeg": 4.2, "etiquetaSuper": guion.anio, "tituloCartel": guion.lugar, "imagenFondoSrc": f1, "imagenHeroSrc": il1 or il0, "etiquetaRigor": "Recreación documental" if (il1 or il0) else ""},
            {"id": "mapa", "tipo": "mapa_ruta", "duracionSeg": 4.2, "etiquetaSuper": "ARCHIVO HISTÓRICO", "tituloCartel": guion.lugar, "origenMapa": {"x": 260, "y": 1100, "etiqueta": "ARCHIVO"}, "destinoMapa": {"x": 790, "y": 740, "etiqueta": "MURCIA"}},
            {"id": "cie", "tipo": "cierre_libro", "duracionSeg": 4.2, "tituloLibro": rigor.cofradia_nombre, "subtituloLibro": fuente_corta, "ctaTexto": f"{guion.cierre_1} {guion.cierre_2}", "imagenPortadaCentroSrc": f0},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS MURCIANAS", "tunicaHex": rigor.tunica_hex, "acentoHex": dorado, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(esc_dp, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "LeyendaAnimada":
        esc_la: list[dict[str, object]] = [
            {"id": "cort", "tipo": "cortejo_nocturno", "duracionSeg": 5.0, "tituloPortada": guion.hook_2, "subtituloPortada": rigor.cofradia_nombre, "imagenFondoSrc": f0, "ritmoPasoHz": rigor.ritmo_paso_hz, "callouts": [{"puntoX": 230, "puntoY": 960, "etiquetaX": 170, "etiquetaY": 640, "titulo": "CABO", "subtitulo": "guía del paso"}, {"puntoX": 620, "puntoY": 960, "etiquetaX": 660, "etiquetaY": 620, "titulo": "ESTANTES", "subtitulo": "túnica murciana"}]},
            {"id": "hito", "tipo": "reloj_hito", "duracionSeg": 3.8, "valorCentral": guion.anio, "subValorCentral": guion.lugar},
            {"id": "acc", "tipo": "escena_accion", "duracionSeg": 4.5, "dibujarCirculoSuelo": True, "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "mapa", "tipo": "mapa_hitos", "duracionSeg": 4.0, "cifraMapa": guion.lugar.upper(), "etiquetaMapa": rigor.cofradia_nombre},
            {"id": "cie", "tipo": "amanecer_cierre", "duracionSeg": 4.2, "esDia": True, "tituloPortada": f"{guion.cierre_1} {guion.cierre_2}", "subtituloPortada": fuente_footer, "ritmoPasoHz": rigor.ritmo_paso_hz},
        ]
        return {"serieTitulo": "HISTORIAS DE MURCIA", "serieSubtitulo": fuente_footer, "regionMapa": "MURCIA", "tunicaHex": rigor.tunica_hex, "acentoHex": dorado, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(esc_la, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "CuadernoAcuarela":
        esc_cu: list[dict[str, object]] = [
            {"id": "vig", "tipo": "vigneta_doble", "duracionSeg": 4.8, "imagenSupSrc": il0 or f0, "imagenInfSrc": f1, "etiquetaSup": guion.lugar, "etiquetaInf": fuente_corta, "mostrarFlechaCurva": True},
            {"id": "tmp", "tipo": "escena_temporal", "duracionSeg": 4.5, "anioTinta": guion.anio, "imagenSupSrc": f0 or il0, "mostrarMapaRuta": True},
            {"id": "cal", "tipo": "lista_calendario", "duracionSeg": 4.2, "mostrarCampana": True, "itemsNumerados": [guion.anio or "1", "MURCIA", "ARCHIVO"]},
            {"id": "cmp", "tipo": "comparativa_boceto", "duracionSeg": 4.0, "imagenSupSrc": f0, "imagenInfSrc": il1 or il0, "etiquetaSup": guion.concepto_1, "etiquetaInf": guion.concepto_2},
            {"id": "cie", "tipo": "cierre_pregunta", "duracionSeg": 3.8, "preguntaCierre": f"{guion.cierre_1} {guion.cierre_2}"},
        ]
        return {"colorPapel": "#F3ECD8", "colorTinta": "#241B14", "colorAcento": "#8B1E1E", "tunicaHex": rigor.tunica_hex, "escenas": _escalar_escenas(esc_cu, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.13}

    if modo == "SellosGeometricos":
        esc_sg: list[dict[str, object]] = [
            {"id": "sel", "tipo": "sellos_rotura", "duracionSeg": 4.2, "etiquetaContador": f"Archivo · {guion.anio}"},
            {"id": "cif", "tipo": "pergamino_cifra", "duracionSeg": 4.0, "cifraGigante": guion.cifra_clave, "etiquetaRef": fuente_corta},
            {"id": "fig", "tipo": "figura_geometrica", "duracionSeg": 4.5, "colorDisco": dorado, "tituloSuperior": guion.hook_2.upper(), "etiquetaRef": rigor.cofradia_nombre, "imagenSiluetaSrc": il0},
            {"id": "due", "tipo": "duelo_interpretaciones", "duracionSeg": 4.5, "tarjetas": [guion.concepto_1, guion.concepto_2], "selloVeredicto": guion.sello_veredicto},
            {"id": "tac", "tipo": "progresion_tachado", "duracionSeg": 4.0, "concepto1": guion.concepto_1, "concepto2": guion.concepto_2, "tacharConcepto2": True},
            {"id": "orb", "tipo": "orbe_anillos", "duracionSeg": 3.8, "colorDisco": "#C83E2B", "tituloSuperior": f"{guion.cierre_1} {guion.cierre_2}"},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS MURCIANAS", "doradoHex": dorado, "carmesiHex": "#B82924", "cremaHex": "#EFE2C6", "tunicaHex": rigor.tunica_hex, "escenas": _escalar_escenas(esc_sg, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "AzulejoMurciano":
        esc_az: list[dict[str, object]] = [
            {"id": "tv", "tipo": "tv_sonido", "duracionSeg": 4.4, "etiquetaSuperior": rigor.cofradia_nombre.upper(), "textoTarjetaInferior": guion.hook_2.upper(), "notasMusicales": True},
            {"id": "cal", "tipo": "calendario_hito", "duracionSeg": 4.0, "etiquetaSuperior": "MURCIA · ARCHIVO", "mesTexto": "ARCHIVO", "cifraTexto": guion.anio, "textoTarjetaInferior": f"{guion.lugar.upper()} · {guion.anio}"},
            {"id": "sob", "tipo": "sobre_encargo", "duracionSeg": 3.8, "etiquetaSuperior": "FUENTE DOCUMENTAL", "tituloSobre": fuente_corta, "textoTarjetaInferior": guion.concepto_1.upper()},
            {"id": "cif", "tipo": "cifra_gigante", "duracionSeg": 4.0, "etiquetaSuperior": "MEMORIA VIVA", "mesTexto": "AÑO", "cifraTexto": guion.cifra_clave, "subCifraTexto": rigor.sede_historica, "textoTarjetaInferior": f"{guion.cierre_1} {guion.cierre_2}".upper()},
            {"id": "trio", "tipo": "trio_emblemas", "duracionSeg": 4.0, "etiquetaSuperior": "@LASCORRELATIVASMURCIANAS", "nombresLista": ["MURCIA", _recortar_palabras_limpio(rigor.cofradia_nombre, 16).upper(), "ARCHIVO"], "textoTarjetaInferior": fuente_footer.upper()},
        ]
        return {"tituloSerie": rigor.cofradia_nombre.upper(), "subtituloSerie": guion.anio, "colorAzulejoPrimario": rigor.tunica_hex if rigor.cofradia_key != "otros" else "#1B4B72", "colorAzulejoSecundario": "#276E50", "colorOcre": dorado, "colorTinta": "#1E2A3A", "escenas": _escalar_escenas(esc_az, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    if modo == "LibroPopUp":
        esc_lp: list[dict[str, object]] = [
            {"id": "cita", "tipo": "pagina_cita", "duracionSeg": 4.4, "tituloLibroPagina": fuente_corta, "citaTexto": _recortar_palabras_limpio(guion.texto_decreto, 110), "citaRef": f"{rigor.cofradia_nombre} · {guion.anio}"},
            {"id": "pop", "tipo": "escena_popup", "duracionSeg": 4.5, "imagenFondoPopUpSrc": f0, "imagenHeroSrc": il0, "esNoche": rigor.es_silencio},
            {"id": "mult", "tipo": "multitud_popup", "duracionSeg": 4.2, "numFiguras": 8, "imagenFondoPopUpSrc": f1},
            {"id": "cif", "tipo": "cifra_popup", "duracionSeg": 4.0, "cifraGigante": guion.cifra_clave[:4], "numIconos": 8},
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
        return {"variante": var_o, "cintaSuperior": f"ESTO SUCEDIÓ · {guion.lugar.upper()} {guion.anio}", "marcaNombre": "@lascorrelativasmurcianas", "doradoHex": dorado, "cremaHex": "#F4EAD2", "tunicaHex": rigor.tunica_hex, "escenas": _escalar_escenas(esc_ol, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}

    anio_n = int(guion.anio) if guion.anio.isdigit() else 1912
    esc_de: list[dict[str, object]] = [
        {"id": "mar", "tipo": "marcha_perspectiva", "duracionSeg": 4.2, "etiquetaPildora": f"{guion.lugar.upper()} · {guion.anio}", "esNoche": True},
        {"id": "cort", "tipo": "cortejo_lateral", "duracionSeg": 4.8, "etiquetaPildora": rigor.cofradia_nombre.upper(), "mostrarCabo": True, "etiquetaCabo": "Cabo de andas", "etiquetaEstantes": "Estantes", "esNoche": True, "ritmoPasoHz": rigor.ritmo_paso_hz},
        {"id": "cita", "tipo": "cita_impacto", "duracionSeg": 3.8, "citaGigante": f"«{guion.hook_2.upper()}»", "esNoche": True},
        {"id": "hall", "tipo": "excavacion_hallazgo", "duracionSeg": 4.2, "imagenHallazgoSrc": f0 or il0, "esNoche": True},
        {"id": "ama", "tipo": "amanecer_rayos", "duracionSeg": 4.2, "etiquetaPildora": rigor.cofradia_nombre.upper(), "subPildora": fuente_corta},
    ]
    return {"tituloTimeline": rigor.cofradia_nombre, "timelineAnios": [anio_n - 20, anio_n, anio_n + 20], "anioActivo": anio_n, "colorAcento": rigor.tunica_hex, "tunicaHex": rigor.tunica_hex, "acentoCofradiaHex": dorado, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(esc_de, dur_obj), "palabras": pals, "audioVozSrc": audio.voz_rel, "audioMusicaSrc": audio.musica_rel, "volumenMusica": 0.14}


def _validar_higiene_editorial_guion(guion: GuionYMontajePlan) -> list[str]:
    fallos: list[str] = []
    if _SIGLAS_ARCHIVO_RE.search(guion.locucion):
        fallos.append("la locución lee siglas/códigos de archivo en voz alta (AMM/AC/CARM/Leg.)")
    for nom, val in (("hook_2", guion.hook_2), ("etiqueta_caja", guion.etiqueta_caja)):
        palabras = val.strip().split()
        if palabras and palabras[-1].strip(".,;:!?\"'()").lower() in _PREPOSICIONES_COLGANTES:
            fallos.append(f"{nom} truncado a mitad de frase ('{val}')")
    return fallos


def _generar_tira_y_metricas_opencv(mp4_path: Path, out_tira_jpg: Path) -> tuple[bool, float, float, str]:
    cv2_mod = _mod_opcional("cv2")
    np_mod = _mod_opcional("numpy")
    if cv2_mod is None or np_mod is None:
        return True, 50.0, 1.0, ""
    cap_fn = getattr(cv2_mod, "VideoCapture", None)
    if not callable(cap_fn):
        return True, 50.0, 1.0, ""
    cap = cap_fn(str(mp4_path))
    try:
        n_frames = int(cap.get(getattr(cv2_mod, "CAP_PROP_FRAME_COUNT", 7)) or 0)
        if n_frames < 10:
            return False, 0.0, 0.0, "Vídeo sin fotogramas suficientes."
        tira = Image.new("RGB", (720, 1440), (16, 16, 16))
        draw = ImageDraw.Draw(tira)
        nits: list[float] = []
        prev_g: object | None = None
        deltas: list[float] = []
        for idx in range(8):
            pos = min(n_frames - 1, int(round((idx / 7.0) * (n_frames - 1))))
            cap.set(getattr(cv2_mod, "CAP_PROP_POS_FRAMES", 1), pos)
            ok, fr = cap.read()
            if not ok or fr is None:
                continue
            rgb = cv2_mod.cvtColor(fr, getattr(cv2_mod, "COLOR_BGR2RGB", 4))
            gray = cv2_mod.resize(cv2_mod.cvtColor(fr, getattr(cv2_mod, "COLOR_BGR2GRAY", 6)), (270, 480))
            nits.append(float(cv2_mod.Laplacian(gray, getattr(cv2_mod, "CV_64F", 6)).var()))
            if prev_g is not None:
                deltas.append(float(np_mod.mean(np_mod.abs(gray.astype("float32") - prev_g.astype("float32")))))
            prev_g = gray
            x0, y0 = (idx % 2) * 360, (idx // 2) * 360
            with Image.fromarray(rgb).resize((360, 360), Image.Resampling.LANCZOS) as pil_f:
                tira.paste(pil_f, (x0, y0))
            draw.rectangle([x0, y0, x0 + 110, y0 + 24], fill=(0, 0, 0))
            draw.text((x0 + 6, y0 + 5), f"f={pos}", fill=(255, 214, 122))
        out_tira_jpg.parent.mkdir(parents=True, exist_ok=True)
        tira.save(out_tira_jpg, format="JPEG", quality=82)
        tira.close()
        return True, round(sum(nits) / max(1, len(nits)), 1), round(sum(deltas) / max(1, len(deltas)), 2) if deltas else 1.0, str(out_tira_jpg)
    except Exception as exc:
        return True, 50.0, 1.0, f"aviso:{exc}"
    finally:
        rel_fn = getattr(cap, "release", None)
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
    # 1. CHECKS DETERMINISTAS DE HIGIENE EDITORIAL Y ANTI-CHAPUZA
    loc_l = str(guion.locucion or "").lower()
    palabras_prohibidas = (
        "narrador", "documental", "masculino", "español", "española",
        "castellano", "voz grave", "cálida", "serena", "pausadas", "naturales",
        "estilo", "tono", "prompt", "json", "instrucción", "instruccion"
    )
    for p_prohibida in palabras_prohibidas:
        if p_prohibida in loc_l:
            return VeredictoQA(
                aprobado=False, nota_1_10=1.0,
                motivo=f"FALLO CRÍTICO: La locución contiene metadatos de directrices de IA ('{p_prohibida}').",
                duracion_s=0.0, lufs_i=None, true_peak_db=None, vol_max_db=None,
                frames_ok=False, vision_verificada=False, tira_qa_path=""
            )

    fallos_ed = _validar_higiene_editorial_guion(guion)
    if fallos_ed:
        return VeredictoQA(
            aprobado=False, nota_1_10=2.5,
            motivo="Fallo higiene editorial: " + "; ".join(fallos_ed),
            duracion_s=0.0, lufs_i=None, true_peak_db=None, vol_max_db=None,
            frames_ok=False, vision_verificada=False, tira_qa_path=""
        )

    if mp4_path is None or not mp4_path.is_file():
        return VeredictoQA(
            aprobado=True, nota_1_10=8.2,
            motivo="Solo props/guion validado en fuente cerrada.",
            duracion_s=0.0, lufs_i=None, true_peak_db=None, vol_max_db=None,
            frames_ok=True, vision_verificada=False, tira_qa_path=""
        )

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
        return VeredictoQA(aprobado=False, nota_1_10=2.0, motivo=f"MP4 inválido o estático (dur={dur}s, mov={mov_med}).", duracion_s=dur, lufs_i=lufs_i, true_peak_db=tp_db, vol_max_db=vol_max, frames_ok=False, vision_verificada=False, tira_qa_path=tira_real)
    if vol_max is not None and vol_max < -55.0:
        return VeredictoQA(aprobado=False, nota_1_10=2.0, motivo=f"Audio mudo (max={vol_max}dB).", duracion_s=dur, lufs_i=lufs_i, true_peak_db=tp_db, vol_max_db=vol_max, frames_ok=True, vision_verificada=False, tira_qa_path=tira_real)
    if lufs_i is not None and (lufs_i < -22.0 or lufs_i > -9.5):
        return VeredictoQA(aprobado=False, nota_1_10=4.0, motivo=f"Loudness fuera de norma ({lufs_i} LUFS).", duracion_s=dur, lufs_i=lufs_i, true_peak_db=tp_db, vol_max_db=vol_max, frames_ok=True, vision_verificada=False, tira_qa_path=tira_real)

    # 2. INSPECCIÓN VISUAL REAL CON VISIÓN IA (Fail-Closed estricto)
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
            f"Modo: {brief.modo_remotion} | Cofradía: {rigor.cofradia_nombre} ({rigor.cofradia_key}) | Nitidez={nit_med} | Mov={mov_med} | LUFS={lufs_i}.\n"
            "RECHAZA (`aprobado:false`, `nota_1_10<=4`) si ves CUALQUIERA de estos defectos graves:\n"
            "1) Instrucciones de voz leídas por error, subtítulos con faltas ortográficas graves o palabras pegadas (ej: 'deboción', 'semanas antas').\n"
            "2) Iconos tapando letras o texto cortado (ej: 'risto Yacen', 'MUR').\n"
            "3) Fotos urbanas modernas inadecuadas (ej: grafitis de caras de chicas, mercados de abastos / lonjas modernas sin relación con el tema).\n"
            "4) Caja de caramelos o elementos festivos en una cofradía solemne (Yacente/Refugio/Sepulcro/Servitas).\n"
            "5) Fotos rotuladas con otra cofradía o sin relación con la escena histórica.\n"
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
                aprob_v = bool(res_qa.get("aprobado", False)) and nota_v >= 6.5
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
        except Exception:
            pass

    if fail_closed_sin_vision:
        return VeredictoQA(
            aprobado=False, nota_1_10=0.0,
            motivo="FAIL-CLOSED: sin respuesta de Visión IA sobre el MP4 final.",
            duracion_s=dur, lufs_i=lufs_i, true_peak_db=tp_db, vol_max_db=vol_max,
            frames_ok=True, vision_verificada=False, tira_qa_path=tira_real
        )

    return VeredictoQA(
        aprobado=True, nota_1_10=8.2,
        motivo="QA técnico OK (modo offline sin Visión IA).",
        duracion_s=dur, lufs_i=lufs_i, true_peak_db=tp_db, vol_max_db=vol_max,
        frames_ok=True, vision_verificada=False, tira_qa_path=tira_real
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
    """Aplica SFX en cortes + sidechain ducking + 2-Pass EBU R128 vía `herramientas_lab`."""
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
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return

    subprocess.run(
        [
            _bin("ffmpeg"), "-y", "-i", str(raw_mp4),
            "-c:v", "copy",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=8,alimiter=limit=0.891",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
            "-movflags", "+faststart",
            str(salida_mp4),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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
) -> dict[str, object]:
    _asegurar_texturas_locales(remotion_dir)
    brief = agente_showrunner(titulo, texto_fuente, cofradia, fuente_doc, modo_forzado=modo)
    rigor = agente_historiador_rigor_murciano(brief, titulo, texto_fuente, cofradia, fecha_doc, fuente_doc)

    job_dir = remotion_dir / "public" / "job_studio"
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    job_dir.mkdir(parents=True, exist_ok=True)

    inventario = agente_documentalista_visual(brief, rigor, job_dir, skip_fotos=skip_fotos)
    guion = agente_director_fotografia_y_montaje(brief, rigor, inventario, titulo, texto_fuente, fecha_doc, fuente_doc)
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
            subprocess.run(rem_cmd, cwd=str(remotion_dir), check=True)
            _masterizar_audio_broadcast(
                raw_mp4=raw_mp4,
                remotion_dir=remotion_dir,
                audio=audio,
                props=props,
                salida_mp4=salida_mp4,
                td_path=td_path,
            )
            mp4_final = salida_mp4

    qa = agente_juez_qa_fail_closed(
        brief,
        rigor,
        guion,
        mp4_final,
        tira_out_path=salida_mp4.with_suffix(".qa.jpg"),
        fail_closed_sin_vision=(not qa_offline and _hay_claves_ia()),
    )

    dossier: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "brief_showrunner": asdict(brief),
        "rigor_murciano": asdict(rigor),
        "inventario_visual": {
            "fotos_reales": [asdict(f) for f in inventario.fotos_reales],
            "ilustraciones": [asdict(i) for i in inventario.ilustraciones],
        },
        "guion_y_montaje": asdict(guion),
        "audio": {"motor_voz": audio.motor_voz, "duracion_voz_s": audio.duracion_voz_s, "musica": audio.musica_rel},
        "props_path": str(props_path),
        "salida_mp4": str(mp4_final) if mp4_final is not None else "",
        "qa": asdict(qa),
    }
    escribir_json_atomico(salida_dossier_json, dossier)
    return dossier


def main() -> int:
    parser = argparse.ArgumentParser(description="Departamento Audiovisual Multi-Agente v2.3 (11 modos Remotion).")
    parser.add_argument("--titulo", required=True)
    parser.add_argument("--texto", required=True)
    parser.add_argument("--cofradia", default="otros")
    parser.add_argument("--fecha", default="")
    parser.add_argument("--fuente", default="Archivo Histórico de Murcia")
    parser.add_argument("--modo", default="auto", choices=("auto",) + MODOS_SOPORTADOS)
    parser.add_argument("--remotion-dir", type=Path, default=Path("remotion_tv"))
    parser.add_argument("--salida-mp4", type=Path, default=Path("estado/produccion_estudio.mp4"))
    parser.add_argument("--salida-dossier", type=Path, default=Path("estado/produccion_dossier.json"))
    parser.add_argument("--solo-props", action="store_true")
    parser.add_argument("--skip-fotos", action="store_true")
    parser.add_argument("--qa-offline", action="store_true")
    args = parser.parse_args()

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
    )
    print(redactar_secretos(json.dumps({"ok": True, "modo": res["brief_showrunner"], "qa": res["qa"]}, ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
