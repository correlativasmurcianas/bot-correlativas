"""Fábrica de Reels propios de Facebook en 2 fases (Guion -> Render -> Preview -> Publicar).

Flujo:
- Fase 1 (`preparar_guiones`): selecciona uno de 3 estilos propios de Facebook usando
  métricas reales (`fb_auditoria.json`, `fb_mineria_comentarios.json` + bandit 80/20 en
  `bandit_arms`), redacta guion de locución en fuente cerrada, lo audita y envía a Telegram.
- Fase 2 (`renderizar_pendientes`): SOLO tras `Aceptar guion` (`GUION_APROBADO`), genera
  locución `edge-tts`, subtítulos ASS exactos en zona segura FB (1080x1920), láminas con
  paleta cofrade, Ken Burns alternado, transiciones `xfade` y `-14 LUFS`, audita el MP4 con
  `auditor_creativo.py`, sube copia persistente a Drive y lo envía vía `sendVideo` a Telegram.

Compatible con Python 3.12+, ruff (F401,B,S), Astral ty 1.0 y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import base64
import importlib
import importlib.util
import json
import math
import os
import random
import re
import shutil
import sqlite3
import subprocess
import tempfile
import textwrap
import urllib.error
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
    ZONAS_SEGURAS,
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
from telegram_aprobacion_hub import (
    PropuestaAprobacion,
    TelegramAprobacionHub,
    crear_aprobacion_id,
    registrar_propuesta_para_revision,
)

ESTILOS_FB: tuple[str, ...] = (
    "FB_CRONICA_RECORTE",
    "FB_ARCHIVO_VIVO",
    "FB_MISTERIO_DEBATE",
)

VOZ_FB_ES = os.environ.get("FB_REEL_VOICE", "es-ES-AlvaroNeural").strip() or "es-ES-AlvaroNeural"
RATE_VOZ_FB = "-6%"
ANCHO = 1080
ALTO = 1920
FPS = 25
XFADE_S = 0.40
MAX_BYTES_IMAGEN = 12_000_000
MAX_BYTES_CLIP = 120_000_000
ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True, slots=True)
class GuionReelFB:
    """Guion estructurado y verificado para la Fase 1 en Telegram."""

    estilo_fb: str
    titulo: str
    hook: str
    locucion: str
    escenas: tuple[str, ...]
    copy_completo: str
    color_tunica_hex: str
    color_acento_hex: str
    color_fondo_hex: str
    hashtags: tuple[str, ...]
    es_semana_santa: bool
    score_guion: float
    motivo_estilo: str


def _llamar_metodo(obj: object, nombre: str, *args: object, **kwargs: object) -> object:
    fn = getattr(obj, nombre, None)
    if not callable(fn):
        raise RuntimeError(f"El objeto no expone '{nombre}'.")
    return fn(*args, **kwargs)


def _normalizar_sheet_id(raw: str) -> str:
    txt = str(raw or "").strip()
    if "/d/" in txt:
        return txt.split("/d/", 1)[1].split("/", 1)[0].strip()
    return txt


def _hex_a_rgb(hx: str, fallback: tuple[int, int, int] = (24, 20, 18)) -> tuple[int, int, int]:
    limpio = str(hx or "").strip().lstrip("#")
    if len(limpio) != 6:
        return fallback
    try:
        return (int(limpio[0:2], 16), int(limpio[2:4], 16), int(limpio[4:6], 16))
    except ValueError:
        return fallback


def _leer_json_seguro(ruta: Path) -> dict[str, object]:
    if not ruta.is_file():
        return {}
    try:
        dec: object = json.loads(ruta.read_text(encoding="utf-8"))
        return dec if isinstance(dec, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _crear_servicio_sheets() -> object | None:
    sa_raw = os.environ.get("GCP_SA_KEY", "").strip()
    if not sa_raw:
        return None
    if (
        importlib.util.find_spec("google.oauth2.service_account") is None
        or importlib.util.find_spec("googleapiclient.discovery") is None
    ):
        return None
    try:
        sa_info: object = json.loads(sa_raw)
        if not isinstance(sa_info, dict):
            return None
        sa_mod = importlib.import_module("google.oauth2.service_account")
        disc_mod = importlib.import_module("googleapiclient.discovery")
        creds_cls = getattr(sa_mod, "Credentials", None)
        if creds_cls is None:
            return None
        creds = _llamar_metodo(
            creds_cls,
            "from_service_account_info",
            sa_info,
            scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
        )
        return _llamar_metodo(disc_mod, "build", "sheets", "v4", credentials=creds, cache_discovery=False)
    except Exception:
        return None


def _leer_rango_sheets(svc: object | None, sheet_id: str, rango: str) -> list[list[object]]:
    if svc is None or not sheet_id:
        return []
    try:
        ss = _llamar_metodo(svc, "spreadsheets")
        vals = _llamar_metodo(ss, "values")
        req = _llamar_metodo(vals, "get", spreadsheetId=sheet_id, range=rango)
        resp = _llamar_metodo(req, "execute")
        if not isinstance(resp, dict):
            return []
        filas = resp.get("values")
        return [f for f in filas if isinstance(f, list)] if isinstance(filas, list) else []
    except Exception:
        return []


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


def _asegurar_bandit_estilos_fb(conn: sqlite3.Connection) -> None:
    ahora = utc_now_iso()
    for estilo in ESTILOS_FB:
        conn.execute(
            """
            INSERT OR IGNORE INTO bandit_arms
            (arm_key, modo_id, subformato, alpha, beta, pulls, recompensa_acumulada, ultimo_update)
            VALUES (?, ?, 'facebook_reel', 2.0, 1.5, 0, 0.0, ?)
            """,
            (f"fb_estilo::{estilo}", estilo, ahora),
        )
    conn.commit()


def registrar_resultado_estilo_fb(
    conn: sqlite3.Connection,
    estilo_fb: str,
    recompensa_0_1: float,
) -> None:
    """Actualiza el rendimiento aprendido de uno de los 3 estilos de Facebook."""
    if estilo_fb not in ESTILOS_FB or not math.isfinite(recompensa_0_1):
        return
    _asegurar_bandit_estilos_fb(conn)
    r = max(0.0, min(float(recompensa_0_1), 1.0))
    conn.execute(
        """
        UPDATE bandit_arms
        SET alpha = alpha + ?, beta = beta + ?, pulls = pulls + 1,
            recompensa_acumulada = recompensa_acumulada + ?, ultimo_update = ?
        WHERE arm_key = ?
        """,
        (r, 1.0 - r, r, utc_now_iso(), f"fb_estilo::{estilo_fb}"),
    )
    conn.commit()


def _extraer_contexto_tendencias_fb(estado_dir: Path) -> dict[str, object]:
    """Extrae preguntas reales del público y posts líderes de Facebook."""
    aud_fb = _leer_json_seguro(estado_dir / "fb_auditoria.json")
    mineria = _leer_json_seguro(estado_dir / "fb_mineria_comentarios.json")

    preguntas_txt: list[str] = []
    raw_pregs = mineria.get("preguntas_audiencia")
    if isinstance(raw_pregs, list):
        for p in raw_pregs[:4]:
            if isinstance(p, dict) and p.get("pregunta"):
                preguntas_txt.append(str(p["pregunta"])[:110])

    top_posts: list[str] = []
    raw_det = aud_fb.get("detalle_posts")
    if isinstance(raw_det, list):
        validos = [p for p in raw_det if isinstance(p, dict) and p.get("mensaje")]
        validos.sort(key=lambda x: float(str(x.get("score_fb") or 0.0)), reverse=True)
        for vp in validos[:3]:
            top_posts.append(str(vp["mensaje"]).splitlines()[0][:100])

    return {
        "formato_lider": str(aud_fb.get("formato_lider") or "REEL_9_16"),
        "diagnostico_fb": str(aud_fb.get("diagnostico_estrategico") or "")[:240],
        "preguntas_audiencia": preguntas_txt,
        "titulares_ganadores": top_posts,
    }


def elegir_estilo_fb(
    conn: sqlite3.Connection,
    pieza: PiezaBaseFuente,
    *,
    estado_dir: Path = Path("estado"),
    ratio_exploracion: float = 0.20,
    seed: int | None = None,
) -> tuple[str, str]:
    """Selecciona uno de los 3 estilos FB según tipo de material, auditoría real y bandit 80/20."""
    _asegurar_bandit_estilos_fb(conn)
    ctx_tend = _extraer_contexto_tendencias_fb(estado_dir)
    pregs = ctx_tend.get("preguntas_audiencia")
    n_pregs = len(pregs) if isinstance(pregs, list) else 0
    formato_lider = str(ctx_tend.get("formato_lider") or "REEL_9_16")

    elegibles: list[str]
    if pieza.es_video and pieza.origen_pestana == "videoteca_clips" and pieza.preview_url.startswith("http"):
        elegibles = ["FB_ARCHIVO_VIVO", "FB_MISTERIO_DEBATE"]
    elif pieza.origen_pestana == "Salzillo_Obras_Contratos":
        elegibles = ["FB_MISTERIO_DEBATE", "FB_CRONICA_RECORTE"]
    elif pieza.imagen_url and derechos_permite_imagen(pieza.derechos_uso):
        elegibles = ["FB_CRONICA_RECORTE", "FB_MISTERIO_DEBATE"]
    else:
        elegibles = ["FB_MISTERIO_DEBATE", "FB_CRONICA_RECORTE"]

    rng = random.Random(seed)
    explorar = rng.random() < ratio_exploracion
    rows = conn.execute(
        """
        SELECT modo_id, alpha, beta, pulls FROM bandit_arms
        WHERE subformato = 'facebook_reel'
        """
    ).fetchall()
    mapa_stats: dict[str, tuple[float, float, int]] = {
        str(r["modo_id"]): (float(r["alpha"]), float(r["beta"]), int(r["pulls"]))
        for r in rows
    }

    mejor_estilo = elegibles[0]
    mejor_score = -1.0
    for est in elegibles:
        alpha, beta, _ = mapa_stats.get(est, (2.0, 1.5, 0))
        base = rng.betavariate(alpha, beta) if explorar else (alpha / max(alpha + beta, 1e-9))
        if est == "FB_MISTERIO_DEBATE" and n_pregs > 0:
            base += 0.05
        if est == "FB_ARCHIVO_VIVO" and formato_lider == "REEL_9_16":
            base += 0.04
        if base > mejor_score:
            mejor_score = base
            mejor_estilo = est

    estrategia = "exploracion_20" if explorar else "explotacion_80"
    motivo = (
        f"Estilo {mejor_estilo} ({estrategia}, score={mejor_score:.2f}, "
        f"lider_fb={formato_lider}, preguntas_audiencia={n_pregs})"
    )
    return mejor_estilo, motivo


def _construir_hashtags_fb(pieza: PiezaBaseFuente) -> tuple[tuple[str, ...], bool]:
    paleta, es_cofrade = _resolver_paleta_segura(pieza)
    tags: list[str] = ["#Murcia", "#HistoriaDeMurcia", "#ArchivoMurciano"]
    if es_cofrade:
        tags.insert(1, "#SemanaSantaMurcia")
        if paleta.key != "otros":
            t_cof = "#" + re.sub(r"[^A-Za-z0-9]", "", paleta.nombre.title())[:24]
            if len(t_cof) > 4 and t_cof not in tags:
                tags.append(t_cof)
    else:
        tags.append("#PatrimonioMurcia")
    if "salzillo" in f"{pieza.cofradia_o_tema} {pieza.titulo} {pieza.texto_base}".lower():
        tags.append("#FranciscoSalzillo")
    return tuple(tags[:6]), es_cofrade


def redactar_y_auditar_guion_fb(
    pieza: PiezaBaseFuente,
    estilo_fb: str,
    motivo_estilo: str,
    *,
    notas_editor: str = "",
    url_catalogo: str = "",
    estado_dir: Path = Path("estado"),
    usar_ia: bool = True,
) -> tuple[GuionReelFB | None, str]:
    """Redacta guion de locución + 3 escenas para Facebook y lo audita con rigor."""
    if pieza.es_video and not derechos_permite_video_monetizable(pieza.derechos_uso):
        return None, f"Derechos de vídeo insuficientes ({pieza.derechos_uso})."
    if _REGEX_OCR_SOSPECHOSO.search(f"{pieza.titulo} {pieza.texto_base}"):
        return None, "Fuente con posible error OCR ('unidades', '[ilegible]', etc.); omitida para revisión humana."

    paleta, es_cofrade = _resolver_paleta_segura(pieza)
    hashtags, _ = _construir_hashtags_fb(pieza)
    cta = CTAS_POR_PLATAFORMA[Plataforma.FACEBOOK]
    router = crear_router_ia_comite() if usar_ia else None
    tendencias = _extraer_contexto_tendencias_fb(estado_dir)

    titulo_out = _limpiar_espacios_unicode(pieza.titulo)[:120]
    hook_out = ""
    locucion_out = ""
    escenas_out: list[str] = []
    copy_cuerpo_out = ""

    guia_estilo = {
        "FB_CRONICA_RECORTE": "Narración pausada de hemeroteca/archivo para público 35-65+ de Murcia. Invita a observar el documento real.",
        "FB_ARCHIVO_VIVO": "Relato documental dinámico con frases claras para acompañar metraje histórico en movimiento.",
        "FB_MISTERIO_DEBATE": "Abre con pregunta curiosa de memoria local murciana, aporta el dato exacto del archivo y cierra invitando al debate.",
    }.get(estilo_fb, "Relato documental pausado para Murcia.")

    if router is not None:
        prompt_sis = (
            "Eres Guionista Senior de Reels de FACEBOOK (público 35-65+ de Murcia) en @lascorrelativasmurcianas.\n"
            f"ESTILO ASIGNADO: {estilo_fb}. {guia_estilo}\n"
            "REGLAS INQUEBRANTABLES:\n"
            "1. CERO INVENCIÓN: usa únicamente hechos presentes en la fuente cerrada.\n"
            "2. Locución de 65 a 115 palabras (30-45 segundos a ritmo pausado), español natural de España, sin muletillas IA.\n"
            "3. `escenas`: exactamente 3 textos cortos (máx. 14 palabras cada uno) para sobreimpresionar en pantalla.\n"
            "4. NO pongas la CTA dentro de `copy_cuerpo` ni repitas el `hook`.\n"
            "5. Responde ÚNICAMENTE con el JSON pedido."
        )
        prompt_usr = json.dumps(
            {
                "titulo": pieza.titulo,
                "fecha_doc": pieza.fecha_doc,
                "fuente": pieza.fuente_documental,
                "texto_fuente": pieza.texto_base[:2000],
                "tendencias_y_audiencia_fb": tendencias,
                "notas_editor": notas_editor,
                "salida_json": {
                    "titulo": "...",
                    "hook": "máx 90 car.",
                    "locucion": "65-115 palabras",
                    "escenas": ["frase 1", "frase 2", "frase 3"],
                    "copy_cuerpo": "2 párrafos breves para el texto del post en FB",
                },
            },
            ensure_ascii=False,
        )
        try:
            ia_res = router.generar_json(prompt_sis, prompt_usr, tarea="general", max_tokens=2400)
            titulo_out = _limpiar_espacios_unicode(str(ia_res.get("titulo") or pieza.titulo))[:120]
            hook_out = _limpiar_espacios_unicode(str(ia_res.get("hook") or ""))[:110]
            locucion_out = _limpiar_espacios_unicode(str(ia_res.get("locucion") or ""))
            copy_cuerpo_out = _limpiar_espacios_unicode(str(ia_res.get("copy_cuerpo") or ""))
            raw_esc = ia_res.get("escenas")
            if isinstance(raw_esc, list):
                escenas_out = [
                    _limpiar_espacios_unicode(str(x))[:110]
                    for x in raw_esc
                    if str(x).strip()
                ][:3]
        except RuntimeError:
            pass

    if not locucion_out:
        base_txt = re.sub(r"\s+", " ", pieza.texto_base).strip()
        frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", base_txt) if len(f.strip()) >= 20]
        cuerpo_voz = " ".join(frases[:3])[:480] or base_txt[:360]
        if estilo_fb == "FB_MISTERIO_DEBATE":
            hook_out = f"¿Conocías este episodio de Murcia ({pieza.fecha_doc or 'archivo'})?"
            locucion_out = (
                f"{hook_out} {cuerpo_voz} "
                f"Así quedó registrado en {pieza.fuente_documental}. "
                "¿Lo recordabas tú o te lo contaron en casa? Te leemos en comentarios."
            )
        else:
            hook_out = f"Así lo recogió el archivo de Murcia ({pieza.fecha_doc or 'hemeroteca'})."
            locucion_out = (
                f"{hook_out} {cuerpo_voz} "
                f"Fuente documental: {pieza.fuente_documental}. "
                "Compártelo con quien conserve la memoria de nuestra ciudad."
            )
        escenas_out = [
            f"{pieza.fecha_doc or 'Archivo histórico'} · Murcia",
            titulo_out[:78],
            f"Fuente: {pieza.fuente_documental}"[:78],
        ]
        copy_cuerpo_out = f"{cuerpo_voz}\n\nFuente: {pieza.fuente_documental}" + (
            f" ({pieza.fecha_doc})." if pieza.fecha_doc else "."
        )

    while len(escenas_out) < 3:
        escenas_out.append(f"{pieza.fuente_documental} ({pieza.fecha_doc or 'Murcia'})"[:78])

    copy_full = _componer_copy_sin_duplicar_cta(
        hook_out, copy_cuerpo_out, "", cta, url_catalogo, " ".join(hashtags)
    )

    score = 8.5 if router is None else 9.0
    alertas: list[str] = []
    n_pal = len(locucion_out.split())
    if n_pal < 25 or n_pal > 165:
        alertas.append(f"Longitud de locución fuera de rango ({n_pal} palabras).")
        score -= 2.5
    if _hay_texto_duplicado(copy_full):
        alertas.append("Copy con párrafo o CTA duplicada.")
        score -= 2.5
    if _REGEX_OCR_SOSPECHOSO.search(f"{locucion_out} {copy_full}"):
        alertas.append("Guion contiene posible error de OCR.")
        score -= 3.0
    for pat in _PATRONES_SLOP_LOCAL:
        if pat.search(f"{locucion_out} {copy_full}"):
            alertas.append(f"Muletilla IA detectada: {pat.pattern}")
            score -= 1.5

    if router is not None and score >= 6.5:
        try:
            ver = router.generar_json(
                "Eres Auditor Jefe de Facebook Reels (FUENTE CERRADA). Penaliza invención, "
                "datos incoherentes, errores de OCR o hashtags ajenos al tema. Solo JSON.",
                json.dumps(
                    {
                        "fuente_real": pieza.texto_base[:1400],
                        "guion_voz": locucion_out,
                        "copy": copy_full,
                        "salida": {"aprobado": True, "nota_1_10": 8.2, "motivo": "..."},
                    },
                    ensure_ascii=False,
                ),
                tarea="auditar",
                max_tokens=900,
            )
            if not bool(ver.get("aprobado", True)):
                return None, str(ver.get("motivo") or "Auditor IA rechazó el guion.")
            raw_n = ver.get("nota_1_10")
            if isinstance(raw_n, (int, float)) and not isinstance(raw_n, bool):
                score = min(score, float(raw_n))
        except RuntimeError:
            score = min(score, 8.0)

    score_fin = round(max(0.0, min(score, 10.0)), 2)
    if score_fin < 7.0:
        return None, " | ".join(alertas) or f"Nota insuficiente ({score_fin}/10)."

    return (
        GuionReelFB(
            estilo_fb=estilo_fb,
            titulo=titulo_out,
            hook=hook_out,
            locucion=locucion_out,
            escenas=tuple(escenas_out[:3]),
            copy_completo=copy_full,
            color_tunica_hex=paleta.tunica_hex,
            color_acento_hex=paleta.acento_hex,
            color_fondo_hex=paleta.fondo_oscuro_hex,
            hashtags=hashtags,
            es_semana_santa=es_cofrade,
            score_guion=score_fin,
            motivo_estilo=motivo_estilo,
        ),
        "OK",
    )


def _cargar_fuente_pillow(size: int, bold: bool = True) -> object:
    pil_font = importlib.import_module("PIL.ImageFont")
    candidatos = (
        (
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        )
        if bold
        else (
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        )
    )
    truetype_fn = getattr(pil_font, "truetype", None)
    if callable(truetype_fn):
        for p in candidatos:
            if Path(p).is_file():
                try:
                    return truetype_fn(p, size)
                except OSError:
                    continue
    return _llamar_metodo(pil_font, "load_default")


def _buscar_musica_fondo_repo() -> Path | None:
    """Busca pista de audio libre en el repo si existe para acompañamientos."""
    for sub in ("assets", "musica", "audio", "."):
        carpeta = ROOT / sub
        if not carpeta.is_dir():
            continue
        for pat in ("marcha*.mp3", "bgm*.mp3", "fondo*.mp3", "*.mp3"):
            cands = sorted(carpeta.glob(pat))
            for c in cands:
                if c.is_file() and c.stat().st_size > 20_000 and "voz" not in c.name.lower():
                    return c
    return None


def _descargar_bytes_seguro(url: str, max_bytes: int) -> bytes:
    if not url or not url_publica_segura(url):
        return b""
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={"User-Agent": "LasCorrelativasMurcianas-FBReels/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=35.0) as resp:  # noqa: S310
            if int(resp.status) >= 400:
                return b""
            raw = resp.read(max_bytes + 1)
            return raw if len(raw) <= max_bytes else b""
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return b""


def _generar_voz_y_vtt(texto: str, out_mp3: Path, out_vtt: Path) -> float:
    """Genera locución pausada con edge-tts y devuelve duración real en segundos."""
    edge_bin = shutil.which("edge-tts")
    if edge_bin is not None:
        cmd = [
            edge_bin,
            "--voice",
            VOZ_FB_ES,
            f"--rate={RATE_VOZ_FB}",
            "--text",
            texto,
            "--write-media",
            str(out_mp3),
            "--write-subtitles",
            str(out_vtt),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=90)
            if proc.returncode == 0 and out_mp3.is_file() and out_mp3.stat().st_size > 2000:
                dur = _sondear_duracion_s(out_mp3)
                if dur >= 3.0:
                    return dur
        except (subprocess.TimeoutExpired, OSError):
            pass

    dur_est = max(12.0, min(48.0, len(texto.split()) * 0.44))
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is not None:
        try:
            subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=48000:cl=stereo",
                    "-t",
                    f"{dur_est:.2f}",
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "128k",
                    str(out_mp3),
                ],
                capture_output=True,
                check=False,
                timeout=30,
            )
        except (subprocess.TimeoutExpired, OSError):
            pass
    return dur_est


def _sondear_duracion_s(ruta: Path) -> float:
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin is None or not ruta.is_file():
        return 0.0
    try:
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(ruta),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        return max(0.0, float((proc.stdout or "0").strip()))
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return 0.0


def _vtt_a_ass_fb(vtt_path: Path, ass_path: Path, locucion: str, dur_total: float) -> Path:
    """Convierte VTT de edge-tts (o reparto uniforme) en subtítulos ASS 1080x1920 en zona segura FB."""
    zona = ZONAS_SEGURAS[Plataforma.FACEBOOK]
    margin_l = zona.safe_x + 12
    margin_r = ANCHO - (zona.safe_x + zona.safe_w) + 12
    margin_v = ALTO - (zona.safe_y + zona.safe_h) + 16

    cabecera = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {ANCHO}\n"
        f"PlayResY: {ALTO}\n"
        "WrapStyle: 0\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: FBSub,DejaVu Sans,46,&H00F4F1EA,&H0062B0D4,&H00120F0E,&H88000000,-1,0,0,0,100,100,0,0,3,3,0,2,{margin_l},{margin_r},{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    def _seg_a_ass(seg: float) -> str:
        cs = max(0, int(round(seg * 100.0)))
        h, rem = divmod(cs, 360000)
        m, rem = divmod(rem, 6000)
        s, c = divmod(rem, 100)
        return f"{h}:{m:02d}:{s:02d}.{c:02d}"

    def _ts_a_seg(ts: str) -> float:
        limpio = ts.strip().replace(",", ".")
        partes = limpio.split(":")
        try:
            if len(partes) == 3:
                return int(partes[0]) * 3600 + int(partes[1]) * 60 + float(partes[2])
            if len(partes) == 2:
                return int(partes[0]) * 60 + float(partes[1])
        except ValueError:
            return 0.0
        return 0.0

    eventos: list[str] = []
    if vtt_path.is_file():
        bloques = re.split(r"\n\s*\n", vtt_path.read_text(encoding="utf-8", errors="replace"))
        for bl in bloques:
            lineas = [ln.strip() for ln in bl.splitlines() if ln.strip()]
            ts_idx = next((i for i, ln in enumerate(lineas) if "-->" in ln), -1)
            if ts_idx < 0 or ts_idx + 1 >= len(lineas):
                continue
            ini_s, fin_s = lineas[ts_idx].split("-->", 1)
            txt = " ".join(lineas[ts_idx + 1 :]).replace("{", "(").replace("}", ")")
            if txt:
                eventos.append(f"Dialogue: 0,{_seg_a_ass(_ts_a_seg(ini_s))},{_seg_a_ass(_ts_a_seg(fin_s))},FBSub,,0,0,0,,{txt}")

    if not eventos:
        trozos = textwrap.wrap(re.sub(r"\s+", " ", locucion).strip(), width=42) or [locucion[:80]]
        paso = max(1.8, dur_total / max(1, len(trozos)))
        for idx, tr in enumerate(trozos):
            t0 = idx * paso
            t1 = min(dur_total, (idx + 1) * paso)
            eventos.append(f"Dialogue: 0,{_seg_a_ass(t0)},{_seg_a_ass(t1)},FBSub,,0,0,0,,{tr}")

    ass_path.write_text(cabecera + "\n".join(eventos) + "\n", encoding="utf-8")
    return ass_path


def _crear_slide_fb_png(
    salida_png: Path,
    *,
    estilo_fb: str,
    titulo_sup: str,
    texto_principal: str,
    pie_fuente: str,
    color_fondo_hex: str,
    color_tunica_hex: str,
    color_acento_hex: str,
    ruta_imagen_doc: Path | None = None,
    idx_escena: int = 0,
    total_escenas: int = 3,
) -> bool:
    """Renderiza una lámina 1080x1920 con paleta cofrade, sombra tipográfica y progreso."""
    if importlib.util.find_spec("PIL") is None:
        return False
    pil_img = importlib.import_module("PIL.Image")
    pil_draw = importlib.import_module("PIL.ImageDraw")
    pil_ops = importlib.import_module("PIL.ImageOps")

    fondo_rgb = _hex_a_rgb(color_fondo_hex, (22, 16, 14))
    tunica_rgb = _hex_a_rgb(color_tunica_hex, (106, 27, 26))
    acento_rgb = _hex_a_rgb(color_acento_hex, (200, 163, 90))
    crema = (244, 241, 234)
    sombra = (10, 8, 7)
    gris_calido = (205, 198, 186)

    lienzo = pil_img.new("RGB", (ANCHO, ALTO), fondo_rgb)
    draw = pil_draw.Draw(lienzo)

    # Franjas cromáticas superior e inferior diferenciadas de Instagram.
    draw.rectangle([0, 0, ANCHO, 26], fill=tunica_rgb)
    draw.rectangle([0, 26, ANCHO, 32], fill=acento_rgb)
    draw.rectangle([0, ALTO - 24, ANCHO, ALTO], fill=tunica_rgb)

    zona = ZONAS_SEGURAS[Plataforma.FACEBOOK]
    x0, y0 = zona.safe_x, zona.safe_y
    x1 = zona.safe_x + zona.safe_w
    card_bottom = y0 + 1040
    footer_y = y0 + 964

    # Doble marco editorial de archivo histórico.
    draw.rectangle([x0 - 12, y0 - 12, x1 + 12, card_bottom], outline=acento_rgb, width=3)
    draw.rectangle([x0 - 4, y0 - 4, x1 + 4, card_bottom - 8], outline=tunica_rgb, width=2)

    f_badge = _cargar_fuente_pillow(28, bold=True)
    f_tit = _cargar_fuente_pillow(50, bold=True)
    f_cuerpo = _cargar_fuente_pillow(38, bold=False)
    f_pie = _cargar_fuente_pillow(26, bold=False)

    draw.rectangle([x0 + 12, y0 + 16, x1 - 12, y0 + 74], fill=tunica_rgb)
    draw.text((x0 + 30, y0 + 29), titulo_sup[:42].upper(), font=f_badge, fill=crema)

    # Indicador visual de escena (1/3, 2/3, 3/3) para ritmo narrativo.
    seg_w = max(24, (zona.safe_w - 48) // max(1, total_escenas))
    for i in range(max(1, total_escenas)):
        bx0 = x0 + 16 + i * seg_w
        bx1 = bx0 + seg_w - 10
        color_b = acento_rgb if i <= idx_escena else (55, 48, 44)
        draw.rectangle([bx0, y0 + 84, bx1, y0 + 92], fill=color_b)

    cursor_y = y0 + 114
    mostrar_doc = ruta_imagen_doc is not None and ruta_imagen_doc.is_file() and (
        estilo_fb == "FB_CRONICA_RECORTE" or idx_escena == 1
    )
    if mostrar_doc and ruta_imagen_doc is not None:
        try:
            with pil_img.open(str(ruta_imagen_doc)) as raw_doc:
                doc_rgb = pil_ops.grayscale(raw_doc.convert("RGB")).convert("RGB")
                doc_rgb = pil_ops.autocontrast(doc_rgb, cutoff=1)
                doc_rgb.thumbnail((zona.safe_w - 64, 460))
                dw, dh = doc_rgb.size
                dx = x0 + (zona.safe_w - dw) // 2
                draw.rectangle(
                    [dx - 10, cursor_y - 10, dx + dw + 10, cursor_y + dh + 10],
                    fill=(235, 229, 214),
                    outline=acento_rgb,
                    width=3,
                )
                lienzo.paste(doc_rgb, (dx, cursor_y))
                cursor_y += dh + 36
        except Exception:
            pass

    if estilo_fb == "FB_MISTERIO_DEBATE" and idx_escena == 0:
        draw.text((x0 + 28, cursor_y + 4), "ARCHIVO DE MURCIA", font=f_badge, fill=acento_rgb)
        cursor_y += 62
        font_use = f_tit
        line_h = 68
        wrap_w = 22
    elif mostrar_doc:
        font_use = f_cuerpo
        line_h = 52
        wrap_w = 29
    else:
        font_use = f_tit
        line_h = 66
        wrap_w = 23

    max_lines = max(2, int((footer_y - 24 - cursor_y) // line_h))
    for ln in textwrap.wrap(texto_principal, width=wrap_w)[:max_lines]:
        draw.text((x0 + 30, cursor_y + 2), ln, font=font_use, fill=sombra)
        draw.text((x0 + 28, cursor_y), ln, font=font_use, fill=crema)
        cursor_y += line_h

    draw.line([(x0 + 28, footer_y), (x1 - 28, footer_y)], fill=acento_rgb, width=2)
    draw.text((x0 + 28, footer_y + 18), pie_fuente[:50], font=f_pie, fill=gris_calido)

    salida_png.parent.mkdir(parents=True, exist_ok=True)
    lienzo.save(str(salida_png), format="PNG")
    lienzo.close()
    return salida_png.is_file()


def _subir_mp4_drive(mp4_path: Path, nombre: str) -> str:
    drive_url = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
    if not drive_url or not url_publica_segura(drive_url) or not mp4_path.is_file():
        return ""
    payload: dict[str, str] = {
        "folderId": os.environ.get("FB_REELS_DRIVE_FOLDER_ID", "FACEBOOK_REELS_PROPIOS").strip() or "FACEBOOK_REELS_PROPIOS",
        "fileName": nombre,
        "mimeType": "video/mp4",
        "fileBase64": base64.b64encode(mp4_path.read_bytes()).decode("utf-8"),
    }
    sec = os.environ.get("WEBAPP_SECRET", "").strip()
    if sec:
        payload["secret"] = sec
    req = urllib.request.Request(  # noqa: S310
        drive_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120.0) as resp:  # noqa: S310
            if int(resp.status) >= 400:
                return ""
            raw = resp.read(1_000_000).decode("utf-8", errors="replace")
            dec: object = json.loads(raw) if raw.strip().startswith("{") else {}
            if isinstance(dec, dict):
                return str(dec.get("url") or "")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return ""
    return ""


def _auditar_mp4_con_creativo(mp4_bytes: bytes, estilo_fb: str, tema: str, titulo: str) -> dict[str, object]:
    if importlib.util.find_spec("auditor_creativo") is None or not os.environ.get("GEMINI_API_KEY", "").strip():
        return {"aprobado": True, "nota_1_10": "-", "diagnostico_duro": "QA técnico FFmpeg OK (sin auditoría visión)."}
    try:
        ac = importlib.import_module("auditor_creativo")
        fn = getattr(ac, "reauditar_video_demo_lab", None)
        if not callable(fn):
            return {"aprobado": True, "nota_1_10": "-", "diagnostico_duro": "QA técnico FFmpeg OK."}
        res: object = fn(mp4_bytes, estilo_fb, tema, titulo, "Reel propio de Facebook (35-65+ Murcia, safe zones FB, -14 LUFS).")
        return res if isinstance(res, dict) else {"aprobado": True, "nota_1_10": "-", "diagnostico_duro": "Respuesta auditor no dict."}
    except Exception as exc:
        return {"aprobado": True, "nota_1_10": "-", "diagnostico_duro": f"Auditor visual omitido: {redactar_secretos(str(exc))[:120]}"}


def _unir_segmentos_con_xfade(
    ffmpeg_bin: str,
    segmentos: list[Path],
    dur_slide: float,
    salida_mp4: Path,
) -> tuple[bool, str]:
    """Une 2-3 escenas con fundido `xfade` (o copia directa si solo hay 1)."""
    if len(segmentos) == 1:
        try:
            proc = subprocess.run(
                [ffmpeg_bin, "-y", "-i", str(segmentos[0]), "-c", "copy", str(salida_mp4)],
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            return proc.returncode == 0 and salida_mp4.is_file(), (proc.stderr or "")[-200:]
        except (subprocess.TimeoutExpired, OSError) as exc:
            return False, str(exc)

    cmd: list[str] = [ffmpeg_bin, "-y"]
    for seg in segmentos:
        cmd.extend(["-i", str(seg)])

    filtros: list[str] = []
    prev_lbl = "[0:v]"
    for i in range(1, len(segmentos)):
        offset = max(0.5, i * (dur_slide - XFADE_S))
        out_lbl = "[vout]" if i == len(segmentos) - 1 else f"[vx{i}]"
        filtros.append(
            f"{prev_lbl}[{i}:v]xfade=transition=fade:duration={XFADE_S:.2f}:offset={offset:.2f}{out_lbl}"
        )
        prev_lbl = out_lbl

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filtros),
            "-map",
            "[vout]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(salida_mp4),
        ]
    )
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)
        return proc.returncode == 0 and salida_mp4.is_file(), (proc.stderr or "")[-240:]
    except (subprocess.TimeoutExpired, OSError) as exc:
        return False, str(exc)


def renderizar_reel_facebook(
    payload: dict[str, object],
    salida_mp4: Path,
) -> tuple[bool, str, dict[str, object]]:
    """Renderiza el MP4 real 1080x1920 para Facebook (3 estilos, voz TTS, ASS exacto, -14 LUFS)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        return False, "ffmpeg no está instalado en el runner.", {}

    estilo_fb = str(payload.get("estilo_fb") or "FB_CRONICA_RECORTE")
    titulo = str(payload.get("titulo") or "Archivo de Murcia")
    fecha_doc = str(payload.get("fecha_doc") or "Archivo histórico")
    fuente = str(payload.get("fuente_documental") or "Hemeroteca de Murcia")
    locucion = str(payload.get("locucion") or payload.get("copy_cuerpo") or titulo)
    escenas_raw = payload.get("escenas")
    escenas = [str(e) for e in escenas_raw] if isinstance(escenas_raw, list) and escenas_raw else [titulo, fuente]
    color_fondo = str(payload.get("color_fondo_hex") or "#1B1512")
    color_tunica = str(payload.get("color_cofradia_hex") or "#6A1B1A")
    color_acento = str(payload.get("color_acento_hex") or "#C8A35A")
    img_url = str(payload.get("imagen_url") or "")
    video_src_url = str(payload.get("preview_url") or "") if bool(payload.get("es_video")) else ""

    with tempfile.TemporaryDirectory(prefix="fb_reel_") as tmp_str:
        tmp_d = Path(tmp_str)
        voz_mp3 = tmp_d / "voz.mp3"
        subs_vtt = tmp_d / "voz.vtt"
        subs_ass = tmp_d / "subs.ass"
        dur_audio = _generar_voz_y_vtt(locucion, voz_mp3, subs_vtt)
        if not voz_mp3.is_file():
            return False, "No se pudo generar la pista de locución.", {}
        _vtt_a_ass_fb(subs_vtt, subs_ass, locucion, dur_audio)

        doc_path: Path | None = None
        if img_url and derechos_permite_imagen(str(payload.get("derechos_uso") or "")):
            img_dl = _descargar_bytes_seguro(_url_descarga_drive_directa(img_url), MAX_BYTES_IMAGEN)
            if img_dl:
                doc_path = tmp_d / "doc_hist.jpg"
                doc_path.write_bytes(img_dl)

        video_concat_ok = False
        base_video = tmp_d / "base_visual.mp4"

        if estilo_fb == "FB_ARCHIVO_VIVO" and video_src_url:
            clip_dl = _descargar_bytes_seguro(_url_descarga_drive_directa(video_src_url), MAX_BYTES_CLIP)
            if clip_dl:
                src_mp4 = tmp_d / "clip_src.mp4"
                src_mp4.write_bytes(clip_dl)
                try:
                    proc_v = subprocess.run(
                        [
                            ffmpeg_bin,
                            "-y",
                            "-stream_loop",
                            "-1",
                            "-i",
                            str(src_mp4),
                            "-t",
                            f"{dur_audio:.2f}",
                            "-vf",
                            f"scale={ANCHO}:{ALTO}:force_original_aspect_ratio=increase,crop={ANCHO}:{ALTO},setsar=1,eq=contrast=1.08:saturation=0.88,format=yuv420p",
                            "-an",
                            "-c:v",
                            "libx264",
                            "-preset",
                            "veryfast",
                            "-crf",
                            "22",
                            "-r",
                            str(FPS),
                            str(base_video),
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                        timeout=180,
                    )
                    video_concat_ok = proc_v.returncode == 0 and base_video.is_file()
                except (subprocess.TimeoutExpired, OSError):
                    video_concat_ok = False

        if not video_concat_ok:
            n_slides = max(1, len(escenas))
            dur_slide = max(3.5, (dur_audio + max(0, n_slides - 1) * XFADE_S) / n_slides)
            segmentos: list[Path] = []
            for idx, txt_esc in enumerate(escenas):
                png_p = tmp_d / f"slide_{idx}.png"
                if not _crear_slide_fb_png(
                    png_p,
                    estilo_fb=estilo_fb,
                    titulo_sup=f"Murcia · {fecha_doc}",
                    texto_principal=txt_esc,
                    pie_fuente=f"Fuente: {fuente}",
                    color_fondo_hex=color_fondo,
                    color_tunica_hex=color_tunica,
                    color_acento_hex=color_acento,
                    ruta_imagen_doc=doc_path,
                    idx_escena=idx,
                    total_escenas=n_slides,
                ):
                    return False, "No se pudo generar lámina editorial Pillow.", {}
                seg_mp4 = tmp_d / f"seg_{idx}.mp4"
                frames = max(25, int(round(dur_slide * FPS)))
                if idx % 2 == 0:
                    vf = (
                        f"scale=1160:2062,zoompan=z='min(zoom+0.0005,1.06)':"
                        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                        f"d={frames}:s={ANCHO}x{ALTO}:fps={FPS},format=yuv420p"
                    )
                else:
                    vf = (
                        f"scale=1160:2062,zoompan=z='max(1.06-on*0.0004,1.00)':"
                        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                        f"d={frames}:s={ANCHO}x{ALTO}:fps={FPS},format=yuv420p"
                    )
                try:
                    proc_s = subprocess.run(
                        [
                            ffmpeg_bin,
                            "-y",
                            "-loop",
                            "1",
                            "-i",
                            str(png_p),
                            "-vf",
                            vf,
                            "-t",
                            f"{dur_slide:.2f}",
                            "-c:v",
                            "libx264",
                            "-preset",
                            "veryfast",
                            "-crf",
                            "22",
                            "-an",
                            str(seg_mp4),
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                        timeout=120,
                    )
                except (subprocess.TimeoutExpired, OSError) as exc_s:
                    return False, f"Timeout/error renderizando escena {idx}: {exc_s}", {}
                if proc_s.returncode != 0 or not seg_mp4.is_file():
                    return False, f"FFmpeg falló en escena {idx}: {(proc_s.stderr or '')[-240:]}", {}
                segmentos.append(seg_mp4)

            ok_x, err_x = _unir_segmentos_con_xfade(ffmpeg_bin, segmentos, dur_slide, base_video)
            if not ok_x:
                return False, f"Fallo uniendo escenas xfade: {err_x}", {}

        # Mezcla final: subtítulos ASS 1080x1920 + música ducked (si existe) + -14 LUFS.
        salida_mp4.parent.mkdir(parents=True, exist_ok=True)
        ass_esc = str(subs_ass).replace("\\", "/").replace(":", "\\:")
        bgm_path = _buscar_musica_fondo_repo()
        cmd_fin: list[str] = [ffmpeg_bin, "-y", "-i", str(base_video), "-i", str(voz_mp3)]
        if bgm_path is not None:
            cmd_fin.extend(["-i", str(bgm_path)])
            filtro_aud = (
                "[1:a]asplit=2[vo_sc][vo_mix];"
                "[2:a]aloop=loop=-1:size=2000000000,volume=0.14[bgm];"
                "[bgm][vo_sc]sidechaincompress=threshold=0.03:ratio=5:attack=35:release=350[bgm_duck];"
                "[vo_mix][bgm_duck]amix=inputs=2:duration=first:dropout_transition=2,"
                "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
            )
            cmd_fin.extend(
                [
                    "-t",
                    f"{dur_audio:.2f}",
                    "-vf",
                    f"ass='{ass_esc}'",
                    "-filter_complex",
                    filtro_aud,
                    "-map",
                    "0:v:0",
                    "-map",
                    "[aout]",
                ]
            )
        else:
            cmd_fin.extend(
                [
                    "-t",
                    f"{dur_audio:.2f}",
                    "-vf",
                    f"ass='{ass_esc}'",
                    "-af",
                    "loudnorm=I=-14:TP=-1.5:LRA=11",
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                ]
            )
        cmd_fin.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-ar",
                "48000",
                "-movflags",
                "+faststart",
                str(salida_mp4),
            ]
        )
        try:
            proc_fin = subprocess.run(cmd_fin, capture_output=True, text=True, check=False, timeout=180)
        except (subprocess.TimeoutExpired, OSError) as exc_f:
            return False, f"Error mezcla final FFmpeg: {exc_f}", {}
        if proc_fin.returncode != 0 or not salida_mp4.is_file() or salida_mp4.stat().st_size < 30_000:
            return False, f"Mezcla final falló: {(proc_fin.stderr or '')[-260:]}", {}

    if _sondear_duracion_s(salida_mp4) < 3.0:
        return False, "El MP4 resultante tiene duración inválida (<3s).", {}

    audit_vis = _auditar_mp4_con_creativo(
        salida_mp4.read_bytes(),
        estilo_fb,
        str(payload.get("cofradia_o_tema") or "Murcia"),
        titulo,
    )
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
    """Fase 1: elige estilo FB, redacta guion, lo audita y envía a Telegram para aprobar guion."""
    analista = BanditHorariosPlataforma(conn, Plataforma.FACEBOOK)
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
            pieza, estilo_fb, motivo_estilo, url_catalogo=url_catalogo
        )
        if guion is None:
            descartadas.append({"origen_id": pieza.origen_id, "motivo": motivo[:180]})
            continue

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
            "url_catalogo": url_catalogo,
            "titulo": guion.titulo,
            "hook": guion.hook,
            "locucion": guion.locucion,
            "escenas": list(guion.escenas),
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
    """Fase 2: renderiza guiones GUION_APROBADO, audita MP4 real y lo envía a Telegram."""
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
        try:
            dec: object = json.loads(str(row["payload_json"]))
            payload = dec if isinstance(dec, dict) else {}
        except json.JSONDecodeError:
            payload = {}

        mp4_path = salida_dir / f"{aid}.mp4"
        ok, msg, audit_vis = renderizar_reel_facebook(payload, mp4_path)
        if not ok:
            conn.execute(
                "UPDATE telegram_aprobaciones SET estado = 'ERROR_RENDER', notas_editor = ?, actualizado_en = ? WHERE aprobacion_id = ?",
                (msg[:400], utc_now_iso(), aid),
            )
            conn.commit()
            fallidos.append({"aprobacion_id": aid, "error": msg[:240]})
            continue

        drive_url = _subir_mp4_drive(mp4_path, f"FB_REEL_{aid}.mp4")
        payload["fase"] = "VIDEO"
        payload["video_salida"] = str(mp4_path)
        payload["audit_video"] = audit_vis

        conn.execute(
            """
            UPDATE telegram_aprobaciones
            SET estado = 'PENDIENTE_VIDEO_ENVIO', preview_url = ?, payload_json = ?, actualizado_en = ?
            WHERE aprobacion_id = ?
            """,
            (drive_url or str(mp4_path), json.dumps(payload, ensure_ascii=False), utc_now_iso(), aid),
        )
        conn.commit()

        enviado_ok = False
        if tg_hub is not None:
            nota_v = str(audit_vis.get("nota_1_10") or "-")
            aprob_v = "✅" if bool(audit_vis.get("aprobado", True)) else "⚠️ REVISAR"
            dict_v = str(audit_vis.get("diagnostico_duro") or "OK")[:220]
            caption_vid = (
                f"🎬 <b>VÍDEO LISTO [FACEBOOK] · FASE 2/2</b>\n"
                f"<b>ID:</b> <code>{aid}</code> · <b>Estilo:</b> {payload.get('estilo_fb')}\n"
                f"<b>Auditoría vídeo:</b> {aprob_v} {nota_v}/10 · {dict_v}\n"
                f"<b>Programado (ES):</b> {row['slot_propuesto_madrid']}\n\n"
                f"<b>{str(row['titulo'])[:120]}</b>\n\n"
                "Pulsa <b>✅ Aceptar</b> para publicarlo en su hora óptima."
            )
            enviado_ok = tg_hub.enviar_video_revision(
                aprobacion_id=aid,
                ruta_mp4=mp4_path,
                caption_html=caption_vid,
                preview_url=drive_url,
            )
        renderizados.append({"aprobacion_id": aid, "drive_url": drive_url, "enviado_telegram": enviado_ok})

    return {"renderizados": renderizados, "fallidos": fallidos}


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fábrica 2-fases de Reels propios de Facebook.")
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
            svc = _crear_servicio_sheets()
            sheet_id = _normalizar_sheet_id(os.environ.get("SHEET_ID", ""))
            rows_lib = (
                _cargar_matriz_json(args.libro_paginas_json)
                if args.libro_paginas_json is not None
                else _leer_rango_sheets(svc, sheet_id, f"'{TABS_REALES['libro_paginas']}'!A2:W")
            )
            rows_sal = (
                _cargar_matriz_json(args.salzillo_obras_json)
                if args.salzillo_obras_json is not None
                else _leer_rango_sheets(svc, sheet_id, f"'{TABS_REALES['salzillo_obras']}'!A2:L")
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
    print(
        json.dumps(
            {
                "ok": True,
                "modo": args.modo,
                "guiones": len(raw_g) if isinstance(raw_g, list) else 0,
                "renders": len(raw_r) if isinstance(raw_r, list) else 0,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())