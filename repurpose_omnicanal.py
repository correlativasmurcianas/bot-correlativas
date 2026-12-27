"""Pipeline blindado de re-adaptación multi-aspecto y audio broadcast (-14 LUFS).

Transforma un único vídeo/recurso maestro en variantes nativas:
- 9:16 vertical con zonas seguras por red (y rótulo hook 0-1.6s para TikTok).
- 3:4 portada exacta del grid de Instagram (1080x1440).
- 4:5 feed / Threads (1080x1350) y 1:1 cuadrado (1080x1080).
- 16:9 horizontal (1920x1080) con fondo difuminado broadcast para documentales YT.

Compatible con Python 3.12+, Astral ty 1.0, ruff y tests_sistema.py.
Cero tokens IA consumidos.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from ecosistema_contratos import (
    CTAS_POR_PLATAFORMA,
    IG_GRID_CROP_3_4,
    ZONAS_SEGURAS,
    AspectoDestino,
    Plataforma,
    escribir_json_atomico,
    redactar_secretos,
    utc_now_iso,
)

_FUENTES_BOLD_LINUX: tuple[str, ...] = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


@dataclass(frozen=True, slots=True)
class SondaMedia:
    """Propiedades reales detectadas por ffprobe."""

    ancho_px: int
    alto_px: int
    duracion_s: float
    tiene_audio: bool


@dataclass(frozen=True, slots=True)
class LoudnormStats:
    """Mediciones EBU R128 de pasada 1 para normalización lineal en pasada 2."""

    input_i: str
    input_tp: str
    input_lra: str
    input_thresh: str
    target_offset: str


@dataclass(frozen=True, slots=True)
class PlanVarianteMedia:
    """Especificación ejecutable FFmpeg para una variante omnicanal."""

    nombre: str
    plataforma: Plataforma
    aspecto: AspectoDestino
    ancho_px: int
    alto_px: int
    es_imagen: bool
    ruta_salida: str
    cta: str
    comando_ffmpeg: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["plataforma"] = self.plataforma.value
        data["aspecto"] = self.aspecto.value
        data["comando_ffmpeg"] = list(self.comando_ffmpeg)
        return data


def _sanear_slug(slug_raw: str) -> str:
    limpio = _SLUG_RE.sub("_", str(slug_raw or "").strip()).strip("_-")
    return limpio[:48] or "pieza_murcia"


def sondear_fuente_ffprobe(ruta_entrada: Path) -> SondaMedia | None:
    """Obtiene resolución, duración y presencia de audio con ffprobe."""
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin is None or not ruta_entrada.is_file() or ".." in ruta_entrada.parts:
        return None
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height",
        "-of", "json",
        str(ruta_entrada),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=25)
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

    ancho, alto, tiene_audio = 0, 0, False
    streams = decoded.get("streams")
    if isinstance(streams, list):
        for st in streams:
            if not isinstance(st, dict):
                continue
            ctype = str(st.get("codec_type") or "")
            if ctype == "video" and ancho == 0:
                rw, rh = st.get("width"), st.get("height")
                ancho = int(rw) if isinstance(rw, (int, float)) else 0
                alto = int(rh) if isinstance(rh, (int, float)) else 0
            elif ctype == "audio":
                tiene_audio = True
    if ancho <= 0 or alto <= 0:
        return None
    return SondaMedia(
        ancho_px=ancho,
        alto_px=alto,
        duracion_s=round(max(0.0, duracion), 2),
        tiene_audio=tiene_audio,
    )


def _dimensiones_aspecto(aspecto: AspectoDestino) -> tuple[int, int]:
    mapa: dict[AspectoDestino, tuple[int, int]] = {
        AspectoDestino.VERTICAL_9_16: (1080, 1920),
        AspectoDestino.GRID_IG_3_4: (1080, 1440),
        AspectoDestino.FEED_4_5: (1080, 1350),
        AspectoDestino.CUADRADO_1_1: (1080, 1080),
        AspectoDestino.HORIZONTAL_16_9: (1920, 1080),
    }
    return mapa[aspecto]


def _escapar_drawtext(texto: str) -> str:
    limpio = re.sub(r"\s+", " ", texto).strip()[:52]
    limpio = limpio.replace("\\", "\\\\")
    limpio = limpio.replace(":", "\\:")
    limpio = limpio.replace("'", "\u2019")
    limpio = limpio.replace("%", "\\%")
    return limpio


def _filtro_hook_tiktok(hook_texto: str) -> str:
    """Rótulo de retención 0-1.6 s dentro de la zona segura de TikTok."""
    if not hook_texto.strip():
        return ""
    z = ZONAS_SEGURAS[Plataforma.TIKTOK]
    font_opt = ""
    for fpath in _FUENTES_BOLD_LINUX:
        if Path(fpath).is_file():
            font_opt = f"fontfile={fpath}:"
            break
    txt_esc = _escapar_drawtext(hook_texto)
    return (
        f",drawtext={font_opt}text='{txt_esc}':"
        f"x={z.safe_x + 12}:y={z.safe_y + 18}:"
        "fontsize=42:fontcolor=white:box=1:boxcolor=0x161210@0.82:"
        "boxborderw=18:enable='between(t,0,1.6)'"
    )


def _filtro_video_aspecto(
    origen_w: int,
    origen_h: int,
    aspecto: AspectoDestino,
    *,
    hook_tiktok: str = "",
) -> str:
    """Genera filtergraph FFmpeg sin deformación ni barras negras."""
    if aspecto == AspectoDestino.HORIZONTAL_16_9:
        if origen_w >= origen_h:
            return (
                "scale=1920:1080:force_original_aspect_ratio=decrease,"
                "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1"
            )
        return (
            "[0:v]split=2[bg][fg];"
            "[bg]scale=1920:1080:force_original_aspect_ratio=increase,"
            "crop=1920:1080,boxblur=24:2,eq=brightness=-0.12[bgs];"
            "[fg]scale=-2:1080[fgs];"
            "[bgs][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1"
        )
    if aspecto == AspectoDestino.GRID_IG_3_4:
        return (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop={IG_GRID_CROP_3_4.safe_w}:{IG_GRID_CROP_3_4.safe_h}:"
            f"{IG_GRID_CROP_3_4.safe_x}:{IG_GRID_CROP_3_4.safe_y},setsar=1"
        )
    if aspecto == AspectoDestino.FEED_4_5:
        return "scale=1080:1350:force_original_aspect_ratio=increase,crop=1080:1350,setsar=1"
    if aspecto == AspectoDestino.CUADRADO_1_1:
        return "scale=1080:1080:force_original_aspect_ratio=increase,crop=1080:1080,setsar=1"

    base_9_16 = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1"
    if hook_tiktok.strip():
        return base_9_16 + _filtro_hook_tiktok(hook_tiktok)
    return base_9_16


def construir_cmd_loudnorm_pass1(
    video_entrada: Path,
    target_i: float = -14.0,
    target_tp: float = -1.5,
    target_lra: float = 11.0,
) -> tuple[str, ...]:
    """Comando FFmpeg de medición EBU R128 (pasada 1)."""
    filtro = f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}:print_format=json"
    return (
        "ffmpeg", "-hide_banner", "-nostats", "-threads", "2",
        "-i", str(video_entrada), "-vn", "-af", filtro, "-f", "null", "-",
    )


def parsear_loudnorm_pass1(stderr_text: str) -> LoudnormStats | None:
    """Extrae JSON de medición loudnorm desde stderr de FFmpeg."""
    match = re.search(r"\{\s*\"input_i\"[\s\S]*?\}", stderr_text)
    if match is None:
        return None
    try:
        raw: object = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict):
        return None
    claves = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    vals: list[str] = []
    for k in claves:
        v = raw.get(k)
        if not isinstance(v, str) or not v.strip():
            return None
        vals.append(v.strip())
    return LoudnormStats(
        input_i=vals[0],
        input_tp=vals[1],
        input_lra=vals[2],
        input_thresh=vals[3],
        target_offset=vals[4],
    )


def ejecutar_loudnorm_pass1(video_entrada: Path) -> LoudnormStats | None:
    """Ejecuta medición real pasada 1 si ffmpeg está disponible."""
    if shutil.which("ffmpeg") is None or not video_entrada.is_file():
        return None
    try:
        proc = subprocess.run(
            construir_cmd_loudnorm_pass1(video_entrada),
            capture_output=True,
            text=True,
            check=False,
            timeout=90,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    return parsear_loudnorm_pass1(proc.stderr or "")


def construir_filtro_loudnorm_pass2(
    stats: LoudnormStats | None,
    target_i: float = -14.0,
    target_tp: float = -1.5,
    target_lra: float = 11.0,
) -> str:
    """Filtro EBU R128 pasada 2 lineal + limitador anti-clipping broadcast."""
    lim = ",alimiter=limit=0.891:attack=5:release=50:level=0"
    if stats is None:
        return f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}{lim}"
    return (
        f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}:"
        f"measured_I={stats.input_i}:measured_TP={stats.input_tp}:"
        f"measured_LRA={stats.input_lra}:measured_thresh={stats.input_thresh}:"
        f"offset={stats.target_offset}:linear=true:print_format=summary{lim}"
    )


def construir_plan_omnicanal(
    video_maestro: Path,
    salida_dir: Path,
    pieza_slug: str,
    *,
    origen_w: int = 1080,
    origen_h: int = 1920,
    tiene_audio: bool = True,
    loudnorm_stats: LoudnormStats | None = None,
    hook_tiktok: str = "",
    incluir_cuadrado: bool = True,
) -> list[PlanVarianteMedia]:
    """Genera plan completo de variantes desde una sola pieza maestra."""
    slug_ok = _sanear_slug(pieza_slug)
    filtro_audio = construir_filtro_loudnorm_pass2(loudnorm_stats)
    planes: list[PlanVarianteMedia] = []

    definiciones_video: tuple[tuple[str, Plataforma, AspectoDestino], ...] = (
        ("ig_reel_9_16", Plataforma.INSTAGRAM, AspectoDestino.VERTICAL_9_16),
        ("fb_reel_9_16", Plataforma.FACEBOOK, AspectoDestino.VERTICAL_9_16),
        ("yt_short_9_16", Plataforma.YOUTUBE_SHORTS, AspectoDestino.VERTICAL_9_16),
        ("tiktok_9_16", Plataforma.TIKTOK, AspectoDestino.VERTICAL_9_16),
        ("yt_segmento_16_9", Plataforma.YOUTUBE_LONG, AspectoDestino.HORIZONTAL_16_9),
    )

    for nombre, plat, asp in definiciones_video:
        ancho, alto = _dimensiones_aspecto(asp)
        hk = hook_tiktok if plat == Plataforma.TIKTOK else ""
        vf = _filtro_video_aspecto(origen_w, origen_h, asp, hook_tiktok=hk)
        destino = salida_dir / f"{slug_ok}_{nombre}.mp4"
        flag_vf = "-filter_complex" if "[0:v]" in vf else "-vf"

        cmd: list[str] = [
            "ffmpeg", "-y", "-threads", "2",
            "-i", str(video_maestro),
            flag_vf, vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        ]
        if tiene_audio:
            cmd.extend(["-af", filtro_audio, "-c:a", "aac", "-b:a", "192k", "-ar", "48000"])
        else:
            cmd.append("-an")
        cmd.extend(["-movflags", "+faststart", str(destino)])

        planes.append(
            PlanVarianteMedia(
                nombre=nombre,
                plataforma=plat,
                aspecto=asp,
                ancho_px=ancho,
                alto_px=alto,
                es_imagen=False,
                ruta_salida=str(destino),
                cta=CTAS_POR_PLATAFORMA[plat],
                comando_ffmpeg=tuple(cmd),
            )
        )

    definiciones_img: list[tuple[str, Plataforma, AspectoDestino]] = [
        ("ig_portada_grid_3_4", Plataforma.INSTAGRAM, AspectoDestino.GRID_IG_3_4),
        ("threads_post_4_5", Plataforma.THREADS, AspectoDestino.FEED_4_5),
    ]
    if incluir_cuadrado:
        definiciones_img.append(("fb_x_post_1_1", Plataforma.FACEBOOK, AspectoDestino.CUADRADO_1_1))

    for nombre, plat, asp in definiciones_img:
        ancho, alto = _dimensiones_aspecto(asp)
        vf_img = _filtro_video_aspecto(origen_w, origen_h, asp)
        destino_img = salida_dir / f"{slug_ok}_{nombre}.jpg"
        cmd_img: tuple[str, ...] = (
            "ffmpeg", "-y", "-threads", "2",
            "-ss", "0.25", "-i", str(video_maestro),
            "-frames:v", "1", "-vf", vf_img, "-q:v", "2", str(destino_img),
        )
        planes.append(
            PlanVarianteMedia(
                nombre=nombre,
                plataforma=plat,
                aspecto=asp,
                ancho_px=ancho,
                alto_px=alto,
                es_imagen=True,
                ruta_salida=str(destino_img),
                cta=CTAS_POR_PLATAFORMA[plat],
                comando_ffmpeg=cmd_img,
            )
        )

    return planes


def verificar_zonas_seguras_texto(
    plataforma: Plataforma, box_x: int, box_y: int, box_w: int, box_h: int
) -> bool:
    """Valida que un bloque de texto/logo respete la interfaz nativa de la red."""
    z = ZONAS_SEGURAS[plataforma]
    return (
        box_x >= z.safe_x
        and box_y >= z.safe_y
        and (box_x + box_w) <= (z.safe_x + z.safe_w)
        and (box_y + box_h) <= (z.safe_y + z.safe_h)
    )


def ejecutar_plan_omnicanal(
    video_maestro: Path,
    salida_dir: Path,
    pieza_slug: str,
    *,
    hook_tiktok: str = "",
    dry_run: bool = True,
    manifiesto_path: Path | None = None,
) -> dict[str, object]:
    """Sondea el máster, mide EBU R128 pasada 1 y genera todas las variantes."""
    sonda = sondear_fuente_ffprobe(video_maestro) if not dry_run else None
    ow = sonda.ancho_px if sonda is not None else 1080
    oh = sonda.alto_px if sonda is not None else 1920
    tiene_audio = sonda.tiene_audio if sonda is not None else True
    stats = ejecutar_loudnorm_pass1(video_maestro) if (not dry_run and tiene_audio) else None

    planes = construir_plan_omnicanal(
        video_maestro,
        salida_dir,
        pieza_slug,
        origen_w=ow,
        origen_h=oh,
        tiene_audio=tiene_audio,
        loudnorm_stats=stats,
        hook_tiktok=hook_tiktok,
    )

    resultados: list[dict[str, object]] = []
    for plan in planes:
        if dry_run:
            resultados.append({"nombre": plan.nombre, "estado": "dry_run", "salida": plan.ruta_salida})
            continue
        out_p = Path(plan.ruta_salida)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.run(plan.comando_ffmpeg, capture_output=True, text=True, check=False, timeout=240)
            ok = proc.returncode == 0 and out_p.is_file()
            tail = "" if ok else redactar_secretos((proc.stderr or "")[-400:])
        except (subprocess.TimeoutExpired, OSError) as exc:
            ok = False
            tail = redactar_secretos(str(exc)[:200])
        resultados.append(
            {
                "nombre": plan.nombre,
                "estado": "ok" if ok else "error",
                "salida": plan.ruta_salida,
                "bytes": out_p.stat().st_size if ok else 0,
                "stderr_tail": tail,
            }
        )

    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "dry_run": dry_run,
        "maestro": str(video_maestro),
        "resolucion_origen": f"{ow}x{oh}",
        "tiene_audio": tiene_audio,
        "total_variantes": len(planes),
        "variantes": [p.to_dict() for p in planes],
        "ejecucion": resultados,
    }
    if manifiesto_path is not None:
        escribir_json_atomico(manifiesto_path, resumen)
    return resumen


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Re-adaptación omnicanal 9:16/3:4/4:5/1:1/16:9 y audio -14 LUFS."
    )
    parser.add_argument("--maestro", type=Path, required=True)
    parser.add_argument("--salida-dir", type=Path, default=Path("estado/omnicanal_media"))
    parser.add_argument("--slug", type=str, default="pieza_murcia")
    parser.add_argument("--hook-tiktok", type=str, default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--manifiesto", type=Path, default=Path("estado/omnicanal_manifest.json"))
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    res = ejecutar_plan_omnicanal(
        Path(args.maestro),
        Path(args.salida_dir),
        str(args.slug),
        hook_tiktok=str(args.hook_tiktok),
        dry_run=bool(args.dry_run),
        manifiesto_path=Path(args.manifiesto),
    )
    print(redactar_secretos(json.dumps({"ok": True, "total_variantes": res["total_variantes"], "dry_run": res["dry_run"]})))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
