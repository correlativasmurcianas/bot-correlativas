"""Archivo Nuevo #7 — Editor e identificador selectivo de videoteca (cero basura en Drive).

Flujo:
1. Pre-chequeo legal (libro_derechos.py), SSRF y tamaño HEAD (<=1.8 GB).
2. Descarga efímera en /tmp (NUNCA en Drive).
3. ffprobe + cambios de plano FFmpeg + nitidez/luminancia (0 tokens IA).
4. Collage de 3 fotogramas por plano -> Consejo de 2 agentes (ia_comite.py real)
   en fuente cerrada (cruce opcional con Hemeroteca / Libro_Paginas).
5. Recorte y normalización -14 LUFS SOLO de clips ganadores -> subida opcional a Drive.
6. Purga total del bruto y descartados en `finally:` + lápida permanente en SQLite.

Compatible con Python 3.12+, Astral ty 1.0, ruff (F401,B,S) y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import base64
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
from typing import Any

import libro_derechos as ld
from ecosistema_contratos import (
    PALETA_COFRADIAS_MURCIA,
    escribir_json_atomico,
    hash_estable,
    inicializar_db_ecosistema,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)
from videoteca_fuentes_y_buscador import es_descarga_segura_runner, obtener_cola_cronologica

DUR_MIN_CLIP_S = 3.0
DUR_MAX_CLIP_S = 18.0
MAX_CANDIDATOS_POR_VIDEO = 12
NOTA_MINIMA_APROBACION = 7.0
MAX_BYTES_DESCARGA_TMP = 1_800_000_000
CLAVES_COFRADIA_VALIDAS: frozenset[str] = frozenset(PALETA_COFRADIAS_MURCIA.keys())

_REGEX_PTS_TIME = re.compile(r"pts_time:(\d+(?:\.\d+)?)")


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
    """Clip histórico verificado listo para telegram_aprobacion_hub.py / edición."""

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

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _cargar_ia_comite() -> Any | None:
    if importlib.util.find_spec("ia_comite") is None:
        return None
    try:
        return importlib.import_module("ia_comite")
    except Exception:
        return None


def _cargar_pillow_image() -> Any | None:
    if importlib.util.find_spec("PIL") is None:
        return None
    try:
        return importlib.import_module("PIL.Image")
    except Exception:
        return None


def descargar_video_efimero(url: str, destino: Path, max_bytes: int = MAX_BYTES_DESCARGA_TMP) -> bool:
    """Descarga por bloques en /tmp respetando límite estricto de disco."""
    if not url_publica_segura(url):
        return False
    destino.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={"User-Agent": "LasCorrelativasMurcianas-EditorVideoteca/1.0 (+research)"},
        method="GET",
    )
    leidos = 0
    try:
        with urllib.request.urlopen(req, timeout=60.0) as resp, destino.open("wb") as fh:  # noqa: S310
            if int(resp.status) >= 400:
                destino.unlink(missing_ok=True)
                return False
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype or "application/json" in ctype:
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


def sondear_video_ffprobe(ruta_video: Path) -> InfoVideo | None:
    """Lee duración, dimensiones y pista de audio reales con ffprobe."""
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin is None or not ruta_video.is_file():
        return None
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type,width,height",
        "-of",
        "json",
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
    umbral_escena: float = 0.30,
) -> list[tuple[float, float]]:
    """Detecta cambios de plano localmente (0 tokens) y subdivide planos largos."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None or duracion_total_s < DUR_MIN_CLIP_S:
        return []

    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-i",
        str(ruta_video),
        "-vf",
        f"select='gt(scene,{umbral_escena:.2f})',showinfo",
        "-an",
        "-f",
        "null",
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
        if 0.5 < t < duracion_total_s - 0.5 and (t - puntos[-1]) >= DUR_MIN_CLIP_S:
            puntos.append(round(t, 2))
    puntos.append(round(duracion_total_s, 2))

    # Subdivide planos sin corte mayores a DUR_MAX_CLIP_S.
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
    pil_img = _cargar_pillow_image()
    if pil_img is None or not rutas_frames:
        return 0.45, 0.25

    lums: list[float] = []
    nits: list[float] = []
    for rf in rutas_frames:
        if not rf.is_file():
            continue
        try:
            with pil_img.open(str(rf)) as raw_im:
                gris = raw_im.convert("L").resize((96, 54))
                pix = [float(p) / 255.0 for p in list(gris.getdata())]
                if not pix:
                    continue
                lums.append(sum(pix) / len(pix))
                # Variación horizontal/vertical media como estimador rápido de enfoque.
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
        "-ss",
        f"{max(0.0, ts_s):.2f}",
        "-i",
        str(ruta_video),
        "-frames:v",
        "1",
        "-vf",
        "scale=480:-2",
        "-q:v",
        "4",
        str(salida_jpg),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=25)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0 and salida_jpg.is_file() and salida_jpg.stat().st_size > 1200


def construir_collage_clip(rutas_frames: list[Path], salida_jpg: Path) -> bool:
    """Une hasta 3 fotogramas clave en 1 solo JPEG compacto (ahorra 3x en tokens visión)."""
    pil_img = _cargar_pillow_image()
    validos = [p for p in rutas_frames if p.is_file()]
    if pil_img is None or not validos:
        return False
    try:
        cw, ch = 420, 236
        lienzo = pil_img.new("RGB", (cw * len(validos), ch), (18, 16, 15))
        for idx, rf in enumerate(validos):
            with pil_img.open(str(rf)) as im:
                tile = im.convert("RGB")
                tile.thumbnail((cw, ch))
                ox = idx * cw + (cw - tile.size[0]) // 2
                oy = (ch - tile.size[1]) // 2
                lienzo.paste(tile, (ox, oy))
        salida_jpg.parent.mkdir(parents=True, exist_ok=True)
        lienzo.save(str(salida_jpg), format="JPEG", quality=82, optimize=True)
        lienzo.close()
        return salida_jpg.is_file()
    except Exception:
        return False


def filtrar_y_empaquetar_candidatos(
    ruta_video: Path,
    segmentos: list[tuple[float, float]],
    tmp_dir: Path,
    max_candidatos: int = MAX_CANDIDATOS_POR_VIDEO,
) -> list[SegmentoCandidato]:
    """Descarta negros, flashazos y planos borrosos antes de gastar tokens IA."""
    buenos: list[SegmentoCandidato] = []
    for idx, (ini, fin) in enumerate(segmentos):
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
        # Filtros duros anti-basura (pantallas negras, sobreexposición, desenfoque).
        if not (0.10 <= lum <= 0.88) or nit < 0.09:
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
    descartados = buenos[max_candidatos:]
    for d in descartados:
        if d.ruta_collage:
            Path(d.ruta_collage).unlink(missing_ok=True)
    seleccion.sort(key=lambda s: s.inicio_s)
    return seleccion


def identificar_y_juzgar_clip(
    registro_video: dict[str, object],
    segmento: SegmentoCandidato,
    *,
    contexto_fuente_cerrada: str = "",
    ia_mod: Any | None = None,
) -> dict[str, object] | None:
    """Consejo de 2 agentes sobre tu `ia_comite.py` real en modo fuente cerrada."""
    ia = ia_mod if ia_mod is not None else _cargar_ia_comite()
    if ia is None or not segmento.ruta_collage or not Path(segmento.ruta_collage).is_file():
        return None
    collage_bytes = Path(segmento.ruta_collage).read_bytes()
    titulo = str(registro_video.get("titulo") or "")
    desc = str(registro_video.get("descripcion") or "")
    anio_cat = str(registro_video.get("anio") or "")
    fuente = str(registro_video.get("fuente") or "")
    cof_pista = str(registro_video.get("cofradia_key") or "otros")

    prompt_ag1 = (
        "Eres Archivista Visual de la Semana Santa de MURCIA CAPITAL.\n"
        f"Fuente: {fuente} | Año catálogo: {anio_cat} | Cofradía pista: {cof_pista}\n"
        f"Título: {titulo}\nDescripción: {desc[:500]}\n"
        f"Tramo: {segmento.inicio_s:.1f}s - {segmento.fin_s:.1f}s\n"
        + (f"Contexto verificado (Hemeroteca/Libro):\n{contexto_fuente_cerrada[:900]}\n" if contexto_fuente_cerrada else "")
        + "Inspecciona el collage de 3 fotogramas. REGLAS:\n"
        "1. Si ves cartela fija, menú, logotipo, publicidad, público sin interés o algo ajeno a Murcia/patrimonio sacro: es_util=false.\n"
        "2. CERO INVENCIÓN: no inventes año, escultor ni cofradía si no constan en imagen o metadatos.\n"
        f"3. Usa solo cofradia_key de esta lista: {sorted(CLAVES_COFRADIA_VALIDAS)}.\n"
        'SOLO JSON: {"es_util":true,"es_murcia_capital":true,"cofradia_key":"otros","anio_verificado":"","paso_o_lugar":"...","hecho_verificado":"1-2 frases fieles solo a metadatos/imagen","calidad_1_10":8}'
    )

    try:
        res1: object = ia.analizar_documento_multimotor(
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
    if not isinstance(res1, dict) or not bool(res1.get("es_util")):
        return None
    if not bool(res1.get("es_murcia_capital", False)):
        return None

    cof_k = str(res1.get("cofradia_key") or "otros").strip().lower()
    if cof_k not in CLAVES_COFRADIA_VALIDAS:
        cof_k = "otros"
    try:
        calidad = float(str(res1.get("calidad_1_10") or 0))
    except (ValueError, TypeError):
        calidad = 0.0
    if calidad < NOTA_MINIMA_APROBACION:
        return None

    prompt_juez = (
        "Eres el Juez Verificador Supremo (FUENTE CERRADA) de @lascorrelativasmurcianas.\n"
        f"METADATOS REALES: [{anio_cat}] {titulo} | {desc[:450]}\n"
        + (f"HEMEROTECA/LIBRO:\n{contexto_fuente_cerrada[:800]}\n" if contexto_fuente_cerrada else "")
        + f"PROPUESTA AGENTE 1: {json.dumps(res1, ensure_ascii=False)}\n"
        "Coteja contra el collage y los metadatos. Rechaza si inventa datos, confunde ciudad o promete algo invisible.\n"
        'SOLO JSON: {"dictamen":"APROBADO|RECHAZADO","hecho_corregido":"...","anio_verificado":"...","motivo":"..."}'
    )
    try:
        res2: object = ia.analizar_documento_multimotor(
            collage_bytes,
            "image/jpeg",
            prompt_juez,
            max_seg=60,
            max_tokens=600,
            tarea="auditar",
            nivel_razonamiento="LOW",
            claves_requeridas=("dictamen",),
        )
    except Exception:
        return None
    if not isinstance(res2, dict):
        return None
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
        "calidad_score": round(min(10.0, calidad), 2),
        "dictamen_juez": "APROBADO",
    }


def recortar_clip_broadcast(
    ruta_raw: Path,
    inicio_s: float,
    fin_s: float,
    salida_mp4: Path,
    *,
    tiene_audio: bool,
) -> bool:
    """Corta y codifica SOLO el clip ganador (H.264/AAC -14 LUFS, ligero para Drive)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None or not ruta_raw.is_file():
        return False
    dur = max(0.5, fin_s - inicio_s)
    salida_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd: list[str] = [
        ffmpeg_bin,
        "-y",
        "-ss",
        f"{inicio_s:.2f}",
        "-i",
        str(ruta_raw),
        "-t",
        f"{dur:.2f}",
        "-vf",
        "scale='min(1080,iw)':'min(1920,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "21",
        "-pix_fmt",
        "yuv420p",
    ]
    if tiene_audio:
        cmd.extend(["-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k", "-ar", "48000"])
    else:
        cmd.append("-an")
    cmd.extend(["-movflags", "+faststart", str(salida_mp4)])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0 and salida_mp4.is_file() and salida_mp4.stat().st_size > 20_000


def subir_clip_drive_apps_script(
    clip_path: Path,
    nombre_archivo: str,
    *,
    drive_upload_url: str,
    folder_id: str,
    webapp_secret: str = "",
) -> str:
    """Reutiliza el contrato exacto de tu Apps Script (`DRIVE_UPLOAD_URL`)."""
    if not drive_upload_url or not url_publica_segura(drive_upload_url) or not clip_path.is_file():
        return ""
    payload: dict[str, str] = {
        "folderId": folder_id or "VIDEOTECA_CLIPS_MURCIA",
        "fileName": nombre_archivo,
        "mimeType": "video/mp4",
        "fileBase64": base64.b64encode(clip_path.read_bytes()).decode("utf-8"),
    }
    if webapp_secret:
        payload["secret"] = webapp_secret
    data_bytes = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        drive_upload_url,
        data=data_bytes,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120.0) as resp:  # noqa: S310
            if int(resp.status) >= 400:
                return ""
            raw = resp.read(1_000_000).decode("utf-8", errors="replace")
            decoded: object = json.loads(raw) if raw.strip().startswith("{") else {}
            if isinstance(decoded, dict):
                return str(decoded.get("url") or "")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return ""
    return ""


def _marcar_estado_video(conn: sqlite3.Connection, video_key: str, estado: str) -> None:
    conn.execute(
        "UPDATE videoteca_indice SET estado = ?, actualizado_en = ? WHERE video_key = ?",
        (estado, utc_now_iso(), video_key),
    )
    conn.commit()


def _guardar_clip_sqlite(conn: sqlite3.Connection, clip: ClipAprobado) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO videoteca_clips (
            clip_id, video_key, inicio_s, fin_s, cofradia_key, anio_verificado,
            paso_o_lugar, hecho_verificado, calidad_score, dictamen_juez,
            ruta_mp4, estado, creado_en
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDIENTE_REVISION', ?)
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
) -> list[ClipAprobado]:
    """Descarga en /tmp, corta SOLO lo bueno, purga bruto en finally y deja lápida SQLite."""
    video_key = str(registro.get("video_key") or "")
    url_dl = str(registro.get("url_descarga_directa") or "")
    derechos = str(registro.get("derechos_video") or "")
    if not video_key or not url_dl or not ld.permite_monetizacion_video(derechos):
        if video_key:
            _marcar_estado_video(conn, video_key, "OMITIDO_DERECHOS")
        return []

    seguro, _, _ = es_descarga_segura_runner(url_dl, MAX_BYTES_DESCARGA_TMP)
    if not seguro:
        _marcar_estado_video(conn, video_key, "OMITIDO_TAMANO")
        return []

    # Evita descargar hasta 1,8 GB y marcar SIN_CLIPS_UTILES si ia_comite no está disponible.
    ia_mod = _cargar_ia_comite()
    if ia_mod is None:
        return []

    clips_aprobados: list[ClipAprobado] = []

    with tempfile.TemporaryDirectory(prefix="videoteca_work_") as tmp_str:
        tmp_dir = Path(tmp_str)
        ruta_raw = tmp_dir / "source_raw.mp4"
        try:
            if not descargar_video_efimero(url_dl, ruta_raw):
                _marcar_estado_video(conn, video_key, "ERROR_DESCARGA")
                return []

            info = sondear_video_ffprobe(ruta_raw)
            if info is None or info.duracion_s < DUR_MIN_CLIP_S:
                _marcar_estado_video(conn, video_key, "INVALIDO_MEDIA")
                return []

            segmentos = detectar_cortes_escena(ruta_raw, info.duracion_s)
            candidatos = filtrar_y_empaquetar_candidatos(ruta_raw, segmentos, tmp_dir)

            for cand in candidatos:
                veredicto = identificar_y_juzgar_clip(
                    registro,
                    cand,
                    contexto_fuente_cerrada=contexto_fuente_cerrada,
                    ia_mod=ia_mod,
                )
                if veredicto is None:
                    continue
                clip_id = "CLIP_" + hash_estable(
                    f"{video_key}|{cand.inicio_s:.2f}|{cand.fin_s:.2f}", 14
                )
                nombre_mp4 = f"{clip_id}_{veredicto['cofradia_key']}_{veredicto['anio_verificado'] or 'sf'}.mp4"
                mp4_local = tmp_dir / nombre_mp4 if subir_drive else (salida_clips_dir / nombre_mp4)
                if not recortar_clip_broadcast(
                    ruta_raw, cand.inicio_s, cand.fin_s, mp4_local, tiene_audio=info.tiene_audio
                ):
                    continue

                destino_final = str(mp4_local)
                if subir_drive and drive_upload_url:
                    url_dr = subir_clip_drive_apps_script(
                        mp4_local,
                        nombre_mp4,
                        drive_upload_url=drive_upload_url,
                        folder_id=drive_folder_id,
                        webapp_secret=webapp_secret,
                    )
                    if url_dr:
                        destino_final = url_dr
                        mp4_local.unlink(missing_ok=True)
                    else:
                        # Fallback local si Drive falla puntualmente.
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
                )
                _guardar_clip_sqlite(conn, clip_obj)
                clips_aprobados.append(clip_obj)

            estado_fin = "PROCESADO" if clips_aprobados else "SIN_CLIPS_UTILES"
            _marcar_estado_video(conn, video_key, estado_fin)
        finally:
            # Purga garantizada: TemporaryDirectory elimina bruto, frames y collages.
            if ruta_raw.exists():
                ruta_raw.unlink(missing_ok=True)
    return clips_aprobados


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Editor e identificador efímero de videoteca histórica (purga bruto en /tmp)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-clips-dir", type=Path, default=Path("estado/clips_aprobados"))
    parser.add_argument("--salida-json", type=Path, default=Path("estado/videoteca_clips.json"))
    parser.add_argument("--limit-videos", type=int, default=2)
    parser.add_argument("--subir-drive", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    conn = inicializar_db_ecosistema(Path(args.db))
    todos_clips: list[dict[str, object]] = []
    videos_procesados = 0
    try:
        cola = obtener_cola_cronologica(conn, solo_descargables=True, limite=max(1, int(args.limit_videos)))
        for reg in cola:
            clips = procesar_video_efimero(
                conn,
                reg,
                salida_clips_dir=Path(args.salida_clips_dir),
                subir_drive=bool(args.subir_drive),
                drive_upload_url=os.environ.get("DRIVE_UPLOAD_URL", "").strip(),
                drive_folder_id=os.environ.get("VIDEOTECA_DRIVE_FOLDER_ID", "VIDEOTECA_CLIPS_MURCIA").strip(),
                webapp_secret=os.environ.get("WEBAPP_SECRET", "").strip(),
            )
            todos_clips.extend(c.to_dict() for c in clips)
            videos_procesados += 1
    finally:
        conn.close()

    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "videos_procesados": videos_procesados,
        "clips_aprobados": len(todos_clips),
        "clips": todos_clips,
    }
    escribir_json_atomico(Path(args.salida_json), resumen)
    print(
        redactar_secretos(
            json.dumps({"ok": True, "videos": videos_procesados, "clips_aprobados": len(todos_clips)})
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())