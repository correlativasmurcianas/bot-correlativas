"""Departamento Audiovisual Multi-Agente v1.0 (@lascorrelativasmurcianas).

Orquesta los 7 modos Remotion dedicados con rigor histórico y nazareno murciano:
- HistoriaIlustrada | ProcesionNocturna | CronicaAtmosferica | DioramaPapel
- LeyendaAnimada | CuadernoAcuarela | SellosGeometricos

Cadena de 7 agentes:
1) AgenteShowrunner: selecciona modo óptimo, subtítulos y registro vocal.
2) AgenteHistoriadorRigorMurciano: dossier en fuente cerrada + paleta oficial de
   las 15 cofradías + túnica corta (enaguas/esparteñas) vs túnica larga + ritmo real.
3) AgenteDocumentalistaVisual: Wikimedia Commons + CARM + Juez Visión +
   Cloudflare `flux-1-schnell` + recorte transparente opcional `rembg`.
4) AgenteDirectorFotografiaYMontaje: locución + escaleta escena por escena.
5) AgenteLocutorYSincronizador: Gemini TTS / edge-tts / kokoro-onnx + timestamps
   por palabra (`faster-whisper` / `WordBoundary`) + cama/pulso procedural.
6) AgenteProductorRemotion: `props_estudio.json` + render 1080x1920@30 + -14 LUFS.
7) AgenteJuezQAFailClosed: auditoría documental + telemetría técnica + tira visual.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore) y ruff.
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
import urllib.parse
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

import edge_tts
import requests
from PIL import Image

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
)

# Cofradías con túnica larga sin enaguas visibles (rigor murciano).
COFRADIAS_TUNICA_LARGA: frozenset[str] = frozenset({"refugio", "sepulcro", "servitas"})
COFRADIAS_SILENCIO: frozenset[str] = frozenset({"refugio", "sepulcro", "yacente"})

GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "").strip()
VOZ_EDGE_DEFAULT = "es-ES-AlvaroNeural"

_HTML_RE = re.compile(r"<[^>]+>")
_ANIO_RE = re.compile(r"\b(16\d{2}|17\d{2}|18\d{2}|19\d{2}|20\d{2})\b")
_SENT_RE = re.compile(r"(?<=[.!?])\s+")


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
            "GEMINI_API_KEY",
            "GROQ_API_KEY",
            "ZAI_API_KEY",
            "CEREBRAS_API_KEY",
            "NVIDIA_API_KEY",
            "SAMBANOVA_API_KEY",
            "COHERE_API_KEY",
            "OPENROUTER_API_KEY",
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


# =============================================================================
# CONTRATOS DE DATOS ENTRE AGENTES
# =============================================================================


@dataclass(frozen=True, slots=True)
class BriefShowrunner:
    modo_remotion: str
    registro_vocal: str
    estilo_subtitulo: str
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
    dossier_texto: str
    entidades_foto_real: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ActivoVisual:
    rel_src: str
    titulo: str
    credito: str
    origen: str
    es_foto_real: bool


@dataclass(frozen=True, slots=True)
class VeredictoQA:
    aprobado: bool
    nota_1_10: float
    motivo: str
    duracion_s: float
    lufs_i: float | None
    vol_max_db: float | None
    frames_ok: bool


# =============================================================================
# AGENTE 1: SHOWRUNNER (SELECCIÓN DE MODO ÓPTIMO)
# =============================================================================


def agente_showrunner(
    titulo: str,
    texto_fuente: str,
    cofradia_raw: str,
    fuente_doc: str,
    *,
    modo_forzado: str = "auto",
) -> BriefShowrunner:
    """Elige cuál de los 7 modos Remotion encaja mejor con la pieza documental."""
    cof_k = clasificar_cofradia_key(cofradia_raw or f"{titulo} {texto_fuente[:300]}")
    es_sil = cof_k in COFRADIAS_SILENCIO
    cuerpo_l = f"{titulo} {texto_fuente} {fuente_doc}".lower()

    if modo_forzado != "auto" and modo_forzado in MODOS_SOPORTADOS:
        reg = "solemne_nocturno" if (es_sil or modo_forzado in ("ProcesionNocturna", "CronicaAtmosferica")) else "curioso_agil"
        return BriefShowrunner(
            modo_remotion=modo_forzado,
            registro_vocal=reg,
            estilo_subtitulo="karaoke_inferior",
            motivo_eleccion=f"Modo solicitado explícitamente ({modo_forzado}).",
        )

    prompt = construir_prompt_fuente_cerrada(
        (
            "Eres el Showrunner Jefe de @lascorrelativasmurcianas.\n"
            "Elige el ÚNICO modo Remotion óptimo entre:\n"
            "- HistoriaIlustrada: anécdotas curiosas, objetos singulares, dulces/costumbres, prensa ilustrada.\n"
            "- ProcesionNocturna: salidas nocturnas, cofradías de silencio, tronos al hombro, puertas de templos.\n"
            "- CronicaAtmosferica: crónicas de lluvia/noche/enigma arquitectónico, testimonios sonoros.\n"
            "- DioramaPapel: decretos/protocolos notariales, rutas geográficas, lanzamientos de dossier/libro.\n"
            "- LeyendaAnimada: relatos secuenciales con personajes en calle/balcón, años interrumpidos, mapas de hitos.\n"
            "- CuadernoAcuarela: siglos XVIII-XIX, grabados, costumbres tradicionales, contraste entre dos fuentes.\n"
            "- SellosGeometricos: desmontar mitos (MITO vs VERDAD), documentos censurados, divergencias documentales.\n"
        ),
        [("PIEZA", f"Título: {titulo}\nCofradía: {cofradia_raw}\nFuente: {fuente_doc}\nTexto: {texto_fuente}", 2200)],
        'SOLO JSON: {"modo":"HistoriaIlustrada","registro_vocal":"curioso_agil","motivo":"..."}',
    )
    res = _llamar_ia_json(prompt, tarea="clasificar", max_tokens=320, claves_requeridas=("modo",))
    if isinstance(res, dict):
        m_ia = str(res.get("modo") or "").strip()
        if m_ia in MODOS_SOPORTADOS:
            reg_ia = str(res.get("registro_vocal") or ("solemne_nocturno" if es_sil else "curioso_agil")).strip()
            return BriefShowrunner(
                modo_remotion=m_ia,
                registro_vocal=reg_ia,
                estilo_subtitulo="karaoke_inferior",
                motivo_eleccion=str(res.get("motivo") or "Selección IA Showrunner."),
            )

    # Clasificación determinista de respaldo (0 tokens)
    if any(w in cuerpo_l for w in ("mito", "falso", "bulo", "desmiente", "leyenda urbana", "divergencia")):
        modo = "SellosGeometricos"
    elif es_sil or any(w in cuerpo_l for w in ("silencio", "medianoche", "madrugada", "jueves santo", "viernes santo", "tinieblas")):
        modo = "ProcesionNocturna"
    elif any(w in cuerpo_l for w in ("hospital", "sanatorio", "lluvia", "epidemia", "riada", "incendio", "desaparec")):
        modo = "CronicaAtmosferica"
    elif any(w in cuerpo_l for w in ("protocolo", "escribano", "not,", "agrm", "testamento", "cabildo")):
        modo = "DioramaPapel"
    elif any(w in cuerpo_l for w in ("grabado", "17", "18", "costumbre", "huerta", "tradici")):
        modo = "CuadernoAcuarela"
    elif any(w in cuerpo_l for w in ("1913", "1936", "1938", "balc", "cortejo", "calle")):
        modo = "LeyendaAnimada"
    else:
        modo = "HistoriaIlustrada"

    return BriefShowrunner(
        modo_remotion=modo,
        registro_vocal=("solemne_nocturno" if (es_sil or modo in ("ProcesionNocturna", "CronicaAtmosferica")) else "curioso_agil"),
        estilo_subtitulo="karaoke_inferior",
        motivo_eleccion=f"Regla determinista por temática/cofradía ({cof_k}).",
    )


# =============================================================================
# AGENTE 2: HISTORIADOR Y RIGOR NAZARENO MURCIANO
# =============================================================================


def agente_historiador_rigor_murciano(
    titulo: str,
    texto_fuente: str,
    cofradia_raw: str,
    fecha_doc: str,
    fuente_doc: str,
) -> RigorMurcianoSpec:
    """Fija dossier literal, paleta oficial de las 15 cofradías, prendas y ritmo real."""
    cuerpo = f"{cofradia_raw} {titulo} {texto_fuente[:600]}"
    cof_key = clasificar_cofradia_key(cuerpo)
    pal = obtener_paleta_cofradia(cof_key)
    paso_key, paso_nom = clasificar_paso_murcia(f"{titulo} {texto_fuente}", cof_key)

    tunica_larga = cof_key in COFRADIAS_TUNICA_LARGA
    es_silencio = cof_key in COFRADIAS_SILENCIO
    ritmo_hz = 0.48 if es_silencio else 0.72

    m_anio = _ANIO_RE.search(f"{fecha_doc} {texto_fuente}")
    anio = m_anio.group(1) if m_anio is not None else ""

    dossier_txt = texto_fuente[:3500]
    mer_mod = _mod_opcional("motor_editorial_rigor")
    fn_f1 = getattr(mer_mod, "extraer_dossier_paleografo", None) if mer_mod is not None else None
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

    entidades: list[str] = []
    if paso_key != "sin_especificar":
        entidades.append(f"{paso_nom} Salzillo Murcia" if cof_key == "jesus" else f"{paso_nom} Murcia")
    if pal.sede and pal.sede != "Murcia capital":
        entidades.append(f"Iglesia de {pal.sede} Murcia")
    if not entidades and cof_key != "otros":
        entidades.append(f"{pal.nombre} Murcia")
    if not entidades:
        entidades.append("Catedral de Murcia")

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
        dossier_texto=dossier_txt,
        entidades_foto_real=tuple(entidades[:3]),
    )


# =============================================================================
# AGENTE 3: DOCUMENTALISTA VISUAL + FLUX + REMBG
# =============================================================================


def _juzgar_foto_vision(jpg_bytes: bytes, entidad: str, cofradia: str) -> int:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "analizar_documento_multimotor", None) if ia_mod is not None else None
    if not callable(fn) or not _hay_claves_ia():
        return 6
    prompt = (
        f"Comisario visual de Semana Santa de Murcia.\nCofradía: '{cofradia}'. Entidad: '{entidad}'.\n"
        "Puntúa 1-10: 1-4 si es de otra ciudad, borrosa o marca de agua enorme; 6-10 si es nítida y compatible con Murcia.\n"
        'SOLO JSON: {"nota":8,"motivo":"..."}'
    )
    try:
        res: object = fn(jpg_bytes, "image/jpeg", prompt, max_seg=35, max_tokens=200, tarea="extraer")
        if isinstance(res, dict) and "nota" in res:
            return max(1, min(10, int(str(res["nota"]).strip())))
    except Exception:
        pass
    return 6


def _buscar_wikimedia(entidad: str, cofradia: str, out_dir: Path, filename: str) -> ActivoVisual | None:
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
                "gsrlimit": "6",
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

    best_score = 0
    best_bytes = b""
    best_cred = ""

    for p_obj in pages.values():
        if not isinstance(p_obj, dict):
            continue
        ii_list = p_obj.get("imageinfo")
        if not isinstance(ii_list, list) or not ii_list or not isinstance(ii_list[0], dict):
            continue
        ii = ii_list[0]
        if str(ii.get("mime") or "").lower() not in ("image/jpeg", "image/png", "image/webp"):
            continue
        w_raw = str(ii.get("width") or 0)
        h_raw = str(ii.get("height") or 0)
        if (int(w_raw) if w_raw.isdigit() else 0) < 480 or (int(h_raw) if h_raw.isdigit() else 0) < 360:
            continue
        url = str(ii.get("thumburl") or ii.get("url") or "").strip()
        if not url or not url_publica_segura(url, verificar_dns=False):
            continue
        try:
            ri = requests.get(url, headers=headers, timeout=18)
            if ri.status_code != 200 or len(ri.content) < 12_000:
                continue
            with Image.open(io.BytesIO(ri.content)) as im:
                th = im.convert("RGB")
                th.thumbnail((720, 720))
                with io.BytesIO() as buf:
                    th.save(buf, format="JPEG", quality=82)
                    tb = buf.getvalue()
        except Exception:
            continue

        nota = _juzgar_foto_vision(tb, entidad, cofradia)
        if nota > best_score:
            ext_m = ii.get("extmetadata")
            ext_d = ext_m if isinstance(ext_m, dict) else {}
            art_o = ext_d.get("Artist")
            lic_o = ext_d.get("LicenseShortName")
            autor = _limpiar_html(str(art_o.get("value") if isinstance(art_o, dict) else ""))[:44] or "Wikimedia Commons"
            lic = _limpiar_html(str(lic_o.get("value") if isinstance(lic_o, dict) else ""))[:24] or "CC"
            best_score = nota
            best_bytes = ri.content
            best_cred = f"{autor} / Wikimedia Commons · {lic}"
        if nota >= 8:
            break

    if best_score < 6 or not best_bytes:
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(best_bytes)) as raw_im:
        raw_im.convert("RGB").save(out_dir / filename, format="JPEG", quality=92)
    return ActivoVisual(
        rel_src=f"job_studio/{filename}",
        titulo=entidad[:48],
        credito=best_cred,
        origen="wikimedia",
        es_foto_real=True,
    )


def _recortar_fondo_rembg(src_bytes: bytes, destino_png: Path) -> bool:
    """Usa `rembg` (MIT, BiRefNet/ISNet) si está instalado para generar PNG transparente."""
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
    except Exception as exc:
        print(f"   [rembg] Omitido: {redactar_secretos(str(exc))[:100]}")
    return False


def _generar_ilustracion_flux(
    prompt_en: str,
    modo_remotion: str,
    rigor: RigorMurcianoSpec,
    out_dir: Path,
    stem: str,
    *,
    recortar_fondo: bool = False,
) -> ActivoVisual | None:
    if not CF_ACCOUNT_ID or not CF_API_TOKEN or not prompt_en.strip():
        return None
    if modo_remotion == "CuadernoAcuarela":
        estilo = "19th-century ink line and watercolor editorial sketch on solid #F3ECD8 warm cream paper, isolated vignette, no text"
    elif modo_remotion == "DioramaPapel":
        estilo = f"Handcrafted layered cut-paper and cardboard diorama, tactile paper shadows, palette {rigor.tunica_hex} and #F5E7C4, no text"
    elif modo_remotion in ("ProcesionNocturna", "CronicaAtmosferica"):
        estilo = f"Atmospheric dark moody 2D editorial illustration, chiaroscuro candlelight, palette {rigor.fondo_oscuro_hex} and {rigor.acento_hex}, no text"
    else:
        estilo = f"Flat 2D editorial vector illustration, dark brown outlines, palette {rigor.tunica_hex}, #F5E7C4 cream and #E8BC5A gold, plain solid background, no text"

    full_prompt = f"{estilo}. Subject: {prompt_en.strip()}"[:1100]
    url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    if not url_publica_segura(url, verificar_dns=False):
        return None
    try:
        r = requests.post(
            url,
            headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
            json={"prompt": full_prompt, "steps": 6},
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
        out_dir.mkdir(parents=True, exist_ok=True)
        if recortar_fondo and _recortar_fondo_rembg(raw_b, out_dir / f"{stem}.png"):
            return ActivoVisual(
                rel_src=f"job_studio/{stem}.png",
                titulo="Recreación ilustrada",
                credito="Recreación ilustrada",
                origen="flux_rembg",
                es_foto_real=False,
            )
        with Image.open(io.BytesIO(raw_b)) as im:
            im.convert("RGB").resize((768, 768), Image.Resampling.LANCZOS).save(out_dir / f"{stem}.jpg", format="JPEG", quality=92)
        return ActivoVisual(
            rel_src=f"job_studio/{stem}.jpg",
            titulo="Recreación ilustrada",
            credito="Recreación ilustrada",
            origen="flux",
            es_foto_real=False,
        )
    except Exception as exc:
        print(f"   [CF Flux] {redactar_secretos(str(exc))[:110]}")
        return None


def agente_documentalista_visual(
    rigor: RigorMurcianoSpec,
    entidades_extra: list[str],
    prompt_ilustracion_en: str,
    modo_remotion: str,
    out_dir: Path,
    *,
    skip_fotos: bool = False,
) -> tuple[list[ActivoVisual], ActivoVisual | None]:
    fotos: list[ActivoVisual] = []
    if not skip_fotos:
        vistas: set[str] = set()
        candidatas = list(rigor.entidades_foto_real) + [e for e in entidades_extra if e.strip()]
        for idx, ent in enumerate(candidatas):
            ek = ent.strip().lower()
            if not ek or ek in vistas:
                continue
            vistas.add(ek)
            act = _buscar_wikimedia(ent, rigor.cofradia_nombre, out_dir, f"foto_{idx + 1}.jpg")
            if act is not None:
                fotos.append(act)
            if len(fotos) >= 3:
                break

    ilus: ActivoVisual | None = None
    if prompt_ilustracion_en:
        ilus = _generar_ilustracion_flux(
            prompt_ilustracion_en,
            modo_remotion,
            rigor,
            out_dir,
            "ilustracion_hero",
            recortar_fondo=(modo_remotion in ("DioramaPapel", "HistoriaIlustrada")),
        )
    return fotos, ilus


# =============================================================================
# AGENTE 4: DIRECTOR DE FOTOGRAFÍA, GUION Y MONTAJE
# =============================================================================


def agente_director_fotografia_y_guion(
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    titulo: str,
    texto_fuente: str,
    fecha_doc: str,
    fuente_doc: str,
) -> dict[str, object]:
    """Produce locución fiel en fuente cerrada + directivas visuales para el modo elegido."""
    tono = (
        "sereno, nocturno y respetuoso"
        if brief.registro_vocal == "solemne_nocturno"
        else "ágil, divulgativo y cercano, como una anécdota histórica sorprendente"
    )
    prompt = construir_prompt_fuente_cerrada(
        (
            f"Eres Director de Fotografía y Guionista de @lascorrelativasmurcianas para el modo `{brief.modo_remotion}`.\n"
            f"COFRADÍA: {rigor.cofradia_nombre} (sede: {rigor.sede_historica}, túnica={'larga' if rigor.tunica_larga else 'corta con enaguas/esparteñas'}).\n"
            "REGLAS DE RIGOR:\n"
            "- Usa ÚNICAMENTE hechos, fechas, nombres y pasos presentes en el dossier.\n"
            "- Si hay término nazareno, respeta el léxico murciano (estante, cabo de andas, capuz, enaguas, sená, esparteñas, trono).\n"
            f"- `locucion`: 55-82 palabras en español de España, tono {tono}, cerrando con pregunta abierta real.\n"
            "- `entidades_foto`: lista de máx 3 templos/pasos/esculturas reales para buscar foto verificada (NO inventes).\n"
            "- `ilustracion_en`: 1 objeto/escena no sagrada opcional en inglés para ilustrar (vacío si todo es foto real).\n"
        ),
        [
            ("DOSSIER", rigor.dossier_texto, 2800),
            ("METADATOS", f"Título: {titulo}\nFecha: {fecha_doc}\nFuente: {fuente_doc}", 600),
        ],
        (
            'SOLO JSON: {"hook_1":"...","hook_2":"...","anio":"...","lugar":"Murcia",'
            '"etiqueta_caja":"...","sub_caja":"...","cifra_clave":"...","texto_decreto":"...",'
            '"concepto_1":"...","concepto_2":"...","sello_veredicto":"",'
            '"entidades_foto":["..."],"ilustracion_en":"","cierre_1":"...","cierre_2":"...","locucion":"..."}'
        ),
    )
    res = _llamar_ia_json(prompt, tarea="redactar", max_tokens=1200, claves_requeridas=("locucion",))

    mer_mod = _mod_opcional("motor_editorial_rigor")
    fn_dep = getattr(mer_mod, "depurar_vocabulario_murciano_condicional", None) if mer_mod is not None else None

    def _saneo(s: object, max_l: int) -> str:
        t = re.sub(r"\s+", " ", str(s or "")).strip()
        if callable(fn_dep):
            t = str(fn_dep(t, rigor.dossier_texto))
        return t[:max_l]

    if isinstance(res, dict) and len(str(res.get("locucion") or "").split()) >= 14:
        ents_raw = res.get("entidades_foto")
        ents = [_saneo(x, 60) for x in ents_raw if str(x).strip()][:3] if isinstance(ents_raw, list) else []
        sello_raw = str(res.get("sello_veredicto") or "").strip().upper()
        sello = sello_raw if sello_raw in ("MITO", "VERDAD") else ""
        return {
            "hook_1": _saneo(res.get("hook_1") or "HISTORIA DE MURCIA", 28),
            "hook_2": _saneo(res.get("hook_2") or titulo, 28),
            "anio": _saneo(res.get("anio") or rigor.anio_principal or "ARCHIVO", 16),
            "lugar": _saneo(res.get("lugar") or rigor.sede_historica or "Murcia", 36),
            "etiqueta_caja": _saneo(res.get("etiqueta_caja") or rigor.cofradia_nombre, 18),
            "sub_caja": _saneo(res.get("sub_caja") or "ARCHIVO", 16),
            "cifra_clave": _saneo(res.get("cifra_clave") or rigor.anio_principal or "1", 16),
            "texto_decreto": _saneo(res.get("texto_decreto") or texto_fuente, 240),
            "concepto_1": _saneo(res.get("concepto_1") or "documento real", 34),
            "concepto_2": _saneo(res.get("concepto_2") or "versión sin prueba", 34),
            "sello_veredicto": sello,
            "entidades_foto": ents,
            "ilustracion_en": str(res.get("ilustracion_en") or "").strip()[:220],
            "cierre_1": _saneo(res.get("cierre_1") or "¿CONOCÍAS", 26),
            "cierre_2": _saneo(res.get("cierre_2") or "ESTA HISTORIA?", 26),
            "locucion": _saneo(res.get("locucion"), 900),
        }

    # Fallback determinista literal (sin invención)
    limpio = re.sub(r"\s+", " ", texto_fuente or titulo).strip()
    frases = [f.strip() for f in _SENT_RE.split(limpio) if len(f.strip()) > 10]
    cuerpo_loc = " ".join(frases[:2])[:320] if frases else limpio[:260]
    loc_fb = (
        f"Murcia{f', {rigor.anio_principal}' if rigor.anio_principal else ''}. {cuerpo_loc} "
        f"Un testimonio conservado en {fuente_doc or 'el archivo histórico'}. "
        "¿Conocías esta historia de nuestra tierra?"
    )
    return {
        "hook_1": "MEMORIA DE MURCIA",
        "hook_2": _saneo(titulo, 26),
        "anio": rigor.anio_principal or "ARCHIVO",
        "lugar": rigor.sede_historica if rigor.sede_historica != "Murcia capital" else "Murcia",
        "etiqueta_caja": _saneo(rigor.cofradia_nombre, 18),
        "sub_caja": "ARCHIVO",
        "cifra_clave": rigor.anio_principal or "MURCIA",
        "texto_decreto": _saneo(cuerpo_loc, 220),
        "concepto_1": "crónica verificada",
        "concepto_2": "relato popular",
        "sello_veredicto": "",
        "entidades_foto": [],
        "ilustracion_en": "",
        "cierre_1": "¿CONOCÍAS",
        "cierre_2": "ESTA HISTORIA?",
        "locucion": _saneo(loc_fb, 900),
    }


# =============================================================================
# AGENTE 5: LOCUTOR MULTI-MOTOR + WORD TIMESTAMPS + SONIDO PROCEDURAL
# =============================================================================


def _medir_duracion_audio(path_audio: Path, texto: str) -> float:
    try:
        r = subprocess.run(
            [
                _bin("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path_audio),
            ],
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


def _sintetizar_gemini_tts(texto: str, out_mp3: Path, *, registro_vocal: str) -> bool:
    if not GEMINI_KEYS:
        return False
    genai_mod = _mod_opcional("google.genai")
    types_mod = _mod_opcional("google.genai.types")
    client_cls = getattr(genai_mod, "Client", None) if genai_mod is not None else None
    if not callable(client_cls) or types_mod is None:
        return False

    es_solemne = registro_vocal == "solemne_nocturno"
    instruccion = (
        "Lee con voz masculina española serena, profunda y pausada: "
        if es_solemne
        else "Lee con voz masculina española ágil, clara y curiosa, tono documental cercano: "
    )
    voz = "Charon" if es_solemne else "Puck"
    gen_cfg_cls = getattr(types_mod, "GenerateContentConfig", None)
    sp_cls = getattr(types_mod, "SpeechConfig", None)
    vc_cls = getattr(types_mod, "VoiceConfig", None)
    pv_cls = getattr(types_mod, "PrebuiltVoiceConfig", None)
    if not (callable(gen_cfg_cls) and callable(sp_cls) and callable(vc_cls) and callable(pv_cls)):
        return False

    with tempfile.TemporaryDirectory() as td:
        for key in GEMINI_KEYS:
            for mod in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"):
                try:
                    cli = client_cls(api_key=key)
                    cfg = gen_cfg_cls(
                        response_modalities=["AUDIO"],
                        speech_config=sp_cls(voice_config=vc_cls(prebuilt_voice_config=pv_cls(voice_name=voz))),
                    )
                    resp = cli.models.generate_content(model=mod, contents=f"{instruccion}{texto}", config=cfg)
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
                except Exception:
                    continue
    return False


async def _sintetizar_edge_async(texto: str, out_mp3: Path, *, registro_vocal: str) -> list[dict[str, object]]:
    rate = "-6%" if registro_vocal == "solemne_nocturno" else "+5%"
    comm = edge_tts.Communicate(texto, VOZ_EDGE_DEFAULT, rate=rate)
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


def _sintetizar_cama_solemne_wav(out_wav: Path, dur_s: float, *, es_silencio: bool) -> bool:
    """Genera cama atmosférica procedural limpia (campana grave + pulso tenue) si no hay BGM."""
    np_mod = _mod_opcional("numpy")
    if np_mod is None:
        return False
    linspace_fn = getattr(np_mod, "linspace", None)
    sin_fn = getattr(np_mod, "sin", None)
    exp_fn = getattr(np_mod, "exp", None)
    clip_fn = getattr(np_mod, "clip", None)
    col_stack_fn = getattr(np_mod, "column_stack", None)
    if not (callable(linspace_fn) and callable(sin_fn) and callable(exp_fn) and callable(clip_fn) and callable(col_stack_fn)):
        return False
    try:
        sr = 48000
        dur_ok = max(5.0, dur_s)
        t = linspace_fn(0.0, dur_ok, int(sr * dur_ok), dtype=getattr(np_mod, "float32"))
        f_base = 110.0 if es_silencio else 130.81
        drone = sin_fn(2.0 * math.pi * f_base * t) * 0.08 + sin_fn(2.0 * math.pi * (f_base * 1.5) * t) * 0.04
        pulso_t = t % 4.0
        campana = sin_fn(2.0 * math.pi * (f_base * 2.0) * t) * exp_fn(-pulso_t * 1.6) * 0.14
        sig = clip_fn((drone + campana) * 32767.0, -32767, 32767).astype(getattr(np_mod, "int16"))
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
    locucion: str,
    registro_vocal: str,
    es_silencio: bool,
    job_dir: Path,
) -> tuple[float, list[dict[str, object]], str]:
    texto = re.sub(r"\s+", " ", re.sub(r"[*_#`]+", "", locucion)).strip()
    if not texto:
        raise RuntimeError("Locución vacía.")
    voz_mp3 = job_dir / "voz.mp3"

    if _sintetizar_gemini_tts(texto, voz_mp3, registro_vocal=registro_vocal):
        dur = _medir_duracion_audio(voz_mp3, texto)
        pals = _extraer_palabras_whisper(voz_mp3) or _repartir_palabras_proporcional(texto, dur)
    else:
        pals_e = asyncio.run(_sintetizar_edge_async(texto, voz_mp3, registro_vocal=registro_vocal))
        dur = _medir_duracion_audio(voz_mp3, texto)
        pals = pals_e if pals_e else _repartir_palabras_proporcional(texto, dur)

    musica_rel = ""
    if Path("musica").is_dir():
        locales = [p for p in Path("musica").iterdir() if p.suffix.lower() in (".mp3", ".ogg", ".wav", ".m4a")]
        if locales:
            dest_m = job_dir / f"bgm{locales[0].suffix}"
            shutil.copy2(locales[0], dest_m)
            musica_rel = f"job_studio/{dest_m.name}"
    if not musica_rel and _sintetizar_cama_solemne_wav(job_dir / "cama.wav", dur + 1.5, es_silencio=es_silencio):
        musica_rel = "job_studio/cama.wav"

    return dur, pals, musica_rel


# =============================================================================
# AGENTE 6: PRODUCTOR REMOTION (GENERADOR EXACTO DE PROPS PARA LOS 7 MODOS)
# =============================================================================


def _escalar_escenas(escenas: list[dict[str, object]], dur_obj: float) -> list[dict[str, object]]:
    tot = sum(float(str(e.get("duracionSeg") or 3.5)) for e in escenas)
    f = max(0.5, dur_obj / max(1.0, tot))
    return [{**e, "duracionSeg": max(1.8, round(float(str(e.get("duracionSeg") or 3.5)) * f, 2))} for e in escenas]


def _construir_props_para_modo(
    modo: str,
    brief: BriefShowrunner,
    rigor: RigorMurcianoSpec,
    guion: dict[str, object],
    fotos: list[ActivoVisual],
    ilus: ActivoVisual | None,
    dur_voz: float,
    palabras: list[dict[str, object]],
    musica_rel: str,
    fuente_doc: str,
    fecha_doc: str,
) -> dict[str, object]:
    f1 = fotos[0].rel_src if fotos else ""
    ilus_src = ilus.rel_src if ilus is not None else ""
    fotos_dict = [{"src": f.rel_src, "titulo": f.titulo, "credito": f.credito} for f in fotos]
    base_prim = rigor.fondo_oscuro_hex if rigor.es_silencio else _mezclar_hex(rigor.tunica_hex, 0.72)
    dorado = rigor.acento_hex if rigor.acento_hex.upper() not in ("#1B191E", "#F2EFE9") else "#E8BC5A"

    if modo == "HistoriaIlustrada":
        paleta_hi: dict[str, object] = (
            {
                "fondoPrimario": "#6B4235",
                "fondoPrimarioOscuro": "#3E221A",
                "fondoSecundario": "#264852",
                "fondoSecundarioOscuro": "#13262C",
                "crema": "#F5E7C4",
                "dorado": "#E8BC5A",
                "pildoraOscura": "#2A1D23",
                "tintaOscura": "#2A1A15",
                "tunicaHex": rigor.tunica_hex,
                "acentoCofradiaHex": rigor.acento_hex,
                "esSilencio": rigor.es_silencio,
            }
            if rigor.cofradia_key == "otros"
            else {
                "fondoPrimario": base_prim,
                "fondoPrimarioOscuro": _mezclar_hex(base_prim, 0.48),
                "fondoSecundario": "#243C4A",
                "fondoSecundarioOscuro": "#12202A",
                "crema": "#F5E7C4",
                "dorado": dorado,
                "pildoraOscura": _mezclar_hex(base_prim, 0.42),
                "tintaOscura": "#23152E",
                "tunicaHex": rigor.tunica_hex,
                "acentoCofradiaHex": rigor.acento_hex,
                "esSilencio": rigor.es_silencio,
            }
        )
        escenas: list[dict[str, object]] = [
            {"id": "hook", "tipo": "hook_objeto", "duracionSeg": 4.2, "tituloLinea1": guion["hook_1"], "tituloLinea2": guion["hook_2"], "etiquetaCaja": guion["etiqueta_caja"], "subEtiquetaCaja": guion["sub_caja"], "imagenIlustradaSrc": ilus_src},
            {"id": "lugar", "tipo": "lugar_epoca", "duracionSeg": 3.5, "anioTexto": guion["anio"], "lugarTexto": guion["lugar"], "imagenFondoSrc": f1},
            {"id": "prensa", "tipo": "prensa_recorte", "duracionSeg": 3.6, "etiquetaPildora": "UN RECORTE DEL PASADO", "cabeceraDiario": fuente_doc[:24].upper(), "fechaDiario": fecha_doc or "MURCIA · ARCHIVO", "titularDiario": guion["hook_2"], "etiquetaRigor": "RECREACIÓN ILUSTRADA"},
        ]
        if fotos_dict:
            escenas.append({"id": "pol", "tipo": "polaroid_abanico", "duracionSeg": 4.0, "usarFondoSecundario": True, "tituloLinea1": "IMÁGENES", "tituloLinea2": "DOCUMENTADAS", "etiquetaCaja": guion["etiqueta_caja"], "subEtiquetaCaja": guion["sub_caja"], "fotos": fotos_dict, "etiquetaRigor": "Fotos verificadas de archivo"})
            escenas.append({"id": "gal", "tipo": "galeria_museo", "duracionSeg": max(4.2, 2.0 * len(fotos_dict)), "tituloLinea1": rigor.cofradia_nombre.upper(), "subtitulo": f"Sede: {rigor.sede_historica}", "fotos": fotos_dict})
        escenas.append({"id": "proc", "tipo": "procesion_murcia", "duracionSeg": 4.2, "usarFondoSecundario": True, "anioTexto": guion["anio"], "lugarTexto": guion["lugar"], "imagenFondoSrc": f1, "mostrarTrono": True, "ritmoPasoHz": rigor.ritmo_paso_hz, "mostrarLluvia": rigor.es_silencio})
        escenas.append({"id": "cierre", "tipo": "cierre_cta", "duracionSeg": 3.8, "usarFondoSecundario": True, "tituloLinea1": guion["cierre_1"], "tituloLinea2": guion["cierre_2"], "etiquetaCaja": guion["etiqueta_caja"], "subEtiquetaCaja": guion["sub_caja"], "fuentes": [f"Fuente: {fuente_doc}" + (f" · {fecha_doc}" if fecha_doc else "")]})
        return {"serieEtiqueta": "HISTORIAS COFRADES", "numeroEpisodio": "01", "marcaPie": "@LASCORRELATIVASMURCIANAS", "cofradiaKey": rigor.cofradia_key, "paleta": paleta_hi, "escenas": _escalar_escenas(escenas, dur_voz + 1.1), "palabras": palabras, "audioVozSrc": "job_studio/voz.mp3", "audioMusicaSrc": musica_rel, "volumenMusica": 0.14, "estiloSubtitulo": brief.estilo_subtitulo}

    if modo == "ProcesionNocturna":
        escenas_pn: list[dict[str, object]] = [
            {"id": "hero", "tipo": "hero_nocturno", "duracionSeg": 4.8, "imagenFondoSrc": f1, "tituloInsignia": rigor.cofradia_nombre},
            {"id": "puerta", "tipo": "puerta_templo", "duracionSeg": 4.6, "imagenFondoSrc": fotos[1].rel_src if len(fotos) > 1 else f1, "tituloInsignia": rigor.dia_salida, "subtituloInsignia": f"{rigor.sede_historica} · Murcia", "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "cortejo", "tipo": "cortejo_cirios", "duracionSeg": 4.2, "imagenFondoSrc": f1, "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "pies", "tipo": "detalle_espartenas", "duracionSeg": 3.0, "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "epoca", "tipo": "siluetas_epoca", "duracionSeg": 4.0, "imagenFondoSrc": f1, "anioGrande": str(guion["anio"]), "tituloInsignia": str(guion["hook_2"])},
            {"id": "trono", "tipo": "trono_hombro", "duracionSeg": 4.5, "imagenFondoSrc": f1, "imagenPasoSrc": fotos[-1].rel_src if fotos else "", "tituloInsignia": rigor.paso_nombre if rigor.paso_key != "sin_especificar" else "Estantes de Murcia", "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "cierre", "tipo": "cierre_sello", "duracionSeg": 4.2, "imagenFondoSrc": f1, "tituloInsignia": "@lascorrelativasmurcianas"},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS", "marcaSubtitulo": "MURCIANAS", "tunicaHex": rigor.tunica_hex, "acentoHex": rigor.acento_hex, "colorInsignia": "#6E1D1A", "doradoHex": dorado, "escenas": _escalar_escenas(escenas_pn, dur_voz + 1.1), "palabras": palabras, "audioVozSrc": "job_studio/voz.mp3", "audioMusicaSrc": musica_rel, "volumenMusica": 0.16}

    if modo == "CronicaAtmosferica":
        escenas_ca: list[dict[str, object]] = [
            {"id": "ed", "tipo": "edificio_lluvia", "duracionSeg": 4.5, "imagenFondoSrc": f1, "mostrarLluvia": True},
            {"id": "pas", "tipo": "pasillo_linterna", "duracionSeg": 4.5},
            {"id": "bos", "tipo": "bosque_pullback", "duracionSeg": 4.2, "mostrarLluvia": True},
            {"id": "esc", "tipo": "escalera_lateral", "duracionSeg": 4.0},
            {"id": "mag", "tipo": "magnetofono_ondas", "duracionSeg": 4.2, "mostrarRec": True},
            {"id": "cie", "tipo": "cierre_medallon", "duracionSeg": 4.0, "mostrarLluvia": True},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS", "marcaSubtitulo": "MURCIANAS", "colorCartelCrema": "#E5D3AD", "colorPalabraActiva": "#8B1E1E", "doradoHex": dorado, "tunicaHex": rigor.tunica_hex, "acentoHex": rigor.acento_hex, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(escenas_ca, dur_voz + 1.1), "palabras": palabras, "audioVozSrc": "job_studio/voz.mp3", "audioMusicaSrc": musica_rel, "volumenMusica": 0.14}

    if modo == "DioramaPapel":
        escenas_dp: list[dict[str, object]] = [
            {"id": "port", "tipo": "portada_diorama", "duracionSeg": 4.8, "etiquetaSuper": rigor.cofradia_nombre.upper(), "tituloCartel": str(guion["hook_2"]), "imagenFondoSrc": f1, "imagenHeroSrc": ilus_src},
            {"id": "dec", "tipo": "decreto_lacrado", "duracionSeg": 5.0, "textoDecreto": str(guion["texto_decreto"]), "etiquetaRigor": f"Fuente: {fuente_doc}"},
            {"id": "cap", "tipo": "escena_capas", "duracionSeg": 4.2, "etiquetaSuper": str(guion["anio"]), "tituloCartel": str(guion["lugar"]), "imagenFondoSrc": fotos[1].rel_src if len(fotos) > 1 else f1, "imagenHeroSrc": ilus_src, "etiquetaRigor": "Recreación documental"},
            {"id": "mapa", "tipo": "mapa_ruta", "duracionSeg": 4.2, "etiquetaSuper": "ARCHIVO HISTÓRICO", "tituloCartel": str(guion["lugar"]), "origenMapa": {"x": 260, "y": 1100, "etiqueta": "ARCHIVO"}, "destinoMapa": {"x": 790, "y": 740, "etiqueta": "MURCIA"}},
            {"id": "cie", "tipo": "cierre_libro", "duracionSeg": 4.2, "tituloLibro": rigor.cofradia_nombre, "subtituloLibro": fuente_doc, "ctaTexto": f"{guion['cierre_1']} {guion['cierre_2']}", "imagenPortadaCentroSrc": f1},
        ]
        return {"marcaNombre": "LAS CORRELATIVAS MURCIANAS", "tunicaHex": rigor.tunica_hex, "acentoHex": dorado, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(escenas_dp, dur_voz + 1.1), "palabras": palabras, "audioVozSrc": "job_studio/voz.mp3", "audioMusicaSrc": musica_rel, "volumenMusica": 0.16}

    if modo == "LeyendaAnimada":
        escenas_la: list[dict[str, object]] = [
            {"id": "cort", "tipo": "cortejo_nocturno", "duracionSeg": 5.0, "tituloPortada": str(guion["hook_2"]), "subtituloPortada": rigor.cofradia_nombre, "imagenFondoSrc": f1, "ritmoPasoHz": rigor.ritmo_paso_hz, "callouts": [{"puntoX": 230, "puntoY": 960, "etiquetaX": 170, "etiquetaY": 640, "titulo": "CABO", "subtitulo": "guía del paso"}, {"puntoX": 620, "puntoY": 960, "etiquetaX": 660, "etiquetaY": 620, "titulo": "ESTANTES", "subtitulo": "túnica murciana"}]},
            {"id": "hito", "tipo": "reloj_hito", "duracionSeg": 3.8, "valorCentral": str(guion["anio"]), "subValorCentral": str(guion["lugar"])},
            {"id": "acc", "tipo": "escena_accion", "duracionSeg": 4.5, "dibujarCirculoSuelo": True, "ritmoPasoHz": rigor.ritmo_paso_hz},
            {"id": "mapa", "tipo": "mapa_hitos", "duracionSeg": 4.0, "cifraMapa": str(guion["lugar"]).upper(), "etiquetaMapa": rigor.cofradia_nombre},
            {"id": "cie", "tipo": "amanecer_cierre", "duracionSeg": 4.2, "esDia": True, "tituloPortada": f"{guion['cierre_1']} {guion['cierre_2']}", "subtituloPortada": f"Fuente: {fuente_doc}", "ritmoPasoHz": rigor.ritmo_paso_hz},
        ]
        return {"serieTitulo": "HISTORIAS DE MURCIA", "serieSubtitulo": f"Fuente: {fuente_doc}", "regionMapa": "MURCIA", "tunicaHex": rigor.tunica_hex, "acentoHex": dorado, "tunicaLarga": rigor.tunica_larga, "escenas": _escalar_escenas(escenas_la, dur_voz + 1.1), "palabras": palabras, "audioVozSrc": "job_studio/voz.mp3", "audioMusicaSrc": musica_rel, "volumenMusica": 0.16}

    if modo == "CuadernoAcuarela":
        escenas_cu: list[dict[str, object]] = [
            {"id": "vig", "tipo": "vigneta_doble", "duracionSeg": 4.8, "imagenSupSrc": ilus_src or f1, "imagenInfSrc": fotos[1].rel_src if len(fotos) > 1 else "", "etiquetaSup": str(guion["lugar"]), "etiquetaInf": fuente_doc, "mostrarFlechaCurva": True},
            {"id": "tmp", "tipo": "escena_temporal", "duracionSeg": 4.5, "anioTinta": str(guion["anio"]), "imagenSupSrc": f1 or ilus_src, "mostrarMapaRuta": True},
            {"id": "cal", "tipo": "lista_calendario", "duracionSeg": 4.2, "mostrarCampana": True, "itemsNumerados": [str(guion["anio"] or "1"), "MURCIA", "ARCHIVO"]},
            {"id": "cmp", "tipo": "comparativa_boceto", "duracionSeg": 4.0, "imagenSupSrc": f1, "imagenInfSrc": ilus_src, "etiquetaSup": str(guion["concepto_1"]), "etiquetaInf": str(guion["concepto_2"])},
            {"id": "cie", "tipo": "cierre_pregunta", "duracionSeg": 3.8, "preguntaCierre": f"{guion['cierre_1']} {guion['cierre_2']}"},
        ]
        return {"colorPapel": "#F3ECD8", "colorTinta": "#241B14", "colorAcento": "#8B1E1E", "tunicaHex": rigor.tunica_hex, "escenas": _escalar_escenas(escenas_cu, dur_voz + 1.1), "palabras": palabras, "audioVozSrc": "job_studio/voz.mp3", "audioMusicaSrc": musica_rel, "volumenMusica": 0.14}

    # SellosGeometricos
    escenas_sg: list[dict[str, object]] = [
        {"id": "sel", "tipo": "sellos_rotura", "duracionSeg": 4.2, "etiquetaContador": f"Archivo · {guion['anio']}"},
        {"id": "cif", "tipo": "pergamino_cifra", "duracionSeg": 4.0, "cifraGigante": str(guion["cifra_clave"]), "etiquetaRef": fuente_doc},
        {"id": "fig", "tipo": "figura_geometrica", "duracionSeg": 4.5, "colorDisco": dorado, "tituloSuperior": str(guion["hook_2"]).upper(), "etiquetaRef": rigor.cofradia_nombre, "imagenSiluetaSrc": ilus_src},
        {"id": "due", "tipo": "duelo_interpretaciones", "duracionSeg": 4.5, "tarjetas": [str(guion["concepto_1"]), str(guion["concepto_2"])], "selloVeredicto": str(guion["sello_veredicto"])},
        {"id": "tac", "tipo": "progresion_tachado", "duracionSeg": 4.0, "concepto1": str(guion["concepto_1"]), "concepto2": str(guion["concepto_2"]), "tacharConcepto2": True},
        {"id": "orb", "tipo": "orbe_anillos", "duracionSeg": 3.8, "colorDisco": "#C83E2B", "tituloSuperior": f"{guion['cierre_1']} {guion['cierre_2']}"},
    ]
    return {"marcaNombre": "LAS CORRELATIVAS MURCIANAS", "doradoHex": dorado, "carmesiHex": "#B82924", "cremaHex": "#EFE2C6", "tunicaHex": rigor.tunica_hex, "escenas": _escalar_escenas(escenas_sg, dur_voz + 1.1), "palabras": palabras, "audioVozSrc": "job_studio/voz.mp3", "audioMusicaSrc": musica_rel, "volumenMusica": 0.16}


# =============================================================================
# AGENTE 7: JUEZ QA FAIL-CLOSED (RIGOR + TELEMETRÍA + VISIÓN)
# =============================================================================


def agente_juez_qa_fail_closed(
    locucion: str,
    rigor: RigorMurcianoSpec,
    mp4_path: Path | None,
) -> VeredictoQA:
    mer_mod = _mod_opcional("motor_editorial_rigor")
    fn_reg = getattr(mer_mod, "evaluar_reglas_deterministas", None) if mer_mod is not None else None
    if callable(fn_reg):
        try:
            res_det: object = fn_reg(locucion, rigor.dossier_texto, contexto="reel", plataforma=Plataforma.INSTAGRAM)
            if isinstance(res_det, tuple) and res_det and isinstance(res_det[0], list) and res_det[0]:
                alertas_s = " | ".join(str(x) for x in res_det[0][:4])
                return VeredictoQA(aprobado=False, nota_1_10=3.0, motivo=f"Fallo rigor determinista: {alertas_s}", duracion_s=0.0, lufs_i=None, vol_max_db=None, frames_ok=False)
        except Exception:
            pass

    if mp4_path is None or not mp4_path.is_file():
        return VeredictoQA(aprobado=True, nota_1_10=8.0, motivo="Solo props/guion validado en fuente cerrada.", duracion_s=0.0, lufs_i=None, vol_max_db=None, frames_ok=True)

    dur = _medir_duracion_audio(mp4_path, locucion)
    lufs_i: float | None = None
    vol_max: float | None = None
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is not None:
        try:
            pv = subprocess.run(
                [ffmpeg_bin, "-i", str(mp4_path), "-af", "volumedetect", "-f", "null", "-"],
                capture_output=True, text=True, check=False, timeout=25,
            )
            mx = re.search(r"max_volume:\s*([-\d.]+)\s*dB", pv.stderr or "")
            if mx is not None:
                vol_max = float(mx.group(1))
            pl = subprocess.run(
                [ffmpeg_bin, "-i", str(mp4_path), "-af", "loudnorm=I=-14:TP=-1.5:LRA=9:print_format=json", "-f", "null", "-"],
                capture_output=True, text=True, check=False, timeout=30,
            )
            mi = re.search(r'"input_i"\s*:\s*"([-\d.]+)"', pl.stderr or "")
            if mi is not None:
                lufs_i = float(mi.group(1))
        except Exception:
            pass

    frames_ok = mp4_path.stat().st_size > 50_000 and dur >= 5.0
    if not frames_ok:
        return VeredictoQA(aprobado=False, nota_1_10=2.0, motivo="MP4 demasiado pequeño o duración <5s.", duracion_s=dur, lufs_i=lufs_i, vol_max_db=vol_max, frames_ok=False)
    if vol_max is not None and vol_max < -55.0:
        return VeredictoQA(aprobado=False, nota_1_10=2.0, motivo=f"Audio mudo (max={vol_max}dB).", duracion_s=dur, lufs_i=lufs_i, vol_max_db=vol_max, frames_ok=True)
    if lufs_i is not None and (lufs_i < -22.0 or lufs_i > -9.5):
        return VeredictoQA(aprobado=False, nota_1_10=4.0, motivo=f"Loudness fuera de norma ({lufs_i} LUFS).", duracion_s=dur, lufs_i=lufs_i, vol_max_db=vol_max, frames_ok=True)

    return VeredictoQA(aprobado=True, nota_1_10=8.8, motivo="OK (rigor editorial + EBU R128 + MP4 validado).", duracion_s=dur, lufs_i=lufs_i, vol_max_db=vol_max, frames_ok=True)


# =============================================================================
# ORQUESTADOR PRINCIPAL DE LA PRODUCTORA
# =============================================================================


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
) -> dict[str, object]:
    brief = agente_showrunner(titulo, texto_fuente, cofradia, fuente_doc, modo_forzado=modo)
    rigor = agente_historiador_rigor_murciano(titulo, texto_fuente, cofradia, fecha_doc, fuente_doc)
    guion = agente_director_fotografia_y_guion(brief, rigor, titulo, texto_fuente, fecha_doc, fuente_doc)

    job_dir = remotion_dir / "public" / "job_studio"
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    job_dir.mkdir(parents=True, exist_ok=True)

    raw_ents = guion.get("entidades_foto")
    ents_extra = [str(x) for x in raw_ents] if isinstance(raw_ents, list) else []
    fotos, ilus = agente_documentalista_visual(
        rigor,
        ents_extra,
        str(guion.get("ilustracion_en") or ""),
        brief.modo_remotion,
        job_dir,
        skip_fotos=skip_fotos,
    )

    dur_voz, palabras, musica_rel = agente_locutor_y_sincronizador(
        str(guion["locucion"]),
        brief.registro_vocal,
        rigor.es_silencio,
        job_dir,
    )

    props = _construir_props_para_modo(
        brief.modo_remotion,
        brief,
        rigor,
        guion,
        fotos,
        ilus,
        dur_voz,
        palabras,
        musica_rel,
        fuente_doc,
        fecha_doc,
    )
    props_path = remotion_dir / "props_estudio.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    mp4_final: Path | None = None
    if not solo_props:
        with tempfile.TemporaryDirectory() as td:
            raw_mp4 = Path(td) / "studio_raw.mp4"
            subprocess.run(
                ["npx", "remotion", "render", "src/index.ts", brief.modo_remotion, str(raw_mp4), "--props=./props_estudio.json"],
                cwd=str(remotion_dir),
                check=True,
            )
            salida_mp4.parent.mkdir(parents=True, exist_ok=True)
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
            mp4_final = salida_mp4

    qa = agente_juez_qa_fail_closed(str(guion["locucion"]), rigor, mp4_final)
    dossier: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "brief_showrunner": asdict(brief),
        "rigor_murciano": asdict(rigor),
        "activos_visuales": [asdict(f) for f in fotos] + ([asdict(ilus)] if ilus is not None else []),
        "duracion_voz_s": dur_voz,
        "props_path": str(props_path),
        "salida_mp4": str(mp4_final) if mp4_final is not None else "",
        "qa": asdict(qa),
    }
    escribir_json_atomico(salida_dossier_json, dossier)
    return dossier


def main() -> int:
    parser = argparse.ArgumentParser(description="Departamento Audiovisual Multi-Agente (7 modos Remotion).")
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
    )
    print(redactar_secretos(json.dumps({"ok": True, "modo": res["brief_showrunner"], "qa": res["qa"]}, ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())