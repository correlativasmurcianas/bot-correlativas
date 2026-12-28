"""Fábrica de Reels de calidad broadcast para Facebook (2 fases + Visión + Voz IG).

Características clave:
- Cross-platform: soporta tanto la composición nativa `FacebookMemoria` (TransitionSeries,
  Lupa OCR, Mapa animado de Murcia, `<OffthreadVideo>`) como los modos editoriales de
  `modos_lab` (`EXPEDIENTE_CENSURADO`, `DUELO_TITULARES`, `CRONOLOGIA_ACELERADA`, etc.)
  adaptados automáticamente para audiencia 35-65+ de Murcia.
- Alcance orgánico protegido: enlace UTM en `primer_comentario_sugerido` (nunca en el
  cuerpo del post), 4 hashtags precisos y pregunta abierta local asegurada.
- Logo corporativo y escudo EXACTO de la cofradía cargados desde `Cola_Reels` / Drive.
- Imágenes de apoyo verificadas por VISIÓN REAL fail-closed (cero fotos equivocadas);
  omite descargar URLs `.mp4` como imágenes PIL y filtra extensiones reales de vídeo.
- Misma voz humana de Instagram (`reels_maker.generar_audio_y_srt`: Gemini TTS 'Charon'
  -> Edge 'AlvaroNeural' -> Piper + faster-whisper + marchas -14 LUFS ducking).
- QA visual ESTRICTAMENTE fail-closed (`auditor_creativo.reauditar_video_demo_lab`).
- Transparencia total en Telegram: avisa al arrancar el render, si falla el render/QA
  visual (motivo exacto) o si `sendVideo` falla (entregando el enlace de Drive).
- Subida Drive doble vía y envío a Telegram con reintento compacto si supera 32/45 MB.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import html
import importlib
import importlib.util
import io
import json
import os
import random
import re
import shutil
import sqlite3
import subprocess
import tempfile
import textwrap
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from agentes_especialistas_plataforma import (
    BanditHorariosPlataforma,
    PiezaBaseFuente,
    _componer_copy_sin_duplicar_cta,
    _hay_texto_duplicado,
    _limpiar_espacios_unicode,
    _PATRONES_SLOP_LOCAL,
    _REGEX_OCR_SOSPECHOSO,
    _resolver_paleta_segura,
)
from ecosistema_contratos import (
    CTAS_POR_PLATAFORMA,
    Plataforma,
    TABS_REALES,
    abrir_url_segura,
    construir_prompt_fuente_cerrada,
    crear_router_ia_comite,
    derechos_permite_imagen,
    derechos_permite_video_monetizable,
    escribir_json_atomico,
    inicializar_db_ecosistema,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)
from fb_publicador_aprobado import (
    _url_descarga_drive_directa,
    piezas_desde_libro_paginas,
    piezas_desde_salzillo_obras,
    piezas_desde_videoteca_clips,
)
from radar_tendencias_y_visual_qa import (
    buscar_imagenes_apoyo_verificadas,
    cargar_activos_marca_corporativos,
    obtener_tendencias_cache,
    validar_voz_y_guion_humano,
)
from sheets_drive_seguro import (
    MAX_BYTES_APPS_SCRIPT_BIN,
    SheetsClienteSeguro,
    subir_archivo_drive_seguro,
)
from telegram_aprobacion_hub import (
    PropuestaAprobacion,
    TelegramAprobacionHub,
    crear_aprobacion_id,
    registrar_propuesta_para_revision,
)

ESTILOS_FB: tuple[str, ...] = (
    "FacebookMemoria",
    "HEMEROTECA_LUPA_VIVA",
    "CURIOSIDADES_COFRADIA",
    "PRENSA_MACRO_DOC",
    "EXPEDIENTE_CENSURADO",
    "DUELO_TITULARES",
    "CRONOLOGIA_ACELERADA",
)

_ALIAS_ESTILOS_FB: dict[str, str] = {
    "FB_CRONICA_RECORTE": "HEMEROTECA_LUPA_VIVA",
    "FB_ARCHIVO_VIVO": "PRENSA_MACRO_DOC",
    "FB_MISTERIO_DEBATE": "DUELO_TITULARES",
    "FB_MEMORIA_NATIVA": "FacebookMemoria",
    "FACEBOOKMEMORIA": "FacebookMemoria",
}

MAX_BYTES_IMAGEN = 20_000_000
MAX_BYTES_TG_SAFE = 45_000_000
NOTA_MINIMA_VIDEO_FB = 7
NOTA_MINIMA_GUION_FB = 7.5
_EXTS_VIDEO: frozenset[str] = frozenset({".mp4", ".mov", ".webm", ".mkv"})
_ENV_CLAVES_VISION: tuple[str, ...] = (
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "ZAI_API_KEY",
    "NVIDIA_API_KEY",
    "OPENROUTER_API_KEY",
    "COHERE_API_KEY",
)


@dataclass(frozen=True, slots=True)
class GuionReelFB:
    """Guion estructurado conectado a los modos reales de Remotion / Lab."""

    estilo_fb: str
    titulo: str
    hook: str
    locucion: str
    laminas_txt: list[dict[str, object]]
    copy_completo: str
    color_tunica_hex: str
    color_acento_hex: str
    color_fondo_hex: str
    hashtags: tuple[str, ...]
    es_semana_santa: bool
    score_guion: float
    motivo_estilo: str
    entidades_apoyo: tuple[tuple[str, str], ...] = ()
    primer_comentario_sugerido: str = ""
    url_utm: str = ""


def _llamar_metodo(obj: object, nombre: str, *args: object, **kwargs: object) -> object:
    fn = getattr(obj, nombre, None)
    if not callable(fn):
        raise RuntimeError(f"El objeto no expone '{nombre}'.")
    return fn(*args, **kwargs)


def _avisar_tg_fb(tg_hub: TelegramAprobacionHub | None, html_txt: str) -> None:
    if tg_hub is None:
        return
    try:
        tg_hub._call(
            "sendMessage",
            {
                "chat_id": tg_hub._chat_id,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
                "text": html_txt[:3900],
            },
        )
    except Exception as exc:
        print(f"   [FB Reels Telegram] {redactar_secretos(str(exc))[:120]}")


def _es_url_o_ruta_video(raw: str) -> bool:
    txt = str(raw or "").strip()
    if not txt:
        return False
    try:
        path_txt = urllib.parse.urlsplit(txt).path if "://" in txt else txt
    except ValueError:
        path_txt = txt
    return Path(path_txt).suffix.lower() in _EXTS_VIDEO


def _construir_url_utm_fb(base_url: str, origen_id: str, cofradia_key: str) -> str:
    txt = base_url.strip()
    if not txt or not url_publica_segura(txt, verificar_dns=False):
        return ""
    sep = "&" if "?" in txt else "?"
    slug_cof = re.sub(r"[^a-z0-9]+", "_", cofradia_key.lower()).strip("_")[:28] or "murcia"
    qs = urllib.parse.urlencode(
        {
            "utm_source": Plataforma.FACEBOOK.value,
            "utm_medium": "organico",
            "utm_campaign": origen_id[:32],
            "utm_content": slug_cof,
        }
    )
    return f"{txt}{sep}{qs}"


def _cargar_matriz_json(ruta: Path | None) -> list[list[object]]:
    if ruta is None or not ruta.is_file():
        return []
    try:
        dec: object = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(dec, dict):
        pos = dec.get("values") or dec.get("rows")
        dec = pos if isinstance(pos, list) else []
    return [f for f in dec if isinstance(f, list)] if isinstance(dec, list) else []


def _leer_feedback_fb_auto(cliente: SheetsClienteSeguro | None) -> str:
    cli = cliente if cliente is not None else SheetsClienteSeguro.desde_entorno()
    if cli is None:
        return ""
    try:
        if "Feedback_FB_Auto" not in cli.listar_pestanas():
            return ""
        rows = cli.leer_rango("Feedback_FB_Auto", "A1:I2")
        if len(rows) < 2:
            return ""
        mapa = {rows[0][i]: (rows[1][i] if i < len(rows[1]) else "") for i in range(len(rows[0]))}
        partes = [
            f"{k}: {mapa[k]}"
            for k in ("Formato_Lider", "Ganchos_Recomendados_JSON", "Que_Potenciar", "Que_Corregir", "Tendencias_Resumen")
            if mapa.get(k)
        ]
        return "\n".join(partes)[:900]
    except Exception:
        return ""


def _asegurar_bandit_estilos_fb(conn: sqlite3.Connection) -> None:
    ahora = utc_now_iso()
    for estilo in ESTILOS_FB:
        conn.execute(
            """
            INSERT OR IGNORE INTO bandit_arms
            (arm_key, modo_id, subformato, alpha, beta, pulls, recompensa_acumulada, ultimo_update)
            VALUES (?, ?, 'facebook_reel', 2.5, 1.2, 0, 0.0, ?)
            """,
            (f"fb_estilo::{estilo}", estilo, ahora),
        )
    conn.commit()


def elegir_estilo_fb(
    conn: sqlite3.Connection,
    pieza: PiezaBaseFuente,
    *,
    ratio_exploracion: float = 0.20,
    seed: int | None = None,
) -> tuple[str, str]:
    _asegurar_bandit_estilos_fb(conn)
    if pieza.imagen_url and derechos_permite_imagen(pieza.derechos_uso):
        elegibles = [
            "FacebookMemoria",
            "HEMEROTECA_LUPA_VIVA",
            "PRENSA_MACRO_DOC",
            "EXPEDIENTE_CENSURADO",
            "DUELO_TITULARES",
            "CRONOLOGIA_ACELERADA",
            "CURIOSIDADES_COFRADIA",
        ]
    else:
        elegibles = [
            "FacebookMemoria",
            "CURIOSIDADES_COFRADIA",
            "DUELO_TITULARES",
            "PRENSA_MACRO_DOC",
        ]

    rng = random.Random(seed)
    explorar = rng.random() < ratio_exploracion
    rows = conn.execute(
        "SELECT modo_id, alpha, beta FROM bandit_arms WHERE subformato = 'facebook_reel'"
    ).fetchall()
    mapa_stats: dict[str, tuple[float, float]] = {
        str(r["modo_id"]): (max(0.1, float(r["alpha"])), max(0.1, float(r["beta"]))) for r in rows
    }

    mejor_estilo = elegibles[0]
    mejor_score = -1.0
    for est in elegibles:
        alpha, beta = mapa_stats.get(est, (2.0, 1.2))
        base = rng.betavariate(alpha, beta) if explorar else (alpha / max(alpha + beta, 1e-9))
        if base > mejor_score:
            mejor_score = base
            mejor_estilo = est

    estrategia = "exploracion_20" if explorar else "explotacion_80"
    return mejor_estilo, f"Modo Remotion {mejor_estilo} ({estrategia}, score={mejor_score:.2f})"


def _construir_hashtags_fb(pieza: PiezaBaseFuente) -> tuple[tuple[str, ...], bool]:
    paleta, es_cofrade = _resolver_paleta_segura(pieza)
    tags: list[str] = ["#Murcia", "#HistoriaDeMurcia"]
    if es_cofrade:
        tags.append("#SemanaSantaMurcia")
        if paleta.key != "otros":
            t_cof = "#" + re.sub(r"[^A-Za-z0-9]", "", paleta.nombre.title())[:24]
            if len(t_cof) > 4 and t_cof not in tags:
                tags.append(t_cof)
    else:
        tags.append("#PatrimonioMurcia")
    if "salzillo" in f"{pieza.cofradia_o_tema} {pieza.titulo} {pieza.texto_base}".lower():
        if "#FranciscoSalzillo" not in tags:
            tags.append("#FranciscoSalzillo")
    if len(tags) < 4 and "#ArchivoMurciano" not in tags:
        tags.append("#ArchivoMurciano")
    return tuple(tags[:4]), es_cofrade


def redactar_y_auditar_guion_fb(
    pieza: PiezaBaseFuente,
    estilo_fb: str,
    motivo_estilo: str,
    *,
    notas_editor: str = "",
    url_catalogo: str = "",
    feedback_fb_txt: str = "",
    tendencias_fb_txt: str = "",
    usar_ia: bool = True,
) -> tuple[GuionReelFB | None, str]:
    """Redacta guion humano real (enlace en primer comentario para proteger alcance FB)."""
    if pieza.es_video and not derechos_permite_video_monetizable(pieza.derechos_uso):
        return None, f"Derechos de vídeo insuficientes ({pieza.derechos_uso})."
    if _REGEX_OCR_SOSPECHOSO.search(f"{pieza.titulo} {pieza.texto_base}"):
        return None, "Error OCR en origen de datos; descartado para evitar baja calidad."

    paleta, es_cofrade = _resolver_paleta_segura(pieza)
    hashtags, _ = _construir_hashtags_fb(pieza)
    cta = CTAS_POR_PLATAFORMA[Plataforma.FACEBOOK]
    url_utm = _construir_url_utm_fb(url_catalogo, pieza.origen_id, paleta.key)
    primer_comentario = (
        f"📂 Expediente completo, archivo gratuito y fuentes verificadas aquí: {url_utm}"
        if url_utm
        else ""
    )

    router = crear_router_ia_comite() if usar_ia else None
    if router is None:
        return None, "FAIL-CLOSED: IA de guion no disponible (se evita plantilla robótica)."

    bloques: list[tuple[str, str, int]] = [
        (
            "FUENTE_HISTORICA",
            json.dumps(
                {
                    "titulo": pieza.titulo,
                    "cofradia_o_tema": pieza.cofradia_o_tema,
                    "fecha_doc": pieza.fecha_doc,
                    "fuente": pieza.fuente_documental,
                    "texto_fuente": pieza.texto_base[:2200],
                },
                ensure_ascii=False,
            ),
            2900,
        ),
    ]
    if notas_editor.strip():
        bloques.append(("NOTAS_EDITOR", notas_editor, 500))
    if feedback_fb_txt.strip():
        bloques.append(("FEEDBACK_FB_REAL", feedback_fb_txt, 800))
    if tendencias_fb_txt.strip():
        bloques.append(("TENDENCIAS_FB_VISTAS", tendencias_fb_txt, 800))

    prompt_sis = (
        "Eres el Guionista Documentalista de 'Las Correlativas Murcianas' para FACEBOOK (35-65+ Murcia).\n"
        "Escribe como un narrador humano cálido, sobrio y apasionante (igual que nuestros Reels de Instagram), "
        "JAMÁS como un acta fría ni como un texto generado por IA.\n"
        "REGLAS INQUEBRANTABLES:\n"
        "1. `hook` (0-3s): Revelación concreta o pregunta de memoria murciana (<95 car.).\n"
        "2. `locucion`: 75-105 palabras fluidas, 100% FIELES a FUENTE_HISTORICA (cero invención).\n"
        "3. Léxico nazareno murciano: 'estante', 'cabo de andas', 'capuz', 'enaguas', 'sená', 'cíngulo', 'trono'/'paso'.\n"
        "4. `laminas_txt`: 2-3 bloques {'numero':1,'titulo':'...','cuerpo':'...'}.\n"
        "5. `entidades_apoyo`: hasta 3 elementos concretos de Murcia mencionados literalmente en el texto "
        "[{'entidad':'...','query':'... Murcia'}] para buscar fotos históricas verificables.\n"
        "6. `copy_cuerpo`: 2 párrafos cercanos que inviten a recordar y comentar (SIN enlaces externos, SIN repetir hook ni CTA ARCHIVO)."
    )
    prompt_usr = construir_prompt_fuente_cerrada(
        "Redacta el guion documental y la lista exacta de entidades visuales verificables.",
        bloques,
        (
            'SOLO JSON: {"titulo":"...","hook":"...","locucion":"...",'
            '"laminas_txt":[{"numero":1,"titulo":"...","cuerpo":"..."}],'
            '"entidades_apoyo":[{"entidad":"...","query":"... Murcia"}],'
            '"copy_cuerpo":"..."}'
        ),
    )

    try:
        ia_res = router.generar_json(
            prompt_sis,
            prompt_usr,
            tarea="general",
            max_tokens=2200,
            claves_requeridas=("titulo", "hook", "locucion", "copy_cuerpo"),
        )
    except RuntimeError as exc:
        return None, f"IA sin respuesta para guion FB: {redactar_secretos(str(exc))[:120]}"

    titulo_out = _limpiar_espacios_unicode(str(ia_res.get("titulo") or pieza.titulo))[:120]
    hook_raw = _limpiar_espacios_unicode(str(ia_res.get("hook") or ""))[:110]
    loc_raw = _limpiar_espacios_unicode(str(ia_res.get("locucion") or ""))
    copy_raw = _limpiar_espacios_unicode(str(ia_res.get("copy_cuerpo") or ""))

    loc_out, score_loc, alertas_loc = validar_voz_y_guion_humano(loc_raw, contexto="reel")
    hook_out, _, _ = validar_voz_y_guion_humano(hook_raw, contexto="facebook")
    copy_cuerpo_out, score_copy, alertas_copy = validar_voz_y_guion_humano(copy_raw, contexto="facebook")

    raw_lam = ia_res.get("laminas_txt")
    laminas_out = [x for x in raw_lam if isinstance(x, dict)][:3] if isinstance(raw_lam, list) else []
    if not laminas_out:
        laminas_out = [
            {"numero": 1, "titulo": titulo_out[:80], "cuerpo": loc_out[:180]},
            {"numero": 2, "titulo": f"{pieza.fuente_documental} ({pieza.fecha_doc})", "cuerpo": loc_out[180:360] or loc_out[:160]},
        ]

    entidades_lista: list[tuple[str, str]] = []
    raw_ent = ia_res.get("entidades_apoyo")
    if isinstance(raw_ent, list):
        for it in raw_ent[:3]:
            if isinstance(it, dict):
                ent_n = str(it.get("entidad") or "").strip()
                q_n = str(it.get("query") or "").strip()
                if ent_n:
                    entidades_lista.append((ent_n[:80], (q_n or f"{ent_n} Murcia")[:100]))

    preg_extra = (
        "¿Lo viviste o te lo contaron en casa? Cuéntanos en comentarios."
        if ("?" not in copy_cuerpo_out and "¿" not in copy_cuerpo_out)
        else ""
    )
    copy_full = _componer_copy_sin_duplicar_cta(
        hook_out,
        copy_cuerpo_out,
        preg_extra,
        cta,
        url_utm,
        " ".join(hashtags),
        incluir_url_en_cuerpo=False,
    )

    score = 9.2
    alertas: list[str] = list(alertas_loc) + list(alertas_copy)
    n_pal = len(loc_out.split())
    if n_pal < 40 or n_pal > 135:
        alertas.append(f"Duración de locución no óptima ({n_pal} palabras).")
        score -= 2.0
    if score_loc < 65 or score_copy < 65:
        score -= 2.0
    if _hay_texto_duplicado(copy_full):
        alertas.append("Párrafo o CTA duplicada.")
        score -= 3.0
    if _REGEX_OCR_SOSPECHOSO.search(f"{loc_out} {copy_full}"):
        alertas.append("Artefactos OCR detectados.")
        score -= 4.0
    for pat in _PATRONES_SLOP_LOCAL:
        if pat.search(f"{loc_out} {copy_full}"):
            alertas.append(f"Muletilla detectada: {pat.pattern}")
            score -= 1.5

    score_fin = round(max(0.0, min(score, 10.0)), 2)
    if score_fin < NOTA_MINIMA_GUION_FB:
        return None, " | ".join(alertas) or f"Guion bajo umbral ({score_fin}/10)."

    return (
        GuionReelFB(
            estilo_fb=estilo_fb,
            titulo=titulo_out,
            hook=hook_out,
            locucion=loc_out,
            laminas_txt=laminas_out,
            copy_completo=copy_full,
            color_tunica_hex=paleta.tunica_hex,
            color_acento_hex=paleta.acento_hex,
            color_fondo_hex=paleta.fondo_oscuro_hex,
            hashtags=hashtags,
            es_semana_santa=es_cofrade,
            score_guion=score_fin,
            motivo_estilo=motivo_estilo,
            entidades_apoyo=tuple(entidades_lista),
            primer_comentario_sugerido=primer_comentario,
            url_utm=url_utm,
        ),
        "OK",
    )


def _cargar_fuente_serif(tam: int, bold: bool = False) -> object:
    pil_font = importlib.import_module("PIL.ImageFont")
    rutas = (
        ("/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf")
        if bold
        else ("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf")
    )
    tt_fn = getattr(pil_font, "truetype", None)
    if callable(tt_fn):
        for r in rutas:
            if Path(r).is_file():
                try:
                    return tt_fn(r, tam)
                except Exception:
                    continue
    return _llamar_metodo(pil_font, "load_default")


def _hex_a_rgb(hex_str: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    h = hex_str.strip().lstrip("#")
    if len(h) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", h):
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    return fallback


def _renderizar_facsimil_tipografico(
    titulo: str,
    fecha: str,
    fuente: str,
    tunica_hex: str,
    acento_hex: str,
) -> object | None:
    """Facsímil de archivo en alta resolución cuando no hay escaneo en Drive."""
    if importlib.util.find_spec("PIL.Image") is None:
        return None
    pil_img = importlib.import_module("PIL.Image")
    pil_draw = importlib.import_module("PIL.ImageDraw")
    ancho, alto = 1080, 1400
    tunica = _hex_a_rgb(tunica_hex, (106, 27, 26))
    acento = _hex_a_rgb(acento_hex, (200, 163, 90))
    doc = _llamar_metodo(pil_img, "new", "RGB", (ancho, alto), (240, 232, 214))
    d = _llamar_metodo(pil_draw, "Draw", doc)

    _llamar_metodo(d, "rectangle", [32, 32, ancho - 32, alto - 32], outline=acento, width=5)
    _llamar_metodo(d, "rectangle", [48, 48, ancho - 48, alto - 48], outline=tunica, width=2)

    f_cab = _cargar_fuente_serif(30, bold=True)
    f_tit = _cargar_fuente_serif(58, bold=True)
    f_sub = _cargar_fuente_serif(32, bold=False)

    _llamar_metodo(d, "text", (ancho // 2, 130), "ARCHIVO HISTÓRICO DE MURCIA", font=f_cab, fill=tunica, anchor="mm")
    _llamar_metodo(d, "line", [(120, 175), (ancho - 120, 175)], fill=acento, width=3)

    y_cur = 310
    for ln in textwrap.wrap(titulo, width=22)[:4]:
        _llamar_metodo(d, "text", (ancho // 2, y_cur), ln, font=f_tit, fill=(36, 26, 20), anchor="mm")
        y_cur += 78

    _llamar_metodo(d, "line", [(220, y_cur + 40), (ancho - 220, y_cur + 40)], fill=acento, width=2)
    _llamar_metodo(d, "text", (ancho // 2, y_cur + 115), fecha or "Archivo documental", font=f_sub, fill=tunica, anchor="mm")
    _llamar_metodo(d, "text", (ancho // 2, y_cur + 175), fuente[:56], font=f_sub, fill=(80, 66, 52), anchor="mm")
    return doc


def _descargar_pil_seguro(url_o_id: str) -> object | None:
    if not url_o_id or _es_url_o_ruta_video(url_o_id) or importlib.util.find_spec("PIL.Image") is None:
        return None
    try:
        import reels_maker as rm

        fid = rm.extraer_drive_id(url_o_id)
        if fid:
            im = rm._descargar_pil_seguro(fid)
            if im is not None:
                return im
    except Exception as exc_rm:
        print(f"   [FB Reels Drive IMG] Fallback directo: {redactar_secretos(str(exc_rm))[:100]}")
    url_directa = _url_descarga_drive_directa(url_o_id)
    if not url_directa or not url_publica_segura(url_directa, verificar_dns=True):
        return None
    req = urllib.request.Request(  # noqa: S310
        url_directa,
        headers={"User-Agent": "LasCorrelativasMurcianas-FBReels/3.2"},
        method="GET",
    )
    try:
        with abrir_url_segura(
            req,
            timeout_s=35.0,
            verificar_dns=True,
            permitir_redirects=True,
        ) as resp:
            if int(getattr(resp, "status", 0)) >= 400:
                return None
            hdrs = getattr(resp, "headers", None)
            ctype = str(hdrs.get("Content-Type") or "").split(";", 1)[0].strip().lower() if hdrs is not None else ""
            if ctype and not ctype.startswith("image/") and ctype != "application/octet-stream":
                return None
            raw = resp.read(MAX_BYTES_IMAGEN)
            if len(raw) > 2000 and not raw.startswith(b"<!DOCTYPE"):
                from PIL import Image

                with Image.open(io.BytesIO(raw)) as im_raw:
                    return im_raw.convert("RGBA")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None
    return None


def _auditar_mp4_fail_closed(
    mp4_bytes: bytes,
    estilo_fb: str,
    tema: str,
    titulo: str,
) -> dict[str, object]:
    """QA VISUAL ESTRICTAMENTE FAIL-CLOSED: nunca aprueba sin visión real + nota >= 7."""
    if importlib.util.find_spec("auditor_creativo") is None:
        return {
            "aprobado": False,
            "nota_1_10": 0,
            "diagnostico_duro": "FAIL-CLOSED: auditor_creativo.py no disponible.",
        }
    tiene_clave_vision = any(os.environ.get(k, "").strip() for k in _ENV_CLAVES_VISION)
    if not tiene_clave_vision:
        return {
            "aprobado": False,
            "nota_1_10": 0,
            "pendiente_vision": True,
            "diagnostico_duro": "FAIL-CLOSED: faltan claves IA visual para verificar el MP4.",
        }
    try:
        ac = importlib.import_module("auditor_creativo")
        fn = getattr(ac, "reauditar_video_demo_lab", None)
        if not callable(fn):
            return {
                "aprobado": False,
                "nota_1_10": 0,
                "diagnostico_duro": "FAIL-CLOSED: auditor_creativo sin reauditar_video_demo_lab.",
            }
        res: object = fn(
            mp4_bytes,
            estilo_fb,
            tema,
            titulo,
            (
                "Reel nativo de FACEBOOK (35-65+ Murcia). Verifica: apertura nítida frame 0, "
                "logo corporativo y escudo visibles, documento original/fotos coherentes (cero errores), "
                "subtítulos legibles en móvil, voz humana y audio EBU R128 -14 LUFS."
            ),
        )
        if not isinstance(res, dict):
            return {
                "aprobado": False,
                "nota_1_10": 0,
                "diagnostico_duro": "FAIL-CLOSED: reauditar_video_demo_lab no devolvió dict válido.",
            }
        out: dict[str, object] = {str(k): v for k, v in res.items()}
        try:
            nota = float(str(out.get("nota_1_10") or 0))
        except (ValueError, TypeError):
            nota = 0.0
        pendiente = bool(out.get("pendiente_vision", False))
        aprobado = bool(out.get("aprobado", False)) and (not pendiente) and nota >= NOTA_MINIMA_VIDEO_FB
        out["aprobado"] = aprobado
        if not aprobado and "nota_1_10" in out and nota < NOTA_MINIMA_VIDEO_FB:
            out["diagnostico_duro"] = (
                f"Nota {nota}/10 < {NOTA_MINIMA_VIDEO_FB}: {str(out.get('diagnostico_duro') or '')}"
            )
        return out
    except Exception as exc:
        return {
            "aprobado": False,
            "nota_1_10": 0,
            "diagnostico_duro": f"FAIL-CLOSED: error auditor visual: {redactar_secretos(str(exc))[:160]}",
        }


def _resolver_modo_lab_real(estilo_raw: str, modos_lab_mod: object) -> str:
    crudo = estilo_raw.strip()
    mapeado = _ALIAS_ESTILOS_FB.get(crudo.upper(), crudo)
    if mapeado in ("FacebookMemoria", "TikTokArchivoHook", "DocumentalYT16x9"):
        return mapeado
    sop_fn = getattr(modos_lab_mod, "soporta_modo", None)
    if callable(sop_fn) and bool(sop_fn(mapeado.upper())):
        return mapeado.upper()
    for cand in ESTILOS_FB:
        if cand in ("FacebookMemoria", "TikTokArchivoHook", "DocumentalYT16x9"):
            continue
        if callable(sop_fn) and bool(sop_fn(cand)):
            return cand
    return "FacebookMemoria"


def _cerrar_imgs_seguro(imgs: list[object]) -> None:
    for im in imgs:
        close_fn = getattr(im, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception as exc_cl:
                print(f"   [FB Reels Close] {redactar_secretos(str(exc_cl))[:60]}")


def _recomprimir_mp4_para_drive(src_mp4: Path, dst_mp4: Path) -> bool:
    """Reduce bitrate para que el MP4 quepa bajo el límite binario de Apps Script (<32 MB)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None or not src_mp4.is_file():
        return False
    cmd = [
        ffmpeg_bin,
        "-y",
        "-threads", "2",
        "-i", str(src_mp4),
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "26",
        "-maxrate", "2200k",
        "-bufsize", "4400k",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(dst_mp4),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=180)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0 and dst_mp4.is_file() and dst_mp4.stat().st_size > 20_000


def _subir_reel_drive_con_respaldo(mp4_path: Path, nombre_drive: str) -> tuple[str, str]:
    drive_url_env = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
    webapp_sec = os.environ.get("WEBAPP_SECRET", "").strip()
    folder = os.environ.get("FB_REELS_DRIVE_FOLDER_ID", "FACEBOOK_REELS_PROPIOS").strip() or "FACEBOOK_REELS_PROPIOS"

    drive_url, metodo_dr = subir_archivo_drive_seguro(
        mp4_path,
        nombre_drive,
        mime_type="video/mp4",
        folder_id=folder,
        drive_upload_url=drive_url_env,
        webapp_secret=webapp_sec,
    )
    if drive_url:
        return drive_url, metodo_dr

    if mp4_path.is_file() and mp4_path.stat().st_size > MAX_BYTES_APPS_SCRIPT_BIN:
        with tempfile.TemporaryDirectory(prefix="fb_cmp_") as td:
            cmp_mp4 = Path(td) / f"cmp_{mp4_path.name}"
            if _recomprimir_mp4_para_drive(mp4_path, cmp_mp4):
                drive_url, metodo_dr = subir_archivo_drive_seguro(
                    cmp_mp4,
                    nombre_drive,
                    mime_type="video/mp4",
                    folder_id=folder,
                    drive_upload_url=drive_url_env,
                    webapp_secret=webapp_sec,
                )
                if drive_url:
                    return drive_url, f"{metodo_dr}_compacto"
    return "", metodo_dr


def renderizar_reel_facebook(
    payload: dict[str, object],
    salida_mp4: Path,
) -> tuple[bool, str, dict[str, object]]:
    """Renderiza Reel FB con voz humana IG, logo/escudo reales, fotos verificadas y QA fail-closed."""
    titulo = str(payload.get("titulo") or "Archivo de Murcia")
    cofradia = str(payload.get("cofradia_o_tema") or "Semana Santa de Murcia")
    periodico = str(payload.get("fuente_documental") or "Hemeroteca de Murcia")
    fecha_doc = str(payload.get("fecha_doc") or "Archivo")
    locucion = str(payload.get("locucion") or "")
    hook_txt = str(payload.get("hook") or titulo[:52])
    es_cofrade = bool(payload.get("es_contexto_semana_santa", True))
    raw_lam = payload.get("laminas_txt")
    laminas_txt = [x for x in raw_lam if isinstance(x, dict)] if isinstance(raw_lam, list) else []

    if not locucion.strip() or len(locucion.split()) < 25:
        return False, "Locución vacía o demasiado corta para Reel FB.", {}

    import herramientas_lab as hl
    import modos_lab
    import reels_maker as rm

    logo_id = str(payload.get("logo_url") or "").strip()
    escudo_id = str(payload.get("escudo_url") or "").strip()
    if not logo_id or (es_cofrade and not escudo_id):
        auto_logo, auto_esc = cargar_activos_marca_corporativos(cofradia, es_cofrade=es_cofrade)
        logo_id = logo_id or auto_logo
        escudo_id = escudo_id or auto_esc

    orig_img: object | None = None
    logo_img: object | None = None
    escudo_img: object | None = None
    lam_imgs: list[object] = []

    try:
        with tempfile.TemporaryDirectory(prefix="fb_remotion_") as tmp_str:
            tmp_d = Path(tmp_str)
            p_mp3 = tmp_d / "voz.mp3"
            p_srt = tmp_d / "subs.srt"
            p_ass = tmp_d / "subs.ass"

            dur = rm.generar_audio_y_srt(locucion, str(p_mp3), str(p_srt), str(p_ass))
            if dur < 8.0:
                return False, f"Audio generado demasiado corto ({dur:.1f}s).", {}
            marcha, m_start = rm.obtener_audio_marcha(str(tmp_d))

            img_src = str(payload.get("imagen_url") or "").strip()
            if not img_src:
                prev_cand = str(payload.get("preview_url") or "").strip()
                if prev_cand and not _es_url_o_ruta_video(prev_cand):
                    img_src = prev_cand
            orig_img = _descargar_pil_seguro(img_src)
            if orig_img is None:
                orig_img = _renderizar_facsimil_tipografico(
                    titulo,
                    fecha_doc,
                    periodico,
                    str(payload.get("color_cofradia_hex") or "#6A1B1A"),
                    str(payload.get("color_acento_hex") or "#C8A35A"),
                )

            if orig_img is not None:
                lam_imgs.append(orig_img)

            raw_ents = payload.get("entidades_apoyo")
            queries_ent: list[tuple[str, str]] = []
            if isinstance(raw_ents, list):
                for it in raw_ents[:3]:
                    if isinstance(it, list) and len(it) >= 2:
                        queries_ent.append((str(it[0]), str(it[1])))
                    elif isinstance(it, dict) and it.get("entidad"):
                        queries_ent.append((str(it["entidad"]), str(it.get("query") or it["entidad"])))

            if queries_ent:
                verificadas = buscar_imagenes_apoyo_verificadas(
                    queries_ent,
                    cofradia_o_tema=cofradia,
                    es_cofrade=es_cofrade,
                    contexto_doc=f"{titulo} {fecha_doc} {periodico} {locucion[:450]}",
                    max_fotos=2,
                    salida_dir=tmp_d / "apoyo",
                )
                from PIL import Image

                for vf in verificadas:
                    rp = str(vf.get("ruta_local") or "")
                    if rp and Path(rp).is_file():
                        try:
                            with Image.open(rp) as im_ap:
                                lam_imgs.append(im_ap.convert("RGB"))
                        except Exception:
                            continue

            logo_img = _descargar_pil_seguro(logo_id)
            escudo_img = _descargar_pil_seguro(escudo_id)

            clips_locales: list[str] = []
            cand_clip = str(payload.get("video_clip_local") or payload.get("preview_url") or "").strip()
            if (
                cand_clip
                and "://" not in cand_clip
                and _es_url_o_ruta_video(cand_clip)
                and ".." not in Path(cand_clip).parts
                and Path(cand_clip).is_file()
            ):
                clips_locales.append(cand_clip)

            citas_resaltar: list[str] = []
            for lt in laminas_txt:
                m_c = re.search(r"[«\"]([^»\"]{12,125})[»\"]", str(lt.get("cuerpo") or ""))
                if m_c:
                    citas_resaltar.append(m_c.group(1))

            modo_elegido = _resolver_modo_lab_real(str(payload.get("estilo_fb") or "FacebookMemoria"), modos_lab)
            salida_mp4.parent.mkdir(parents=True, exist_ok=True)
            rm_ctx = rm._ctx_cine_completo() if hasattr(rm, "_ctx_cine_completo") else {}

            if modo_elegido in ("FacebookMemoria", "TikTokArchivoHook", "DocumentalYT16x9"):
                from PIL import Image as PilImage

                orig_typed = orig_img if isinstance(orig_img, PilImage.Image) else None
                lam_typed = [x for x in lam_imgs if isinstance(x, PilImage.Image)]
                logo_typed = logo_img if isinstance(logo_img, PilImage.Image) else None
                esc_typed = escudo_img if isinstance(escudo_img, PilImage.Image) else None
                hl.renderizar_con_remotion_plataforma(
                    plataforma=Plataforma.FACEBOOK,
                    modo_o_estilo=modo_elegido,
                    tmp_dir=str(tmp_d),
                    orig_img=orig_typed,
                    lamina_imgs=lam_typed,
                    logo_img=logo_typed,
                    escudo_img=esc_typed,
                    cofradia=cofradia,
                    periodico=periodico,
                    fecha_doc=fecha_doc,
                    laminas_texto=[dict(x) for x in laminas_txt],
                    path_mp3=str(p_mp3),
                    path_srt=str(p_srt),
                    dur_audio=dur,
                    audio_marcha=marcha,
                    marcha_start=m_start,
                    out_mp4=str(salida_mp4),
                    citas_resaltar=citas_resaltar,
                    video_clips=clips_locales or None,
                    hook_titulo=hook_txt,
                    cta_texto=CTAS_POR_PLATAFORMA[Plataforma.FACEBOOK],
                )
            else:
                modos_lab.ejecutar_modo_lab(
                    modo_elegido,
                    str(tmp_d),
                    orig_img,
                    lam_imgs,
                    logo_img,
                    escudo_img,
                    cofradia,
                    periodico,
                    fecha_doc,
                    locucion,
                    laminas_txt,
                    str(p_mp3),
                    str(p_srt),
                    str(p_ass),
                    dur,
                    marcha,
                    m_start,
                    str(salida_mp4),
                    video_archivo_in=(clips_locales[0] if clips_locales else None),
                    rm_ctx=rm_ctx,
                )

            if not salida_mp4.is_file() or salida_mp4.stat().st_size < 30_000:
                return False, f"El render con {modo_elegido} no produjo un MP4 válido.", {}
    finally:
        objs_cerrar = list(lam_imgs)
        if orig_img is not None and orig_img not in lam_imgs:
            objs_cerrar.append(orig_img)
        if logo_img is not None:
            objs_cerrar.append(logo_img)
        if escudo_img is not None:
            objs_cerrar.append(escudo_img)
        _cerrar_imgs_seguro(objs_cerrar)

    audit_vis = _auditar_mp4_fail_closed(
        salida_mp4.read_bytes(),
        modo_elegido,
        cofradia,
        titulo,
    )
    if not bool(audit_vis.get("aprobado", False)):
        salida_mp4.unlink(missing_ok=True)
        return False, f"QA visual rechazó el MP4: {str(audit_vis.get('diagnostico_duro') or '')[:260]}", audit_vis
    return True, "OK", audit_vis


def preparar_guiones_facebook(
    conn: sqlite3.Connection,
    piezas: list[PiezaBaseFuente],
    *,
    max_guiones: int = 2,
    url_catalogo: str = "",
    dry_run: bool = False,
    tg_hub: TelegramAprobacionHub | None = None,
) -> dict[str, object]:
    analista = BanditHorariosPlataforma(conn, Plataforma.FACEBOOK)
    cli_sh = SheetsClienteSeguro.desde_entorno()
    feedback_fb = _leer_feedback_fb_auto(cli_sh)
    raw_vv = obtener_tendencias_cache(conn, Plataforma.FACEBOOK).get("videos_vistos")
    vv_fb = raw_vv[:2] if isinstance(raw_vv, list) else []
    tendencias_fb = json.dumps(vv_fb, ensure_ascii=False)[:800]

    enviadas: list[str] = []
    descartadas: list[dict[str, object]] = []

    for pieza in piezas:
        if len(enviadas) >= max_guiones:
            break
        aid = crear_aprobacion_id("facebook", f"reel_{pieza.origen_id}")
        existe = conn.execute(
            "SELECT 1 FROM telegram_aprobaciones WHERE aprobacion_id = ?",
            (aid,),
        ).fetchone()
        if existe is not None:
            continue

        estilo_fb, motivo_estilo = elegir_estilo_fb(conn, pieza)
        if dry_run:
            enviadas.append(f"{aid}:{estilo_fb}")
            continue

        guion, motivo = redactar_y_auditar_guion_fb(
            pieza,
            estilo_fb,
            motivo_estilo,
            url_catalogo=url_catalogo,
            feedback_fb_txt=feedback_fb,
            tendencias_fb_txt=tendencias_fb,
        )
        if guion is None:
            descartadas.append({"origen_id": pieza.origen_id, "motivo": motivo[:180]})
            continue

        logo_id, escudo_id = cargar_activos_marca_corporativos(
            pieza.cofradia_o_tema,
            es_cofrade=guion.es_semana_santa,
            cliente_sheets=cli_sh,
        )
        slot = analista.elegir_slot_optimo()
        payload_g: dict[str, object] = {
            "fase": "GUION",
            "estilo_fb": guion.estilo_fb,
            "motivo_estilo": guion.motivo_estilo,
            "origen_pestana": pieza.origen_pestana,
            "origen_id": pieza.origen_id,
            "cofradia_o_tema": pieza.cofradia_o_tema,
            "fecha_doc": pieza.fecha_doc,
            "fuente_documental": pieza.fuente_documental,
            "derechos_uso": pieza.derechos_uso,
            "es_video": True,
            "imagen_url": pieza.imagen_url,
            "preview_url": pieza.preview_url,
            "logo_url": logo_id,
            "escudo_url": escudo_id,
            "url_catalogo": url_catalogo,
            "url_utm": guion.url_utm,
            "primer_comentario_sugerido": guion.primer_comentario_sugerido,
            "titulo": guion.titulo,
            "hook": guion.hook,
            "locucion": guion.locucion,
            "laminas_txt": guion.laminas_txt,
            "entidades_apoyo": [list(pair) for pair in guion.entidades_apoyo],
            "copy_completo": guion.copy_completo,
            "color_cofradia_hex": guion.color_tunica_hex,
            "color_acento_hex": guion.color_acento_hex,
            "color_fondo_hex": guion.color_fondo_hex,
            "hashtags": list(guion.hashtags),
            "es_contexto_semana_santa": guion.es_semana_santa,
            "motivo_horario": slot.motivo,
            "slot_key": slot.slot_key,
        }
        prop = PropuestaAprobacion(
            aprobacion_id=aid,
            plataforma="facebook",
            origen_id=pieza.origen_id,
            titulo=guion.titulo,
            slot_propuesto_utc=slot.slot_utc_iso,
            slot_propuesto_madrid=slot.slot_madrid_str,
            preview_url="",
            derechos_uso=pieza.derechos_uso,
            score_auditor=guion.score_guion,
            payload=payload_g,
        )
        if registrar_propuesta_para_revision(conn, prop):
            conn.execute(
                "UPDATE telegram_aprobaciones SET estado = 'PENDIENTE_GUION_ENVIO' WHERE aprobacion_id = ?",
                (aid,),
            )
            conn.commit()
            enviadas.append(aid)

    if not dry_run and tg_hub is not None and enviadas:
        tg_hub.enviar_pendientes_revision(max_envios=max(len(enviadas), 5))

    return {"guiones_preparados": enviadas, "descartadas": descartadas[:8]}


def renderizar_guiones_aprobados(
    conn: sqlite3.Connection,
    *,
    max_renders: int = 1,
    salida_dir: Path = Path("estado/fb_reels_render"),
    tg_hub: TelegramAprobacionHub | None = None,
) -> dict[str, object]:
    rows = conn.execute(
        """
        SELECT * FROM telegram_aprobaciones
        WHERE plataforma = 'facebook' AND estado = 'GUION_APROBADO'
        ORDER BY slot_propuesto_utc ASC
        LIMIT ?
        """,
        (max(1, max_renders),),
    ).fetchall()

    renderizados: list[dict[str, object]] = []
    fallidos: list[dict[str, object]] = []

    for row in rows:
        aid = str(row["aprobacion_id"])
        tit_raw = str(row["titulo"] or "")[:120]
        try:
            dec: object = json.loads(str(row["payload_json"] or "{}"))
            payload = {str(k): v for k, v in dec.items()} if isinstance(dec, dict) else {}
        except json.JSONDecodeError:
            payload = {}

        _avisar_tg_fb(
            tg_hub,
            f"🎬 <b>Renderizando Reel FB</b> · <code>{html.escape(aid)}</code>\n"
            f"<b>Título:</b> {html.escape(tit_raw)}\n"
            "<i>Generando locución, Remotion MP4 y QA visual (2-4 min)…</i>",
        )

        mp4_path = salida_dir / f"{aid}.mp4"
        try:
            ok, msg, audit_vis = renderizar_reel_facebook(payload, mp4_path)
        except Exception as exc_ren:
            ok = False
            msg = f"Excepción en render: {redactar_secretos(str(exc_ren))[:260]}"
            audit_vis = {}

        if not ok:
            conn.execute(
                """
                UPDATE telegram_aprobaciones
                SET estado = 'RECHAZADO_QA_VISUAL', notas_editor = ?, actualizado_en = ?
                WHERE aprobacion_id = ?
                """,
                (msg[:450], utc_now_iso(), aid),
            )
            conn.commit()
            fallidos.append({"aprobacion_id": aid, "error": msg[:260]})
            _avisar_tg_fb(
                tg_hub,
                f"⚠️ <b>Render / QA rechazó el Reel</b> · <code>{html.escape(aid)}</code>\n"
                f"<b>Título:</b> {html.escape(tit_raw)}\n"
                f"<b>Estado:</b> <code>RECHAZADO_QA_VISUAL</code>\n"
                f"<b>Motivo exacto:</b> {html.escape(msg[:320])}",
            )
            continue

        drive_url, metodo_dr = _subir_reel_drive_con_respaldo(mp4_path, f"FB_REEL_{aid}.mp4")
        if drive_url:
            print(f"   [FB Reel Drive] {aid} subido vía {metodo_dr}.")
        else:
            print(f"   ⚠️ [FB Reel Drive] {aid} sin URL de Drive ({metodo_dr}); quedará solo local en este ciclo.")

        payload["fase"] = "VIDEO"
        payload["video_salida"] = str(mp4_path)
        payload["ruta_video_render"] = str(mp4_path)
        payload["audit_video"] = audit_vis

        conn.execute(
            """
            UPDATE telegram_aprobaciones
            SET estado = 'PENDIENTE_VIDEO_ENVIO', preview_url = ?, payload_json = ?,
                approved_sha256 = '', nonce = '', actualizado_en = ?
            WHERE aprobacion_id = ?
            """,
            (drive_url or str(mp4_path), json.dumps(payload, ensure_ascii=False), utc_now_iso(), aid),
        )
        conn.commit()

        enviado_ok = False
        if tg_hub is not None:
            nota_v = html.escape(str(audit_vis.get("nota_1_10") or "-"))
            dict_v = html.escape(str(audit_vis.get("diagnostico_duro") or "QA visual aprobado")[:220])
            estilo_esc = html.escape(str(payload.get("estilo_fb") or "FacebookMemoria"))
            slot_esc = html.escape(str(row["slot_propuesto_madrid"] or ""))
            tit_esc = html.escape(tit_raw)
            caption_vid = (
                f"🎬 <b>VÍDEO [FACEBOOK] · FASE 2/2 (QA VISIÓN OK)</b>\n"
                f"<b>ID:</b> <code>{html.escape(aid)}</code> · <b>Modo:</b> {estilo_esc}\n"
                f"<b>Auditoría visual:</b> ✅ {nota_v}/10 · {dict_v}\n"
                f"<b>Programado (ES):</b> {slot_esc}\n\n"
                f"<b>{tit_esc}</b>\n\n"
                "Elige <b>⚡ Adelantar y publicar hoy</b> o <b>📅 Mantener horario óptimo</b> para sellar y publicar."
            )
            enviado_ok = tg_hub.enviar_video_revision(
                aprobacion_id=aid,
                ruta_mp4=mp4_path,
                caption_html=caption_vid,
                preview_url=drive_url,
            )
            if not enviado_ok and mp4_path.is_file() and mp4_path.stat().st_size > MAX_BYTES_TG_SAFE:
                with tempfile.TemporaryDirectory(prefix="fb_tg_") as td_tg:
                    tg_cmp = Path(td_tg) / f"tg_{mp4_path.name}"
                    if _recomprimir_mp4_para_drive(mp4_path, tg_cmp) and tg_cmp.stat().st_size <= MAX_BYTES_TG_SAFE:
                        enviado_ok = tg_hub.enviar_video_revision(
                            aprobacion_id=aid,
                            ruta_mp4=tg_cmp,
                            caption_html=caption_vid,
                            preview_url=drive_url,
                        )
            if not enviado_ok:
                link_dr = (
                    f'\n🔗 <a href="{html.escape(drive_url, quote=True)}">Ver MP4 en Drive ↗</a>'
                    if drive_url
                    else ""
                )
                _avisar_tg_fb(
                    tg_hub,
                    f"⚠️ <b>Reel renderizado pero falló sendVideo en Telegram</b> · <code>{html.escape(aid)}</code>\n"
                    f"<b>Estado en DB:</b> <code>PENDIENTE_VIDEO_ENVIO</code>"
                    f"{link_dr}",
                )
        renderizados.append({"aprobacion_id": aid, "drive_url": drive_url, "enviado_telegram": enviado_ok})

    return {"renderizados": renderizados, "fallidos": fallidos}


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fábrica de Reels de Facebook (Visión + Voz IG + Logo/Escudo + QA fail-closed)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--modo", choices=("preparar_guiones", "renderizar_pendientes", "ciclo_completo"), default="ciclo_completo")
    parser.add_argument("--max-guiones", type=int, default=2)
    parser.add_argument("--max-renders", type=int, default=1)
    parser.add_argument("--libro-paginas-json", type=Path, default=None)
    parser.add_argument("--salzillo-obras-json", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--salida-json", type=Path, default=Path("estado/fb_reels_resultado.json"))
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    conn = inicializar_db_ecosistema(Path(args.db))
    tg_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    hub = TelegramAprobacionHub(conn, tg_tok, tg_chat) if (tg_tok and tg_chat) else None
    url_cat = os.environ.get("LANDING_BASE_URL", "").strip()

    res_guiones: dict[str, object] = {}
    res_renders: dict[str, object] = {}
    try:
        if args.modo in ("preparar_guiones", "ciclo_completo"):
            cli_sh = SheetsClienteSeguro.desde_entorno()
            rows_lib = (
                _cargar_matriz_json(args.libro_paginas_json)
                if args.libro_paginas_json is not None
                else (cli_sh.leer_rango(TABS_REALES["libro_paginas"], "A2:W") if cli_sh is not None else [])
            )
            rows_sal = (
                _cargar_matriz_json(args.salzillo_obras_json)
                if args.salzillo_obras_json is not None
                else (cli_sh.leer_rango(TABS_REALES["salzillo_obras"], "A2:L") if cli_sh is not None else [])
            )
            piezas = (
                piezas_desde_videoteca_clips(conn, url_cat)
                + piezas_desde_salzillo_obras(rows_sal, url_cat)
                + piezas_desde_libro_paginas(rows_lib, url_cat)
            )
            res_guiones = preparar_guiones_facebook(
                conn,
                piezas,
                max_guiones=max(1, int(args.max_guiones)),
                url_catalogo=url_cat,
                dry_run=bool(args.dry_run),
                tg_hub=hub,
            )

        if args.modo in ("renderizar_pendientes", "ciclo_completo") and not args.dry_run:
            res_renders = renderizar_guiones_aprobados(
                conn,
                max_renders=max(1, int(args.max_renders)),
                tg_hub=hub,
            )
    finally:
        conn.close()

    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "modo": args.modo,
        "dry_run": bool(args.dry_run),
        "guiones": res_guiones,
        "renders": res_renders,
    }
    escribir_json_atomico(Path(args.salida_json), resumen)
    raw_g = res_guiones.get("guiones_preparados")
    raw_r = res_renders.get("renderizados")
    raw_f = res_renders.get("fallidos")
    print(
        redactar_secretos(
            json.dumps(
                {
                    "ok": True,
                    "modo": args.modo,
                    "guiones": len(raw_g) if isinstance(raw_g, list) else 0,
                    "renders": len(raw_r) if isinstance(raw_r, list) else 0,
                    "rechazados_qa": len(raw_f) if isinstance(raw_f, list) else 0,
                },
                ensure_ascii=False,
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())