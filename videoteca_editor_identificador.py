"""Editor e identificador selectivo de videoteca histórica (alta recuperación, cero basura en Drive).

Flujo:
1. Pre-chequeo SSRF/DNS, tamaño (<= 1.8 GB) y estado legal real (`libro_derechos.py` +
   estado humano `AUTORIZADO`). En modo archivo privado (`VIDEOTECA_MODO_ARCHIVO=1` o
   `--permitir-archivo-privado`), descarga y recorta para archivo interno etiquetando los
   clips sin cesión como `PENDIENTE_PERMISO` (sin falsear derechos).
2. Descarga efímera en /tmp (NUNCA en Drive): HTTP directo para MP4/WebM o `yt-dlp` acotado
   (`source_raw.%(ext)s`) para YouTube / `cine.patrimonio.digital` / `regmurcia.com` / RTVE.
3. ffprobe + cambios de plano FFmpeg optimizado (320p @ 2 fps, umbral 0.20 para B/N y fundidos)
   + filtro luminancia/nitidez apto para procesiones nocturnas (0 tokens IA).
4. Collage de 3 fotogramas -> Consejo de 2 agentes (`ia_comite.py` real) en fuente cerrada.
   Si el Agente 1 aprueba (>= 5.5/10) y el Juez sufre timeout/429, el clip se conserva como
   `PENDIENTE_REVISION_JUEZ` para no perder joyas.
5. Recorte H.264/AAC -14 LUFS + alimiter SOLO de clips ganadores -> subida Drive doble vía.
6. Sync Google Sheets (`Videoteca_Clips`) + aviso Telegram con enlace Drive.
7. Purga total del bruto y descartados en `finally:` + lápida permanente en SQLite.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

import libro_derechos as ld
import notificador
from ecosistema_contratos import (
    DEFAULT_HTTP_USER_AGENT,
    PALETA_COFRADIAS_MURCIA,
    TABS_REALES,
    IaComiteRouterAdapter,
    abrir_url_segura,
    clasificar_cofradia_key,
    construir_prompt_fuente_cerrada,
    crear_router_ia_comite,
    escribir_json_atomico,
    hash_estable,
    inicializar_db_ecosistema,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)
from sheets_drive_seguro import (
    MAX_BYTES_APPS_SCRIPT_BIN,
    SheetsClienteSeguro,
    subir_archivo_drive_seguro,
)
from videoteca_fuentes_y_buscador import es_descarga_segura_runner, obtener_cola_cronologica


def _env_int(nombre: str, defecto: int, minimo: int, maximo: int) -> int:
    raw = os.environ.get(nombre, "").strip()
    try:
        val = int(raw) if raw else defecto
    except ValueError:
        return defecto
    return max(minimo, min(maximo, val))


def _env_float(nombre: str, defecto: float, minimo: float, maximo: float) -> float:
    raw = os.environ.get(nombre, "").strip()
    try:
        val = float(raw) if raw else defecto
    except ValueError:
        return defecto
    return max(minimo, min(maximo, val))


DUR_MIN_CLIP_S = 3.0
DUR_MAX_CLIP_S = 24.0
MAX_CANDIDATOS_POR_VIDEO = _env_int("MAX_CANDIDATOS_VIDEO", 32, 4, 60)
NOTA_MINIMA_APROBACION = _env_float("VIDEOTECA_NOTA_MIN", 5.5, 3.0, 9.5)
UMBRAL_ESCENA_DEFAULT = _env_float("VIDEOTECA_UMBRAL_ESCENA", 0.20, 0.08, 0.60)
MAX_BYTES_DESCARGA_TMP = 1_800_000_000
MAX_ANALISIS_SEGUNDOS = 1200.0  # 20 min máx. en runner gratuito por archivo largo.
CLAVES_COFRADIA_VALIDAS: frozenset[str] = frozenset(PALETA_COFRADIAS_MURCIA.keys())

CABECERAS_VIDEOTECA_CLIPS: list[str] = [
    "clip_id", "video_key", "anio_verificado", "cofradia_key",
    "inicio_s", "fin_s", "duracion_s", "calidad_score", "dictamen_juez",
    "estado", "paso_o_lugar", "hecho_verificado", "ruta_mp4_o_drive",
    "video_url_ficha", "creado_en",
]

_REGEX_PTS_TIME = re.compile(r"pts_time:(\d+(?:\.\d+)?)")
_REGEX_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_EXTS_VIDEO_YTDLP = frozenset({".mp4", ".mkv", ".webm", ".mov", ".m4v", ".ts", ".flv"})


@dataclass(frozen=True, slots=True)
class InfoVideo:
    """Metadatos técnicos reales obtenidos vía ffprobe."""

    duracion_s: float
    ancho_px: int
    alto_px: int
    tiene_audio: bool


@dataclass(frozen=True, slots=True)
class SegmentoCandidato:
    """Tramo temporal candidato detectado localmente sin gastar tokens."""

    inicio_s: float
    fin_s: float
    luminancia: float
    nitidez: float
    ruta_collage: str = ""

    def duracion_s(self) -> float:
        return round(max(0.0, self.fin_s - self.inicio_s), 2)


@dataclass(frozen=True, slots=True)
class ClipAprobado:
    """Clip histórico verificado listo para Sheets / Telegram / revisión."""

    clip_id: str
    video_key: str
    inicio_s: float
    fin_s: float
    cofradia_key: str
    anio_verificado: str
    paso_o_lugar: str
    hecho_verificado: str
    calidad_score: float
    dictamen_juez: str
    ruta_mp4_o_drive: str
    video_url_ficha: str = ""
    estado_clip: str = "PENDIENTE_REVISION"

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _cargar_pillow_image_mod() -> object | None:
    if importlib.util.find_spec("PIL.Image") is None:
        return None
    try:
        return importlib.import_module("PIL.Image")
    except Exception:
        return None


def _resolver_adapter_ia(ia_mod: object | None) -> IaComiteRouterAdapter | None:
    if isinstance(ia_mod, IaComiteRouterAdapter):
        return ia_mod
    if ia_mod is not None:
        return IaComiteRouterAdapter(ia_mod)
    return crear_router_ia_comite()


def _resolver_url_descarga_ytdlp(registro: dict[str, object]) -> str:
    """Resuelve la URL real de vídeo para `yt-dlp` (YouTube directo o embebido en CinePD)."""
    ext_id = str(registro.get("id_externo") or "").strip()
    if ":" in ext_id:
        _, posible_yt = ext_id.split(":", 1)
        if _REGEX_YT_ID.fullmatch(posible_yt.strip()):
            return f"https://www.youtube.com/watch?v={posible_yt.strip()}"

    url_ficha = str(registro.get("url_ficha") or "").strip()
    if url_ficha and url_publica_segura(url_ficha, verificar_dns=False):
        return url_ficha
    return ""


def descargar_video_efimero(url: str, destino: Path, max_bytes: int = MAX_BYTES_DESCARGA_TMP) -> bool:
    """Descarga por bloques en /tmp validando SSRF/DNS, MIME y límite estricto."""
    if not url_publica_segura(url, verificar_dns=True):
        return False
    destino.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={"User-Agent": DEFAULT_HTTP_USER_AGENT},
        method="GET",
    )
    leidos = 0
    try:
        with abrir_url_segura(
            req,
            timeout_s=60.0,
            verificar_dns=True,
            permitir_redirects=True,
        ) as resp, destino.open("wb") as fh:
            status_code = int(getattr(resp, "status", 200))
            if status_code >= 400:
                destino.unlink(missing_ok=True)
                return False
            hdrs = getattr(resp, "headers", None)
            ctype = str(hdrs.get("Content-Type") or "").lower() if hdrs is not None else ""
            if "text/html" in ctype or "application/json" in ctype or "text/plain" in ctype:
                destino.unlink(missing_ok=True)
                return False
            while True:
                bloque = resp.read(1024 * 1024)
                if not bloque:
                    break
                leidos += len(bloque)
                if leidos > max_bytes:
                    destino.unlink(missing_ok=True)
                    return False
                fh.write(bloque)
        if leidos < 10_000:
            destino.unlink(missing_ok=True)
            return False
        return True
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        destino.unlink(missing_ok=True)
        return False


def descargar_video_ytdlp_efimero(
    url: str,
    destino: Path,
    max_bytes: int = MAX_BYTES_DESCARGA_TMP,
) -> Path | None:
    """Descarga efímera en /tmp mediante `yt-dlp` usando `%(ext)s` para evitar fallos de contenedor."""
    ytdlp_bin = shutil.which("yt-dlp")
    if ytdlp_bin is None or not url_publica_segura(url, verificar_dns=True):
        return None

    destino.parent.mkdir(parents=True, exist_ok=True)
    for previo in destino.parent.glob(f"{destino.stem}.*"):
        previo.unlink(missing_ok=True)

    plantilla = str(destino.parent / f"{destino.stem}.%(ext)s")
    max_mb = max(10, int(max_bytes // (1024 * 1024)))
    cmd = [
        ytdlp_bin,
        "--no-playlist",
        "--no-cache-dir",
        "--no-warnings",
        "--retries", "2",
        "--socket-timeout", "15",
        "--max-filesize", f"{max_mb}M",
        "--format", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b",
        "--merge-output-format", "mp4",
        "-o", plantilla,
        "--",
        url,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=240)
    except (subprocess.TimeoutExpired, OSError):
        for resto in destino.parent.glob(f"{destino.stem}.*"):
            resto.unlink(missing_ok=True)
        return None

    candidatos = [
        p
        for p in destino.parent.glob(f"{destino.stem}.*")
        if p.is_file() and p.suffix.lower() in _EXTS_VIDEO_YTDLP and p.stat().st_size >= 10_000
    ]
    if proc.returncode != 0 and not candidatos:
        err_det = redactar_secretos((proc.stderr or "").replace("\n", " "))[:160]
        print(f"   [Videoteca yt-dlp] Fallo descarga {url[:75]}: {err_det}")
        return None
    if not candidatos:
        return None

    elegido = max(candidatos, key=lambda p: p.stat().st_size)
    if elegido.stat().st_size > max_bytes:
        for resto in destino.parent.glob(f"{destino.stem}.*"):
            resto.unlink(missing_ok=True)
        return None
    return elegido


def sondear_video_ffprobe(ruta_video: Path) -> InfoVideo | None:
    """Lee duración, dimensiones y pista de audio reales con ffprobe."""
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin is None or not ruta_video.is_file():
        return None
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height",
        "-of", "json",
        str(ruta_video),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if proc.returncode != 0:
        return None
    try:
        decoded: object = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(decoded, dict):
        return None

    fmt = decoded.get("format")
    dur_raw = fmt.get("duration") if isinstance(fmt, dict) else 0
    try:
        duracion = float(str(dur_raw or 0))
    except ValueError:
        duracion = 0.0
    if duracion <= 0:
        return None

    ancho, alto, tiene_audio = 0, 0, False
    streams = decoded.get("streams")
    if isinstance(streams, list):
        for st in streams:
            if not isinstance(st, dict):
                continue
            ctype = str(st.get("codec_type") or "")
            if ctype == "video" and ancho == 0:
                raw_w = st.get("width")
                raw_h = st.get("height")
                ancho = int(raw_w) if isinstance(raw_w, (int, float)) else 0
                alto = int(raw_h) if isinstance(raw_h, (int, float)) else 0
            elif ctype == "audio":
                tiene_audio = True
    return InfoVideo(duracion_s=round(duracion, 2), ancho_px=ancho, alto_px=alto, tiene_audio=tiene_audio)


def detectar_cortes_escena(
    ruta_video: Path,
    duracion_total_s: float,
    umbral_escena: float = UMBRAL_ESCENA_DEFAULT,
    max_analisis_s: float = MAX_ANALISIS_SEGUNDOS,
) -> list[tuple[float, float]]:
    """Detecta cambios de plano localmente (320p @ 2 fps, umbral 0.20 para B/N y fundidos)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None or duracion_total_s < DUR_MIN_CLIP_S:
        return []
    limite_s = min(duracion_total_s, max(DUR_MIN_CLIP_S, max_analisis_s))

    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-threads", "2",
        "-t", f"{limite_s:.2f}",
        "-i", str(ruta_video),
        "-vf", f"scale=320:-2,fps=2,select='gt(scene,{umbral_escena:.2f})',showinfo",
        "-an",
        "-f", "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=180)
    except (subprocess.TimeoutExpired, OSError):
        return []

    puntos: list[float] = [0.0]
    for match in _REGEX_PTS_TIME.finditer(proc.stderr or ""):
        try:
            t = float(match.group(1))
        except ValueError:
            continue
        if 0.5 < t < limite_s - 0.5 and (t - puntos[-1]) >= DUR_MIN_CLIP_S:
            puntos.append(round(t, 2))
    puntos.append(round(limite_s, 2))

    segmentos: list[tuple[float, float]] = []
    for idx in range(len(puntos) - 1):
        ini, fin = puntos[idx], puntos[idx + 1]
        cursor = ini
        while (fin - cursor) > DUR_MAX_CLIP_S:
            segmentos.append((round(cursor, 2), round(cursor + DUR_MAX_CLIP_S, 2)))
            cursor += DUR_MAX_CLIP_S
        if (fin - cursor) >= DUR_MIN_CLIP_S:
            segmentos.append((round(cursor, 2), round(fin, 2)))
    return segmentos


def _medir_luminancia_y_nitidez(rutas_frames: list[Path]) -> tuple[float, float]:
    """Calcula (luminancia_media 0..1, nitidez_gradiente 0..1) con Pillow."""
    pil_img = _cargar_pillow_image_mod()
    open_fn = getattr(pil_img, "open", None) if pil_img is not None else None
    if not callable(open_fn) or not rutas_frames:
        return 0.45, 0.25

    lums: list[float] = []
    nits: list[float] = []
    for rf in rutas_frames:
        if not rf.is_file():
            continue
        try:
            raw_im = open_fn(str(rf))
            try:
                conv_fn = getattr(raw_im, "convert", None)
                if not callable(conv_fn):
                    continue
                im_l = conv_fn("L")
                res_fn = getattr(im_l, "resize", None)
                if not callable(res_fn):
                    continue
                gris = res_fn((96, 54))
                data_fn = getattr(gris, "getdata", None)
                if not callable(data_fn):
                    continue
                raw_pix = data_fn()
                pix = [float(p) / 255.0 for p in list(raw_pix)]
                if len(pix) < 96 * 54:
                    continue
                lums.append(sum(pix) / len(pix))
                w, h = 96, 54
                diffs = 0.0
                cnt = 0
                for y in range(h - 1):
                    row = y * w
                    for x in range(w - 1):
                        v = pix[row + x]
                        diffs += abs(v - pix[row + x + 1]) + abs(v - pix[row + w + x])
                        cnt += 2
                nits.append(min(1.0, (diffs / max(1, cnt)) * 6.0))
            finally:
                close_fn = getattr(raw_im, "close", None)
                if callable(close_fn):
                    close_fn()
        except Exception:
            continue
    if not lums:
        return 0.0, 0.0
    return round(sum(lums) / len(lums), 4), round(sum(nits) / len(nits), 4)


def _extraer_frame_jpg(ruta_video: Path, ts_s: float, salida_jpg: Path) -> bool:
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        return False
    cmd = [
        ffmpeg_bin,
        "-y",
        "-ss", f"{max(0.0, ts_s):.2f}",
        "-i", str(ruta_video),
        "-frames:v", "1",
        "-vf", "scale=480:-2",
        "-q:v", "4",
        str(salida_jpg),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=25)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0 and salida_jpg.is_file() and salida_jpg.stat().st_size > 1200


def construir_collage_clip(rutas_frames: list[Path], salida_jpg: Path) -> bool:
    """Une hasta 3 fotogramas clave en 1 solo JPEG compacto (ahorra 3x en tokens visión)."""
    pil_img = _cargar_pillow_image_mod()
    open_fn = getattr(pil_img, "open", None) if pil_img is not None else None
    new_fn = getattr(pil_img, "new", None) if pil_img is not None else None
    validos = [p for p in rutas_frames if p.is_file()]
    if not callable(open_fn) or not callable(new_fn) or not validos:
        return False
    try:
        cw, ch = 420, 236
        lienzo = new_fn("RGB", (cw * len(validos), ch), (18, 16, 15))
        paste_fn = getattr(lienzo, "paste", None)
        save_fn = getattr(lienzo, "save", None)
        close_l_fn = getattr(lienzo, "close", None)
        if not callable(paste_fn) or not callable(save_fn):
            return False
        try:
            for idx, rf in enumerate(validos):
                im_raw = open_fn(str(rf))
                try:
                    conv_fn = getattr(im_raw, "convert", None)
                    if not callable(conv_fn):
                        continue
                    tile = conv_fn("RGB")
                    thumb_fn = getattr(tile, "thumbnail", None)
                    if callable(thumb_fn):
                        thumb_fn((cw, ch))
                    size_obj = getattr(tile, "size", (cw, ch))
                    tw = int(size_obj[0]) if isinstance(size_obj, tuple) and len(size_obj) >= 2 else cw
                    th = int(size_obj[1]) if isinstance(size_obj, tuple) and len(size_obj) >= 2 else ch
                    ox = idx * cw + (cw - tw) // 2
                    oy = (ch - th) // 2
                    paste_fn(tile, (ox, oy))
                finally:
                    close_i = getattr(im_raw, "close", None)
                    if callable(close_i):
                        close_i()
            salida_jpg.parent.mkdir(parents=True, exist_ok=True)
            save_fn(str(salida_jpg), format="JPEG", quality=82, optimize=True)
        finally:
            if callable(close_l_fn):
                close_l_fn()
        return salida_jpg.is_file()
    except Exception:
        return False


def filtrar_y_empaquetar_candidatos(
    ruta_video: Path,
    segmentos: list[tuple[float, float]],
    tmp_dir: Path,
    max_candidatos: int = MAX_CANDIDATOS_POR_VIDEO,
) -> list[SegmentoCandidato]:
    """Descarta solo negros absolutos/flashazos y reparte candidatos por todo el vídeo."""
    buenos: list[SegmentoCandidato] = []
    lote = segmentos
    if len(segmentos) > max_candidatos * 3:
        paso = len(segmentos) / float(max_candidatos * 3)
        lote = [segmentos[int(i * paso)] for i in range(max_candidatos * 3)]

    for idx, (ini, fin) in enumerate(lote):
        dur = fin - ini
        if dur < DUR_MIN_CLIP_S:
            continue
        frames: list[Path] = []
        for pos_idx, frac in enumerate((0.20, 0.50, 0.80)):
            fp = tmp_dir / f"seg_{idx:03d}_f{pos_idx}.jpg"
            if _extraer_frame_jpg(ruta_video, ini + dur * frac, fp):
                frames.append(fp)
        if not frames:
            continue
        lum, nit = _medir_luminancia_y_nitidez(frames)
        # Rango amplio para preservar procesiones nocturnas (Silencio, Perdón, Sepulcro) y cine 16 mm.
        if not (0.04 <= lum <= 0.94) or nit < 0.035:
            for fp in frames:
                fp.unlink(missing_ok=True)
            continue
        collage_p = tmp_dir / f"seg_{idx:03d}_collage.jpg"
        ok_col = construir_collage_clip(frames, collage_p)
        for fp in frames:
            fp.unlink(missing_ok=True)
        if not ok_col:
            continue
        buenos.append(
            SegmentoCandidato(
                inicio_s=ini,
                fin_s=fin,
                luminancia=lum,
                nitidez=nit,
                ruta_collage=str(collage_p),
            )
        )

    buenos.sort(key=lambda s: (s.nitidez, s.duracion_s()), reverse=True)
    seleccion = buenos[:max_candidatos]
    for d in buenos[max_candidatos:]:
        if d.ruta_collage:
            Path(d.ruta_collage).unlink(missing_ok=True)
    seleccion.sort(key=lambda s: s.inicio_s)
    return seleccion


def identificar_y_juzgar_clip(
    registro_video: dict[str, object],
    segmento: SegmentoCandidato,
    *,
    contexto_fuente_cerrada: str = "",
    ia_mod: object | None = None,
    permitir_fallback_sin_juez: bool = True,
) -> dict[str, object] | None:
    """Consejo de 2 agentes blindado contra prompt-injection en modo alta recuperación."""
    adapter = _resolver_adapter_ia(ia_mod)
    if adapter is None or not segmento.ruta_collage or not Path(segmento.ruta_collage).is_file():
        return None
    collage_bytes = Path(segmento.ruta_collage).read_bytes()
    titulo = str(registro_video.get("titulo") or "")
    desc = str(registro_video.get("descripcion") or "")
    anio_cat = str(registro_video.get("anio") or "")
    fuente = str(registro_video.get("fuente") or "")
    cof_pista = str(registro_video.get("cofradia_key") or "otros")

    bloques_ag1: list[tuple[str, str, int]] = [
        (
            "METADATOS_VIDEO",
            f"Fuente: {fuente}\nAño catálogo: {anio_cat}\nCofradía pista: {cof_pista}\n"
            f"Título: {titulo}\nDescripción: {desc}\nTramo: {segmento.inicio_s:.1f}s - {segmento.fin_s:.1f}s",
            900,
        ),
    ]
    if contexto_fuente_cerrada.strip():
        bloques_ag1.append(("CONTEXTO_HEMEROTECA", contexto_fuente_cerrada, 900))

    prompt_ag1 = construir_prompt_fuente_cerrada(
        (
            "Eres Archivista Visual de la Semana Santa de MURCIA CAPITAL.\n"
            "El vídeo fuente YA ha sido filtrado como Semana Santa de Murcia / Salzillo.\n"
            "Inspecciona el collage de 3 fotogramas. REGLAS (modo alta recuperación):\n"
            "1. Marca es_util=false SOLO si es cartela fija de título/créditos, menú, logotipo, "
            "pantalla negra/vacía, publicidad o algo claramente ajeno a Murcia/patrimonio sacro.\n"
            "2. NO descartes primeros planos (tallas, manos, túnicas, capuces, estantes, tronos, "
            "bordados, restauraciones, archivo en B/N) aunque no se lea un cartel de 'Murcia'.\n"
            "3. Marca es_murcia_capital=false SOLO si ves prueba explícita de otra ciudad.\n"
            "4. CERO INVENCIÓN: no inventes año, escultor ni cofradía si no constan en imagen o metadatos.\n"
            f"5. Usa solo cofradia_key de esta lista: {sorted(CLAVES_COFRADIA_VALIDAS)}."
        ),
        bloques_ag1,
        'SOLO JSON: {"es_util":true,"es_murcia_capital":true,"cofradia_key":"otros","anio_verificado":"","paso_o_lugar":"...","hecho_verificado":"1-2 frases fieles solo a metadatos/imagen","calidad_1_10":7}',
    )

    try:
        res1 = adapter.analizar_imagen_json(
            collage_bytes,
            "image/jpeg",
            prompt_ag1,
            max_seg=70,
            max_tokens=750,
            tarea="auditar",
            nivel_razonamiento="LOW",
            claves_requeridas=("es_util", "cofradia_key", "calidad_1_10"),
        )
    except Exception:
        return None
    if res1 is None or not bool(res1.get("es_util")):
        return None
    if res1.get("es_murcia_capital") is False:
        return None

    cof_raw = str(res1.get("cofradia_key") or cof_pista or "otros").strip().lower()
    cof_k = cof_raw if cof_raw in CLAVES_COFRADIA_VALIDAS else clasificar_cofradia_key(cof_raw)
    try:
        calidad = float(str(res1.get("calidad_1_10") or 0))
    except (ValueError, TypeError):
        calidad = 0.0
    if calidad < NOTA_MINIMA_APROBACION:
        return None

    bloques_juez: list[tuple[str, str, int]] = [
        ("METADATOS_REALES", f"[{anio_cat}] {titulo}\n{desc}", 700),
        ("PROPUESTA_AGENTE_1", json.dumps(res1, ensure_ascii=False), 1200),
    ]
    if contexto_fuente_cerrada.strip():
        bloques_juez.append(("HEMEROTECA_LIBRO", contexto_fuente_cerrada, 800))

    prompt_juez = construir_prompt_fuente_cerrada(
        (
            "Eres el Juez Verificador (FUENTE CERRADA) de @lascorrelativasmurcianas.\n"
            "Coteja la propuesta del Agente 1 contra el collage y los metadatos reales.\n"
            "Rechaza SOLO si inventa hechos falsos, corresponde claramente a otra ciudad o es "
            "una cartela vacía/logotipo/publicidad sin valor documental."
        ),
        bloques_juez,
        'SOLO JSON: {"dictamen":"APROBADO|RECHAZADO","hecho_corregido":"...","anio_verificado":"...","motivo":"..."}',
    )
    res2: dict[str, object] | None = None
    try:
        res2 = adapter.analizar_imagen_json(
            collage_bytes,
            "image/jpeg",
            prompt_juez,
            max_seg=55,
            max_tokens=600,
            tarea="auditar",
            nivel_razonamiento="LOW",
            claves_requeridas=("dictamen",),
        )
    except Exception:
        res2 = None

    if res2 is None:
        if not permitir_fallback_sin_juez:
            return None
        dictamen = "PENDIENTE_REVISION_JUEZ"
        hecho_ok = str(res1.get("hecho_verificado") or titulo).strip()
        anio_ok = str(res1.get("anio_verificado") or anio_cat).strip()
    else:
        dictamen = str(res2.get("dictamen") or "RECHAZADO").strip().upper()
        if dictamen != "APROBADO":
            return None
        hecho_ok = str(res2.get("hecho_corregido") or res1.get("hecho_verificado") or titulo).strip()
        anio_ok = str(res2.get("anio_verificado") or res1.get("anio_verificado") or anio_cat).strip()

    return {
        "cofradia_key": cof_k,
        "anio_verificado": anio_ok[:20],
        "paso_o_lugar": str(res1.get("paso_o_lugar") or "Murcia")[:140],
        "hecho_verificado": hecho_ok[:450],
        "calidad_score": round(max(0.0, min(10.0, calidad)), 2),
        "dictamen_juez": dictamen,
    }


def recortar_clip_broadcast(
    ruta_raw: Path,
    inicio_s: float,
    fin_s: float,
    salida_mp4: Path,
    *,
    tiene_audio: bool,
    modo_compacto: bool = False,
) -> bool:
    """Corta y codifica SOLO el clip ganador (H.264/AAC -14 LUFS + alimiter)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None or not ruta_raw.is_file():
        return False
    ini_ok = max(0.0, inicio_s)
    dur = max(0.5, fin_s - ini_ok)
    salida_mp4.parent.mkdir(parents=True, exist_ok=True)
    crf = "25" if modo_compacto else "21"
    cmd: list[str] = [
        ffmpeg_bin,
        "-y",
        "-threads", "2",
        "-ss", f"{ini_ok:.2f}",
        "-i", str(ruta_raw),
        "-t", f"{dur:.2f}",
        "-vf", "scale='min(1080,iw)':'min(1920,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", crf,
        "-pix_fmt", "yuv420p",
    ]
    if modo_compacto:
        cmd.extend(["-maxrate", "2500k", "-bufsize", "5000k"])
    if tiene_audio:
        cmd.extend(
            [
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.891",
                "-c:a", "aac", "-b:a", "128k" if modo_compacto else "160k", "-ar", "48000",
            ]
        )
    else:
        cmd.append("-an")
    cmd.extend(["-movflags", "+faststart", str(salida_mp4)])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0 and salida_mp4.is_file() and salida_mp4.stat().st_size > 20_000


def _marcar_estado_video(
    conn: sqlite3.Connection,
    video_key: str,
    estado: str,
    *,
    num_clips: int | None = None,
    derechos_video: str | None = None,
) -> None:
    ahora = utc_now_iso()
    if num_clips is not None and derechos_video is not None:
        conn.execute(
            "UPDATE videoteca_indice SET estado = ?, drive_clip_count = ?, derechos_video = ?, actualizado_en = ? WHERE video_key = ?",
            (estado, int(num_clips), derechos_video, ahora, video_key),
        )
    elif num_clips is not None:
        conn.execute(
            "UPDATE videoteca_indice SET estado = ?, drive_clip_count = ?, actualizado_en = ? WHERE video_key = ?",
            (estado, int(num_clips), ahora, video_key),
        )
    elif derechos_video is not None:
        conn.execute(
            "UPDATE videoteca_indice SET estado = ?, derechos_video = ?, actualizado_en = ? WHERE video_key = ?",
            (estado, derechos_video, ahora, video_key),
        )
    else:
        conn.execute(
            "UPDATE videoteca_indice SET estado = ?, actualizado_en = ? WHERE video_key = ?",
            (estado, ahora, video_key),
        )
    conn.commit()


def _guardar_clip_sqlite(conn: sqlite3.Connection, clip: ClipAprobado) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO videoteca_clips (
            clip_id, video_key, inicio_s, fin_s, cofradia_key, anio_verificado,
            paso_o_lugar, hecho_verificado, calidad_score, dictamen_juez,
            ruta_mp4, video_url_ficha, estado, creado_en
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            clip.clip_id,
            clip.video_key,
            clip.inicio_s,
            clip.fin_s,
            clip.cofradia_key,
            clip.anio_verificado,
            clip.paso_o_lugar,
            clip.hecho_verificado,
            clip.calidad_score,
            clip.dictamen_juez,
            clip.ruta_mp4_o_drive,
            clip.video_url_ficha,
            clip.estado_clip,
            utc_now_iso(),
        ),
    )
    conn.commit()


def procesar_video_efimero(
    conn: sqlite3.Connection,
    registro: dict[str, object],
    *,
    salida_clips_dir: Path,
    subir_drive: bool = False,
    drive_upload_url: str = "",
    drive_folder_id: str = "VIDEOTECA_CLIPS_MURCIA",
    webapp_secret: str = "",
    contexto_fuente_cerrada: str = "",
    permitir_archivo_privado: bool = False,
) -> list[ClipAprobado]:
    """Descarga en /tmp, corta todos los clips válidos y purga el bruto en finally."""
    video_key = str(registro.get("video_key") or "")
    url_dl = str(registro.get("url_descarga_directa") or "").strip()
    url_ficha_raw = str(registro.get("url_ficha") or "").strip()
    url_ficha = url_ficha_raw if url_publica_segura(url_ficha_raw, verificar_dns=False) else ""
    estado_actual = str(registro.get("estado") or "").strip().upper()
    derechos_orig = str(registro.get("derechos_video") or "")
    derechos_eval = derechos_orig

    es_autorizado_humano = estado_actual == "AUTORIZADO"
    if es_autorizado_humano and not ld.permite_monetizacion_video(derechos_eval):
        derechos_eval = "AUTORIZADO_ARCHIVO"

    tiene_permiso_pub = ld.permite_monetizacion_video(derechos_eval)
    if not video_key:
        return []
    if not tiene_permiso_pub and not permitir_archivo_privado:
        _marcar_estado_video(conn, video_key, "OMITIDO_DERECHOS")
        return []

    estado_clip_final = "PENDIENTE_REVISION" if tiene_permiso_pub else "PENDIENTE_PERMISO"

    url_ytdlp = "" if url_dl else _resolver_url_descarga_ytdlp(registro)
    if not url_dl and not url_ytdlp:
        _marcar_estado_video(conn, video_key, "SIN_URL_DESCARGA")
        return []

    if url_dl:
        seguro, _, _ = es_descarga_segura_runner(url_dl, MAX_BYTES_DESCARGA_TMP)
        if not seguro:
            _marcar_estado_video(conn, video_key, "OMITIDO_TAMANO")
            return []

    ia_adapter = crear_router_ia_comite()
    if ia_adapter is None:
        print(f"   [Videoteca Editor] ia_comite no disponible; omitiendo {video_key} sin marcar fallo.")
        return []

    clips_aprobados: list[ClipAprobado] = []
    print(
        f"   [Videoteca Editor] Procesando {video_key} | derechos={derechos_orig} "
        f"| clip_estado={estado_clip_final} | via={'HTTP' if url_dl else 'yt-dlp'}"
    )

    with tempfile.TemporaryDirectory(prefix="videoteca_work_") as tmp_str:
        tmp_dir = Path(tmp_str)
        ruta_raw_base = tmp_dir / "source_raw.mp4"
        ruta_raw: Path | None = None
        try:
            if url_dl:
                ok_dl = descargar_video_efimero(url_dl, ruta_raw_base)
                ruta_raw = ruta_raw_base if ok_dl else None
            else:
                ruta_raw = descargar_video_ytdlp_efimero(url_ytdlp, ruta_raw_base)

            if ruta_raw is None or not ruta_raw.is_file():
                _marcar_estado_video(
                    conn,
                    video_key,
                    "ERROR_DESCARGA",
                    derechos_video=derechos_eval if es_autorizado_humano else None,
                )
                return []

            info = sondear_video_ffprobe(ruta_raw)
            if info is None or info.duracion_s < DUR_MIN_CLIP_S:
                _marcar_estado_video(
                    conn,
                    video_key,
                    "INVALIDO_MEDIA",
                    derechos_video=derechos_eval if es_autorizado_humano else None,
                )
                return []

            segmentos = detectar_cortes_escena(ruta_raw, info.duracion_s)
            candidatos = filtrar_y_empaquetar_candidatos(ruta_raw, segmentos, tmp_dir)
            print(
                f"   [Videoteca Editor] {video_key}: dur={info.duracion_s:.1f}s "
                f"| planos={len(segmentos)} | candidatos_ia={len(candidatos)}"
            )

            descartados_ia = 0
            for cand in candidatos:
                veredicto = identificar_y_juzgar_clip(
                    registro,
                    cand,
                    contexto_fuente_cerrada=contexto_fuente_cerrada,
                    ia_mod=ia_adapter,
                    permitir_fallback_sin_juez=True,
                )
                if veredicto is None:
                    descartados_ia += 1
                    continue
                clip_id = "CLIP_" + hash_estable(
                    f"{video_key}|{cand.inicio_s:.2f}|{cand.fin_s:.2f}", 14
                )
                anio_slug = re.sub(r"[^0-9a-zA-Z]", "", str(veredicto["anio_verificado"])) or "sf"
                nombre_mp4 = f"{clip_id}_{veredicto['cofradia_key']}_{anio_slug}.mp4"
                mp4_local = tmp_dir / nombre_mp4 if subir_drive else (salida_clips_dir / nombre_mp4)
                if not recortar_clip_broadcast(
                    ruta_raw, cand.inicio_s, cand.fin_s, mp4_local, tiene_audio=info.tiene_audio
                ):
                    continue

                destino_final = str(mp4_local)
                if subir_drive:
                    url_dr, metodo = subir_archivo_drive_seguro(
                        mp4_local,
                        nombre_mp4,
                        mime_type="video/mp4",
                        folder_id=drive_folder_id,
                        drive_upload_url=drive_upload_url,
                        webapp_secret=webapp_secret,
                    )
                    if not url_dr and mp4_local.stat().st_size > MAX_BYTES_APPS_SCRIPT_BIN:
                        mp4_comp = tmp_dir / f"cmp_{nombre_mp4}"
                        if recortar_clip_broadcast(
                            ruta_raw,
                            cand.inicio_s,
                            cand.fin_s,
                            mp4_comp,
                            tiene_audio=info.tiene_audio,
                            modo_compacto=True,
                        ):
                            url_dr, metodo = subir_archivo_drive_seguro(
                                mp4_comp,
                                nombre_mp4,
                                mime_type="video/mp4",
                                folder_id=drive_folder_id,
                                drive_upload_url=drive_upload_url,
                                webapp_secret=webapp_secret,
                            )
                            mp4_comp.unlink(missing_ok=True)
                    if url_dr:
                        print(f"   [Videoteca Drive] {clip_id} ({estado_clip_final}) subido vía {metodo}.")
                        destino_final = url_dr
                        mp4_local.unlink(missing_ok=True)
                    else:
                        respaldo = salida_clips_dir / nombre_mp4
                        respaldo.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(mp4_local), str(respaldo))
                        destino_final = str(respaldo)

                clip_obj = ClipAprobado(
                    clip_id=clip_id,
                    video_key=video_key,
                    inicio_s=cand.inicio_s,
                    fin_s=cand.fin_s,
                    cofradia_key=str(veredicto["cofradia_key"]),
                    anio_verificado=str(veredicto["anio_verificado"]),
                    paso_o_lugar=str(veredicto["paso_o_lugar"]),
                    hecho_verificado=str(veredicto["hecho_verificado"]),
                    calidad_score=float(str(veredicto["calidad_score"])),
                    dictamen_juez=str(veredicto["dictamen_juez"]),
                    ruta_mp4_o_drive=destino_final,
                    video_url_ficha=url_ficha,
                    estado_clip=estado_clip_final,
                )
                _guardar_clip_sqlite(conn, clip_obj)
                clips_aprobados.append(clip_obj)

            print(
                f"   [Videoteca Editor] {video_key}: clips_guardados={len(clips_aprobados)} "
                f"| descartados_ia={descartados_ia}"
            )
            estado_fin = "PROCESADO" if clips_aprobados else "SIN_CLIPS_UTILES"
            _marcar_estado_video(
                conn,
                video_key,
                estado_fin,
                num_clips=len(clips_aprobados),
                derechos_video=derechos_eval if es_autorizado_humano else None,
            )
        finally:
            if ruta_raw is not None and ruta_raw.exists():
                ruta_raw.unlink(missing_ok=True)
    return clips_aprobados


def sincronizar_clips_sheets(
    conn: sqlite3.Connection,
    *,
    cliente: SheetsClienteSeguro | None = None,
) -> bool:
    """Sincroniza todos los clips verificados de SQLite hacia `Videoteca_Clips`."""
    cli = cliente if cliente is not None else SheetsClienteSeguro.desde_entorno()
    if cli is None:
        return False
    try:
        rows = conn.execute(
            """
            SELECT * FROM videoteca_clips
            ORDER BY anio_verificado ASC, calidad_score DESC, clip_id ASC
            LIMIT 2500
            """
        ).fetchall()
        filas: list[list[object]] = []
        for r in rows:
            ini = float(r["inicio_s"] or 0.0)
            fin = float(r["fin_s"] or 0.0)
            filas.append(
                [
                    r["clip_id"],
                    r["video_key"],
                    r["anio_verificado"],
                    r["cofradia_key"],
                    round(ini, 2),
                    round(fin, 2),
                    round(max(0.0, fin - ini), 2),
                    r["calidad_score"],
                    r["dictamen_juez"],
                    r["estado"],
                    r["paso_o_lugar"],
                    r["hecho_verificado"],
                    r["ruta_mp4"],
                    r["video_url_ficha"],
                    r["creado_en"],
                ]
            )
        cli.upsert_por_clave(
            TABS_REALES["videoteca_clips"],
            CABECERAS_VIDEOTECA_CLIPS,
            filas,
            col_clave=0,
            preservar_estado_cols=(9,),
        )
        return True
    except Exception as exc:
        print(f"   [Videoteca Clips Sheets] Error: {redactar_secretos(str(exc))[:160]}")
        return False


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Editor e identificador efímero de videoteca histórica (purga bruto en /tmp)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-clips-dir", type=Path, default=Path("estado/clips_aprobados"))
    parser.add_argument("--salida-json", type=Path, default=Path("estado/videoteca_clips.json"))
    parser.add_argument("--limit-videos", type=int, default=2)
    parser.add_argument("--subir-drive", action="store_true")
    parser.add_argument("--permitir-archivo-privado", action="store_true")
    parser.add_argument("--no-sheets", action="store_true")
    parser.add_argument("--no-telegram", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    modo_archivo = bool(args.permitir_archivo_privado) or (
        os.environ.get("VIDEOTECA_MODO_ARCHIVO", "1").strip() == "1"
    )
    conn = inicializar_db_ecosistema(Path(args.db))
    todos_clips: list[dict[str, object]] = []
    videos_procesados = 0
    sync_sheets_ok = False
    try:
        if not args.dry_run:
            # En modo archivo privado incluye TODOS los vídeos INDEXADO/PRIORIZAR/AUTORIZADO válidos.
            cola = obtener_cola_cronologica(
                conn,
                solo_descargables=not modo_archivo,
                limite=max(1, int(args.limit_videos)),
            )
            for reg in cola:
                clips = procesar_video_efimero(
                    conn,
                    reg,
                    salida_clips_dir=Path(args.salida_clips_dir),
                    subir_drive=bool(args.subir_drive),
                    drive_upload_url=os.environ.get("DRIVE_UPLOAD_URL", "").strip(),
                    drive_folder_id=os.environ.get("VIDEOTECA_DRIVE_FOLDER_ID", "VIDEOTECA_CLIPS_MURCIA").strip(),
                    webapp_secret=os.environ.get("WEBAPP_SECRET", "").strip(),
                    permitir_archivo_privado=modo_archivo,
                )
                todos_clips.extend(c.to_dict() for c in clips)
                videos_procesados += 1

            if not args.no_sheets:
                sync_sheets_ok = sincronizar_clips_sheets(conn)
    finally:
        conn.close()

    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "modo_archivo_privado": modo_archivo,
        "videos_procesados": videos_procesados,
        "clips_aprobados": len(todos_clips),
        "sync_sheets_ok": sync_sheets_ok,
        "clips": todos_clips,
    }
    escribir_json_atomico(Path(args.salida_json), resumen)

    if todos_clips and not args.no_telegram and not args.dry_run:
        notificador.enviar_alerta_videoteca(
            clips_nuevos=todos_clips,
            sync_sheets_ok=sync_sheets_ok,
        )

    print(
        redactar_secretos(
            json.dumps(
                {
                    "ok": True,
                    "modo_archivo": modo_archivo,
                    "videos": videos_procesados,
                    "clips_aprobados": len(todos_clips),
                    "sheets_ok": sync_sheets_ok,
                }
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())