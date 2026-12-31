"""Editor e identificador exhaustivo de videoteca histórica (v2.2 Broadcast, 4× ahorro tokens).

Equipo técnico integrado por fases:
1. Descarga efímera en /tmp (NUNCA en Drive) con fallback HTTP -> RTVE directo/HLS -> `yt-dlp`
   (con soporte opcional de `YT_COOKIES_B64`, `YT_DLP_PROXY` y JS runtime `deno`/`node`).
2. Detección híbrida de planos (0 tokens IA): PySceneDetect -> FFmpeg scene+blackdetect.
3. Deduplicación perceptual dHash + filtro nocturno/16mm.
4. Contexto de audio/subtítulos (0 tokens IA): RTVE `.vtt` o `faster-whisper` local.
5. Identificación por LOTES 2×2 (4 planos por llamada visión = 4× ahorro tokens) + Juez
   Verificador por lote en fuente cerrada (tolera `num`/`calidad` numéricos o en texto).
6. Protección `PRIORIZAR` si la IA de visión no respondió (no marca `SIN_CLIPS_UTILES`).
7. Recorte H.264/AAC -14 LUFS + alimiter -> subida Drive doble vía con `drive_file_id` real.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import base64
import binascii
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
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

import libro_derechos as ld
import notificador
from ecosistema_contratos import (
    DEFAULT_HTTP_USER_AGENT,
    IDX_VIDEOTECA_CLIPS,
    PALETA_COFRADIAS_MURCIA,
    TABS_REALES,
    IaComiteRouterAdapter,
    Plataforma,
    abrir_url_segura,
    clasificar_cofradia_key,
    clasificar_paso_murcia,
    construir_prompt_fuente_cerrada,
    crear_router_ia_comite,
    es_tombstone_videoteca,
    escribir_json_atomico,
    extraer_drive_file_id,
    hash_estable,
    inicializar_db_ecosistema,
    kv_get,
    kv_set,
    redactar_secretos,
    registrar_tombstone_videoteca,
    url_publica_segura,
    utc_now_iso,
)
from sheets_drive_seguro import (
    MAX_BYTES_APPS_SCRIPT_BIN,
    SheetsClienteSeguro,
    eliminar_archivo_drive_seguro,
    subir_archivo_drive_seguro,
)
from videoteca_fuentes_y_buscador import (
    BuscadorVideotecas,
    es_descarga_segura_runner,
    obtener_cola_cronologica,
)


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


DUR_MIN_CLIP_S = 2.8
DUR_MAX_CLIP_S = 24.0
MAX_CANDIDATOS_POR_VIDEO = _env_int("MAX_CANDIDATOS_VIDEO", 120, 8, 240)
BATCH_VISION_TAMANO = _env_int("VIDEOTECA_BATCH_VISION", 4, 1, 4)
NOTA_MINIMA_APROBACION = _env_float("VIDEOTECA_NOTA_MIN", 5.5, 3.0, 9.5)
UMBRAL_ESCENA_DEFAULT = _env_float("VIDEOTECA_UMBRAL_ESCENA", 0.18, 0.08, 0.55)
MAX_BYTES_DESCARGA_TMP = 1_800_000_000
MAX_ANALISIS_SEGUNDOS = _env_float("VIDEOTECA_MAX_ANALISIS_S", 1800.0, 120.0, 5400.0)
CLAVES_COFRADIA_VALIDAS: frozenset[str] = frozenset(PALETA_COFRADIAS_MURCIA.keys())

CABECERAS_VIDEOTECA_CLIPS: list[str] = [
    "clip_id", "video_key", "anio_verificado", "cofradia_key",
    "inicio_s", "fin_s", "duracion_s", "calidad_score", "dictamen_juez",
    "estado", "paso_o_lugar", "hecho_verificado", "ruta_mp4_o_drive",
    "video_url_ficha", "creado_en", "paso_key", "paso_nombre", "drive_file_id",
]

_ESTADOS_CLIPS_BORRAR: frozenset[str] = frozenset({"BORRAR", "ELIMINAR", "ELIMINADO", "DESCARTADO"})
_ESTADOS_CLIPS_HUMANOS: frozenset[str] = frozenset(
    {"PENDIENTE_REVISION", "PENDIENTE_PERMISO", "PENDIENTE_REVISION_JUEZ", "APROBADO", "USADO"}
)

_REGEX_PTS_TIME = re.compile(r"pts_time:(\d+(?:\.\d+)?)")
_REGEX_BLACK_START = re.compile(r"black_start:(\d+(?:\.\d+)?)\s+black_end:(\d+(?:\.\d+)?)")
_REGEX_VTT_CUE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[.,](\d{3})"
)
_REGEX_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_REGEX_YT_BOT_BLOCK = re.compile(
    r"sign\s+in\s+to\s+confirm|not\s+a\s+bot|cookies\s+are\s+no\s+longer\s+valid|bot\s+detection",
    re.I,
)
_EXTS_VIDEO_YTDLP = frozenset({".mp4", ".mkv", ".webm", ".mov", ".m4v", ".ts", ".flv"})
_SCHEMES_PROXY_VALIDOS = frozenset({"http", "https", "socks4", "socks5", "socks5h"})

_YT_BOT_BLOQUEADO_SESION = False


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
    ruta_frame_clave: str = ""
    ruta_collage: str = ""
    dhash_bits: tuple[int, ...] = ()

    def duracion_s(self) -> float:
        return round(max(0.0, self.fin_s - self.inicio_s), 2)


@dataclass(frozen=True, slots=True)
class ClipAprobado:
    """Clip histórico verificado y clasificado por cofradía y paso."""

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
    paso_key: str = "sin_especificar"
    paso_nombre: str = "Sin especificar"
    drive_file_id: str = ""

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


def _parse_int_flexible(val: object, default: int = 0) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return int(round(val))
    m = re.search(r"\d+", str(val or ""))
    return int(m.group(0)) if m is not None else default


def _parse_float_flexible(val: object, default: float = 0.0) -> float:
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


def _es_url_youtube(url: str) -> bool:
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return host == "youtu.be" or host.endswith("youtube.com") or host.endswith("youtube-nocookie.com")


def _preparar_cookies_ytdlp_tmp(tmp_dir: Path) -> Path | None:
    """Decodifica `YT_COOKIES_B64` a un archivo Netscape efímero (0600) en /tmp."""
    b64 = os.environ.get("YT_COOKIES_B64", "").strip()
    if not b64:
        return None
    try:
        raw = base64.b64decode(b64, validate=False)
    except (binascii.Error, ValueError):
        print("   [Videoteca yt-dlp] YT_COOKIES_B64 no es Base64 válido; se omite.")
        return None
    if len(raw) < 20 or len(raw) > 512_000:
        print("   [Videoteca yt-dlp] YT_COOKIES_B64 tiene un tamaño inválido; se omite.")
        return None
    txt_head = raw[:400].decode("utf-8", errors="ignore")
    if "\t" not in txt_head and "netscape" not in txt_head.lower():
        print("   [Videoteca yt-dlp] YT_COOKIES_B64 no parece formato cookies Netscape; se omite.")
        return None

    tmp_dir.mkdir(parents=True, exist_ok=True)
    cookies_path = tmp_dir / "yt_cookies.txt"
    try:
        cookies_path.write_bytes(raw)
        os.chmod(cookies_path, 0o600)
        return cookies_path
    except OSError:
        cookies_path.unlink(missing_ok=True)
        return None


def _obtener_proxy_ytdlp_seguro() -> str:
    raw = os.environ.get("YT_DLP_PROXY", "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in _SCHEMES_PROXY_VALIDOS or not parsed.hostname:
        return ""
    return raw


def _detectar_args_js_runtime_ytdlp() -> list[str]:
    """Activa el mejor runtime JS instalado para resolver retos EJS de YouTube (yt-dlp 2026+)."""
    for nombre in ("deno", "node", "bun", "quickjs", "qjs"):
        bin_path = shutil.which(nombre)
        if bin_path is None:
            continue
        if nombre == "deno":
            return ["--js-runtimes", f"deno:{bin_path}"]
        if nombre == "node":
            return ["--js-runtimes", f"node:{bin_path}"]
        if nombre == "bun":
            return ["--js-runtimes", f"bun:{bin_path}"]
        return ["--js-runtimes", f"quickjs:{bin_path}"]
    return []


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


def _es_registro_solo_youtube(registro: dict[str, object]) -> bool:
    url_dl = str(registro.get("url_descarga_directa") or "").strip()
    if url_dl and "accion=imagen" not in url_dl.lower():
        return False
    return _es_url_youtube(_resolver_url_descarga_ytdlp(registro))


def _resolver_streams_rtve_directo(registro: dict[str, object]) -> tuple[str, str]:
    """Intenta resolver URL directa `(mp4_url, hls_m3u8_url)` desde endpoints públicos de RTVE."""
    fuente = str(registro.get("fuente") or "")
    vid = str(registro.get("id_externo") or "").strip()
    if not fuente.startswith("rtve") or not vid.isdigit():
        return "", ""
    mp4_url = ""
    hls_url = ""
    for api_u in (
        f"https://www.rtve.es/api/videos/{vid}/config/alacarta_videos.json",
        f"https://www.rtve.es/api/videos/{vid}.json",
    ):
        if not url_publica_segura(api_u, verificar_dns=True):
            continue
        req = urllib.request.Request(api_u, headers={"User-Agent": DEFAULT_HTTP_USER_AGENT})  # noqa: S310
        try:
            with abrir_url_segura(req, timeout_s=12.0, verificar_dns=True, permitir_redirects=True) as resp:
                raw_txt = resp.read(500_000).decode("utf-8", errors="replace")
            if not mp4_url:
                for m in re.finditer(r"https://[^\"'\\\s<>]+\.mp4(?:\?[^\"'\\\s<>]+)?", raw_txt, re.I):
                    cand = m.group(0).strip()
                    if url_publica_segura(cand, verificar_dns=False):
                        mp4_url = cand
                        break
            if not hls_url:
                for mh in re.finditer(r"https://[^\"'\\\s<>]+\.m3u8(?:\?[^\"'\\\s<>]+)?", raw_txt, re.I):
                    cand_h = mh.group(0).strip()
                    if url_publica_segura(cand_h, verificar_dns=False):
                        hls_url = cand_h
                        break
            if mp4_url:
                return mp4_url, hls_url
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
            continue
    return mp4_url, hls_url


def _resolver_stream_rtve_directo(registro: dict[str, object]) -> str:
    """Wrapper retrocompatible que devuelve únicamente la URL MP4 directa de RTVE."""
    mp4_url, _ = _resolver_streams_rtve_directo(registro)
    return mp4_url


def descargar_video_efimero(url: str, destino: Path, max_bytes: int = MAX_BYTES_DESCARGA_TMP) -> bool:
    """Descarga por bloques en /tmp validando SSRF/DNS, MIME y límite estricto."""
    if not url_publica_segura(url, verificar_dns=True):
        return False
    if "accion=imagen" in url.lower():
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
            if any(
                bad in ctype
                for bad in ("text/html", "application/json", "text/plain", "text/xml", "application/xml", "image/")
            ):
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


def _descargar_video_ytdlp_con_estado(
    url: str,
    destino: Path,
    max_bytes: int = MAX_BYTES_DESCARGA_TMP,
) -> tuple[Path | None, str]:
    """Descarga efímera en /tmp mediante `yt-dlp` devolviendo `(ruta_o_none, codigo_error)`."""
    ytdlp_bin = shutil.which("yt-dlp")
    if ytdlp_bin is None or not url_publica_segura(url, verificar_dns=True):
        return None, "NO_YTDLP_O_URL"
    destino.parent.mkdir(parents=True, exist_ok=True)

    plantilla = str(destino.parent / f"{destino.stem}.%(ext)s")
    max_mb = max(10, int(max_bytes // (1024 * 1024)))
    es_youtube = _es_url_youtube(url)
    cookies_p = _preparar_cookies_ytdlp_tmp(destino.parent) if es_youtube else None
    proxy_url = _obtener_proxy_ytdlp_seguro()
    js_args = _detectar_args_js_runtime_ytdlp() if es_youtube else []

    if es_youtube:
        formatos = (
            "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b",
            "b[ext=mp4]/b",
        )
        # No forzar android_vr cuando se pasan cookies: android_vr ignora sesiones autenticadas.
        clientes_yt: tuple[str, ...] = (
            ("default", "web,web_safari", "web_safari,tv", "mweb")
            if cookies_p is not None
            else ("android_vr,web", "default")
        )
    else:
        formatos = ("b[ext=mp4]/bv*+ba/b", "best")
        clientes_yt = ("",)

    motivo_error = "ERROR_DESCARGA"
    try:
        for cliente_yt in clientes_yt:
            for fmt in formatos:
                for previo in destino.parent.glob(f"{destino.stem}.*"):
                    if previo != cookies_p:
                        previo.unlink(missing_ok=True)
                cmd = [
                    ytdlp_bin,
                    "--no-playlist",
                    "--no-cache-dir",
                    "--no-warnings",
                    "--retries", "2",
                    "--socket-timeout", "15",
                    "--max-filesize", f"{max_mb}M",
                    "--format", fmt,
                    "--merge-output-format", "mp4",
                ]
                if proxy_url:
                    cmd.extend(["--proxy", proxy_url])
                if cookies_p is not None:
                    cmd.extend(["--cookies", str(cookies_p)])
                if js_args:
                    cmd.extend(js_args)
                if es_youtube and cliente_yt and cliente_yt != "default":
                    cmd.extend(["--extractor-args", f"youtube:player_client={cliente_yt}"])
                cmd.extend(["-o", plantilla, "--", url])

                try:
                    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=300)
                except (subprocess.TimeoutExpired, OSError):
                    motivo_error = "TIMEOUT_YTDLP"
                    continue

                candidatos = [
                    p
                    for p in destino.parent.glob(f"{destino.stem}.*")
                    if p != cookies_p
                    and p.is_file()
                    and p.suffix.lower() in _EXTS_VIDEO_YTDLP
                    and p.stat().st_size >= 10_000
                ]
                if candidatos:
                    elegido = max(candidatos, key=lambda p: p.stat().st_size)
                    if elegido.stat().st_size <= max_bytes:
                        return elegido, "OK"
                    for resto in destino.parent.glob(f"{destino.stem}.*"):
                        if resto != cookies_p:
                            resto.unlink(missing_ok=True)
                    return None, "MAX_BYTES"

                if proc.returncode != 0:
                    stderr_raw = proc.stderr or ""
                    err_det = redactar_secretos(stderr_raw.replace("\n", " "))[:180]
                    print(f"   [Videoteca yt-dlp] Intento fallo {url[:70]}: {err_det}")
                    if es_youtube and _REGEX_YT_BOT_BLOCK.search(stderr_raw):
                        motivo_error = "BOT_BLOCK_YT"
                        if cookies_p is None and not proxy_url:
                            # Sin cookies ni proxy, reintentar más formatos no supera el bloqueo de IP.
                            return None, motivo_error

        for resto in destino.parent.glob(f"{destino.stem}.*"):
            if resto != cookies_p:
                resto.unlink(missing_ok=True)
        return None, motivo_error
    finally:
        if cookies_p is not None:
            cookies_p.unlink(missing_ok=True)


def descargar_video_ytdlp_efimero(
    url: str,
    destino: Path,
    max_bytes: int = MAX_BYTES_DESCARGA_TMP,
) -> Path | None:
    """Descarga efímera en /tmp mediante `yt-dlp` con cookies, JS runtime y respaldo de formato."""
    ruta, _ = _descargar_video_ytdlp_con_estado(url, destino, max_bytes=max_bytes)
    return ruta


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


def _consolidar_puntos_a_segmentos(
    puntos_corte: list[float],
    inicio_base: float,
    limite_s: float,
) -> list[tuple[float, float]]:
    limpios: list[float] = [round(inicio_base, 2)]
    for t in sorted(puntos_corte):
        if t <= inicio_base + 0.5 or t >= limite_s - 0.5:
            continue
        if (t - limpios[-1]) >= DUR_MIN_CLIP_S:
            limpios.append(round(t, 2))
    limpios.append(round(limite_s, 2))

    segmentos: list[tuple[float, float]] = []
    for idx in range(len(limpios) - 1):
        ini, fin = limpios[idx], limpios[idx + 1]
        cursor = ini
        while (fin - cursor) > DUR_MAX_CLIP_S:
            segmentos.append((round(cursor, 2), round(cursor + DUR_MAX_CLIP_S, 2)))
            cursor += DUR_MAX_CLIP_S
        if (fin - cursor) >= DUR_MIN_CLIP_S:
            segmentos.append((round(cursor, 2), round(fin, 2)))
    return segmentos


def _detectar_cortes_pyscenedetect(ruta_video: Path, inicio_s: float, limite_s: float) -> list[float] | None:
    """Usa PySceneDetect (Adaptive + Histogram Y-channel B/N + Threshold fundidos) si existe."""
    if importlib.util.find_spec("scenedetect") is None:
        return None
    try:
        sd_mod = importlib.import_module("scenedetect")
        det_mod = importlib.import_module("scenedetect.detectors")
        open_video = getattr(sd_mod, "open_video", None)
        scene_mgr_cls = getattr(sd_mod, "SceneManager", None)
        adaptive_cls = getattr(det_mod, "AdaptiveDetector", None)
        threshold_cls = getattr(det_mod, "ThresholdDetector", None)
        hist_cls = getattr(det_mod, "HistogramDetector", None)
        if not (callable(open_video) and callable(scene_mgr_cls)):
            return None

        video = open_video(str(ruta_video))
        sm = scene_mgr_cls()
        if callable(adaptive_cls):
            sm.add_detector(adaptive_cls(adaptive_threshold=2.8, min_scene_len=24))
        if callable(hist_cls):
            sm.add_detector(hist_cls(threshold=0.08, bins=128, min_scene_len=24))
        if callable(threshold_cls):
            sm.add_detector(threshold_cls(threshold=10, min_scene_len=15))

        sm.detect_scenes(
            video,
            start_time=inicio_s if inicio_s > 0.0 else None,
            end_time=limite_s,
            show_progress=False,
        )
        scene_list = sm.get_scene_list()
        puntos: list[float] = []
        for pair in scene_list:
            if isinstance(pair, tuple) and len(pair) >= 2:
                get_s = getattr(pair[0], "get_seconds", None)
                if callable(get_s):
                    puntos.append(float(get_s()))
        return puntos
    except Exception as exc_sd:
        print(f"   [Videoteca PySceneDetect] Fallback FFmpeg: {redactar_secretos(str(exc_sd))[:110]}")
        return None


def detectar_cortes_escena(
    ruta_video: Path,
    duracion_total_s: float,
    umbral_escena: float = UMBRAL_ESCENA_DEFAULT,
    max_analisis_s: float = MAX_ANALISIS_SEGUNDOS,
    inicio_s: float = 0.0,
) -> list[tuple[float, float]]:
    """Detector híbrido: PySceneDetect (si existe) -> FFmpeg scene + blackdetect."""
    if duracion_total_s < DUR_MIN_CLIP_S:
        return []
    ini_ok = max(0.0, min(inicio_s, max(0.0, duracion_total_s - DUR_MIN_CLIP_S)))
    limite_s = min(duracion_total_s, ini_ok + max(DUR_MIN_CLIP_S, max_analisis_s))

    puntos_sd = _detectar_cortes_pyscenedetect(ruta_video, ini_ok, limite_s)
    if puntos_sd is not None and len(puntos_sd) >= 1:
        print(f"   [Videoteca Escenas] PySceneDetect detectó {len(puntos_sd)} cambios de plano.")
        return _consolidar_puntos_a_segmentos(puntos_sd, ini_ok, limite_s)

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        return _consolidar_puntos_a_segmentos([], ini_ok, limite_s)

    dur_tramo = max(DUR_MIN_CLIP_S, limite_s - ini_ok)
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-threads", "2",
        "-ss", f"{ini_ok:.2f}",
        "-t", f"{dur_tramo:.2f}",
        "-i", str(ruta_video),
        "-vf", f"scale=320:-2,fps=2,blackdetect=d=0.25:pix_th=0.08,select='gt(scene,{umbral_escena:.2f})',showinfo",
        "-an",
        "-f", "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=240)
    except (subprocess.TimeoutExpired, OSError):
        return _consolidar_puntos_a_segmentos([], ini_ok, limite_s)

    stderr_txt = proc.stderr or ""
    puntos: list[float] = []
    for match in _REGEX_PTS_TIME.finditer(stderr_txt):
        try:
            puntos.append(ini_ok + float(match.group(1)))
        except ValueError:
            continue
    for mb in _REGEX_BLACK_START.finditer(stderr_txt):
        try:
            puntos.append(ini_ok + (float(mb.group(1)) + float(mb.group(2))) / 2.0)
        except ValueError:
            continue
    return _consolidar_puntos_a_segmentos(puntos, ini_ok, limite_s)


def _cargar_subtitulos_rtve_o_whisper(
    registro: dict[str, object],
    ruta_raw: Path,
    *,
    tiene_audio: bool,
    tmp_dir: Path,
) -> list[tuple[float, float, str]]:
    """Obtiene segmentos `(ini_s, fin_s, texto)` sin gastar tokens IA."""
    cues: list[tuple[float, float, str]] = []
    fuente = str(registro.get("fuente") or "")
    ext_id = str(registro.get("id_externo") or "").strip()

    if fuente.startswith("rtve") and ext_id.isdigit():
        try:
            busc = BuscadorVideotecas()
            vtt_url = busc.obtener_subtitulos_vtt_url_rtve(ext_id)
            if vtt_url and url_publica_segura(vtt_url, verificar_dns=True):
                req = urllib.request.Request(vtt_url, headers={"User-Agent": DEFAULT_HTTP_USER_AGENT})  # noqa: S310
                with abrir_url_segura(req, timeout_s=12.0, verificar_dns=True, permitir_redirects=True) as resp:
                    vtt_txt = resp.read(1_000_000).decode("utf-8", errors="replace")
                bloques = re.split(r"\r?\n\r?\n", vtt_txt)
                for bl in bloques:
                    mc = _REGEX_VTT_CUE.search(bl)
                    if mc is None:
                        continue
                    ini_c = int(mc.group(1)) * 3600 + int(mc.group(2)) * 60 + int(mc.group(3)) + int(mc.group(4)) / 1000.0
                    fin_c = int(mc.group(5)) * 3600 + int(mc.group(6)) * 60 + int(mc.group(7)) + int(mc.group(8)) / 1000.0
                    lineas_txt = [
                        re.sub(r"<[^>]+>", "", ln).strip()
                        for ln in bl.splitlines()
                        if ln.strip() and "-->" not in ln and not ln.strip().isdigit() and ln.strip().upper() != "WEBVTT"
                    ]
                    if lineas_txt:
                        cues.append((ini_c, fin_c, " ".join(lineas_txt)[:220]))
        except Exception as exc_vtt:
            print(f"   [Videoteca VTT] Omitido: {redactar_secretos(str(exc_vtt))[:90]}")

    if cues or not tiene_audio or importlib.util.find_spec("faster_whisper") is None:
        return cues

    if os.environ.get("VIDEOTECA_USAR_WHISPER", "1").strip() != "1":
        return []

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        return []
    wav_tmp = tmp_dir / "audio_16k.wav"
    try:
        proc = subprocess.run(
            [
                ffmpeg_bin, "-y", "-i", str(ruta_raw),
                "-t", "900", "-vn", "-ac", "1", "-ar", "16000",
                str(wav_tmp),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=90,
        )
        if proc.returncode != 0 or not wav_tmp.is_file():
            return []
        fw_mod = importlib.import_module("faster_whisper")
        wm_cls = getattr(fw_mod, "WhisperModel", None)
        if not callable(wm_cls):
            return []
        model = wm_cls("tiny", device="cpu", compute_type="int8")
        tr_fn = getattr(model, "transcribe", None)
        if not callable(tr_fn):
            return []
        segs_iter, _ = tr_fn(str(wav_tmp), language="es", vad_filter=True)
        for seg in segs_iter:
            txt_s = str(getattr(seg, "text", "") or "").strip()
            if txt_s:
                cues.append((float(getattr(seg, "start", 0.0)), float(getattr(seg, "end", 0.0)), txt_s[:220]))
    except Exception as exc_fw:
        print(f"   [Videoteca Whisper] Omitido: {redactar_secretos(str(exc_fw))[:90]}")
    finally:
        wav_tmp.unlink(missing_ok=True)
    return cues


def _texto_audio_en_rango(cues: list[tuple[float, float, str]], ini_s: float, fin_s: float) -> str:
    if not cues:
        return ""
    margen = 2.0
    trozos = [t for ci, cf, t in cues if cf >= (ini_s - margen) and ci <= (fin_s + margen)]
    return " ".join(trozos)[:260]


def _medir_frame_metricas(ruta_frame: Path) -> tuple[float, float, tuple[int, ...]]:
    """Calcula `(luminancia 0..1, nitidez 0..1, dhash_64bits)` en una sola lectura."""
    pil_img = _cargar_pillow_image_mod()
    open_fn = getattr(pil_img, "open", None) if pil_img is not None else None
    if not callable(open_fn) or not ruta_frame.is_file():
        return 0.45, 0.25, ()
    try:
        raw_im = open_fn(str(ruta_frame))
        try:
            conv_fn = getattr(raw_im, "convert", None)
            if not callable(conv_fn):
                return 0.45, 0.25, ()
            im_l = conv_fn("L")
            res_fn = getattr(im_l, "resize", None)
            if not callable(res_fn):
                return 0.45, 0.25, ()
            gris = res_fn((96, 54))
            data_fn = getattr(gris, "getdata", None)
            if not callable(data_fn):
                return 0.45, 0.25, ()
            pix = [float(p) / 255.0 for p in list(data_fn())]
            if len(pix) < 96 * 54:
                return 0.0, 0.0, ()
            lum = sum(pix) / len(pix)
            w, h = 96, 54
            diffs = 0.0
            cnt = 0
            for y in range(h - 1):
                row = y * w
                for x in range(w - 1):
                    v = pix[row + x]
                    diffs += abs(v - pix[row + x + 1]) + abs(v - pix[row + w + x])
                    cnt += 2
            nit = min(1.0, (diffs / max(1, cnt)) * 6.0)

            small = res_fn((9, 8))
            sd_fn = getattr(small, "getdata", None)
            bits: list[int] = []
            if callable(sd_fn):
                sp = [int(p) for p in list(sd_fn())]
                for row_i in range(8):
                    off = row_i * 9
                    for col_i in range(8):
                        bits.append(1 if sp[off + col_i] > sp[off + col_i + 1] else 0)
            return round(lum, 4), round(nit, 4), tuple(bits)
        finally:
            close_fn = getattr(raw_im, "close", None)
            if callable(close_fn):
                close_fn()
    except Exception:
        return 0.0, 0.0, ()


def _es_dhash_similar(a: tuple[int, ...], b: tuple[int, ...], max_dist: int = 5) -> bool:
    if not a or len(a) != len(b):
        return False
    return sum(1 for x, y in zip(a, b, strict=True) if x != y) <= max_dist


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
                    paste_fn(tile, (idx * cw + (cw - tw) // 2, (ch - th) // 2))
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


def construir_hoja_contacto_lote(lote: list[SegmentoCandidato], salida_jpg: Path) -> bool:
    """Construye una hoja 2×2 numerada (#1..#4) para clasificar hasta 4 planos en 1 llamada."""
    pil_img = _cargar_pillow_image_mod()
    if pil_img is None or not lote or importlib.util.find_spec("PIL.ImageDraw") is None:
        return False
    try:
        pil_draw = importlib.import_module("PIL.ImageDraw")
        open_fn = getattr(pil_img, "open", None)
        new_fn = getattr(pil_img, "new", None)
        draw_fn = getattr(pil_draw, "Draw", None)
        if not (callable(open_fn) and callable(new_fn) and callable(draw_fn)):
            return False
        cols = 2 if len(lote) > 1 else 1
        rows = 2 if len(lote) > 2 else 1
        cw, ch = 512, 288
        lienzo = new_fn("RGB", (cw * cols, ch * rows), (14, 12, 11))
        draw = draw_fn(lienzo)
        paste_fn = getattr(lienzo, "paste", None)
        save_fn = getattr(lienzo, "save", None)
        close_l_fn = getattr(lienzo, "close", None)
        rect_fn = getattr(draw, "rectangle", None)
        text_fn = getattr(draw, "text", None)
        if not (callable(paste_fn) and callable(save_fn) and callable(rect_fn) and callable(text_fn)):
            return False
        try:
            for idx, seg in enumerate(lote[:4]):
                ruta_src = seg.ruta_frame_clave or seg.ruta_collage
                if not ruta_src or not Path(ruta_src).is_file():
                    continue
                ox = (idx % cols) * cw
                oy = (idx // cols) * ch
                im_raw = open_fn(ruta_src)
                try:
                    conv_fn = getattr(im_raw, "convert", None)
                    if not callable(conv_fn):
                        continue
                    tile = conv_fn("RGB")
                    thumb_fn = getattr(tile, "thumbnail", None)
                    if callable(thumb_fn):
                        thumb_fn((cw - 6, ch - 28))
                    size_obj = getattr(tile, "size", (cw - 6, ch - 28))
                    tw = int(size_obj[0]) if isinstance(size_obj, tuple) and len(size_obj) >= 2 else (cw - 6)
                    th = int(size_obj[1]) if isinstance(size_obj, tuple) and len(size_obj) >= 2 else (ch - 28)
                    paste_fn(tile, (ox + (cw - tw) // 2, oy + 24 + (ch - 26 - th) // 2))
                finally:
                    close_i = getattr(im_raw, "close", None)
                    if callable(close_i):
                        close_i()
                rect_fn([ox, oy, ox + cw, oy + 22], fill=(95, 22, 22))
                text_fn(
                    (ox + 8, oy + 5),
                    f"#{idx + 1} | {seg.inicio_s:.1f}s - {seg.fin_s:.1f}s ({seg.duracion_s():.1f}s)",
                    fill=(255, 238, 190),
                )
            salida_jpg.parent.mkdir(parents=True, exist_ok=True)
            save_fn(str(salida_jpg), format="JPEG", quality=82, optimize=True)
            return salida_jpg.is_file()
        finally:
            if callable(close_l_fn):
                close_l_fn()
    except Exception:
        return False


def filtrar_y_empaquetar_candidatos(
    ruta_video: Path,
    segmentos: list[tuple[float, float]],
    tmp_dir: Path,
    max_candidatos: int = MAX_CANDIDATOS_POR_VIDEO,
) -> list[SegmentoCandidato]:
    """Filtra solo negros/borrosos y agrupa consecutivos casi idénticos (dHash) sin perder planos."""
    buenos: list[SegmentoCandidato] = []
    for idx, (ini, fin) in enumerate(segmentos):
        if len(buenos) >= max_candidatos:
            break
        dur = fin - ini
        if dur < DUR_MIN_CLIP_S:
            continue
        fp_mid = tmp_dir / f"seg_{idx:04d}_mid.jpg"
        fp_ini = tmp_dir / f"seg_{idx:04d}_ini.jpg"
        fp_fin = tmp_dir / f"seg_{idx:04d}_fin.jpg"

        frames: list[Path] = []
        if _extraer_frame_jpg(ruta_video, ini + dur * 0.50, fp_mid):
            frames.append(fp_mid)
        if _extraer_frame_jpg(ruta_video, ini + dur * 0.22, fp_ini):
            frames.append(fp_ini)
        if _extraer_frame_jpg(ruta_video, ini + dur * 0.78, fp_fin):
            frames.append(fp_fin)
        if not frames:
            continue

        mejor_fp = frames[0]
        mejor_lum, mejor_nit, mejor_hash = _medir_frame_metricas(mejor_fp)
        for fp_c in frames[1:]:
            lc, nc, hc = _medir_frame_metricas(fp_c)
            if nc > mejor_nit:
                mejor_fp = fp_c
                mejor_lum, mejor_nit, mejor_hash = lc, nc, hc

        if not (0.02 <= mejor_lum <= 0.96) or mejor_nit < 0.02:
            for fp in frames:
                fp.unlink(missing_ok=True)
            continue

        if buenos and _es_dhash_similar(buenos[-1].dhash_bits, mejor_hash, max_dist=5):
            prev = buenos[-1]
            if mejor_nit > prev.nitidez and (fin - prev.inicio_s) <= DUR_MAX_CLIP_S:
                Path(prev.ruta_frame_clave).unlink(missing_ok=True)
                Path(prev.ruta_collage).unlink(missing_ok=True)
                fp_keep = tmp_dir / f"seg_{idx:04d}_keep.jpg"
                shutil.copy2(mejor_fp, fp_keep)
                collage_p = tmp_dir / f"seg_{idx:04d}_collage.jpg"
                construir_collage_clip(frames, collage_p)
                for fp in frames:
                    fp.unlink(missing_ok=True)
                buenos[-1] = SegmentoCandidato(
                    inicio_s=prev.inicio_s,
                    fin_s=fin,
                    luminancia=mejor_lum,
                    nitidez=mejor_nit,
                    ruta_frame_clave=str(fp_keep),
                    ruta_collage=str(collage_p),
                    dhash_bits=mejor_hash,
                )
                continue
            if (fin - prev.inicio_s) <= DUR_MAX_CLIP_S:
                for fp in frames:
                    fp.unlink(missing_ok=True)
                buenos[-1] = SegmentoCandidato(
                    inicio_s=prev.inicio_s,
                    fin_s=fin,
                    luminancia=prev.luminancia,
                    nitidez=prev.nitidez,
                    ruta_frame_clave=prev.ruta_frame_clave,
                    ruta_collage=prev.ruta_collage,
                    dhash_bits=prev.dhash_bits,
                )
                continue

        fp_keep = tmp_dir / f"seg_{idx:04d}_keep.jpg"
        shutil.copy2(mejor_fp, fp_keep)
        collage_p = tmp_dir / f"seg_{idx:04d}_collage.jpg"
        ok_col = construir_collage_clip(frames, collage_p)
        for fp in frames:
            fp.unlink(missing_ok=True)
        if not ok_col:
            fp_keep.unlink(missing_ok=True)
            continue

        buenos.append(
            SegmentoCandidato(
                inicio_s=ini,
                fin_s=fin,
                luminancia=mejor_lum,
                nitidez=mejor_nit,
                ruta_frame_clave=str(fp_keep),
                ruta_collage=str(collage_p),
                dhash_bits=mejor_hash,
            )
        )
    return buenos


def _identificar_y_juzgar_lote_con_estado(
    registro_video: dict[str, object],
    lote: list[SegmentoCandidato],
    *,
    cues_audio: list[tuple[float, float, str]] | None = None,
    contexto_fuente_cerrada: str = "",
    ia_mod: object | None = None,
    tmp_dir: Path | None = None,
) -> tuple[dict[int, dict[str, object]], bool]:
    """Devuelve `(clips_aprobados_por_idx, ia_respondio_ok)`."""
    adapter = _resolver_adapter_ia(ia_mod)
    if adapter is None or not lote:
        return {}, False

    sheet_dir = tmp_dir or Path(tempfile.gettempdir())
    hoja_jpg = sheet_dir / f"batch_{hash_estable(str(lote[0].inicio_s), 8)}.jpg"
    hoja_bytes = b""
    if construir_hoja_contacto_lote(lote, hoja_jpg):
        try:
            hoja_bytes = hoja_jpg.read_bytes()
        finally:
            hoja_jpg.unlink(missing_ok=True)
    elif len(lote) == 1:
        ruta_unica = lote[0].ruta_collage or lote[0].ruta_frame_clave
        if ruta_unica and Path(ruta_unica).is_file():
            hoja_bytes = Path(ruta_unica).read_bytes()

    if not hoja_bytes:
        return {}, False

    titulo = str(registro_video.get("titulo") or "")
    desc = str(registro_video.get("descripcion") or "")
    anio_cat = str(registro_video.get("anio") or "")
    fuente = str(registro_video.get("fuente") or "")
    cof_pista = str(registro_video.get("cofradia_key") or "otros")

    lineas_tramos: list[str] = []
    for idx, seg in enumerate(lote, start=1):
        txt_aud = _texto_audio_en_rango(cues_audio or [], seg.inicio_s, seg.fin_s)
        lineas_tramos.append(
            f"#{idx}: {seg.inicio_s:.1f}s - {seg.fin_s:.1f}s ({seg.duracion_s():.1f}s)"
            + (f" | Audio/Subtítulo: «{txt_aud}»" if txt_aud else "")
        )

    bloques: list[tuple[str, str, int]] = [
        (
            "METADATOS_VIDEO",
            f"Fuente: {fuente}\nAño catálogo: {anio_cat}\nCofradía pista: {cof_pista}\n"
            f"Título: {titulo}\nDescripción: {desc}",
            1100,
        ),
        ("PLANOS_EN_HOJA", "\n".join(lineas_tramos), 1600),
    ]
    if contexto_fuente_cerrada.strip():
        bloques.append(("CONTEXTO_HEMEROTECA", contexto_fuente_cerrada, 900))

    prompt_ag1 = construir_prompt_fuente_cerrada(
        (
            "Eres Archivista Visual Jefe de Semana Santa de MURCIA CAPITAL.\n"
            f"La imagen adjunta contiene {len(lote)} planos numerados (#1..#{len(lote)}).\n"
            "OBJETIVO: Extraer TODOS los clips útiles sin perder joyas documentales.\n"
            "REGLAS:\n"
            "1. Marca es_util=false SOLO si el plano es cartela fija de título/créditos, logo, negro vacío, "
            "publicidad o prueba clara de otra ciudad.\n"
            "2. NO descartes primeros planos (tallas, manos, túnicas, bordados, restauraciones, archivo B/N, "
            "multitud en procesión) aunque no aparezca un cartel de 'Murcia'.\n"
            "3. CERO INVENCIÓN: no inventes año, escultor, paso ni cofradía si no constan en imagen/audio/metadatos.\n"
            f"4. Usa solo `cofradia_key` de: {sorted(CLAVES_COFRADIA_VALIDAS)}.\n"
            "5. En `paso_o_lugar`, nombra el paso exacto SOLO si lo reconoces o figura en audio/título."
        ),
        bloques,
        (
            'SOLO JSON: {"clips":[{"num":1,"es_util":true,"es_murcia_capital":true,'
            '"cofradia_key":"otros","anio_verificado":"","paso_o_lugar":"...",'
            '"hecho_verificado":"1 frase fiel","calidad_1_10":7}]}'
        ),
    )

    claves_ag1: tuple[str, ...] = ("clips",) if len(lote) > 1 else ()
    try:
        res1 = adapter.analizar_imagen_json(
            hoja_bytes,
            "image/jpeg",
            prompt_ag1,
            max_seg=75,
            max_tokens=1100,
            tarea="auditar",
            nivel_razonamiento="LOW",
            claves_requeridas=claves_ag1,
        )
    except Exception:
        return {}, False
    if res1 is None:
        return {}, False

    raw_clips: object = res1.get("clips")
    if not isinstance(raw_clips, list) and len(lote) == 1 and "es_util" in res1:
        raw_clips = [{**res1, "num": 1}]
    if not isinstance(raw_clips, list):
        return {}, False

    preaprobados: dict[int, dict[str, object]] = {}
    for item in raw_clips:
        if not isinstance(item, dict):
            continue
        idx_num = _parse_int_flexible(item.get("num"), default=0)
        if idx_num < 1 or idx_num > len(lote):
            continue
        es_util_val = item.get("es_util", False)
        if isinstance(es_util_val, str):
            if es_util_val.strip().lower() not in ("true", "si", "sí", "1"):
                continue
        elif not bool(es_util_val):
            continue
        if item.get("es_murcia_capital") is False:
            continue
        calidad = _parse_float_flexible(item.get("calidad_1_10"), default=0.0)
        if calidad < NOTA_MINIMA_APROBACION:
            continue
        cof_raw = str(item.get("cofradia_key") or cof_pista or "otros").strip().lower()
        cof_k = cof_raw if cof_raw in CLAVES_COFRADIA_VALIDAS else clasificar_cofradia_key(cof_raw)
        paso_lugar = str(item.get("paso_o_lugar") or "").strip()[:140]
        hecho = str(item.get("hecho_verificado") or titulo).strip()[:420]
        txt_audio = _texto_audio_en_rango(cues_audio or [], lote[idx_num - 1].inicio_s, lote[idx_num - 1].fin_s)
        paso_key, paso_nom = clasificar_paso_murcia(f"{paso_lugar} {hecho} {txt_audio} {titulo}", cof_k)
        preaprobados[idx_num - 1] = {
            "num": idx_num,
            "cofradia_key": cof_k,
            "paso_key": paso_key,
            "paso_nombre": paso_nom,
            "anio_verificado": str(item.get("anio_verificado") or anio_cat).strip()[:20],
            "paso_o_lugar": paso_lugar or (paso_nom if paso_key != "sin_especificar" else "Murcia"),
            "hecho_verificado": hecho,
            "calidad_score": round(max(0.0, min(10.0, calidad)), 2),
            "dictamen_juez": "PENDIENTE_REVISION_JUEZ",
        }

    if not preaprobados:
        return {}, True

    prompt_juez = construir_prompt_fuente_cerrada(
        (
            "Eres el Juez Verificador (FUENTE CERRADA) de @lascorrelativasmurcianas.\n"
            "Revisa la lista de clips preaprobados frente a la hoja 2×2, el audio y los metadatos.\n"
            "Rechaza SOLO si inventan hechos falsos, son de otra ciudad o son cartelas vacías/logos/publicidad."
        ),
        [
            ("METADATOS", f"[{anio_cat}] {titulo}\n{desc}", 700),
            ("PROPUESTAS_AG1", json.dumps(list(preaprobados.values()), ensure_ascii=False), 2000),
        ],
        'SOLO JSON: {"veredictos":[{"num":1,"dictamen":"APROBADO|RECHAZADO","hecho_corregido":"","paso_o_lugar":""}]}',
    )
    claves_juez: tuple[str, ...] = ("veredictos",) if len(lote) > 1 else ()
    try:
        res2 = adapter.analizar_imagen_json(
            hoja_bytes,
            "image/jpeg",
            prompt_juez,
            max_seg=60,
            max_tokens=800,
            tarea="auditar",
            nivel_razonamiento="LOW",
            claves_requeridas=claves_juez,
        )
    except Exception:
        res2 = None

    if res2 is not None:
        ver_list_raw: object = res2.get("veredictos")
        if not isinstance(ver_list_raw, list) and len(lote) == 1 and "dictamen" in res2:
            ver_list_raw = [{**res2, "num": 1}]
        if isinstance(ver_list_raw, list):
            aprobados_final: dict[int, dict[str, object]] = {}
            ver_map: dict[int, dict[str, object]] = {}
            for v in ver_list_raw:
                if isinstance(v, dict):
                    num_v = _parse_int_flexible(v.get("num"), default=0)
                    if num_v > 0:
                        ver_map[num_v] = v
            for idx0, prop in preaprobados.items():
                num = idx0 + 1
                vr = ver_map.get(num)
                if vr is None:
                    aprobados_final[idx0] = prop
                    continue
                dict_str = str(vr.get("dictamen") or "RECHAZADO").strip().upper()
                if dict_str != "APROBADO":
                    continue
                hc = str(vr.get("hecho_corregido") or "").strip()
                pc = str(vr.get("paso_o_lugar") or "").strip()
                if hc:
                    prop["hecho_verificado"] = hc[:420]
                if pc:
                    prop["paso_o_lugar"] = pc[:140]
                    pk, pn = clasificar_paso_murcia(f"{pc} {prop['hecho_verificado']}", str(prop["cofradia_key"]))
                    prop["paso_key"] = pk
                    prop["paso_nombre"] = pn
                prop["dictamen_juez"] = "APROBADO"
                aprobados_final[idx0] = prop
            return aprobados_final, True

    print("   [Videoteca Juez] Sin veredicto del juez visual; los clips quedan PENDIENTE_REVISION_JUEZ.")
    return preaprobados, True


def identificar_y_juzgar_lote_clips(
    registro_video: dict[str, object],
    lote: list[SegmentoCandidato],
    *,
    cues_audio: list[tuple[float, float, str]] | None = None,
    contexto_fuente_cerrada: str = "",
    ia_mod: object | None = None,
    tmp_dir: Path | None = None,
) -> dict[int, dict[str, object]]:
    """Clasifica y audita hasta 4 planos por ciclo en 2 llamadas totales (4× ahorro tokens)."""
    res_map, _ = _identificar_y_juzgar_lote_con_estado(
        registro_video,
        lote,
        cues_audio=cues_audio,
        contexto_fuente_cerrada=contexto_fuente_cerrada,
        ia_mod=ia_mod,
        tmp_dir=tmp_dir,
    )
    return res_map


def identificar_y_juzgar_clip(
    registro_video: dict[str, object],
    segmento: SegmentoCandidato,
    *,
    contexto_fuente_cerrada: str = "",
    ia_mod: object | None = None,
    permitir_fallback_sin_juez: bool = True,
) -> dict[str, object] | None:
    """Wrapper unitario retrocompatible que delega en el clasificador por lotes."""
    res_map = identificar_y_juzgar_lote_clips(
        registro_video,
        [segmento],
        contexto_fuente_cerrada=contexto_fuente_cerrada,
        ia_mod=ia_mod,
    )
    out = res_map.get(0)
    if out is None:
        return None
    if not permitir_fallback_sin_juez and str(out.get("dictamen_juez")) != "APROBADO":
        return None
    return out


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
            ruta_mp4, video_url_ficha, estado, creado_en, paso_key, paso_nombre, drive_file_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            clip.paso_key,
            clip.paso_nombre,
            clip.drive_file_id,
        ),
    )
    conn.commit()


def eliminar_clip_definitivo(
    conn: sqlite3.Connection,
    clip_id: str,
    *,
    cliente_sheets: SheetsClienteSeguro | None = None,
    motivo: str = "borrado_editor",
) -> bool:
    """Elimina un clip de Drive (papelera), SQLite, Sheets y deja lápida."""
    cid = str(clip_id or "").strip()
    if not cid:
        return False
    row = conn.execute(
        "SELECT ruta_mp4, drive_file_id FROM videoteca_clips WHERE clip_id = ?",
        (cid,),
    ).fetchone()
    if row is not None:
        fid = str(row["drive_file_id"] or "").strip() or str(row["ruta_mp4"] or "").strip()
        if fid and ("drive.google.com" in fid or re.fullmatch(r"[A-Za-z0-9_-]{15,120}", fid)):
            eliminar_archivo_drive_seguro(fid)
        elif fid and "://" not in fid:
            p_loc = Path(fid)
            if p_loc.is_file() and ".." not in p_loc.parts:
                p_loc.unlink(missing_ok=True)
    conn.execute("DELETE FROM videoteca_clips WHERE clip_id = ?", (cid,))
    registrar_tombstone_videoteca(conn, cid, "clip", motivo=motivo)
    conn.commit()
    if cliente_sheets is not None:
        cliente_sheets.eliminar_filas_por_clave(TABS_REALES["videoteca_clips"], {cid}, col_clave=0)
    return True


def _importar_cambios_clips_sheets(conn: sqlite3.Connection, cliente: SheetsClienteSeguro) -> int:
    tab_clips = TABS_REALES["videoteca_clips"]
    if tab_clips not in cliente.listar_pestanas():
        return 0
    rows = cliente.leer_rango(tab_clips, "A2:J5000")
    col_id = IDX_VIDEOTECA_CLIPS["clip_id"]
    col_est = IDX_VIDEOTECA_CLIPS["estado"]
    aplicados = 0
    for row in rows:
        if len(row) <= max(col_id, col_est):
            continue
        cid = row[col_id].strip()
        est = row[col_est].strip().upper()
        if not cid:
            continue
        if est in _ESTADOS_CLIPS_BORRAR:
            if eliminar_clip_definitivo(conn, cid, cliente_sheets=cliente, motivo="borrado_desde_sheets"):
                aplicados += 1
        elif est in _ESTADOS_CLIPS_HUMANOS:
            if est in ("APROBADO", "VERIFICADO"):
                cur = conn.execute(
                    "UPDATE videoteca_clips SET estado = ?, dictamen_juez = 'APROBADO' "
                    "WHERE clip_id = ? AND (estado != ? OR dictamen_juez != 'APROBADO')",
                    (est, cid, est),
                )
            else:
                cur = conn.execute(
                    "UPDATE videoteca_clips SET estado = ? WHERE clip_id = ? AND estado != ?",
                    (est, cid, est),
                )
            if cur.rowcount > 0:
                aplicados += 1
    conn.commit()
    return aplicados


def obtener_clips_por_cofradia_y_paso(
    conn: sqlite3.Connection,
    *,
    cofradia_key: str = "",
    paso_key: str = "",
    plataforma_destino: Plataforma | str = "",
    solo_monetizables: bool = True,
    min_score: float = 5.5,
    limite: int = 30,
) -> list[dict[str, object]]:
    """Selector reutilizable por TODAS las plataformas (incluido Instagram)."""
    rows = conn.execute(
        """
        SELECT c.*, i.derechos_video, i.titulo AS video_titulo, i.fuente
        FROM videoteca_clips c
        LEFT JOIN videoteca_indice i ON i.video_key = c.video_key
        WHERE c.calidad_score >= ?
        ORDER BY c.calidad_score DESC, c.anio_verificado ASC
        LIMIT 500
        """,
        (float(min_score),),
    ).fetchall()
    plat = (
        plataforma_destino.value
        if isinstance(plataforma_destino, Plataforma)
        else str(plataforma_destino or "").strip().lower()
    )
    usados_plat: set[str] = set()
    if plat:
        u_rows = conn.execute(
            "SELECT origen_id FROM uso_por_plataforma WHERE plataforma = ? AND estado_uso IN ('USADO','PROGRAMADO','PUBLICADO','DESCARTADO','EN_COLA')",
            (plat,),
        ).fetchall()
        usados_plat = {str(ur["origen_id"]) for ur in u_rows}

    salida: list[dict[str, object]] = []
    for r in rows:
        cid = str(r["clip_id"])
        if es_tombstone_videoteca(conn, cid):
            continue
        if plat and cid in usados_plat:
            continue
        est = str(r["estado"] or "").upper()
        if est in _ESTADOS_CLIPS_BORRAR:
            continue
        dict_est = str(r["dictamen_juez"] or "").upper()
        if est == "PENDIENTE_REVISION_JUEZ":
            continue
        if dict_est and dict_est != "APROBADO" and est not in ("APROBADO", "VERIFICADO"):
            continue
        if solo_monetizables:
            der = str(r["derechos_video"] or "")
            if est == "PENDIENTE_PERMISO" or (der and not ld.permite_monetizacion_video(der)):
                continue
        if cofradia_key and str(r["cofradia_key"]) != cofradia_key:
            continue
        if paso_key and str(r["paso_key"]) != paso_key:
            continue
        salida.append({k: r[k] for k in r.keys()})
        if len(salida) >= max(1, limite):
            break
    return salida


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
    """Descarga en /tmp, extrae TODOS los clips válidos en lotes 2×2 y purga el bruto."""
    global _YT_BOT_BLOQUEADO_SESION

    video_key = str(registro.get("video_key") or "")
    if not video_key or es_tombstone_videoteca(conn, video_key):
        return []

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
    if not tiene_permiso_pub and not permitir_archivo_privado:
        _marcar_estado_video(conn, video_key, "OMITIDO_DERECHOS")
        return []

    estado_clip_base = "PENDIENTE_REVISION" if tiene_permiso_pub else "PENDIENTE_PERMISO"
    url_rtve_mp4, url_rtve_hls = _resolver_streams_rtve_directo(registro)
    url_ytdlp = _resolver_url_descarga_ytdlp(registro)
    if not url_dl and not url_rtve_mp4 and not url_rtve_hls and not url_ytdlp:
        _marcar_estado_video(conn, video_key, "SIN_URL_DESCARGA")
        return []

    solo_yt = (
        not url_dl
        and not url_rtve_mp4
        and not url_rtve_hls
        and bool(url_ytdlp)
        and _es_url_youtube(url_ytdlp)
    )
    if solo_yt and _YT_BOT_BLOQUEADO_SESION:
        print(
            f"   [Videoteca yt-dlp] Omitido {video_key}: YouTube bloqueó esta IP en la sesión "
            "(configura YT_COOKIES_B64 o YT_DLP_PROXY)."
        )
        return []

    ia_adapter = crear_router_ia_comite()
    if ia_adapter is None:
        print(f"   [Videoteca Editor] ia_comite no disponible; omitiendo {video_key}.")
        return []

    cursor_kv = f"vid_seg_cursor::{video_key}"
    raw_cur = kv_get(conn, cursor_kv, "0")
    try:
        inicio_cursor_s = max(0.0, float(raw_cur))
    except ValueError:
        inicio_cursor_s = 0.0

    clips_aprobados: list[ClipAprobado] = []
    with tempfile.TemporaryDirectory(prefix="videoteca_work_") as tmp_str:
        tmp_dir = Path(tmp_str)
        ruta_raw_base = tmp_dir / "source_raw.mp4"
        ruta_raw: Path | None = None
        ultimo_err_yt = ""
        try:
            for cand_http in (url_dl, url_rtve_mp4):
                if not cand_http or "accion=imagen" in cand_http.lower():
                    continue
                seguro, _, _ = es_descarga_segura_runner(cand_http, MAX_BYTES_DESCARGA_TMP)
                if seguro and descargar_video_efimero(cand_http, ruta_raw_base):
                    ruta_raw = ruta_raw_base
                    break
            if ruta_raw is None and url_rtve_hls:
                ruta_raw, ultimo_err_yt = _descargar_video_ytdlp_con_estado(url_rtve_hls, ruta_raw_base)
            if ruta_raw is None and url_ytdlp:
                if _es_url_youtube(url_ytdlp) and _YT_BOT_BLOQUEADO_SESION:
                    ultimo_err_yt = "BOT_BLOCK_YT"
                else:
                    ruta_raw, ultimo_err_yt = _descargar_video_ytdlp_con_estado(url_ytdlp, ruta_raw_base)
                    if ultimo_err_yt == "BOT_BLOCK_YT" and _es_url_youtube(url_ytdlp):
                        _YT_BOT_BLOQUEADO_SESION = True
                        print(
                            "   [Videoteca yt-dlp] AVISO: YouTube pidió login anti-bot desde esta IP. "
                            "Añade el secret YT_COOKIES_B64 (Base64 de cookies.txt Netscape) o YT_DLP_PROXY."
                        )
            if ruta_raw is None and url_dl and "accion=imagen" not in url_dl.lower():
                ruta_raw, ultimo_err_yt = _descargar_video_ytdlp_con_estado(url_dl, ruta_raw_base)
                if ultimo_err_yt == "BOT_BLOCK_YT" and _es_url_youtube(url_dl):
                    _YT_BOT_BLOQUEADO_SESION = True

            if ruta_raw is None or not ruta_raw.is_file():
                if ultimo_err_yt == "BOT_BLOCK_YT" or (solo_yt and _YT_BOT_BLOQUEADO_SESION):
                    print(
                        f"   [Videoteca yt-dlp] Se pospone {video_key}: bloqueo anti-bot de YouTube "
                        "(no se marca ERROR_DESCARGA; configura cookies/proxy válidos)."
                    )
                    return []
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

            cues_audio = _cargar_subtitulos_rtve_o_whisper(
                registro, ruta_raw, tiene_audio=info.tiene_audio, tmp_dir=tmp_dir
            )
            segmentos = detectar_cortes_escena(
                ruta_raw,
                info.duracion_s,
                inicio_s=inicio_cursor_s,
            )
            candidatos = filtrar_y_empaquetar_candidatos(ruta_raw, segmentos, tmp_dir)
            print(
                f"   [Videoteca Editor] {video_key}: dur={info.duracion_s:.1f}s "
                f"| desde={inicio_cursor_s:.1f}s | planos={len(segmentos)} "
                f"| candidatos_unicos={len(candidatos)} | cues_audio={len(cues_audio)}"
            )

            lotes_totales = 0
            lotes_con_respuesta_ia = 0
            for i in range(0, len(candidatos), BATCH_VISION_TAMANO):
                lote = candidatos[i : i + BATCH_VISION_TAMANO]
                lotes_totales += 1
                veredictos, ia_ok = _identificar_y_juzgar_lote_con_estado(
                    registro,
                    lote,
                    cues_audio=cues_audio,
                    contexto_fuente_cerrada=contexto_fuente_cerrada,
                    ia_mod=ia_adapter,
                    tmp_dir=tmp_dir,
                )
                if ia_ok:
                    lotes_con_respuesta_ia += 1
                for idx_local, veredicto in veredictos.items():
                    cand = lote[idx_local]
                    clip_id = "CLIP_" + hash_estable(
                        f"{video_key}|{cand.inicio_s:.2f}|{cand.fin_s:.2f}", 14
                    )
                    if es_tombstone_videoteca(conn, clip_id):
                        continue
                    anio_slug = re.sub(r"[^0-9a-zA-Z]", "", str(veredicto["anio_verificado"])) or "sf"
                    paso_k = str(veredicto.get("paso_key") or "sin_especificar")
                    nombre_mp4 = f"{clip_id}_{veredicto['cofradia_key']}_{paso_k[:18]}_{anio_slug}.mp4"
                    mp4_local = tmp_dir / nombre_mp4 if subir_drive else (salida_clips_dir / nombre_mp4)
                    if not recortar_clip_broadcast(
                        ruta_raw, cand.inicio_s, cand.fin_s, mp4_local, tiene_audio=info.tiene_audio
                    ):
                        continue

                    destino_final = str(mp4_local)
                    drive_fid = ""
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
                            print(f"   [Videoteca Drive] {clip_id} ({veredicto['cofradia_key']}/{paso_k}) vía {metodo}.")
                            destino_final = url_dr
                            drive_fid = extraer_drive_file_id(url_dr)
                            mp4_local.unlink(missing_ok=True)
                        else:
                            respaldo = salida_clips_dir / nombre_mp4
                            respaldo.parent.mkdir(parents=True, exist_ok=True)
                            shutil.move(str(mp4_local), str(respaldo))
                            destino_final = str(respaldo)

                    dictamen_clip = str(veredicto.get("dictamen_juez") or "").upper()
                    estado_clip_final = (
                        estado_clip_base
                        if (not tiene_permiso_pub or dictamen_clip == "APROBADO")
                        else "PENDIENTE_REVISION_JUEZ"
                    )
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
                        paso_key=paso_k,
                        paso_nombre=str(veredicto.get("paso_nombre") or "Sin especificar"),
                        drive_file_id=drive_fid,
                    )
                    _guardar_clip_sqlite(conn, clip_obj)
                    clips_aprobados.append(clip_obj)

                for seg_clean in lote:
                    if seg_clean.ruta_frame_clave:
                        Path(seg_clean.ruta_frame_clave).unlink(missing_ok=True)
                    if seg_clean.ruta_collage:
                        Path(seg_clean.ruta_collage).unlink(missing_ok=True)

            fin_procesado = candidatos[-1].fin_s if candidatos else info.duracion_s
            total_clips_db = conn.execute(
                "SELECT COUNT(*) FROM videoteca_clips WHERE video_key = ?",
                (video_key,),
            ).fetchone()
            n_tot_clips = int(total_clips_db[0]) if total_clips_db is not None else len(clips_aprobados)
            if lotes_totales > 0 and lotes_con_respuesta_ia == 0 and n_tot_clips == 0:
                print(f"   [Videoteca Editor] Ninguna IA de visión respondió para {video_key}; se conserva en PRIORIZAR.")
                estado_fin = "PRIORIZAR"
            elif info.duracion_s - fin_procesado > 20.0 and len(candidatos) >= MAX_CANDIDATOS_POR_VIDEO:
                kv_set(conn, cursor_kv, f"{fin_procesado:.2f}", namespace="videoteca")
                estado_fin = "PRIORIZAR"
            else:
                kv_set(conn, cursor_kv, "0", namespace="videoteca")
                estado_fin = "PROCESADO" if n_tot_clips > 0 else "SIN_CLIPS_UTILES"

            _marcar_estado_video(
                conn,
                video_key,
                estado_fin,
                num_clips=n_tot_clips,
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
    """Sincroniza bidireccionalmente `Videoteca_Clips` (18 columnas, con paso y drive_file_id)."""
    cli = cliente if cliente is not None else SheetsClienteSeguro.desde_entorno()
    if cli is None:
        return False
    try:
        _importar_cambios_clips_sheets(conn, cli)
        rows = conn.execute(
            """
            SELECT * FROM videoteca_clips
            WHERE clip_id NOT IN (SELECT item_key FROM videoteca_tombstones WHERE tipo = 'clip')
            ORDER BY cofradia_key ASC, paso_key ASC, anio_verificado ASC, calidad_score DESC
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
                    r["paso_key"],
                    r["paso_nombre"],
                    r["drive_file_id"],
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
        description="Editor e identificador exhaustivo de videoteca histórica (lotes 2×2 + PySceneDetect)."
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
            cli_sh = None if args.no_sheets else SheetsClienteSeguro.desde_entorno()
            if cli_sh is not None:
                _importar_cambios_clips_sheets(conn, cli_sh)

            limite_videos = max(1, int(args.limit_videos))
            cola = obtener_cola_cronologica(
                conn,
                solo_descargables=not modo_archivo,
                limite=max(limite_videos * 5, 5),
            )
            for reg in cola:
                if videos_procesados >= limite_videos:
                    break
                if _YT_BOT_BLOQUEADO_SESION and _es_registro_solo_youtube(reg):
                    print(
                        f"   [Videoteca Editor] Omitido {reg.get('video_key', '')}: "
                        "YouTube bloqueado en esta sesión."
                    )
                    continue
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

            if cli_sh is not None:
                sync_sheets_ok = sincronizar_clips_sheets(conn, cliente=cli_sh)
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
