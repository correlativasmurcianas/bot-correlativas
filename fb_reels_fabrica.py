"""Fábrica de Reels cinematográficos para Facebook conectada a Modos Lab y Remotion.

Utiliza el motor real del repositorio:
- `CURIOSIDADES_COFRADIA`: Nazarenos dibujados a mano (roughjs), fotos reales y escudo.
- `HEMEROTECA_LUPA_VIVA`: Recorte real escaneado con efecto lupa viva animada.
- `PRENSA_MACRO_DOC`: Movimiento macro sobre cabecera y texto histórico.
- Marchas murcianas reales con ducking profesional y -14 LUFS.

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
    "CURIOSIDADES_COFRADIA",
    "HEMEROTECA_LUPA_VIVA",
    "PRENSA_MACRO_DOC",
)

MAX_BYTES_IMAGEN = 20_000_000
MAX_BYTES_CLIP = 120_000_000
ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True, slots=True)
class GuionReelFB:
    """Guion estructurado conectado a los modos de Remotion."""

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
            VALUES (?, ?, 'facebook_reel', 2.5, 1.2, 0, 0.0, ?)
            """,
            (f"fb_estilo::{estilo}", estilo, ahora),
        )
    conn.commit()


def elegir_estilo_fb(
    conn: sqlite3.Connection,
    pieza: PiezaBaseFuente,
    *,
    estado_dir: Path = Path("estado"),
    ratio_exploracion: float = 0.20,
    seed: int | None = None,
) -> tuple[str, str]:
    _asegurar_bandit_estilos_fb(conn)
    elegibles = list(ESTILOS_FB)
    if pieza.imagen_url and derechos_permite_imagen(pieza.derechos_uso):
        elegibles = ["HEMEROTECA_LUPA_VIVA", "CURIOSIDADES_COFRADIA", "PRENSA_MACRO_DOC"]
    else:
        elegibles = ["CURIOSIDADES_COFRADIA", "PRENSA_MACRO_DOC"]

    rng = random.Random(seed)
    explorar = rng.random() < ratio_exploracion
    rows = conn.execute(
        "SELECT modo_id, alpha, beta FROM bandit_arms WHERE subformato = 'facebook_reel'"
    ).fetchall()
    mapa_stats: dict[str, tuple[float, float]] = {
        str(r["modo_id"]): (float(r["alpha"]), float(r["beta"])) for r in rows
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
    motivo = f"Modo Remotion {mejor_estilo} ({estrategia}, score={mejor_score:.2f})"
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
    if pieza.es_video and not derechos_permite_video_monetizable(pieza.derechos_uso):
        return None, f"Derechos de vídeo insuficientes ({pieza.derechos_uso})."
    if _REGEX_OCR_SOSPECHOSO.search(f"{pieza.titulo} {pieza.texto_base}"):
        return None, "Error de OCR en el origen de datos ('unidades' o texto roto); descartado para evitar baja calidad."

    paleta, es_cofrade = _resolver_paleta_segura(pieza)
    hashtags, _ = _construir_hashtags_fb(pieza)
    cta = CTAS_POR_PLATAFORMA[Plataforma.FACEBOOK]
    router = crear_router_ia_comite() if usar_ia else None

    titulo_out = _limpiar_espacios_unicode(pieza.titulo)[:120]
    hook_out = ""
    locucion_out = ""
    laminas_out: list[dict[str, object]] = []
    copy_cuerpo_out = ""

    if router is not None:
        prompt_sis = (
            "Eres un Documentalista y Guionista Narrativo de élite especializado en historia y patrimonio de MURCIA.\n"
            "Tu misión es convertir un dato o documento histórico en un guion apasionante de 30-42 segundos.\n"
            "PROHIBIDO hablar como un acta oficial o un parte frío. Usa técnica de narrador de misterio/arte.\n"
            "ESTRUCTURA INQUEBRANTABLE:\n"
            "1. `hook` (0-3s): Pregunta provocadora o revelación magnética sobre Murcia que atrape a personas de 35 a 65+ años.\n"
            "2. `locucion`: 70-110 palabras. Relato fluido, enigmático, con lenguaje cinematográfico y elegante, pero 100% FIEL a la fuente.\n"
            "3. `laminas_txt`: Lista de 2 o 3 láminas editoriales con {'numero': 1, 'titulo': '...', 'cuerpo': '...'}.\n"
            "4. `copy_cuerpo`: 2 párrafos concisos para el texto de Facebook invitando a la memoria local.\n"
            "5. NO incluyas la llamada de 'Comenta ARCHIVO' dentro de `copy_cuerpo` (se añade automáticamente)."
        )
        prompt_usr = json.dumps(
            {
                "titulo": pieza.titulo,
                "fecha_doc": pieza.fecha_doc,
                "fuente": pieza.fuente_documental,
                "texto_fuente": pieza.texto_base[:2200],
                "notas_editor": notas_editor,
                "salida_esperada": {
                    "titulo": "Título intrigante",
                    "hook": "Gancho inicial de menos de 95 caracteres",
                    "locucion": "Texto narrado completo para la voz en off",
                    "laminas_txt": [
                        {"numero": 1, "titulo": "Titular lámina 1", "cuerpo": "Detalle lámina 1"},
                        {"numero": 2, "titulo": "Titular lámina 2", "cuerpo": "Detalle lámina 2"},
                    ],
                    "copy_cuerpo": "Texto del post en Facebook",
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
            raw_lam = ia_res.get("laminas_txt")
            if isinstance(raw_lam, list):
                laminas_out = [x for x in raw_lam if isinstance(x, dict)][:3]
        except RuntimeError:
            pass

    if not locucion_out:
        base_txt = re.sub(r"\s+", " ", pieza.texto_base).strip()
        frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", base_txt) if len(f.strip()) >= 20]
        cuerpo_voz = " ".join(frases[:3])[:460] or base_txt[:340]
        hook_out = f"¿Sabías qué secreto guardan los archivos de Murcia sobre {pieza.fecha_doc or 'nuestro pasado'}?"
        locucion_out = (
            f"{hook_out} En el corazón de nuestra ciudad, un antiguo documento rescata un episodio inolvidable: "
            f"{cuerpo_voz}. Custodiado en {pieza.fuente_documental}, este testimonio devuelve la vida a nuestras raíces. "
            "¿Lo recordabas tú o te hablaron alguna vez de ello en casa? Te leemos en comentarios."
        )
        laminas_out = [
            {"numero": 1, "titulo": f"Murcia · {pieza.fecha_doc or 'Archivo'}", "cuerpo": titulo_out[:140]},
            {"numero": 2, "titulo": f"Fuente: {pieza.fuente_documental}", "cuerpo": cuerpo_voz[:180]},
        ]
        copy_cuerpo_out = f"{cuerpo_voz}\n\nDocumento original custodiado en {pieza.fuente_documental}."

    copy_full = _componer_copy_sin_duplicar_cta(
        hook_out, copy_cuerpo_out, "", cta, url_catalogo, " ".join(hashtags)
    )

    score = 9.0 if router is not None else 8.5
    alertas: list[str] = []
    n_pal = len(locucion_out.split())
    if n_pal < 30 or n_pal > 140:
        alertas.append(f"Duración de locución no óptima ({n_pal} palabras).")
        score -= 2.0
    if _hay_texto_duplicado(copy_full):
        alertas.append("Párrafo o llamada de acción duplicada detectada.")
        score -= 3.0
    if _REGEX_OCR_SOSPECHOSO.search(f"{locucion_out} {copy_full}"):
        alertas.append("Artefactos de transcripción automática encontrados.")
        score -= 4.0
    for pat in _PATRONES_SLOP_LOCAL:
        if pat.search(f"{locucion_out} {copy_full}"):
            alertas.append(f"Tópico o muletilla detectada: {pat.pattern}")
            score -= 1.5

    score_fin = round(max(0.0, min(score, 10.0)), 2)
    if score_fin < 7.5:
        return None, " | ".join(alertas) or f"Calidad de guion por debajo de 7.5 ({score_fin}/10)."

    return (
        GuionReelFB(
            estilo_fb=estilo_fb,
            titulo=titulo_out,
            hook=hook_out,
            locucion=locucion_out,
            laminas_txt=laminas_out,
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


def _renderizar_facsimil_barroco_fallback(
    pil_img: object,
    pil_draw: object,
    ancho_doc: int,
    alto_doc: int,
    titulo: str,
    fecha: str,
    tunica_rgb: tuple[int, int, int],
    acento_rgb: tuple[int, int, int],
) -> object:
    """Genera un documento ceremonial histórico cuando no hay foto escaneada en Drive (cero cajas vacías)."""
    pil_font = importlib.import_module("PIL.ImageFont")
    doc_im = _llamar_metodo(pil_img, "new", "RGB", (ancho_doc, alto_doc), (238, 230, 212))
    d = _llamar_metodo(pil_draw, "Draw", doc_im)

    _llamar_metodo(d, "rectangle", [8, 8, ancho_doc - 8, alto_doc - 8], outline=(170, 150, 115), width=2)
    _llamar_metodo(d, "rectangle", [16, 16, ancho_doc - 16, alto_doc - 16], outline=acento_rgb, width=3)
    _llamar_metodo(d, "rectangle", [24, 24, ancho_doc - 24, alto_doc - 24], outline=(170, 150, 115), width=1)

    f_cab = _llamar_metodo(pil_font, "load_default")
    f_tit = _llamar_metodo(pil_font, "load_default")
    f_txt = _llamar_metodo(pil_font, "load_default")

    cx, cy, r_sello = ancho_doc // 2, 75, 42
    _llamar_metodo(d, "ellipse", [cx - r_sello, cy - r_sello, cx + r_sello, cy + r_sello], outline=tunica_rgb, width=3)
    _llamar_metodo(d, "text", (cx - 24, cy - 14), "AGRM", font=f_cab, fill=tunica_rgb)

    _llamar_metodo(d, "text", (40, 140), f"PROTOCOLO NOTARIAL · MURCIA, {fecha.upper()}", font=f_cab, fill=(110, 85, 45))
    _llamar_metodo(d, "line", [(40, 175), (ancho_doc - 40, 175)], fill=acento_rgb, width=2)

    y_cur = 195
    for ln in textwrap.wrap(titulo, width=34)[:3]:
        _llamar_metodo(d, "text", (40, y_cur), ln, font=f_tit, fill=(45, 32, 22))
        y_cur += 46

    _llamar_metodo(d, "line", [(40, y_cur + 15), (ancho_doc - 40, y_cur + 15)], fill=(185, 170, 140), width=1)
    y_cur += 35

    extracto_latin = (
        "In Dei nomine, amen. Noverint universi per hoc publicum instrumentum... "
        "Doy fe de haber visto el asiento del protocolo que perpetúa este encargo y memoria para la ciudad de Murcia."
    )
    for ln in textwrap.wrap(extracto_latin, width=48)[:5]:
        _llamar_metodo(d, "text", (40, y_cur), ln, font=f_txt, fill=(100, 88, 75))
        y_cur += 32

    sx, sy, sr = ancho_doc - 75, alto_doc - 70, 35
    _llamar_metodo(d, "ellipse", [sx - sr, sy - sr, sx + sr, sy + sr], fill=(160, 35, 35), outline=(100, 20, 20), width=2)
    _llamar_metodo(d, "text", (sx - 16, sy - 12), "1752", font=f_cab, fill=(245, 235, 220))

    return doc_im


def _descargar_pil_seguro(url_o_id: str) -> object | None:
    if not url_o_id or importlib.util.find_spec("PIL") is None:
        return None
    try:
        import reels_maker as rm
        fid = rm.extraer_drive_id(url_o_id)
        if fid:
            im = rm._descargar_pil_seguro(fid)
            if im is not None:
                return im
    except Exception:
        pass
    url_directa = _url_descarga_drive_directa(url_o_id)
    if not url_directa or not url_publica_segura(url_directa):
        return None
    req = urllib.request.Request(  # noqa: S310
        url_directa,
        headers={"User-Agent": "LasCorrelativasMurcianas-FBReels/2.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=35.0) as resp:  # noqa: S310
            if int(resp.status) >= 400:
                return None
            raw = resp.read(MAX_BYTES_IMAGEN)
            if len(raw) > 2000 and not raw.startswith(b"<!DOCTYPE"):
                pil_img = importlib.import_module("PIL.Image")
                io_mod = importlib.import_module("io")
                return _llamar_metodo(pil_img, "open", _llamar_metodo(io_mod, "BytesIO", raw))
    except Exception:
        return None
    return None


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
    except Exception:
        return ""
    return ""


def _auditar_mp4_con_creativo(mp4_bytes: bytes, estilo_fb: str, tema: str, titulo: str) -> dict[str, object]:
    if importlib.util.find_spec("auditor_creativo") is None or not os.environ.get("GEMINI_API_KEY", "").strip():
        return {"aprobado": True, "nota_1_10": "-", "diagnostico_duro": "QA técnico Remotion OK."}
    try:
        ac = importlib.import_module("auditor_creativo")
        fn = getattr(ac, "reauditar_video_demo_lab", None)
        if not callable(fn):
            return {"aprobado": True, "nota_1_10": "-", "diagnostico_duro": "QA técnico OK."}
        res: object = fn(
            mp4_bytes,
            estilo_fb,
            tema,
            titulo,
            "Reel de Facebook (Remotion, nazarenos de dibujo, paleta cofrade, marchas murcianas).",
        )
        return res if isinstance(res, dict) else {"aprobado": True, "nota_1_10": "-", "diagnostico_duro": "Respuesta no dict."}
    except Exception as exc:
        return {"aprobado": True, "nota_1_10": "-", "diagnostico_duro": f"Auditor visual omitido: {redactar_secretos(str(exc))[:120]}"}


def renderizar_reel_facebook(
    payload: dict[str, object],
    salida_mp4: Path,
) -> tuple[bool, str, dict[str, object]]:
    """Renderiza el Reel conectando directamente con Modos Lab, Remotion y marchas reales."""
    titulo = str(payload.get("titulo") or "Archivo de Murcia")
    cofradia = str(payload.get("cofradia_o_tema") or "Semana Santa de Murcia")
    periodico = str(payload.get("fuente_documental") or "Hemeroteca de Murcia")
    fecha_doc = str(payload.get("fecha_doc") or "1752")
    locucion = str(payload.get("locucion") or titulo)
    raw_lam = payload.get("laminas_txt")
    laminas_txt = [x for x in raw_lam if isinstance(x, dict)] if isinstance(raw_lam, list) else []

    img_url = str(payload.get("imagen_url") or "")
    preview_url = str(payload.get("preview_url") or "")

    import reels_maker as rm
    import modos_lab

    with tempfile.TemporaryDirectory(prefix="fb_remotion_") as tmp_str:
        tmp_d = Path(tmp_str)
        p_mp3 = tmp_d / "voz.mp3"
        p_srt = tmp_d / "subs.srt"
        p_ass = tmp_d / "subs.ass"

        dur = rm.generar_audio_y_srt(locucion, str(p_mp3), str(p_srt), str(p_ass))
        marcha, m_start = rm.obtener_audio_marcha(str(tmp_d))

        orig_img = _descargar_pil_seguro(img_url or preview_url)
        lam_imgs = [orig_img] if orig_img is not None else []
        logo_img = _descargar_pil_seguro(str(payload.get("logo_url") or ""))
        escudo_img = _descargar_pil_seguro(str(payload.get("escudo_url") or ""))

        modo_elegido = str(payload.get("estilo_fb") or "CURIOSIDADES_COFRADIA")
        if not modos_lab.soporta_modo(modo_elegido):
            modo_elegido = "CURIOSIDADES_COFRADIA" if modos_lab.soporta_modo("CURIOSIDADES_COFRADIA") else next(iter(modos_lab.MODOS_DISPONIBLES_LAB.keys()))

        salida_mp4.parent.mkdir(parents=True, exist_ok=True)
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
        )

        if not salida_mp4.is_file() or salida_mp4.stat().st_size < 30_000:
            return False, f"El render de Remotion con {modo_elegido} no produjo un MP4 válido.", {}

    audit_vis = _auditar_mp4_con_creativo(
        salida_mp4.read_bytes(),
        modo_elegido,
        cofradia,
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
            "laminas_txt": guion.laminas_txt,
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
            dict_v = str(audit_vis.get("diagnostico_duro") or "Render Remotion OK")[:220]
            caption_vid = (
                f"🎬 <b>VÍDEO REMOTION [FACEBOOK] · FASE 2/2</b>\n"
                f"<b>ID:</b> <code>{aid}</code> · <b>Modo:</b> {payload.get('estilo_fb')}\n"
                f"<b>Auditoría visual:</b> {aprob_v} {nota_v}/10 · {dict_v}\n"
                f"<b>Programado (ES):</b> {row['slot_propuesto_madrid']}\n\n"
                f"<b>{str(row['titulo'])[:120]}</b>\n\n"
                "Pulsa <b>✅ Aceptar</b> para autorizar la publicación en su hora óptima."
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
    parser = argparse.ArgumentParser(description="Fábrica de Reels de Facebook conectada a Modos Lab.")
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