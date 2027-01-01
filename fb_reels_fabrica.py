"""Fábrica omnicanal de vídeo broadcast v2.2 (Fuente Cerrada + Departamento 11 modos + QA Respaldo).

Novedades v2.2:
- Conectado a `AUTO_DEPARTAMENTO` y los 11 modos Remotion de `departamento_audiovisual`:
  `HistoriaIlustrada`, `ProcesionNocturna`, `CronicaAtmosferica`, `DioramaPapel`,
  `LeyendaAnimada`, `CuadernoAcuarela`, `SellosGeometricos`, `AzulejoMurciano`,
  `LibroPopUp`, `OleoYCineArchivo`, `DioramaEstrategico`.
- Captura y persiste el dossier real de los 7 agentes en `payload["dossier_departamento"]`
  con fallback controlado al flujo clásico Remotion/Lab si el departamento falla.
- `_auditar_mp4_fail_closed` con telemetría `hl.inspeccionar_video_qa_completo` (OpenCV
  8 frames + EBU R128) y respaldo de Visión IA vía `ia_comite.analizar_video_multimotor`.
- Python 3.12+, ruff y Astral ty 1.0 (cero Any / cero # type: ignore).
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
    _resolver_paleta_segura,
)
from ecosistema_contratos import (
    CTAS_POR_PLATAFORMA,
    Plataforma,
    TABS_REALES,
    abrir_url_segura,
    crear_router_ia_comite,
    derechos_permite_imagen,
    derechos_permite_video_monetizable,
    escribir_json_atomico,
    extraer_drive_file_id,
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
from motor_editorial_rigor import (
    evaluar_reglas_deterministas,
    redactar_guion_reel_fuente_cerrada,
)
from radar_tendencias_y_visual_qa import (
    buscar_imagenes_apoyo_verificadas,
    cargar_activos_marca_corporativos,
    obtener_tendencias_cache,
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

_MODOS_DEPARTAMENTO_CANON: dict[str, str] = {
    "AUTO_DEPARTAMENTO": "AUTO_DEPARTAMENTO",
    "DEPARTAMENTO_AUDIOVISUAL": "AUTO_DEPARTAMENTO",
    "HISTORIAILUSTRADA": "HistoriaIlustrada",
    "HISTORIA_ILUSTRADA": "HistoriaIlustrada",
    "PROCESIONNOCTURNA": "ProcesionNocturna",
    "PROCESION_NOCTURNA": "ProcesionNocturna",
    "CRONICAATMOSFERICA": "CronicaAtmosferica",
    "CRONICA_ATMOSFERICA": "CronicaAtmosferica",
    "DIORAMAPAPEL": "DioramaPapel",
    "DIORAMA_PAPEL": "DioramaPapel",
    "LEYENDAANIMADA": "LeyendaAnimada",
    "LEYENDA_ANIMADA": "LeyendaAnimada",
    "CUADERNOACUARELA": "CuadernoAcuarela",
    "CUADERNO_ACUARELA": "CuadernoAcuarela",
    "SELLOSGEOMETRICOS": "SellosGeometricos",
    "SELLOS_GEOMETRICOS": "SellosGeometricos",
    "AZULEJOMURCIANO": "AzulejoMurciano",
    "AZULEJO_MURCIANO": "AzulejoMurciano",
    "LIBROPOPUP": "LibroPopUp",
    "LIBRO_POPUP": "LibroPopUp",
    "OLEOYCINEARCHIVO": "OleoYCineArchivo",
    "OLEO_Y_CINE_ARCHIVO": "OleoYCineArchivo",
    "DIORAMAESTRATEGICO": "DioramaEstrategico",
    "DIORAMA_ESTRATEGICO": "DioramaEstrategico",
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
    """Guion estructurado en fuente cerrada conectado a los modos reales de Remotion / Lab."""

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
    dossier_fase1: str = ""
    lexico_condicional_activo: bool = False
    dictamen_juez_estado: str = ""
    dictamen_juez_motivo: str = ""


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


def _plataforma_desde_str(raw: str) -> Plataforma:
    norm = str(raw or "facebook").strip().lower()
    for p in Plataforma:
        if p.value == norm:
            return p
    if "youtube_long" in norm:
        return Plataforma.YOUTUBE_LONG
    if "youtube" in norm:
        return Plataforma.YOUTUBE_SHORTS
    if "tiktok" in norm:
        return Plataforma.TIKTOK
    return Plataforma.FACEBOOK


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
            for k in (
                "Formato_Lider",
                "Ganchos_Recomendados_JSON",
                "Que_Potenciar",
                "Que_Corregir",
                "Tendencias_Resumen",
            )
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


def _partir_laminas_por_frases(titulo: str, locucion: str, fuente: str, fecha_doc: str) -> list[dict[str, object]]:
    frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", locucion.strip()) if f.strip()]
    if not frases:
        return [{"numero": 1, "titulo": titulo[:80], "cuerpo": locucion[:220]}]
    mitad = max(1, len(frases) // 2)
    b1 = " ".join(frases[:mitad])[:320]
    b2 = " ".join(frases[mitad:])[:320]
    laminas: list[dict[str, object]] = [{"numero": 1, "titulo": titulo[:80], "cuerpo": b1}]
    if b2:
        laminas.append(
            {
                "numero": 2,
                "titulo": f"{fuente} ({fecha_doc})"[:80],
                "cuerpo": b2,
            }
        )
    return laminas


def redactar_y_auditar_guion_fb(
    pieza: PiezaBaseFuente,
    estilo_fb: str,
    motivo_estilo: str,
    *,
    notas_editor: str = "",
    url_catalogo: str = "",
    feedback_fb_txt: str = "",
    tendencias_fb_txt: str = "",
    memoria_editorial_prompt: str = "",
    usar_ia: bool = True,
) -> tuple[GuionReelFB | None, str]:
    """Redacta guion en fuente cerrada (Paleógrafo -> Léxico condicional -> Juez fail-closed)."""
    if pieza.es_video and not derechos_permite_video_monetizable(pieza.derechos_uso):
        return None, f"Derechos de vídeo insuficientes ({pieza.derechos_uso})."

    router = crear_router_ia_comite() if usar_ia else None
    if router is None:
        return None, "FAIL-CLOSED: IA de guion/verificación no disponible (se evita plantilla robótica)."

    paleta, es_cofrade = _resolver_paleta_segura(pieza)
    hashtags, _ = _construir_hashtags_fb(pieza)
    cta = CTAS_POR_PLATAFORMA[Plataforma.FACEBOOK]
    url_utm = _construir_url_utm_fb(url_catalogo, pieza.origen_id, paleta.key)
    primer_comentario = (
        f"📂 Expediente completo, archivo gratuito y fuentes verificadas aquí: {url_utm}"
        if url_utm
        else ""
    )

    res_ed = redactar_guion_reel_fuente_cerrada(
        plataforma=Plataforma.FACEBOOK,
        titulo=pieza.titulo,
        cofradia_o_tema=pieza.cofradia_o_tema,
        fecha_doc=pieza.fecha_doc,
        fuente_documental=pieza.fuente_documental,
        texto_fuente=pieza.texto_base,
        palabras_min=75,
        palabras_max=108,
        notas_editor=notas_editor,
        feedback_plataforma=feedback_fb_txt,
        tendencias_vistas=tendencias_fb_txt,
        memoria_editorial_prompt=memoria_editorial_prompt,
        nota_minima_juez=NOTA_MINIMA_GUION_FB,
        llm_router=router,
    )
    if not res_ed.ok:
        return None, f"[{res_ed.dictamen_juez.estado}] {res_ed.motivo_rechazo}"

    laminas_out = (
        list(res_ed.laminas_txt)
        if res_ed.laminas_txt
        else _partir_laminas_por_frases(
            res_ed.titulo,
            res_ed.locucion,
            pieza.fuente_documental,
            pieza.fecha_doc,
        )
    )

    preg_extra = (
        "¿Lo viviste o te lo contaron en casa? Cuéntanos en comentarios."
        if ("?" not in res_ed.copy_cuerpo and "¿" not in res_ed.copy_cuerpo)
        else ""
    )
    copy_full = _componer_copy_sin_duplicar_cta(
        res_ed.hook,
        res_ed.copy_cuerpo,
        preg_extra,
        cta,
        url_utm,
        " ".join(hashtags),
        incluir_url_en_cuerpo=False,
    )
    if "http://" in copy_full.lower() or "https://" in copy_full.lower():
        return None, "Enlace externo detectado en cuerpo de Facebook tras composición final."
    if _hay_texto_duplicado(copy_full):
        return None, "Párrafo o CTA duplicada en el copy final de Facebook."

    return (
        GuionReelFB(
            estilo_fb=estilo_fb,
            titulo=res_ed.titulo,
            hook=res_ed.hook,
            locucion=res_ed.locucion,
            laminas_txt=laminas_out,
            copy_completo=copy_full,
            color_tunica_hex=paleta.tunica_hex,
            color_acento_hex=paleta.acento_hex,
            color_fondo_hex=paleta.fondo_oscuro_hex,
            hashtags=hashtags,
            es_semana_santa=es_cofrade,
            score_guion=res_ed.dictamen_juez.nota_1_10,
            motivo_estilo=motivo_estilo,
            entidades_apoyo=res_ed.entidades_apoyo,
            primer_comentario_sugerido=primer_comentario,
            url_utm=url_utm,
            dossier_fase1=res_ed.dossier_fase1,
            lexico_condicional_activo=res_ed.lexico_condicional_activo,
            dictamen_juez_estado=res_ed.dictamen_juez.estado,
            dictamen_juez_motivo=res_ed.dictamen_juez.motivo,
        ),
        "OK",
    )


def _cargar_fuente_serif(tam: int, bold: bool = False) -> object:
    pil_font = importlib.import_module("PIL.ImageFont")
    rutas = (
        (
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        )
        if bold
        else (
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        )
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
        headers={"User-Agent": "LasCorrelativasMurcianas-FBReels/3.4"},
        method="GET",
    )
    try:
        with abrir_url_segura(req, timeout_s=35.0, verificar_dns=True, permitir_redirects=True) as resp:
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


def _parsear_nota_segura(val: object) -> float:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if isinstance(val, str):
        try:
            return float(val.strip().replace(",", "."))
        except ValueError:
            return 0.0
    return 0.0


def _qa_respaldo_ia_comite(
    mp4_bytes: bytes,
    estilo_fb: str,
    tema: str,
    titulo: str,
    plataforma_nombre: str,
) -> dict[str, object] | None:
    """Respaldo real de Visión IA cuando `auditor_creativo` no está o falla."""
    if importlib.util.find_spec("ia_comite") is None or importlib.util.find_spec("herramientas_lab") is None:
        return None
    try:
        hl = importlib.import_module("herramientas_lab")
        ia = importlib.import_module("ia_comite")
        fn_vid = getattr(ia, "analizar_video_multimotor", None)
        if not callable(fn_vid):
            return None
        with tempfile.TemporaryDirectory(prefix="fb_qa_fbk_") as td:
            p_mp4 = Path(td) / "qa.mp4"
            p_mp4.write_bytes(mp4_bytes)
            ins: object = hl.inspeccionar_video_qa_completo(str(p_mp4), td)
            ins_d = ins if isinstance(ins, dict) else {}
            if not bool(ins_d.get("ok", False)):
                return {
                    "aprobado": False,
                    "nota_1_10": 2.0,
                    "diagnostico_duro": f"Telemetría MP4 inválida: {ins_d.get('error') or 'sin frames/resolución'}",
                }
            mov = _parsear_nota_segura(ins_d.get("movimiento_medio"))
            vol_max = ins_d.get("vol_max_db")
            if isinstance(vol_max, (int, float)) and vol_max < -55.0:
                return {"aprobado": False, "nota_1_10": 2.0, "diagnostico_duro": f"Audio mudo ({vol_max}dB)."}
            if mov < 0.08:
                return {"aprobado": False, "nota_1_10": 3.0, "diagnostico_duro": f"Vídeo congelado (mov={mov})."}

            raw_tira = ins_d.get("tira_qa_bytes")
            tira_b = bytes(raw_tira) if isinstance(raw_tira, (bytes, bytearray)) else b""
            proxy_b: bytes = hl.generar_proxy_analisis_mp4(mp4_bytes)
            prompt = (
                f"Juez QA Visual FAIL-CLOSED ({plataforma_nombre} · modo={estilo_fb} · {tema} · {titulo}).\n"
                f"Telemetría: dur={ins_d.get('duracion_s')}s, res={ins_d.get('resolucion')}, "
                f"LUFS={ins_d.get('loudness_i')}, TP={ins_d.get('true_peak_db')}, nitidez={ins_d.get('nitidez_media')}, mov={mov}.\n"
                "Evalúa contraste, legibilidad móvil, zonas seguras y rigor visual con Murcia.\n"
                'SOLO JSON: {"aprobado":true,"nota_1_10":8.0,"diagnostico_duro":"..."}'
            )
            res: object = fn_vid(
                prompt,
                mp4_bytes=proxy_b,
                tira_jpg=tira_b,
                max_seg=75,
                max_tokens=450,
                tarea="auditar",
                nivel_razonamiento="LOW",
                claves_requeridas=("nota_1_10", "aprobado"),
            )
            if isinstance(res, dict):
                nota = _parsear_nota_segura(res.get("nota_1_10"))
                return {
                    "aprobado": bool(res.get("aprobado", False)) and nota >= NOTA_MINIMA_VIDEO_FB,
                    "nota_1_10": nota,
                    "diagnostico_duro": str(res.get("diagnostico_duro") or "QA Visión respaldo OK")[:260],
                    "origen_qa": "ia_comite_respaldo",
                }
    except Exception as exc:
        print(f"   [FB QA Respaldo] {redactar_secretos(str(exc))[:120]}")
    return None


def _auditar_mp4_fail_closed(
    mp4_bytes: bytes,
    estilo_fb: str,
    tema: str,
    titulo: str,
    plataforma_nombre: str = "FACEBOOK",
) -> dict[str, object]:
    """QA VISUAL ESTRICTAMENTE FAIL-CLOSED con doble vía (`auditor_creativo` -> `ia_comite`)."""
    tiene_clave_vision = any(os.environ.get(k, "").strip() for k in _ENV_CLAVES_VISION)
    if not tiene_clave_vision:
        return {
            "aprobado": False,
            "nota_1_10": 0,
            "pendiente_vision": True,
            "diagnostico_duro": "FAIL-CLOSED: faltan claves IA visual para verificar el MP4.",
        }

    if importlib.util.find_spec("auditor_creativo") is not None:
        try:
            ac = importlib.import_module("auditor_creativo")
            fn = getattr(ac, "reauditar_video_demo_lab", None)
            if callable(fn):
                res: object = fn(
                    mp4_bytes,
                    estilo_fb,
                    tema,
                    titulo,
                    (
                        f"Vídeo nativo de {plataforma_nombre} (Murcia). Verifica: apertura nítida frame 0, "
                        "logo corporativo y escudo visibles, documento original/fotos coherentes (cero errores), "
                        "subtítulos legibles en móvil, voz humana y audio EBU R128 -14 LUFS."
                    ),
                )
                if isinstance(res, dict):
                    out: dict[str, object] = {str(k): v for k, v in res.items()}
                    nota = _parsear_nota_segura(out.get("nota_1_10"))
                    pendiente = bool(out.get("pendiente_vision", False))
                    if not pendiente:
                        aprobado = bool(out.get("aprobado", False)) and nota >= NOTA_MINIMA_VIDEO_FB
                        out["aprobado"] = aprobado
                        if not aprobado and nota < NOTA_MINIMA_VIDEO_FB:
                            out["diagnostico_duro"] = f"Nota {nota}/10 < {NOTA_MINIMA_VIDEO_FB}: {str(out.get('diagnostico_duro') or '')}"
                        return out
        except Exception as exc:
            print(f"   [FB QA Primario] Fallback a ia_comite: {redactar_secretos(str(exc))[:140]}")

    res_fbk = _qa_respaldo_ia_comite(mp4_bytes, estilo_fb, tema, titulo, plataforma_nombre)
    if res_fbk is not None:
        return res_fbk

    return {
        "aprobado": False,
        "nota_1_10": 0,
        "pendiente_vision": True,
        "diagnostico_duro": "FAIL-CLOSED: ni auditor_creativo ni el respaldo visual pudieron verificar el MP4.",
    }


def _resolver_modo_lab_real(estilo_raw: str, modos_lab_mod: object) -> str:
    crudo = estilo_raw.strip()
    dep_canon = _MODOS_DEPARTAMENTO_CANON.get(crudo.upper())
    if dep_canon is not None:
        return dep_canon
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
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None or not src_mp4.is_file():
        return False
    cmd = [
        ffmpeg_bin, "-y", "-threads", "2", "-i", str(src_mp4),
        "-c:v", "libx264", "-preset", "medium", "-crf", "26",
        "-maxrate", "2200k", "-bufsize", "4400k", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(dst_mp4),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=180)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0 and dst_mp4.is_file() and dst_mp4.stat().st_size > 20_000


def _subir_reel_drive_con_respaldo(
    mp4_path: Path,
    nombre_drive: str,
    *,
    plataforma: Plataforma = Plataforma.FACEBOOK,
) -> tuple[str, str]:
    drive_url_env = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
    webapp_sec = os.environ.get("WEBAPP_SECRET", "").strip()
    if plataforma in (Plataforma.YOUTUBE_SHORTS, Plataforma.YOUTUBE_LONG):
        folder = os.environ.get("YT_VIDEOS_DRIVE_FOLDER_ID", "YOUTUBE_VIDEOS_PROPIOS").strip() or "YOUTUBE_VIDEOS_PROPIOS"
    elif plataforma == Plataforma.TIKTOK:
        folder = os.environ.get("TIKTOK_VIDEOS_DRIVE_FOLDER_ID", "TIKTOK_VIDEOS_PROPIOS").strip() or "TIKTOK_VIDEOS_PROPIOS"
    else:
        folder = os.environ.get("FB_REELS_DRIVE_FOLDER_ID", "FACEBOOK_REELS_PROPIOS").strip() or "FACEBOOK_REELS_PROPIOS"

    drive_url, metodo_dr = subir_archivo_drive_seguro(
        mp4_path, nombre_drive, mime_type="video/mp4", folder_id=folder,
        drive_upload_url=drive_url_env, webapp_secret=webapp_sec,
    )
    if drive_url:
        return drive_url, metodo_dr

    if mp4_path.is_file() and mp4_path.stat().st_size > MAX_BYTES_APPS_SCRIPT_BIN:
        with tempfile.TemporaryDirectory(prefix="fb_cmp_") as td:
            cmp_mp4 = Path(td) / f"cmp_{mp4_path.name}"
            if _recomprimir_mp4_para_drive(mp4_path, cmp_mp4):
                drive_url, metodo_dr = subir_archivo_drive_seguro(
                    cmp_mp4, nombre_drive, mime_type="video/mp4", folder_id=folder,
                    drive_upload_url=drive_url_env, webapp_secret=webapp_sec,
                )
                if drive_url:
                    return drive_url, f"{metodo_dr}_compacto"
    return "", metodo_dr


def _actualizar_drive_en_registro_departamento(payload: dict[str, object], drive_url: str) -> None:
    """Añade URL e ID de Drive al mismo JSON del guion cuando el reel lo generó el departamento."""
    url_limpia = drive_url.strip()
    if not url_limpia:
        return
    dossier_raw = payload.get("dossier_departamento")
    if not isinstance(dossier_raw, dict):
        return
    registro_raw = dossier_raw.get("registro_guion")
    if not isinstance(registro_raw, dict):
        return
    registro_path = str(registro_raw.get("registro_path") or "").strip()
    if not registro_path:
        return
    file_id = extraer_drive_file_id(url_limpia)
    try:
        import departamento_audiovisual as depto

        actualizado = depto.actualizar_registro_guion_drive(registro_path, url_limpia, file_id)
    except Exception as exc:
        print(
            f"   [Depto Guion IA][AVISO] no se pudo actualizar el registro {registro_path} con Drive: "
            f"{type(exc).__name__}: {redactar_secretos(str(exc))[:160]}"
        )
        return
    if actualizado:
        registro_raw["video_drive_url"] = url_limpia
        registro_raw["video_drive_file_id"] = file_id


def renderizar_reel_facebook(
    payload: dict[str, object],
    salida_mp4: Path,
    *,
    plataforma: Plataforma | None = None,
) -> tuple[bool, str, dict[str, object]]:
    """Renderiza vídeo con comunicación real entre agentes, fallback y QA fail-closed."""
    plat_dest = plataforma if plataforma is not None else _plataforma_desde_str(str(payload.get("plataforma") or "facebook"))
    titulo = str(payload.get("titulo") or "Archivo de Murcia")
    cofradia = str(payload.get("cofradia_o_tema") or "Semana Santa de Murcia")
    periodico = str(payload.get("fuente_documental") or "Hemeroteca de Murcia")
    fecha_doc = str(payload.get("fecha_doc") or "Archivo")
    locucion = str(payload.get("locucion") or "")
    hook_txt = str(payload.get("hook") or titulo[:52])
    es_cofrade = bool(payload.get("es_contexto_semana_santa", True))
    dossier_f1 = str(payload.get("dossier_fase1") or "").strip()
    raw_lam = payload.get("laminas_txt")
    laminas_txt = [x for x in raw_lam if isinstance(x, dict)] if isinstance(raw_lam, list) else []
    if not laminas_txt and locucion.strip():
        laminas_txt = _partir_laminas_por_frases(titulo, locucion, periodico, fecha_doc)

    if not locucion.strip() or len(locucion.split()) < 20:
        return False, "Locución vacía o demasiado corta para renderizar vídeo.", {}

    if dossier_f1:
        alertas_pre, _, _ = evaluar_reglas_deterministas(
            f"{titulo}\n{hook_txt}\n{locucion}",
            dossier_f1,
            fecha_doc=fecha_doc,
            contexto="reel",
            plataforma=plat_dest,
        )
        if alertas_pre:
            return False, f"Pre-render bloqueado por rigor documental: {' | '.join(alertas_pre[:4])}", {}

    import herramientas_lab as hl
    import modos_lab
    import reels_maker as rm

    estilo_default = (
        "DocumentalYT16x9"
        if plat_dest == Plataforma.YOUTUBE_LONG
        else ("TikTokArchivoHook" if plat_dest in (Plataforma.YOUTUBE_SHORTS, Plataforma.TIKTOK) else "FacebookMemoria")
    )
    modo_elegido = _resolver_modo_lab_real(str(payload.get("estilo_fb") or payload.get("modo_video") or estilo_default), modos_lab)
    es_modo_depto = modo_elegido in _MODOS_DEPARTAMENTO_CANON.values()

    if es_modo_depto:
        salida_mp4.parent.mkdir(parents=True, exist_ok=True)
        texto_fuente_dep = "\n\n".join(
            p for p in (dossier_f1, locucion, str(payload.get("copy_completo") or "")) if p
        )
        try:
            dossier_dep = hl.renderizar_con_departamento_audiovisual(
                modo_departamento=modo_elegido,
                titulo=hook_txt or titulo,
                texto_fuente=texto_fuente_dep,
                cofradia=cofradia,
                fecha_doc=fecha_doc,
                fuente_doc=periodico,
                out_mp4=str(salida_mp4),
            )
            payload["dossier_departamento"] = dossier_dep
            if salida_mp4.is_file() and salida_mp4.stat().st_size >= 30_000:
                qa_raw = dossier_dep.get("qa")
                qa_d = qa_raw if isinstance(qa_raw, dict) else {}
                nota_dep = _parsear_nota_segura(qa_d.get("nota_1_10"))
                if (
                    bool(qa_d.get("vision_verificada", False))
                    and bool(qa_d.get("aprobado", False))
                    and nota_dep >= NOTA_MINIMA_VIDEO_FB
                ):
                    return True, "OK", {
                        "aprobado": True,
                        "nota_1_10": nota_dep,
                        "diagnostico_duro": str(qa_d.get("motivo") or "QA Departamento Visión OK"),
                        "origen_qa": "departamento_audiovisual",
                    }
                pendiente_dep = bool(qa_d.get("pendiente_revision_humana", False))
                if not pendiente_dep:
                    reg_dep = dossier_dep.get("registro_guion")
                    if isinstance(reg_dep, dict):
                        reg_qa = reg_dep.get("qa")
                        if isinstance(reg_qa, dict):
                            pendiente_dep = bool(reg_qa.get("pendiente_revision_humana", False))
                if pendiente_dep:
                    motivo_pend = str(qa_d.get("motivo") or "Posible lectura errónea del juez visual")[:260]
                    return False, f"QA Departamento pendiente de revisión humana: {motivo_pend}", {
                        "aprobado": False,
                        "pendiente_revision_humana": True,
                        "nota_1_10": nota_dep,
                        "diagnostico_duro": motivo_pend,
                        "origen_qa": "departamento_audiovisual",
                    }
                audit_vis = _auditar_mp4_fail_closed(
                    salida_mp4.read_bytes(),
                    modo_elegido,
                    cofradia,
                    titulo,
                    plataforma_nombre=plat_dest.value.upper(),
                )
                if not bool(audit_vis.get("aprobado", False)):
                    salida_mp4.unlink(missing_ok=True)
                    return False, f"QA visual rechazó el MP4: {str(audit_vis.get('diagnostico_duro') or '')[:260]}", audit_vis
                return True, "OK", audit_vis
            raise RuntimeError(f"El modo {modo_elegido} no produjo un MP4 válido.")
        except Exception as exc_dep:
            print(f"   [FB Fallback Departamento -> Clásico] {redactar_secretos(str(exc_dep))[:180]}")
            modo_elegido = estilo_default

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
        with tempfile.TemporaryDirectory(prefix="omni_remotion_") as tmp_str:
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
                if m_c is not None:
                    citas_resaltar.append(m_c.group(1))

            salida_mp4.parent.mkdir(parents=True, exist_ok=True)
            rm_ctx = rm._ctx_cine_completo() if hasattr(rm, "_ctx_cine_completo") else {}

            if plat_dest != Plataforma.FACEBOOK or modo_elegido in ("FacebookMemoria", "TikTokArchivoHook", "DocumentalYT16x9"):
                from PIL import Image as PilImage

                orig_typed = orig_img if isinstance(orig_img, PilImage.Image) else None
                lam_typed = [x for x in lam_imgs if isinstance(x, PilImage.Image)]
                logo_typed = logo_img if isinstance(logo_img, PilImage.Image) else None
                esc_typed = escudo_img if isinstance(escudo_img, PilImage.Image) else None
                laminas_obj_legacy: list[object] = [dict(x) for x in laminas_txt]
                hl.renderizar_con_remotion_plataforma(
                    plataforma=plat_dest,
                    modo_o_estilo=modo_elegido,
                    tmp_dir=str(tmp_d),
                    orig_img=orig_typed,
                    lamina_imgs=lam_typed,
                    logo_img=logo_typed,
                    escudo_img=esc_typed,
                    cofradia=cofradia,
                    periodico=periodico,
                    fecha_doc=fecha_doc,
                    laminas_texto=laminas_obj_legacy,
                    path_mp3=str(p_mp3),
                    path_srt=str(p_srt),
                    dur_audio=dur,
                    audio_marcha=marcha,
                    marcha_start=m_start,
                    out_mp4=str(salida_mp4),
                    citas_resaltar=citas_resaltar,
                    video_clips=clips_locales or None,
                    hook_titulo=hook_txt,
                    cta_texto=CTAS_POR_PLATAFORMA.get(plat_dest, CTAS_POR_PLATAFORMA[Plataforma.FACEBOOK]),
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
        plataforma_nombre=plat_dest.value.upper(),
    )
    if not bool(audit_vis.get("aprobado", False)):
        salida_mp4.unlink(missing_ok=True)
        return False, f"QA visual rechazó el MP4: {str(audit_vis.get('diagnostico_duro') or '')[:260]}", audit_vis
    return True, "OK", audit_vis


def renderizar_pendientes_suite_omnicanal(
    conn: sqlite3.Connection,
    *,
    max_renders: int = 3,
    salida_dir: Path = Path("estado/suite_renders"),
    dry_run: bool = False,
    tg_hub: TelegramAprobacionHub | None = None,
) -> dict[str, object]:
    """Renderiza piezas `PENDIENTE_RENDER` de `programadas_plataforma` (FB, YT Shorts/Long, TikTok)."""
    rows = conn.execute(
        """
        SELECT p.*, c.hook AS cola_hook, c.locucion AS cola_locucion,
               c.fuente_documental AS cola_fuente, c.fecha_doc AS cola_fecha,
               c.derechos_uso AS cola_derechos, c.dossier_fase1 AS cola_dossier,
               c.entidades_apoyo_json AS cola_ents, c.cofradia_key AS cola_cof,
               c.origen_id AS cola_origen_id, c.origen_pestana AS cola_origen_pestana
        FROM programadas_plataforma p
        LEFT JOIN cola_editorial_plataforma c ON c.id_pieza = p.id_pieza
        WHERE p.estado = 'PENDIENTE_RENDER'
        ORDER BY p.slot_utc_iso ASC
        LIMIT ?
        """,
        (max(1, max_renders),),
    ).fetchall()

    renderizados: list[dict[str, object]] = []
    fallidos: list[dict[str, object]] = []
    pendientes_revision: list[dict[str, object]] = []

    for r in rows:
        id_prog = str(r["id_prog"])
        id_pieza = str(r["id_pieza"] or id_prog)
        plat_raw = str(r["plataforma"] or "facebook").strip().lower()
        plat_enum = _plataforma_desde_str(plat_raw)
        titulo = str(r["titulo"] or "Archivo de Murcia")
        locucion = str(r["cola_locucion"] or r["copy_completo"] or "").strip()
        derechos = str(r["cola_derechos"] or "DOMINIO_PUBLICO_OK")

        if not derechos_permite_video_monetizable(derechos):
            err_lic = f"Bloqueado por derechos no monetizables: {derechos}"
            conn.execute(
                "UPDATE programadas_plataforma SET estado = 'BLOQUEADO_DERECHOS', resultado_auditoria = ?, actualizado_en = ? WHERE id_prog = ?",
                (err_lic[:260], utc_now_iso(), id_prog),
            )
            conn.commit()
            fallidos.append({"id_prog": id_prog, "plataforma": plat_raw, "error": err_lic})
            continue

        if dry_run:
            renderizados.append({"id_prog": id_prog, "plataforma": plat_raw, "estado": "dry_run_pendiente"})
            continue

        try:
            ents_dec: object = json.loads(str(r["cola_ents"] or "[]"))
            ents_list = ents_dec if isinstance(ents_dec, list) else []
        except json.JSONDecodeError:
            ents_list = []

        media_prev = str(r["media_url"] or "").strip()
        cof_key = str(r["cofradia_key"] or r["cola_cof"] or "otros")
        payload: dict[str, object] = {
            "plataforma": plat_raw,
            "modo_video": str(r["modo_video"] or ""),
            "estilo_fb": str(r["modo_video"] or ""),
            "titulo": titulo,
            "hook": str(r["cola_hook"] or titulo[:52]),
            "locucion": locucion,
            "cofradia_o_tema": cof_key,
            "fuente_documental": str(r["cola_fuente"] or "Archivo de Murcia"),
            "fecha_doc": str(r["cola_fecha"] or "Archivo"),
            "dossier_fase1": str(r["cola_dossier"] or ""),
            "entidades_apoyo": ents_list,
            "preview_url": media_prev,
            "imagen_url": "" if _es_url_o_ruta_video(media_prev) else media_prev,
            "es_contexto_semana_santa": cof_key != "otros",
        }

        mp4_path = salida_dir / f"{id_pieza}.mp4"
        try:
            ok, msg, audit_vis = renderizar_reel_facebook(payload, mp4_path, plataforma=plat_enum)
        except Exception as exc_r:
            ok = False
            msg = f"Excepción en render omnicanal: {redactar_secretos(str(exc_r))[:240]}"
            audit_vis = {}

        ahora = utc_now_iso()
        pendiente_rev = bool(audit_vis.get("pendiente_revision_humana", False))
        if not ok and not pendiente_rev:
            conn.execute(
                "UPDATE programadas_plataforma SET estado = 'RECHAZADO_QA_VISUAL', resultado_auditoria = ?, actualizado_en = ? WHERE id_prog = ?",
                (msg[:300], ahora, id_prog),
            )
            conn.execute(
                "UPDATE cola_editorial_plataforma SET estado = 'RECHAZADO_QA_VISUAL', notas_editor = ?, actualizado_en = ? WHERE id_pieza = ?",
                (msg[:400], ahora, id_pieza),
            )
            conn.commit()
            fallidos.append({"id_prog": id_prog, "plataforma": plat_raw, "error": msg[:260]})
            _avisar_tg_fb(
                tg_hub,
                f"⚠️ <b>Render / QA rechazó [{html.escape(plat_raw.upper())}]</b> · <code>{html.escape(id_prog)}</code>\n"
                f"{html.escape(msg[:300])}",
            )
            continue

        drive_url, metodo_dr = _subir_reel_drive_con_respaldo(
            mp4_path, f"{plat_raw.upper()}_{id_pieza}.mp4", plataforma=plat_enum,
        )
        _actualizar_drive_en_registro_departamento(payload, drive_url)
        if pendiente_rev:
            media_pend = drive_url or str(mp4_path)
            res_pend = f"PENDIENTE_REVISION_HUMANA: {msg}"[:300]
            conn.execute(
                """
                UPDATE programadas_plataforma
                SET media_url = ?, estado = 'PENDIENTE_REVISION', resultado_auditoria = ?, actualizado_en = ?
                WHERE id_prog = ?
                """,
                (media_pend, res_pend, ahora, id_prog),
            )
            if drive_url:
                conn.execute(
                    """
                    UPDATE cola_editorial_plataforma
                    SET estado = 'PENDIENTE_REVISION', media_url = ?, drive_file_id = ?, notas_editor = ?, actualizado_en = ?
                    WHERE id_pieza = ?
                    """,
                    (drive_url, extraer_drive_file_id(drive_url), res_pend[:400], ahora, id_pieza),
                )
            else:
                conn.execute(
                    "UPDATE cola_editorial_plataforma SET estado = 'PENDIENTE_REVISION', notas_editor = ?, actualizado_en = ? WHERE id_pieza = ?",
                    (res_pend[:400], ahora, id_pieza),
                )
            conn.commit()
            pendientes_revision.append(
                {
                    "id_prog": id_prog,
                    "id_pieza": id_pieza,
                    "plataforma": plat_raw,
                    "mp4_local": str(mp4_path),
                    "drive_url": drive_url,
                    "motivo": msg[:260],
                }
            )
            _avisar_tg_fb(
                tg_hub,
                f"⚠️ <b>QA dudoso · pendiente de revisión humana [{html.escape(plat_raw.upper())}]</b> · <code>{html.escape(id_prog)}</code>\n"
                f"{html.escape(msg[:300])}",
            )
            continue

        media_programada = (
            str(mp4_path)
            if plat_enum in (Plataforma.YOUTUBE_SHORTS, Plataforma.YOUTUBE_LONG, Plataforma.TIKTOK)
            else (drive_url or str(mp4_path))
        )
        res_aud_txt = (
            f"QA_VISION_OK {audit_vis.get('nota_1_10', '-')}/10 · Drive({metodo_dr}): "
            f"{str(audit_vis.get('diagnostico_duro') or '')[:160]}"
        )
        conn.execute(
            """
            UPDATE programadas_plataforma
            SET media_url = ?, estado = 'PROGRAMADO', resultado_auditoria = ?, actualizado_en = ?
            WHERE id_prog = ?
            """,
            (media_programada, res_aud_txt[:300], ahora, id_prog),
        )
        if drive_url:
            conn.execute(
                "UPDATE cola_editorial_plataforma SET media_url = ?, drive_file_id = ?, actualizado_en = ? WHERE id_pieza = ?",
                (drive_url, extraer_drive_file_id(drive_url), ahora, id_pieza),
            )
        conn.commit()
        renderizados.append(
            {
                "id_prog": id_prog,
                "id_pieza": id_pieza,
                "plataforma": plat_raw,
                "mp4_local": str(mp4_path),
                "drive_url": drive_url,
            }
        )

    return {"renderizados": renderizados, "fallidos": fallidos, "pendientes_revision": pendientes_revision}


def preparar_guiones_facebook(
    conn: sqlite3.Connection,
    piezas: list[PiezaBaseFuente],
    *,
    max_guiones: int = 2,
    url_catalogo: str = "",
    memoria_editorial_prompt: str = "",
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
            pieza, estilo_fb, motivo_estilo, url_catalogo=url_catalogo,
            feedback_fb_txt=feedback_fb, tendencias_fb_txt=tendencias_fb,
            memoria_editorial_prompt=memoria_editorial_prompt,
        )
        if guion is None:
            descartadas.append({"origen_id": pieza.origen_id, "motivo": motivo[:220]})
            continue

        logo_id, escudo_id = cargar_activos_marca_corporativos(
            pieza.cofradia_o_tema, es_cofrade=guion.es_semana_santa, cliente_sheets=cli_sh,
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
            "dossier_fase1": guion.dossier_fase1,
            "lexico_condicional_activo": guion.lexico_condicional_activo,
            "dictamen_juez_estado": guion.dictamen_juez_estado,
            "dictamen_juez_motivo": guion.dictamen_juez_motivo,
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
            ok, msg, audit_vis = renderizar_reel_facebook(payload, mp4_path, plataforma=Plataforma.FACEBOOK)
        except Exception as exc_ren:
            ok = False
            msg = f"Excepción en render: {redactar_secretos(str(exc_ren))[:260]}"
            audit_vis = {}

        pendiente_rev = bool(audit_vis.get("pendiente_revision_humana", False))
        if not ok and not pendiente_rev:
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

        drive_url, metodo_dr = _subir_reel_drive_con_respaldo(
            mp4_path, f"FB_REEL_{aid}.mp4", plataforma=Plataforma.FACEBOOK
        )
        _actualizar_drive_en_registro_departamento(payload, drive_url)
        if drive_url:
            print(f"   [FB Reel Drive] {aid} subido vía {metodo_dr}.")
        else:
            print(f"   ⚠️ [FB Reel Drive] {aid} sin URL de Drive ({metodo_dr}); quedará solo local.")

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
            dict_origen = audit_vis.get("diagnostico_duro") or (
                "QA visual aprobado" if not pendiente_rev else msg
            )
            dict_v = html.escape(str(dict_origen)[:220])
            estilo_esc = html.escape(str(payload.get("estilo_fb") or "FacebookMemoria"))
            slot_esc = html.escape(str(row["slot_propuesto_madrid"] or ""))
            tit_esc = html.escape(tit_raw)
            if pendiente_rev:
                caption_vid = (
                    "⚠️ <b>VÍDEO [FACEBOOK] · PENDIENTE DE REVISIÓN HUMANA</b>\n"
                    f"<b>ID:</b> <code>{html.escape(aid)}</code> · <b>Modo:</b> {estilo_esc}\n"
                    f"<b>Auditoría visual:</b> ⚠️ {nota_v}/10 · {dict_v}\n"
                    f"<b>Programado (ES):</b> {slot_esc}\n\n"
                    f"<b>{tit_esc}</b>\n\n"
                    "El QA citó una errata dudosa. Revisa el vídeo y aprueba o rechaza."
                )
            else:
                caption_vid = (
                    f"🎬 <b>VÍDEO [FACEBOOK] · FASE 2/2 (QA VISIÓN OK)</b>\n"
                    f"<b>ID:</b> <code>{html.escape(aid)}</code> · <b>Modo:</b> {estilo_esc}\n"
                    f"<b>Auditoría visual:</b> ✅ {nota_v}/10 · {dict_v}\n"
                    f"<b>Programado (ES):</b> {slot_esc}\n\n"
                    f"<b>{tit_esc}</b>\n\n"
                    "Revisa y aprueba desde la Suite Web (o aquí como respaldo)."
                )
            enviado_ok = tg_hub.enviar_video_revision(
                aprobacion_id=aid, ruta_mp4=mp4_path, caption_html=caption_vid, preview_url=drive_url,
            )
            if not enviado_ok and mp4_path.is_file() and mp4_path.stat().st_size > MAX_BYTES_TG_SAFE:
                with tempfile.TemporaryDirectory(prefix="fb_tg_") as td_tg:
                    tg_cmp = Path(td_tg) / f"tg_{mp4_path.name}"
                    if _recomprimir_mp4_para_drive(mp4_path, tg_cmp) and tg_cmp.stat().st_size <= MAX_BYTES_TG_SAFE:
                        enviado_ok = tg_hub.enviar_video_revision(
                            aprobacion_id=aid, ruta_mp4=tg_cmp, caption_html=caption_vid, preview_url=drive_url,
                        )
            if not enviado_ok:
                link_dr = f'\n🔗 <a href="{html.escape(drive_url, quote=True)}">Ver MP4 en Drive ↗</a>' if drive_url else ""
                _avisar_tg_fb(
                    tg_hub,
                    f"⚠️ <b>Reel renderizado pero falló sendVideo en Telegram</b> · <code>{html.escape(aid)}</code>\n"
                    f"<b>Estado en DB:</b> <code>PENDIENTE_VIDEO_ENVIO</code>{link_dr}",
                )
        renderizados.append(
            {
                "aprobacion_id": aid,
                "drive_url": drive_url,
                "enviado_telegram": enviado_ok,
                "pendiente_revision_humana": pendiente_rev,
            }
        )

    return {"renderizados": renderizados, "fallidos": fallidos}


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fábrica omnicanal de vídeo broadcast v2.2 (FB + Suite Web YT/TikTok + Departamento 11 modos)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument(
        "--modo",
        choices=("preparar_guiones", "renderizar_pendientes", "renderizar_suite_omnicanal", "ciclo_completo"),
        default="ciclo_completo",
    )
    parser.add_argument("--max-guiones", type=int, default=2)
    parser.add_argument("--max-renders", type=int, default=2)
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
    res_suite: dict[str, object] = {}
    try:
        if args.modo in ("preparar_guiones", "ciclo_completo"):
            cli_sh = SheetsClienteSeguro.desde_entorno()
            rows_lib: list[list[object]] = (
                _cargar_matriz_json(args.libro_paginas_json)
                if args.libro_paginas_json is not None
                else ([list(r) for r in cli_sh.leer_rango(TABS_REALES["libro_paginas"], "A2:W")] if cli_sh is not None else [])
            )
            rows_sal: list[list[object]] = (
                _cargar_matriz_json(args.salzillo_obras_json)
                if args.salzillo_obras_json is not None
                else ([list(r) for r in cli_sh.leer_rango(TABS_REALES["salzillo_obras"], "A2:L")] if cli_sh is not None else [])
            )
            piezas = (
                piezas_desde_videoteca_clips(conn, url_cat)
                + piezas_desde_salzillo_obras(rows_sal, url_cat)
                + piezas_desde_libro_paginas(rows_lib, url_cat)
            )
            res_guiones = preparar_guiones_facebook(
                conn, piezas, max_guiones=max(1, int(args.max_guiones)),
                url_catalogo=url_cat, dry_run=bool(args.dry_run), tg_hub=hub,
            )

        if args.modo in ("renderizar_pendientes", "ciclo_completo") and not args.dry_run:
            res_renders = renderizar_guiones_aprobados(conn, max_renders=max(1, int(args.max_renders)), tg_hub=hub)

        if args.modo in ("renderizar_suite_omnicanal", "ciclo_completo"):
            res_suite = renderizar_pendientes_suite_omnicanal(
                conn, max_renders=max(1, int(args.max_renders)), dry_run=bool(args.dry_run), tg_hub=hub,
            )
    finally:
        conn.close()

    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "modo": args.modo,
        "dry_run": bool(args.dry_run),
        "guiones": res_guiones,
        "renders": res_renders,
        "renders_suite_omnicanal": res_suite,
    }
    escribir_json_atomico(Path(args.salida_json), resumen)
    raw_g = res_guiones.get("guiones_preparados")
    raw_r = res_renders.get("renderizados")
    raw_rs = res_suite.get("renderizados")
    raw_f = res_renders.get("fallidos")
    print(
        redactar_secretos(
            json.dumps(
                {
                    "ok": True,
                    "modo": args.modo,
                    "guiones": len(raw_g) if isinstance(raw_g, list) else 0,
                    "renders_fb": len(raw_r) if isinstance(raw_r, list) else 0,
                    "renders_suite": len(raw_rs) if isinstance(raw_rs, list) else 0,
                    "rechazados_qa": len(raw_f) if isinstance(raw_f, list) else 0,
                },
                ensure_ascii=False,
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())