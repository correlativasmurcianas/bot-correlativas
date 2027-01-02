"""Motor visual compartido v2.6 (Remotion + CinemaKit v2 + --gl=swangle + Depto 11 modos + OpenCV + ONNX + EBU R128).

- `MODOS_DEPARTAMENTO_AUDIOVISUAL`, `CATALOGO_MODOS_VIDEO_UI` y `describir_modo_video(...)`
  sincronizados con `AUTO_DEPARTAMENTO` y los 11 modos de `departamento_audiovisual.py` v2.5.
- `obtener_capacidades_reales_lab()` expone `cinema_kit_v2`, `nucleo_v25`, backend GL (`REMOTION_GL_BACKEND`)
  y detección real de `@remotion/effects`, `@remotion/motion-blur` y `@remotion/noise`.
- `inspeccionar_video_qa_completo(...)`: ffprobe + EBU R128 + muestreo OpenCV (8 frames en 9:16 real
  `1080x960`, 4x2 tiles `270x480` sin deformar) + proxy MP4 para auditoría visual real.
- `extraer_palabras_sincronizadas(...)`: si `LAB_USE_WHISPER=1`, conserva SIEMPRE el texto real del SRT
  alineando solo los timestamps de Whisper (cero erratas tipo 'Zarcillo'/'Gonia').
- Limpio para ruff (`F401,B,S`) y Astral ty 1.0 (cero Any / cero # type: ignore).
- No altera ningún modo legado de Instagram ni requiere editar los `.tsx`.
"""

from __future__ import annotations

from collections.abc import Iterable
from difflib import SequenceMatcher
import importlib
import importlib.util
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
import wave
from pathlib import Path
from typing import Protocol, runtime_checkable

import cv2
import numpy as np
import requests
from PIL import Image, ImageDraw

import estudio_vivo as ev
import ia_comite
from ecosistema_contratos import (
    CTAS_POR_PLATAFORMA,
    Plataforma,
    obtener_paleta_cofradia,
    redactar_secretos,
    url_publica_segura,
)

try:
    import onnxruntime as ort
except Exception:
    ort = None

try:
    import pytesseract
except Exception:
    pytesseract = None

REALESRGAN_X2_ONNX_URL = (
    "https://huggingface.co/SceneWorks/real-esrgan-onnx/resolve/main/real_esrgan_x2.onnx"
)
FSRCNN_X2_PB_URL = (
    "https://github.com/Saafke/FSRCNN_Tensorflow/raw/master/models/FSRCNN_x2.pb"
)

_MODELS_DIR = os.environ.get("LAB_MODELS_DIR", "/opt/models_cache").strip() or "/opt/models_cache"
_AUTO_DL_MODELS = os.environ.get("LAB_AUTO_DOWNLOAD_MODELS", "0").strip() == "1"

_SR_ONNX_SESSION: object | None = None
_DEPTH_ONNX_SESSION: object | None = None
_SEG_ONNX_SESSION: object | None = None
_PADDLE_OCR_ENGINE: object | None = None

_EXT_CLIP_VALIDAS: frozenset[str] = frozenset({".mp4", ".mov", ".webm"})


def _borrar_temporal_lab(ruta: str) -> None:
    """Borra un temporal del laboratorio y avisa si falla."""
    try:
        if os.path.exists(ruta):
            os.remove(ruta)
    except OSError as exc:
        print(
            f"   ⚠️ [herramientas_lab] No se pudo borrar temporal {ruta}: "
            f"{type(exc).__name__}: {redactar_secretos(str(exc))[:120]}"
        )
_GL_BACKENDS_VALIDOS: frozenset[str] = frozenset(
    {"swangle", "swiftshader", "angle", "angle-egl", "egl", "vulkan"}
)

MODOS_DEPARTAMENTO_AUDIOVISUAL: tuple[str, ...] = (
    "AUTO_DEPARTAMENTO",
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


@runtime_checkable
class _DnnSuperResProto(Protocol):
    def readModel(self, path: str) -> None: ...
    def setModel(self, algo: str, scale: int) -> None: ...
    def upsample(self, img: np.ndarray) -> np.ndarray: ...


CATALOGO_MODOS_VIDEO_UI: tuple[dict[str, object], ...] = (
    {"id": "AUTO_DEPARTAMENTO", "nombre": "Departamento Audiovisual IA (Auto-Selector)", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "28–48 s", "objetivo": "El consejo de 7 agentes elige el mejor de los 11 modos, vestimenta oficial y locución.", "que_muestra": "Selección automática + CinemaKit v2 + fotos Wikimedia/CARM verificadas (>=8/10) + subtítulos literales."},
    {"id": "HistoriaIlustrada", "nombre": "Historia Ilustrada (Estampas / Cofradías)", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "25–42 s", "objetivo": "Anécdotas históricas, objetos y curiosidades con paleta oficial de las 15 cofradías.", "que_muestra": "Placa barroca solemne o caja dulce según cofradía, prensa, polaroids sin solape, TransitionSeries y karaoke seguro."},
    {"id": "ProcesionNocturna", "nombre": "Procesión Nocturna y Silencio", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "30–50 s", "objetivo": "Retención emocional nocturna con rigor nazareno murciano.", "que_muestra": "Foto real nocturna Ken Burns, velas con halo orgánico, puerta dorada, tambor, TransitionSeries y luz dorada."},
    {"id": "CronicaAtmosferica", "nombre": "Crónica Atmosférica Oscura", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "30–55 s", "objetivo": "Crónicas de noche, lluvia, sanatorios/edificios y enigmas históricos.", "que_muestra": "Lluvia 2 capas, linterna móvil, escalera cenital, magnetófono con ondas vivas, TransitionSeries y cartel crema seguro."},
    {"id": "DioramaPapel", "nombre": "Diorama en Papel y Cartón", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "30–55 s", "objetivo": "Protocolos notariales, escrituras y lanzamientos de dossier/libro.", "que_muestra": "Capas de cartón con sombras, grano CPU rápido, decreto con sello lacre, foto verificada y TransitionSeries (sin mapa ficticio)."},
    {"id": "LeyendaAnimada", "nombre": "Relato Animado con Marionetas 2D", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "35–60 s", "objetivo": "Storytelling narrativo dinámico y guardados.", "que_muestra": "Marionetas articuladas con sombras, callouts, mapas de hitos, TransitionSeries y cartel crema anticolisión."},
    {"id": "CuadernoAcuarela", "nombre": "Cuaderno Tinta y Acuarela (s. XVIII–XIX)", "plataformas": ["instagram", "facebook", "youtube_shorts"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "28–50 s", "objetivo": "Autoridad histórica con grabados antiguos y fuentes paralelas.", "que_muestra": "Papel crema con viñetas tinta/acuarela, flechas manuscritas, campana animada, TransitionSeries y karaoke tinta."},
    {"id": "SellosGeometricos", "nombre": "Sellos Geométricos (Mito vs. Verdad)", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "28–50 s", "objetivo": "Desmontar mitos locales y explicar divergencias documentales.", "que_muestra": "Sellos partiéndose, cifra en pergamino, duelo MITO/VERDAD, tachado rojo y TransitionSeries con light leak."},
    {"id": "AzulejoMurciano", "nombre": "Azulejo Barroco Murciano (3D Flip)", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "28–50 s", "objetivo": "Aniversarios, tradiciones populares y genealogías documentales.", "que_muestra": "Orla de cerámica murciana, cortina 3D, calendario, fichas, TransitionSeries y karaoke tinta."},
    {"id": "LibroPopUp", "nombre": "Libro 3D Desplegable (Pop-Up)", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "30–50 s", "objetivo": "Pasajes bíblicos de pasos, crónicas y protocolos notariales antiguos.", "que_muestra": "Mesa con velas orgánicas, cita iluminada, diorama 3D saliendo del lomo, cierre en cuero y TransitionSeries."},
    {"id": "OleoYCineArchivo", "nombre": "Óleo Clásico / Novela Gráfica", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "30–55 s", "objetivo": "Máximo prestigio estético para biografías, Salzillo e imaginería.", "que_muestra": "Pintura/foto Ken Burns, haces dorados, motas de polvo, velas de altar, light leak y TransitionSeries."},
    {"id": "DioramaEstrategico", "nombre": "Diorama Táctico & Cortejo Lateral", "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "30–55 s", "objetivo": "Efemérides con cifras/multitudes y cortejos laterales con rigor murciano.", "que_muestra": "Foco cenital, línea temporal, contadores, estantes/cabo de andas en calle y TransitionSeries."},
    {"id": "DocumentalYT16x9", "nombre": "Documental TV 16:9 (YPP)", "plataformas": ["youtube_long"], "aspecto": "16:9 (1920×1080)", "duracion_objetivo": "8–15 min (mid-roll YPP) o cápsula 1–3 min", "objetivo": "Retención larga, horas YPP y suscripciones.", "que_muestra": "Barra de capítulos, año odómetro, documento en marco museo, lupa OCR, clips, mapa de Murcia y fuentes."},
    {"id": "TikTokArchivoHook", "nombre": "Short / TikTok Gancho Rápido", "plataformas": ["youtube_shorts", "tiktok"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "25–58 s (YT Shorts) o 61–90 s (TikTok Creator Rewards)", "objetivo": "Retención 0–1,5 s, repeticiones y compartidos.", "que_muestra": "Hook de impacto con flash obturador, contador 01/04, lupa OCR, karaoke palabra a palabra y CTA final."},
    {"id": "FacebookMemoria", "nombre": "Memoria de Murcia (FB 35–65+)", "plataformas": ["facebook"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "30–75 s", "objetivo": "Compartidos, comentarios y leads ARCHIVO.", "que_muestra": "Partículas doradas, sello del año, documento completo sin recortes, lupa OCR, subtítulos grandes y debate."},
    {"id": "prensa_macro", "nombre": "Prensa Macro Multi-Beat", "plataformas": ["facebook", "youtube_shorts", "tiktok", "instagram"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "28–55 s", "objetivo": "Autoridad documental.", "que_muestra": "Recorte de prensa nítido desde frame 0, pop-out 3D sobre la cita OCR y foto restaurada 2.5D."},
    {"id": "cronica_3d", "nombre": "Crónica 3D Profundidad", "plataformas": ["facebook", "youtube_shorts", "tiktok", "instagram"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "30–60 s", "objetivo": "Impacto visual moderno.", "que_muestra": "Cámara 3D orbitando con capas flotantes, enfoque y año destacado."},
    {"id": "comparativa_archivo", "nombre": "Expediente de Legajo", "plataformas": ["facebook", "youtube_shorts", "tiktok", "instagram"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "30–55 s", "objetivo": "Guardados por rareza histórica.", "que_muestra": "Sello notarial animado con año, pase de legajos y cita textual."},
    {"id": "dossier_citas", "nombre": "Dossier Claro de Citas", "plataformas": ["facebook", "youtube_shorts", "instagram"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "25–50 s", "objetivo": "Lectura muy limpia en móvil.", "que_muestra": "Fondo pergamino claro, plana con subrayado Rough.js y tarjeta tipográfica."},
    {"id": "expediente_censurado", "nombre": "Expediente Desclasificado", "plataformas": ["tiktok", "youtube_shorts", "facebook", "instagram"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "25–48 s", "objetivo": "Retención por open-loop (revela al 36 %).", "que_muestra": "Sello CONFIDENCIAL→DESCLASIFICADO y barras negras que se retiran."},
    {"id": "duelo_titulares", "nombre": "Mito vs. Hemeroteca Real", "plataformas": ["facebook", "tiktok", "youtube_shorts", "instagram"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "25–50 s", "objetivo": "Debate corrigiendo mitos locales.", "que_muestra": "Pantalla partida: creencia popular arriba vs. prueba documental abajo."},
    {"id": "cronologia_acelerada", "nombre": "Cronología Acelerada", "plataformas": ["youtube_shorts", "tiktok", "facebook", "instagram"], "aspecto": "9:16 (1080×1920)", "duracion_objetivo": "25–55 s", "objetivo": "Retención contando evolución por décadas.", "que_muestra": "Odómetro mecánico del año y carrusel rápido de recortes."},
)

_STOPWORDS_ES: frozenset[str] = frozenset(
    {
        "para", "como", "pero", "sobre", "entre", "desde", "hasta", "todos", "todas",
        "este", "esta", "estos", "estas", "esos", "esas", "unos", "unas", "otro", "otra",
        "otros", "otras", "muy", "mas", "sin", "con", "por", "los", "las", "del", "que",
        "una", "uno", "sus", "les", "nos", "cuando", "donde", "habia", "habian", "fueron",
        "fuera", "sido", "tiene", "tienen", "hacer", "hizo", "solo", "también", "tambien",
        "puede", "pueden", "dijo", "dice", "bajo", "cada", "cual", "cuyo", "todo", "toda",
        "mismo", "misma", "antes", "despues", "después", "ahora", "aqui", "aquí", "años",
        "anos", "dias", "días", "tras", "hacia", "ante", "segun", "según", "contra",
    }
)


def describir_modo_video(modo_id: str) -> dict[str, object]:
    clave = str(modo_id or "").strip().lower()
    for item in CATALOGO_MODOS_VIDEO_UI:
        if str(item.get("id") or "").lower() == clave:
            return dict(item)
    return {
        "id": modo_id or "LabEditorial",
        "nombre": modo_id or "Modo Editorial",
        "plataformas": ["instagram", "facebook", "youtube_shorts", "tiktok"],
        "aspecto": "9:16 (1080×1920)",
        "duracion_objetivo": "25–60 s",
        "objetivo": "Divulgación documental verificada.",
        "que_muestra": "Documento original animado con subtítulos y fuentes.",
    }


def _bin(nombre: str) -> str:
    return shutil.which(nombre) or nombre


def _tiene_modulo(nombre: str) -> bool:
    try:
        return importlib.util.find_spec(nombre) is not None
    except Exception:
        return False


def _norm_ocr(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or ""))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _norm_token(txt: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _norm_ocr(txt))


def _ruta_modelo_cache(nombre_archivo: str) -> str:
    for d in (_MODELS_DIR, tempfile.gettempdir()):
        p = os.path.join(d, nombre_archivo)
        if os.path.exists(p) and os.path.getsize(p) > 500_000:
            return p
    return ""


def _ruta_clip_local_segura(ruta_raw: str) -> str:
    txt = str(ruta_raw or "").strip()
    if not txt or "://" in txt or "\x00" in txt or "\n" in txt or "\r" in txt:
        return ""
    p = Path(txt)
    if ".." in p.parts or p.suffix.lower() not in _EXT_CLIP_VALIDAS:
        return ""
    return str(p) if p.is_file() and p.stat().st_size > 8_000 else ""


def _leer_estilos_remotion_reales(remotion_dir: str = "remotion_tv") -> list[str]:
    tsx = os.path.join(remotion_dir, "src", "LabEditorial.tsx")
    if os.path.isfile(tsx):
        try:
            src = Path(tsx).read_text(encoding="utf-8")
            m = re.search(r"export\s+type\s+EstiloLabEditorial\s*=([\s\S]*?);", src)
            if m is not None:
                estilos = re.findall(r"'([a-z0-9_]+)'", m.group(1))
                if estilos:
                    return estilos
        except OSError as exc:
            print(
                f"   ⚠️ [herramientas_lab] No se pudo leer {tsx}: "
                f"{type(exc).__name__}: {redactar_secretos(str(exc))[:120]}"
            )
    return [
        "prensa_macro", "cronica_3d", "comparativa_archivo", "dossier_citas",
        "expediente_censurado", "duelo_titulares", "cronologia_acelerada", "curiosidades_cofradia",
    ]


def obtener_capacidades_reales_lab() -> dict[str, object]:
    plugins_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modos_lab_plugins")
    plugins = (
        sorted(f"modos_lab_plugins/{fn}" for fn in os.listdir(plugins_dir) if fn.endswith(".py") and fn != "__init__.py")
        if os.path.isdir(plugins_dir) else []
    )
    tiene_dav2 = bool(_ruta_modelo_cache("depth_anything_v2_small.onnx") or _ruta_modelo_cache("dav2_small_fp16.onnx"))
    rem_pkg = Path("remotion_tv/package.json")
    try:
        pkg_txt = rem_pkg.read_text(encoding="utf-8") if rem_pkg.is_file() else ""
    except OSError:
        pkg_txt = ""
    return {
        "motor_video": "Remotion v4 + CinemaKit v2 + Departamento Audiovisual v2.5 (11 modos) + FFmpeg EBU R128 2-Pass + Sidechain + SFX",
        "estilos_remotion_reales": _leer_estilos_remotion_reales(),
        "composiciones_plataforma": ["FacebookMemoria", "TikTokArchivoHook", "DocumentalYT16x9", "LabEditorial", "CuriosidadesCofrades"],
        "composiciones_departamento": list(MODOS_DEPARTAMENTO_AUDIOVISUAL),
        "departamento_disponible": _tiene_modulo("departamento_audiovisual"),
        "nucleo_v25": [
            "Alineación Whisper -> texto literal del guion/SRT (cero 'Zarcillo'/'Gonia')",
            "Anti-cruce de advocaciones/pasos + lectura literal de texto_visible + umbral 8/10",
            "Presupuestos seguros de texto para evitar desbordes sin tocar .tsx",
            "Eliminada escena mapa_ruta genérica ARCHIVO -> MURCIA en DioramaPapel",
            "Hoja de contacto QA en 9:16 real (1080x960, 4x2 tiles 270x480)",
        ],
        "cinema_kit_v2": {
            "archivo": "remotion_tv/src/CinemaKit.tsx",
            "primitivas": [
                "CINEMA_EASE",
                "CinemaAtmosphere",
                "CinemaLightLeakFlash",
                "CinemaRainLayer",
                "CinemaPhotoStage",
                "PlacaArchivoMuseografica",
                "CinemaKaraokeSafe",
                "CinemaProgressRail",
                "autoFitFontSize",
                "TransitionSeries (fade + slide)",
            ],
            "gl_backend": os.environ.get("REMOTION_GL_BACKEND", "").strip() or "auto",
            "effects_webgl_instalado": "@remotion/effects" in pkg_txt,
            "motion_blur_instalado": "@remotion/motion-blur" in pkg_txt,
            "noise_instalado": "@remotion/noise" in pkg_txt,
        },
        "catalogo_modos_ui": list(CATALOGO_MODOS_VIDEO_UI),
        "ocr": {"tesseract": bool(pytesseract is not None and shutil.which("tesseract")), "paddleocr": _tiene_modulo("paddleocr"), "rapidocr": _tiene_modulo("rapidocr")},
        "respaldos_fase1": {"bm25s": _tiene_modulo("bm25s"), "imagehash": _tiene_modulo("imagehash")},
        "alineacion_palabras": {"whisperx": _tiene_modulo("whisperx"), "faster_whisper": _tiene_modulo("faster_whisper"), "alineacion_sobre_guion": True, "fallback_silabico_srt": True},
        "deteccion_escenas": {"pyscenedetect": _tiene_modulo("scenedetect"), "fallback_hist_opencv": True},
        "recorte_fondo": {"rembg": _tiene_modulo("rembg")},
        "tts_local": {"kokoro_onnx": _tiene_modulo("kokoro_onnx")},
        "vision_25d_onnx": {
            "onnxruntime": ort is not None,
            "real_esrgan_x2": bool(_ruta_modelo_cache("real_esrgan_x2.onnx")),
            "depth_anything_v2": tiene_dav2,
            "birefnet_lite": bool(_ruta_modelo_cache("birefnet_lite.onnx")),
            "lama_inpaint": bool(_ruta_modelo_cache("lama_fp32.onnx")),
        },
        "binarios": {k: bool(shutil.which(k)) for k in ("ffmpeg", "ffprobe", "node", "npx", "yt-dlp")},
        "plugins_activos": plugins,
        "cpu_count": max(1, os.cpu_count() or 2),
    }


def _obtener_duracion_media(path_media: str, fallback: float = 0.0) -> float:
    ffprobe_bin = shutil.which("ffprobe")
    if not path_media or not os.path.exists(path_media) or not ffprobe_bin:
        return fallback
    try:
        p = subprocess.run(
            [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path_media],
            capture_output=True, text=True, timeout=15, check=False,
        )
        val = float((p.stdout or "").strip())
        return val if val > 0.1 else fallback
    except Exception:
        return fallback


def calcular_dhash_frame(img_arr: np.ndarray, hash_size: int = 8) -> int:
    if img_arr.size == 0:
        return 0
    gray = cv2.cvtColor(img_arr, cv2.COLOR_BGR2GRAY) if img_arr.ndim == 3 else img_arr
    small = cv2.resize(gray, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    diff = small[:, 1:] > small[:, :-1]
    val = 0
    for bit in diff.flatten():
        val = (val << 1) | int(bool(bit))
    return val


def similitud_dhash(h1: int, h2: int, bits: int = 64) -> float:
    if not h1 and not h2:
        return 1.0
    return round(1.0 - ((int(h1) ^ int(h2)).bit_count() / float(max(1, bits))), 4)


def generar_proxy_analisis_mp4(
    mp4_bytes: bytes, out_path: str = "", width: int = 360, height: int = 640, fps: int = 10, timeout_s: int = 45
) -> bytes:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not mp4_bytes or not ffmpeg_bin:
        return mp4_bytes
    with tempfile.NamedTemporaryFile(suffix="_in.mp4", delete=False) as tf_in:
        tf_in.write(mp4_bytes)
        p_in = tf_in.name
    p_out = out_path or p_in.replace("_in.mp4", "_proxy.mp4")
    try:
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-i", p_in,
                "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps={fps}",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "31", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ac", "1", "-ar", "16000", "-b:a", "48k", "-movflags", "+faststart", p_out,
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout_s,
        )
        if os.path.exists(p_out) and os.path.getsize(p_out) > 10_000:
            datos = Path(p_out).read_bytes()
            return datos if len(datos) < len(mp4_bytes) else mp4_bytes
    except Exception as e:
        print(f"   [herramientas_lab L336] {type(e).__name__}: {str(e)[:60]}")
    finally:
        for fp, cond in ((p_in, True), (p_out, not out_path)):
            if cond:
                _borrar_temporal_lab(fp)
    return mp4_bytes


def inspeccionar_video_qa_completo(mp4_path: str, tmp_dir: str = "") -> dict[str, object]:
    """Telemetría real de un MP4 (ffprobe + EBU R128 + OpenCV 8 frames 9:16 real 1080x960)."""
    ruta = Path(mp4_path)
    if not ruta.is_file() or ruta.stat().st_size < 10_000:
        return {"ok": False, "error": "Archivo MP4 inexistente o demasiado pequeño."}

    dur_s = _obtener_duracion_media(str(ruta), fallback=0.0)
    ebu = medir_loudness_ebur128(str(ruta), timeout_s=30)
    vol_max_db: float | None = None
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is not None:
        try:
            pv = subprocess.run(
                [ffmpeg_bin, "-i", str(ruta), "-af", "volumedetect", "-f", "null", "-"],
                capture_output=True, text=True, timeout=25, check=False,
            )
            mx = re.search(r"max_volume:\s*([-\d.]+)\s*dB", pv.stderr or "")
            if mx is not None:
                vol_max_db = float(mx.group(1))
        except Exception as e:
            print(f"   [herramientas_lab L367] {type(e).__name__}: {str(e)[:60]}")

    ancho, alto, nit_med, mov_med, frames_leidos = 0, 0, 0.0, 0.0, 0
    tira_bytes = b""
    cap = cv2.VideoCapture(str(ruta))
    try:
        ancho = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        alto = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if n_frames >= 10:
            nits: list[float] = []
            deltas: list[float] = []
            prev_g: np.ndarray | None = None
            # Hoja de contacto 9:16 REAL (4x2 tiles de 270x480) sin deformar
            with Image.new("RGB", (1080, 960), (16, 16, 16)) as tira:
                draw = ImageDraw.Draw(tira)
                for idx in range(8):
                    pos = min(n_frames - 1, int(round((idx / 7.0) * (n_frames - 1))))
                    cap.set(cv2.CAP_PROP_POS_FRAMES, pos)
                    ok, fr = cap.read()
                    if not ok or fr is None:
                        continue
                    frames_leidos += 1
                    rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
                    gray = cv2.resize(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY), (270, 480))
                    nits.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))
                    if prev_g is not None:
                        deltas.append(float(np.mean(np.abs(gray.astype(np.float32) - prev_g.astype(np.float32)))))
                    prev_g = gray
                    x0, y0 = (idx % 4) * 270, (idx // 4) * 480
                    with Image.fromarray(rgb) as raw_f:
                        pf = raw_f.resize((270, 480), Image.Resampling.LANCZOS)
                        try:
                            tira.paste(pf, (x0, y0))
                        finally:
                            pf.close()
                    draw.rectangle([x0, y0, x0 + 96, y0 + 22], fill=(0, 0, 0))
                    draw.text((x0 + 5, y0 + 4), f"f={pos}", fill=(255, 214, 122))
                with io.BytesIO() as buf:
                    tira.save(buf, format="JPEG", quality=88)
                    tira_bytes = buf.getvalue()
            nit_med = round(sum(nits) / max(1, len(nits)), 1)
            mov_med = round(sum(deltas) / max(1, len(deltas)), 2) if deltas else 0.0
    finally:
        cap.release()

    tira_path = ""
    if tmp_dir and tira_bytes:
        tira_p = Path(tmp_dir) / "qa_tira_8frames.jpg"
        tira_p.parent.mkdir(parents=True, exist_ok=True)
        tira_p.write_bytes(tira_bytes)
        tira_path = str(tira_p)

    return {
        "ok": frames_leidos >= 4 and ancho >= 200 and alto >= 200 and dur_s >= 4.0,
        "duracion_s": round(dur_s, 2),
        "resolucion": f"{ancho}x{alto}",
        "nitidez_media": nit_med,
        "movimiento_medio": mov_med,
        "frames_muestreados": frames_leidos,
        "loudness_i": ebu.get("input_i"),
        "true_peak_db": ebu.get("input_tp"),
        "lra_lu": ebu.get("input_lra"),
        "vol_max_db": vol_max_db,
        "tira_qa_path": tira_path,
        "tira_qa_bytes": tira_bytes,
    }


def detector_zonas_texto_y_titular(img_rgb: np.ndarray) -> dict[str, object]:
    h, w = img_rgb.shape[:2]
    fb_par = [
        (int(h * 0.25), int(w * 0.12), int(h * 0.42), int(w * 0.88)),
        (int(h * 0.45), int(w * 0.12), int(h * 0.62), int(w * 0.88)),
        (int(h * 0.65), int(w * 0.12), int(h * 0.82), int(w * 0.88)),
    ]
    fb_tit = (int(h * 0.08), int(w * 0.10), int(h * 0.22), int(w * 0.90))
    try:
        gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
        inv = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 12)
        dil = cv2.dilate(inv, cv2.getStructuringElement(cv2.MORPH_RECT, (max(12, w // 42), max(4, h // 160))), iterations=2)
        cnts, _ = cv2.findContours(dil, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cajas: list[tuple[int, int, int, int, int]] = []
        area_min = (w * h) * 0.0025
        for c in cnts:
            x, y, bw, bh = cv2.boundingRect(c)
            if bw * bh < area_min or bw < w * 0.14 or bh < 14 or y < int(h * 0.03) or y > int(h * 0.94):
                continue
            if 0.03 < float(np.mean(gray[y : y + bh, x : x + bw] < 140)) < 0.65:
                cajas.append((y, x, y + bh, x + bw, bw * bh))
        cajas.sort(key=lambda b: (b[0], -b[4]))
        titular = cajas[0][:4] if cajas else fb_tit
        cuerpo = [b[:4] for b in sorted(cajas[1:], key=lambda z: -z[4])[:3]] or fb_par
        return {"titular": titular, "parrafos": sorted(cuerpo, key=lambda b: b[0])}
    except Exception:
        return {"titular": fb_tit, "parrafos": fb_par}


def _deskew_texto_ocr(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    try:
        h, w = gray.shape[:2]
        _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        coords = np.column_stack(np.where(bw > 0))[..., ::-1].astype(np.float32)
        if len(coords) < 200:
            return gray, None
        angle = float(cv2.minAreaRect(coords)[-1])
        if angle > 45.0:
            angle -= 90.0
        if abs(angle) < 0.3 or abs(angle) > 8.0:
            return gray, None
        mat = cv2.getRotationMatrix2D((w * 0.5, h * 0.5), angle, 1.0)
        rot = cv2.warpAffine(gray, mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        return rot, cv2.invertAffineTransform(mat)
    except Exception:
        return gray, None


def _proyectar_caja_inversa(x: int, y: int, bw: int, bh: int, m_inv: np.ndarray | None, w: int, h: int) -> tuple[int, int, int, int]:
    if m_inv is None:
        return x, y, x + bw, y + bh
    pts = np.array([[[x, y], [x + bw, y], [x + bw, y + bh], [x, y + bh]]], dtype=np.float32)
    orig = cv2.transform(pts, m_inv)[0]
    x1, y1 = max(0, min(w, int(np.min(orig[:, 0])))), max(0, min(h, int(np.min(orig[:, 1]))))
    return x1, y1, max(x1 + 1, min(w, int(np.max(orig[:, 0])))), max(y1 + 1, min(h, int(np.max(orig[:, 1]))))


def _tokens_objetivo_limpios(citas_objetivo: list[str] | None) -> set[str]:
    return {tok for c in (citas_objetivo or []) for tok in re.findall(r"[a-z0-9]{4,}", _norm_ocr(c)) if tok not in _STOPWORDS_ES}


def _token_coincide_estricto(norm_t: str, tokens_obj: set[str]) -> bool:
    if len(norm_t) < 4 or norm_t in _STOPWORDS_ES:
        return False
    if norm_t in tokens_obj:
        return True
    return any(len(tok) >= 5 and len(norm_t) >= 5 and (tok.startswith(norm_t[:5]) or norm_t.startswith(tok[:5])) for tok in tokens_obj)


def _localizar_cajas_paddleocr(rgb: np.ndarray, tokens_obj: set[str]) -> list[dict[str, object]]:
    global _PADDLE_OCR_ENGINE
    if not _tiene_modulo("paddleocr"):
        return []
    try:
        if _PADDLE_OCR_ENGINE is None:
            ocr_cls = getattr(importlib.import_module("paddleocr"), "PaddleOCR", None)
            if not callable(ocr_cls):
                return []
            _PADDLE_OCR_ENGINE = ocr_cls(use_angle_cls=True, lang="es", show_log=False)
        h, w = rgb.shape[:2]
        ocr_fn = getattr(_PADDLE_OCR_ENGINE, "ocr", None)
        if not callable(ocr_fn):
            return []
        res: object = ocr_fn(rgb, cls=True)
        if not isinstance(res, list) or not res or not isinstance(res[0], list):
            return []
        cands: list[dict[str, object]] = []
        for item in res[0]:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            pts, meta = item[0], item[1]
            if not isinstance(meta, (list, tuple)) or len(meta) < 2 or float(str(meta[1] or 0)) < 0.50:
                continue
            txt = str(meta[0])
            palabras = [re.sub(r"[^a-z0-9]", "", _norm_ocr(t)) for t in txt.split()]
            hits = sum(1 for p in palabras if _token_coincide_estricto(p, tokens_obj)) if tokens_obj else 1
            if tokens_obj and hits == 0:
                continue
            if not isinstance(pts, (list, tuple)):
                continue
            xs = [float(p[0]) for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2]
            ys = [float(p[1]) for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2]
            if xs and ys:
                cands.append({
                    "ymin": max(0, min(1000, int((min(ys) / h) * 1000))),
                    "xmin": max(0, min(1000, int((min(xs) / w) * 1000))),
                    "ymax": max(0, min(1000, int((max(ys) / h) * 1000))),
                    "xmax": max(0, min(1000, int((max(xs) / w) * 1000))),
                    "texto": txt.strip()[:100], "hits": hits,
                })
        cands.sort(key=lambda c: (-int(str(c["hits"])), int(str(c["ymin"]))))
        return [{k: v for k, v in c.items() if k != "hits"} for c in cands[:4]]
    except Exception:
        return []


def localizar_cajas_palabras_ocr(img_pil: Image.Image, citas_objetivo: list[str] | None = None) -> list[dict[str, object]]:
    rgb = np.array(img_pil.convert("RGB"))
    h, w = rgb.shape[:2]
    tokens_obj = _tokens_objetivo_limpios(citas_objetivo)
    p_cands = _localizar_cajas_paddleocr(rgb, tokens_obj)
    if p_cands:
        return p_cands

    if pytesseract is not None and shutil.which("tesseract"):
        try:
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            scale = (2200.0 / max(h, w)) if max(h, w) > 2200 else 1.0
            gray_in = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA) if scale != 1.0 else gray
            gray_ocr, m_inv = _deskew_texto_ocr(gray_in)
            gh, gw = gray_ocr.shape[:2]
            lang = "spa"
            try:
                if "spa" not in pytesseract.get_languages(config=""):
                    lang = "eng"
            except Exception:
                lang = "eng"
            data = pytesseract.image_to_data(gray_ocr, lang=lang, output_type=pytesseract.Output.DICT, timeout=22)
            lineas_all: dict[tuple[int, int, int], dict[str, object]] = {}
            textos = data.get("text") or []
            for i in range(len(textos)):
                txt = str(textos[i] or "").strip()
                if len(txt) < 2:
                    continue
                conf_raw = str(data["conf"][i])
                if (int(float(conf_raw)) if conf_raw.lstrip("-").isdigit() else 0) < 30:
                    continue
                norm_t = re.sub(r"[^a-z0-9]", "", _norm_ocr(txt))
                es_hit = bool(tokens_obj and _token_coincide_estricto(norm_t, tokens_obj))
                key = (int(data["block_num"][i]), int(data["par_num"][i]), int(data["line_num"][i]))
                x1, y1, x2, y2 = _proyectar_caja_inversa(int(data["left"][i]), int(data["top"][i]), int(data["width"][i]), int(data["height"][i]), m_inv, gw, gh)
                if scale != 1.0:
                    x1, y1, x2, y2 = int(x1 / scale), int(y1 / scale), int(x2 / scale), int(y2 / scale)
                ent = lineas_all.setdefault(key, {"xmin": x1, "ymin": y1, "xmax": x2, "ymax": y2, "palabras": [], "hits": 0})
                ent["xmin"] = min(int(str(ent["xmin"])), x1)
                ent["ymin"] = min(int(str(ent["ymin"])), y1)
                ent["xmax"] = max(int(str(ent["xmax"])), x2)
                ent["ymax"] = max(int(str(ent["ymax"])), y2)
                p_lst = ent["palabras"]
                if isinstance(p_lst, list):
                    p_lst.append(txt)
                if es_hit:
                    ent["hits"] = int(str(ent["hits"])) + 1

            cands = [
                v for v in lineas_all.values()
                if (int(str(v["xmax"])) - int(str(v["xmin"]))) > 36 and (int(str(v["ymax"])) - int(str(v["ymin"]))) > 10
                and isinstance(v["palabras"], list) and len(v["palabras"]) >= 2
            ]
            if tokens_obj:
                con_hit = [v for v in cands if int(str(v["hits"])) > 0]
                if con_hit:
                    cands = con_hit
            cands.sort(key=lambda v: (-int(str(v["hits"])), -(len(v["palabras"]) if isinstance(v["palabras"], list) else 0), int(str(v["ymin"]))))
            if cands:
                return [
                    {
                        "ymin": max(0, min(1000, int((int(str(c["ymin"])) / h) * 1000))),
                        "xmin": max(0, min(1000, int((int(str(c["xmin"])) / w) * 1000))),
                        "ymax": max(0, min(1000, int((int(str(c["ymax"])) / h) * 1000))),
                        "xmax": max(0, min(1000, int((int(str(c["xmax"])) / w) * 1000))),
                        "texto": " ".join(str(x) for x in (c["palabras"] if isinstance(c["palabras"], list) else []))[:95],
                    }
                    for c in cands[:4]
                ]
        except Exception as e:
            print(f"   [herramientas_lab L622] {type(e).__name__}: {str(e)[:60]}")

    zonas = detector_zonas_texto_y_titular(rgb)
    par_boxes = zonas["parrafos"]
    cajas_zona: list[object] = [zonas["titular"]] + (list(par_boxes) if isinstance(par_boxes, list) else [])
    out: list[dict[str, object]] = []
    for b in cajas_zona[:4]:
        if isinstance(b, (list, tuple)) and len(b) >= 4:
            y1, x1, y2, x2 = int(b[0]), int(b[1]), int(b[2]), int(b[3])
            out.append({
                "ymin": max(0, min(1000, int((y1 / max(1, h)) * 1000))),
                "xmin": max(0, min(1000, int((x1 / max(1, w)) * 1000))),
                "ymax": max(0, min(1000, int((min(y2, y1 + max(24, h // 18)) / max(1, h)) * 1000))),
                "xmax": max(0, min(1000, int((x2 / max(1, w)) * 1000))),
                "texto": "",
            })
    return out


def _candidatos_fotos_opencv(rgb: np.ndarray) -> list[list[int]]:
    h, w = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    mag = cv2.magnitude(cv2.Sobel(blur, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3))
    med = cv2.GaussianBlur(mag, (21, 21), 0)
    mask = ((med > np.percentile(med, 62)) & (gray < 238)).astype(np.uint8) * 255
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (max(14, w // 40), max(14, h // 40))), iterations=2)
    cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cands: list[list[int]] = []
    for c in cnts:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw < w * 0.14 or bh < h * 0.09 or (bw > w * 0.94 and bh > h * 0.90):
            continue
        roi = gray[y : y + bh, x : x + bw]
        if float(np.mean(roi > 215)) < 0.42 and float(np.mean((roi >= 40) & (roi <= 198))) > 0.38:
            cands.append([max(0, int((y / h) * 1000)), max(0, int((x / w) * 1000)), min(1000, int(((y + bh) / h) * 1000)), min(1000, int(((x + bw) / w) * 1000))])
    cands.sort(key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
    return cands[:4]


def _calcular_foco_saliencia_25d(rgb: np.ndarray) -> tuple[float, float]:
    try:
        h, w = rgb.shape[:2]
        esc = min(1.0, 420.0 / float(max(h, w)))
        small = cv2.resize(rgb, (max(1, int(w * esc)), max(1, int(h * esc))), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        edge = cv2.GaussianBlur(cv2.magnitude(cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)), (0, 0), sigmaX=7.0)
        lap = cv2.GaussianBlur(np.abs(cv2.Laplacian(gray, cv2.CV_32F, ksize=3)), (0, 0), sigmaX=7.0)
        sal = (0.60 * (edge / max(1e-5, float(np.max(edge)))) + 0.40 * (lap / max(1e-5, float(np.max(lap))))).astype(np.float32)
        ys, xs = np.where(sal >= float(np.percentile(sal, 78)))
        if len(xs) >= 15:
            return (
                max(0.15, min(0.85, float(np.median(xs)) / float(max(1, small.shape[1])))),
                max(0.18, min(0.82, float(np.percentile(ys, 42)) / float(max(1, small.shape[0])))),
            )
    except Exception as e:
        print(f"   [herramientas_lab L678] {type(e).__name__}: {str(e)[:60]}")
    return 0.50, 0.45


def localizar_y_extraer_fotos_periodico(orig_pil: Image.Image, cofradia: str = "", titular: str = "") -> list[dict[str, object]]:
    rgb_full = orig_pil.convert("RGB")
    try:
        rgb = np.array(rgb_full)
        h, w = rgb.shape[:2]
        cands_cv = _candidatos_fotos_opencv(rgb)
        if not cands_cv:
            return []
        cajas_norm: list[list[int]] = []
        thumb = rgb_full.copy()
        try:
            thumb.thumbnail((1150, 1150), Image.Resampling.LANCZOS)
            with io.BytesIO() as buf:
                thumb.save(buf, format="JPEG", quality=80)
                jpg_b = buf.getvalue()
        finally:
            thumb.close()

        prompt_f = (
            f"Página de periódico histórico. ¿Hay alguna FOTOGRAFÍA o GRABADO IMPRESO vinculado a '{cofradia}' / '{titular}'?\n"
            'Ignora texto, anuncios y fotos ajenas. SOLO JSON: {"fotos": []} o {"fotos": [{"caja": [ymin, xmin, ymax, xmax]}]} (0-1000).'
        )
        d: object = None
        try:
            d = ia_comite.analizar_documento_multimotor(
                jpg_b, "image/jpeg", prompt_f, max_seg=38, max_tokens=500,
                tarea="extraer", nivel_razonamiento="MINIMAL", claves_requeridas=("fotos",),
            )
        except Exception as exc:
            print(f"   [Aviso extractor fotos periódico] {redactar_secretos(str(exc))[:110]}")

        if isinstance(d, dict) and isinstance(d.get("fotos"), list):
            for it in d["fotos"][:2]:
                c = it.get("caja") if isinstance(it, dict) else None
                if isinstance(c, list) and len(c) == 4:
                    try:
                        y1, x1, y2, x2 = [max(0, min(1000, int(v))) for v in c]
                        if y2 > y1 + 70 and x2 > x1 + 70:
                            cajas_norm.append([y1, x1, y2, x2])
                    except Exception as e:
                        print(f"   [herramientas_lab L722] {type(e).__name__}: {str(e)[:60]}")
        elif d is None:
            cajas_norm = cands_cv[:1]

        fotos_out: list[dict[str, object]] = []
        for y1, x1, y2, x2 in cajas_norm:
            py1, px1, py2, px2 = int((y1 / 1000.0) * h), int((x1 / 1000.0) * w), int((y2 / 1000.0) * h), int((x2 / 1000.0) * w)
            if (px2 - px1) >= 85 and (py2 - py1) >= 85:
                fotos_out.append({"pil": rgb_full.crop((px1, py1, px2, py2)), "caja": {"ymin": y1, "xmin": x1, "ymax": y2, "xmax": x2}})
        return fotos_out
    finally:
        rgb_full.close()


def destramar_halftone_fft(img_pil: Image.Image) -> Image.Image:
    rgb = np.array(img_pil.convert("RGB"))
    if max(rgb.shape[:2]) > 960:
        sc = 960.0 / max(rgb.shape[:2])
        rgb = cv2.resize(rgb, (int(rgb.shape[1] * sc), int(rgb.shape[0] * sc)), interpolation=cv2.INTER_AREA)
    l_ch, a_ch, b_ch = cv2.split(cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB))
    h, w = l_ch.shape
    fshift = np.fft.fftshift(np.fft.fft2(l_ch.astype(np.float32)))
    mag = np.log1p(np.abs(fshift))
    yy, xx = np.ogrid[:h, :w]
    dist = np.sqrt((yy - h // 2) ** 2 + (xx - w // 2) ** 2)
    r_pres = max(14.0, min(h, w) * 0.14)
    zona_alta = mag.copy()
    zona_alta[dist <= r_pres] = 0.0
    if float(np.max(zona_alta)) > 0:
        base_vals = zona_alta[dist > r_pres]
        umbral = float(np.mean(base_vals) + 2.6 * np.std(base_vals))
        picos = cv2.dilate(((zona_alta > umbral) & (dist > r_pres)).astype(np.uint8), np.ones((5, 5), np.uint8), iterations=1)
        fshift[picos > 0] *= 0.16
    l_clean = cv2.bilateralFilter(np.clip(np.real(np.fft.ifft2(np.fft.ifftshift(fshift))), 0, 255).astype(np.uint8), d=5, sigmaColor=20, sigmaSpace=20)
    l_final = cv2.addWeighted(l_clean, 0.58, cv2.createCLAHE(clipLimit=1.7, tileGridSize=(8, 8)).apply(l_clean), 0.42, 0)
    return Image.fromarray(cv2.cvtColor(cv2.merge([l_final, a_ch, b_ch]), cv2.COLOR_LAB2RGB))


def _obtener_sesion_esrgan_x2() -> object | None:
    global _SR_ONNX_SESSION
    if _SR_ONNX_SESSION is not None:
        return _SR_ONNX_SESSION
    if ort is None:
        return None
    cache_p = _ruta_modelo_cache("real_esrgan_x2.onnx")
    if not cache_p and _AUTO_DL_MODELS and url_publica_segura(REALESRGAN_X2_ONNX_URL, verificar_dns=False):
        dest = os.path.join(tempfile.gettempdir(), "real_esrgan_x2.onnx")
        try:
            r = requests.get(REALESRGAN_X2_ONNX_URL, timeout=60, allow_redirects=True)
            if r.status_code == 200 and len(r.content) > 10_000_000:
                Path(dest).write_bytes(r.content)
                cache_p = dest
        except Exception as e:
            print(f"   [herramientas_lab L775] {type(e).__name__}: {str(e)[:60]}")
    if not cache_p:
        return None
    try:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, min(4, os.cpu_count() or 2))
        _SR_ONNX_SESSION = ort.InferenceSession(cache_p, sess_options=opts, providers=["CPUExecutionProvider"])
        return _SR_ONNX_SESSION
    except Exception:
        return None


def _esrgan_tiled_x2(rgb: np.ndarray, sess: object, max_seg: float = 25.0) -> np.ndarray | None:
    t0 = time.time()
    h, w = rgb.shape[:2]
    get_ins, run_fn = getattr(sess, "get_inputs", None), getattr(sess, "run", None)
    if not callable(get_ins) or not callable(run_fn):
        return None
    ins_list: object = get_ins()
    if not isinstance(ins_list, list) or not ins_list:
        return None
    in_name = str(getattr(ins_list[0], "name", ""))
    tile, pad = 256, 16
    out = np.zeros((h * 2, w * 2, 3), dtype=np.uint8)
    for y0 in range(0, h, tile):
        for x0 in range(0, w, tile):
            if (time.time() - t0) > max_seg:
                return None
            y1, x1 = min(h, y0 + tile), min(w, x0 + tile)
            py0, px0, py1, px1 = max(0, y0 - pad), max(0, x0 - pad), min(h, y1 + pad), min(w, x1 + pad)
            inp = np.transpose(rgb[py0:py1, px0:px1].astype(np.float32) / 255.0, (2, 0, 1))[None, ...].astype(np.float32)
            pred_all: object = run_fn(None, {in_name: inp})
            if not isinstance(pred_all, list) or not pred_all:
                return None
            pred_rgb = np.clip(np.transpose(np.asarray(pred_all[0])[0], (1, 2, 0)) * 255.0, 0, 255).astype(np.uint8)
            oy0, ox0 = (y0 - py0) * 2, (x0 - px0) * 2
            out[y0 * 2 : y1 * 2, x0 * 2 : x1 * 2] = pred_rgb[oy0 : oy0 + (y1 - y0) * 2, ox0 : ox0 + (x1 - x0) * 2]
    return out


def mejorar_calidad_foto_superres(img_pil: Image.Image) -> Image.Image:
    rgb = np.array(destramar_halftone_fft(img_pil))
    if max(rgb.shape[:2]) > 820:
        sc = 820.0 / max(rgb.shape[:2])
        rgb = cv2.resize(rgb, (int(rgb.shape[1] * sc), int(rgb.shape[0] * sc)), interpolation=cv2.INTER_AREA)

    sess = _obtener_sesion_esrgan_x2()
    if sess is not None:
        try:
            up_sr = _esrgan_tiled_x2(rgb, sess, max_seg=25.0)
            if up_sr is not None:
                return Image.fromarray(up_sr)
        except Exception as e:
            print(f"   [herramientas_lab L828] {type(e).__name__}: {str(e)[:60]}")

    dnn_sr_mod = getattr(cv2, "dnn_superres", None)
    if dnn_sr_mod is not None:
        pb_path = os.path.join(tempfile.gettempdir(), "FSRCNN_x2.pb")
        if not os.path.exists(pb_path) and _AUTO_DL_MODELS and url_publica_segura(FSRCNN_X2_PB_URL, verificar_dns=False):
            try:
                r = requests.get(FSRCNN_X2_PB_URL, timeout=20, allow_redirects=True)
                if r.status_code == 200 and len(r.content) > 10_000:
                    Path(pb_path).write_bytes(r.content)
            except Exception as e:
                print(f"   [herramientas_lab L839] {type(e).__name__}: {str(e)[:60]}")
        if os.path.exists(pb_path) and os.path.getsize(pb_path) > 10_000:
            try:
                create_fn = getattr(dnn_sr_mod, "DnnSuperResImpl_create", None)
                if callable(create_fn):
                    sr_obj: object = create_fn()
                    if isinstance(sr_obj, _DnnSuperResProto):
                        sr_obj.readModel(pb_path)
                        sr_obj.setModel("fsrcnn", 2)
                        return Image.fromarray(cv2.cvtColor(sr_obj.upsample(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)), cv2.COLOR_BGR2RGB))
            except Exception as e:
                print(f"   [herramientas_lab L850] {type(e).__name__}: {str(e)[:60]}")

    up_l = cv2.resize(rgb, (rgb.shape[1] * 2, rgb.shape[0] * 2), interpolation=cv2.INTER_LANCZOS4)
    return Image.fromarray(np.clip(cv2.addWeighted(up_l, 1.34, cv2.GaussianBlur(up_l, (0, 0), 1.3), -0.34, 0), 0, 255).astype(np.uint8))


def _estimar_profundidad_onnx_si_existe(rgb: np.ndarray) -> np.ndarray | None:
    global _DEPTH_ONNX_SESSION
    if ort is None:
        return None
    sess = _DEPTH_ONNX_SESSION
    if sess is None:
        p = _ruta_modelo_cache("depth_anything_v2_small.onnx") or _ruta_modelo_cache("dav2_small_fp16.onnx")
        if p:
            try:
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = max(1, min(4, os.cpu_count() or 2))
                sess = ort.InferenceSession(p, sess_options=opts, providers=["CPUExecutionProvider"])
                _DEPTH_ONNX_SESSION = sess
            except Exception:
                sess = None
        if sess is None and hasattr(ev, "_obtener_sesion_depth_anything"):
            sess = ev._obtener_sesion_depth_anything()
            if sess is not None:
                _DEPTH_ONNX_SESSION = sess
    if sess is None:
        return None
    try:
        get_ins, run_fn = getattr(sess, "get_inputs", None), getattr(sess, "run", None)
        if not callable(get_ins) or not callable(run_fn):
            return None
        ins_list: object = get_ins()
        if not isinstance(ins_list, list) or not ins_list:
            return None
        h, w = rgb.shape[:2]
        inp = cv2.resize(rgb, (518, 518), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
        mean, std = np.array([0.485, 0.456, 0.406], dtype=np.float32), np.array([0.229, 0.224, 0.225], dtype=np.float32)
        tensor = np.transpose((inp - mean) / std, (2, 0, 1))[None, ...].astype(np.float32)
        pred_all: object = run_fn(None, {str(getattr(ins_list[0], "name", "")): tensor})
        if not isinstance(pred_all, list) or not pred_all:
            return None
        depth = np.squeeze(np.asarray(pred_all[0])).astype(np.float32)
        depth = (depth - float(np.min(depth))) / max(1e-6, float(np.max(depth) - np.min(depth)))
        return cv2.resize(depth, (w, h), interpolation=cv2.INTER_CUBIC)
    except Exception:
        return None


def _estimar_mascara_birefnet_si_existe(rgb: np.ndarray) -> np.ndarray | None:
    global _SEG_ONNX_SESSION
    if ort is None:
        return None
    p = _ruta_modelo_cache("birefnet_lite.onnx")
    if not p:
        return None
    try:
        if _SEG_ONNX_SESSION is None:
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = max(1, min(4, os.cpu_count() or 2))
            _SEG_ONNX_SESSION = ort.InferenceSession(p, sess_options=opts, providers=["CPUExecutionProvider"])
        get_ins, run_fn = getattr(_SEG_ONNX_SESSION, "get_inputs", None), getattr(_SEG_ONNX_SESSION, "run", None)
        if not callable(get_ins) or not callable(run_fn):
            return None
        ins_list: object = get_ins()
        if not isinstance(ins_list, list) or not ins_list:
            return None
        h, w = rgb.shape[:2]
        in_info = ins_list[0]
        shape_info = getattr(in_info, "shape", ())
        sz = int(shape_info[-1]) if (isinstance(shape_info, (list, tuple)) and shape_info and isinstance(shape_info[-1], int) and shape_info[-1] in (256, 384, 512, 768, 1024)) else 512
        tensor = np.transpose(cv2.resize(rgb, (sz, sz), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0, (2, 0, 1))[None, ...].astype(np.float32)
        pred_all: object = run_fn(None, {str(getattr(in_info, "name", "")): tensor})
        if not isinstance(pred_all, list) or not pred_all:
            return None
        pred = np.squeeze(np.asarray(pred_all[0])).astype(np.float32)
        if float(pred.min()) < 0 or float(pred.max()) > 1.2:
            pred = 1.0 / (1.0 + np.exp(-np.clip(pred, -20, 20)))
        return np.clip(cv2.resize(pred, (w, h), interpolation=cv2.INTER_LINEAR), 0.0, 1.0)
    except Exception:
        return None


def _transformar_plano_rigido(img_rgb: np.ndarray, zoom: float, dx: float, dy: float) -> np.ndarray:
    h, w = img_rgb.shape[:2]
    mat = np.array([[zoom, 0.0, (1.0 - zoom) * (w * 0.5) + dx], [0.0, zoom, (1.0 - zoom) * (h * 0.5) + dy]], dtype=np.float32)
    return cv2.warpAffine(img_rgb, mat, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def renderizar_clip_foto_25d(
    foto_pil: Image.Image, out_mp4: str, dur_seg: float = 6.0, out_w: int = 920, out_h: int = 860, timeout_s: int = 75
) -> str:
    fps, total_frames = 30, max(60, int(round(dur_seg * 30)))
    src = foto_pil.convert("RGB")
    r_img = src.width / max(1, src.height)
    tw = max(out_w, int(round(out_h * r_img)))
    th = int(round(tw / max(0.1, r_img)))
    if th < out_h:
        th, tw = out_h, int(round(out_h * r_img))

    arr_base = np.array(src.resize((tw, th), Image.Resampling.LANCZOS))
    fx_n, fy_n = _calcular_foco_saliencia_25d(arr_base)
    cx0, cy0 = max(0, min(tw - out_w, int(round(fx_n * tw - out_w * 0.5)))), max(0, min(th - out_h, int(round(fy_n * th - out_h * 0.5))))
    crop_arr = arr_base[cy0 : cy0 + out_h, cx0 : cx0 + out_w]

    mask_bi = _estimar_mascara_birefnet_si_existe(crop_arr)
    if mask_bi is not None and 0.08 < float(np.mean(mask_bi > 0.5)) < 0.85:
        fg_bin = (mask_bi > 0.45).astype(np.uint8) * 255
        fg_alpha = cv2.GaussianBlur(mask_bi.astype(np.float32), (17, 17), 0)[:, :, None]
    else:
        depth = _estimar_profundidad_onnx_si_existe(crop_arr)
        if depth is None:
            depth = ev.estimar_profundidad_25d(crop_arr)
        fg_bin = cv2.morphologyEx((depth >= float(np.percentile(depth, 58))).astype(np.uint8) * 255, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
        fg_alpha = (cv2.GaussianBlur(fg_bin.astype(np.float32) / 255.0, (25, 25), 0))[:, :, None]

    hw, hh = max(64, out_w // 2), max(64, out_h // 2)
    small_mask = cv2.dilate(cv2.resize((fg_bin > 128).astype(np.uint8), (hw, hh), interpolation=cv2.INTER_NEAREST), np.ones((13, 13), np.uint8))
    bg_bokeh = cv2.GaussianBlur(cv2.resize(cv2.inpaint(cv2.resize(crop_arr, (hw, hh), interpolation=cv2.INTER_AREA), small_mask, 5, cv2.INPAINT_TELEA), (out_w, out_h), interpolation=cv2.INTER_LINEAR), (5, 5), 0)
    fg_alpha_3 = np.repeat(fg_alpha, 3, axis=2)

    proc = subprocess.Popen(
        [_bin("ffmpeg"), "-y", "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{out_w}x{out_h}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_mp4],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    stdin = proc.stdin
    if stdin is None:
        proc.kill()
        proc.wait()
        raise RuntimeError("No se pudo abrir stdin de ffmpeg en renderizar_clip_foto_25d.")

    t_inicio = time.time()
    try:
        for f_idx in range(total_frames):
            if (time.time() - t_inicio) > timeout_s:
                raise TimeoutError(f"renderizar_clip_foto_25d superó {timeout_s}s")
            prog = f_idx / max(1, total_frames - 1)
            ease = 0.5 - 0.5 * math.cos(prog * math.pi)
            bg_fr = _transformar_plano_rigido(bg_bokeh, 1.01 + 0.04 * prog, dx=-10.0 * (ease - 0.5), dy=4.0 * (ease - 0.5))
            fg_fr = _transformar_plano_rigido(crop_arr, 1.03 + 0.08 * prog, dx=16.0 * (ease - 0.5), dy=-6.0 * (ease - 0.5))
            a_fr = _transformar_plano_rigido(fg_alpha_3, 1.03 + 0.08 * prog, dx=16.0 * (ease - 0.5), dy=-6.0 * (ease - 0.5))[:, :, 0:1]
            stdin.write(np.clip(bg_fr.astype(np.float32) * (1.0 - a_fr) + fg_fr.astype(np.float32) * a_fr, 0, 255).astype(np.uint8).tobytes())
        stdin.close()
        proc.wait(timeout=max(10, timeout_s - int(time.time() - t_inicio)))
    except Exception:
        try:
            proc.kill()
        except Exception as e:
            print(f"   [herramientas_lab L997] {type(e).__name__}: {str(e)[:60]}")
        raise
    finally:
        if not stdin.closed:
            try:
                stdin.close()
            except Exception as e:
                print(f"   [herramientas_lab L1004] {type(e).__name__}: {str(e)[:60]}")
    return out_mp4


def leer_bloques_srt(path_srt: str) -> list[dict[str, object]]:
    bloques: list[dict[str, object]] = []
    if not path_srt or not os.path.exists(path_srt):
        return bloques
    for blk in re.split(r"\n\s*\n", Path(path_srt).read_text(encoding="utf-8").strip()):
        ls = [lin.strip() for lin in blk.splitlines() if lin.strip()]
        if len(ls) >= 3:
            m = re.match(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)", ls[1])
            if m is not None:
                h1, m1, s1, ms1, h2, m2, s2, ms2 = [int(x) for x in m.groups()]
                bloques.append({"start": round(h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0, 3), "end": round(h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0, 3), "text": " ".join(ls[2:])})
    return bloques


def _interpolar_palabras_srt(bloques_srt: list[dict[str, object]]) -> list[dict[str, object]]:
    palabras: list[dict[str, object]] = []
    for b in bloques_srt:
        tokens = [t for t in str(b.get("text") or "").split() if t.strip()]
        if not tokens:
            continue
        ini = float(str(b.get("start") or 0.0))
        dur = max(0.15, float(str(b.get("end") or ini + 0.5)) - ini)
        pesos = [
            max(1.0, len(re.sub(r"[^a-zA-ZáéíóúüñÁÉÍÓÚÜÑ0-9]", "", t)) * 0.75)
            + (1.6 if t.endswith((",", ";", ":")) else (2.2 if t.endswith((".", "!", "?", "»")) else 0.0))
            for t in tokens
        ]
        tot, cursor = sum(pesos) or 1.0, ini
        for t, w_p in zip(tokens, pesos, strict=True):
            d_w = dur * (w_p / tot)
            palabras.append({"start": round(cursor, 3), "end": round(cursor + d_w, 3), "text": t})
            cursor += d_w
    return palabras


def _alinear_srt_con_whisper(
    palabras_srt: list[dict[str, object]],
    whisper_words: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Conserva SIEMPRE el texto exacto del SRT/guion tomando solo los timestamps de Whisper."""
    if not palabras_srt or not whisper_words:
        return palabras_srt
    norm_r = [_norm_token(str(p.get("text") or "")) for p in palabras_srt]
    norm_w = [_norm_token(str(w.get("text") or "")) for w in whisper_words]
    tiempos: list[tuple[float, float] | None] = [None] * len(palabras_srt)

    matcher = SequenceMatcher(None, norm_r, norm_w, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("equal", "replace") and i2 > i1 and j2 > j1:
            t_ini = float(str(whisper_words[j1]["start"]))
            t_fin = float(str(whisper_words[j2 - 1]["end"]))
            seg_len = max(0.08 * (i2 - i1), t_fin - t_ini)
            pesos = [max(2, len(norm_r[k]) or 2) for k in range(i1, i2)]
            tot = float(sum(pesos)) or 1.0
            cur = t_ini
            for offset, peso in enumerate(pesos):
                d_w = seg_len * (float(peso) / tot)
                tiempos[i1 + offset] = (cur, cur + d_w)
                cur += d_w

    out: list[dict[str, object]] = []
    for base_p, par in zip(palabras_srt, tiempos, strict=True):
        if par is not None:
            out.append({"start": round(max(0.0, par[0]), 3), "end": round(max(par[0] + 0.08, par[1]), 3), "text": str(base_p["text"])})
        else:
            out.append(base_p)
    return out


def extraer_palabras_sincronizadas(
    path_mp3: str, path_srt: str, bloques_srt: list[dict[str, object]] | None = None, timeout_s: int = 45
) -> list[dict[str, object]]:
    b_srt = bloques_srt if bloques_srt is not None else leer_bloques_srt(path_srt)
    base_srt = _interpolar_palabras_srt(b_srt)
    if os.environ.get("LAB_USE_WHISPER", "0").strip() == "1" and path_mp3 and os.path.exists(path_mp3) and _tiene_modulo("faster_whisper"):
        try:
            wm_cls = getattr(importlib.import_module("faster_whisper"), "WhisperModel", None)
            if callable(wm_cls):
                t0 = time.time()
                model = wm_cls("base", device="cpu", compute_type="int8")
                tr_fn = getattr(model, "transcribe", None)
                if callable(tr_fn):
                    res_tr: object = tr_fn(path_mp3, language="es", word_timestamps=True, vad_filter=True)
                    segments: object = res_tr[0] if isinstance(res_tr, tuple) and res_tr else ()
                    out_w: list[dict[str, object]] = []
                    if isinstance(segments, Iterable):
                        for seg in segments:
                            if (time.time() - t0) > timeout_s:
                                break
                            words_raw = getattr(seg, "words", None)
                            if isinstance(words_raw, list):
                                for w in words_raw:
                                    txt = str(getattr(w, "word", "") or "").strip()
                                    if txt:
                                        ws = float(getattr(w, "start", 0.0))
                                        out_w.append({"start": round(ws, 3), "end": round(max(float(getattr(w, "end", ws + 0.08)), ws + 0.08), 3), "text": txt})
                    if len(out_w) >= 3:
                        return _alinear_srt_con_whisper(base_srt, out_w) if base_srt else out_w
        except Exception as e:
            print(f"   [herramientas_lab L1107] {type(e).__name__}: {str(e)[:60]}")
    return base_srt


def calcular_marcas_corte_inteligentes(bloques_srt: list[dict[str, object]], dur_total: float, min_cortes: int = 3, max_cortes: int = 7) -> list[float]:
    n_obj = max(min_cortes, min(max_cortes, int(round(dur_total / 4.0))))
    if n_obj <= 1:
        return []
    fronteras = [float(str(b["start"])) for b in bloques_srt if 1.6 < float(str(b.get("start") or 0.0)) < dur_total - 1.5]
    marcas: list[float] = []
    for ideal in [(dur_total * i) / float(n_obj) for i in range(1, n_obj)]:
        snap = min(fronteras, key=lambda x: abs(x - ideal)) if fronteras else ideal
        elegido = snap if (fronteras and abs(snap - ideal) <= 1.25) else ideal
        if not marcas or (elegido - marcas[-1]) >= 2.0:
            marcas.append(round(elegido, 2))
    return marcas


def _mezclar_pulso(buf: np.ndarray, t_ini: float, clip: np.ndarray, ganancia: float = 1.0, sr: int = 48000) -> None:
    i0 = max(0, int(round(t_ini * sr)))
    n = min(len(clip), len(buf) - i0) if i0 < len(buf) else 0
    if n > 0:
        buf[i0 : i0 + n] += clip[:n] * ganancia


def generar_sfx_cinematograficos_wav(
    path_wav: str,
    dur_total: float,
    marcas_whoosh: list[float] | None = None,
    golpe_inicio: bool = True,
    marcas_sello: list[float] | None = None,
) -> None:
    sr, n_samples = 48000, max(48000, int(round(dur_total * 48000)))
    buf = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(1929)
    if golpe_inicio:
        ts = np.arange(min(n_samples, int(0.42 * sr)), dtype=np.float32) / sr
        env_boom = np.maximum(0.0, np.sin(np.linspace(0.0, math.pi, len(ts), dtype=np.float32)))
        boom = (
            np.sin(2.0 * math.pi * np.cumsum(86.0 * np.exp(-ts * 5.6) + 40.0) / sr)
            * env_boom
            * np.exp(-ts * 4.8)
        )
        _mezclar_pulso(buf, 0.0, boom, ganancia=0.38, sr=sr)
    if marcas_whoosh:
        dur_w = int(0.28 * sr)
        suave = np.convolve(
            rng.standard_normal(dur_w).astype(np.float32),
            np.ones(18, dtype=np.float32) / 18.0,
            mode="same",
        )
        env_whoosh = np.maximum(
            0.0, np.sin(np.linspace(0.0, math.pi, dur_w, dtype=np.float32))
        ) ** 1.7
        whoosh = (
            suave
            - np.convolve(
                suave, np.ones(95, dtype=np.float32) / 95.0, mode="same"
            )
        ) * env_whoosh
        whoosh_peak = float(np.max(np.abs(whoosh))) or 1.0
        whoosh = whoosh / whoosh_peak
        for t_w in marcas_whoosh:
            if 0.6 <= float(t_w) <= dur_total - 0.5:
                _mezclar_pulso(
                    buf, max(0.0, float(t_w) - 0.12), whoosh, ganancia=0.22, sr=sr
                )
    if marcas_sello:
        dur_s = int(0.18 * sr)
        ts_s = np.arange(dur_s, dtype=np.float32) / sr
        sello = (
            np.sin(2.0 * math.pi * np.cumsum(165.0 * np.exp(-ts_s * 18.0) + 58.0) / sr)
            * np.exp(-ts_s * 21.0)
            + rng.standard_normal(dur_s).astype(np.float32) * np.exp(-ts_s * 65.0) * 0.25
        )
        sello_peak = float(np.max(np.abs(sello))) or 1.0
        sello = sello / sello_peak
        for t_s in marcas_sello:
            if 0.05 <= float(t_s) <= dur_total - 0.4:
                _mezclar_pulso(buf, float(t_s), sello, ganancia=0.36, sr=sr)

    buf = np.nan_to_num(buf, nan=0.0, posinf=0.88, neginf=-0.88)
    peak_tot = float(np.max(np.abs(buf)))
    if peak_tot > 0.88:
        buf = buf * (0.88 / peak_tot)
    os.makedirs(os.path.dirname(path_wav) or ".", exist_ok=True)
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(np.clip(buf * 32000.0, -32767, 32767).astype(np.int16).tobytes())


def construir_filtro_audio_sidechain_broadcast(
    idx_voz: int, idx_marcha: int | None, idx_sfx: int | None, dur_total: float, loudnorm_params: dict[str, object] | None = None
) -> str:
    cadenas = [
        f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,adelay=40|40,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,highpass=f=75,volume=1.12,asplit=2[voz_mix][voz_sc]"
    ]
    entradas = ["[voz_mix]"]
    if idx_marcha is not None:
        fade_out = max(0.5, dur_total - 1.8)
        cadenas.append(
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,afade=t=in:st=0:d=0.6,afade=t=out:st={fade_out:.2f}:d=1.8,volume=0.20[mar_raw];[mar_raw][voz_sc]sidechaincompress=threshold=0.035:ratio=3.5:attack=25:release=380[mar_duck]"
        )
        entradas.append("[mar_duck]")
    if idx_sfx is not None:
        cadenas.append(f"[{idx_sfx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.32[sfx]")
        entradas.append("[sfx]")

    if loudnorm_params and all(k in loudnorm_params for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")):
        ln = f"loudnorm=I=-14:TP=-1.5:LRA=7:measured_I={loudnorm_params['input_i']}:measured_TP={loudnorm_params['input_tp']}:measured_LRA={loudnorm_params['input_lra']}:measured_thresh={loudnorm_params['input_thresh']}:offset={loudnorm_params['target_offset']}:linear=true,alimiter=limit=0.891:attack=5:release=50:level=0"
    else:
        ln = "loudnorm=I=-14:TP=-1.5:LRA=7,alimiter=limit=0.891:attack=5:release=50:level=0"

    mix_in = "".join(entradas)
    cadenas.append(f"{mix_in}{ln}[aout]" if len(entradas) == 1 else f"{mix_in}amix=inputs={len(entradas)}:duration=longest:dropout_transition=0:normalize=0,{ln}[aout]")
    return ";".join(cadenas)


def medir_loudness_ebur128(path_audio: str, timeout_s: int = 30) -> dict[str, object]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not path_audio or not os.path.exists(path_audio) or not ffmpeg_bin:
        return {}
    try:
        p = subprocess.run([ffmpeg_bin, "-i", path_audio, "-vn", "-af", "loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json", "-f", "null", "-"], capture_output=True, text=True, timeout=timeout_s, check=False)
        m = re.search(r"(\{[\s\S]*?\"input_i\"[\s\S]*?\})", p.stderr or "")
        if m is not None:
            d: object = json.loads(m.group(1))
            return {str(k): v for k, v in d.items()} if isinstance(d, dict) else {}
    except Exception as e:
        print(f"   [herramientas_lab L1238] {type(e).__name__}: {str(e)[:60]}")
    return {}


def _medir_pass1_mix_audio(inputs_audio: list[str], af_pass1: str, dur_total: float, timeout_s: int = 45) -> dict[str, object] | None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None
    try:
        af_json = af_pass1.replace(
            "loudnorm=I=-14:TP=-1.5:LRA=7,alimiter=limit=0.891:attack=5:release=50:level=0[aout]",
            "loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json[aout]",
        ).replace("loudnorm=I=-14:TP=-1.5:LRA=7[aout]", "loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json[aout]")
        p = subprocess.run([ffmpeg_bin, "-y", *inputs_audio, "-filter_complex", af_json, "-map", "[aout]", "-t", f"{dur_total:.2f}", "-f", "null", "-"], capture_output=True, text=True, timeout=timeout_s, check=False)
        m = re.search(r"(\{[\s\S]*?\"input_i\"[\s\S]*?\})", p.stderr or "")
        if m is not None:
            d: object = json.loads(m.group(1))
            if isinstance(d, dict) and str(d.get("input_i", "")).strip() not in ("-inf", "inf", ""):
                return {str(k): v for k, v in d.items()}
    except Exception as e:
        print(f"   [herramientas_lab L1258] {type(e).__name__}: {str(e)[:60]}")
    return None


def _resolver_flags_remotion() -> list[str]:
    conc = max(1, min(4, max(1, os.cpu_count() or 2)))
    flags = [
        f"--concurrency={conc}",
        "--offthreadvideo-cache-size-in-bytes=536870912",
        "--offthreadvideo-video-threads=2",
        "--codec=h264",
        "--crf=20",
    ]
    gl_raw = os.environ.get("REMOTION_GL_BACKEND", "").strip().lower()
    if gl_raw in _GL_BACKENDS_VALIDOS:
        flags.append(f"--gl={gl_raw}")
    return flags


def renderizar_fotogramas_qa_remotion(
    remotion_dir: str, props_path: str, frames: list[int], out_dir: str, composition_id: str = "LabEditorial", timeout_s: int = 90
) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    salidas: list[str] = []
    t0, npx_bin = time.time(), _bin("npx")
    gl_raw = os.environ.get("REMOTION_GL_BACKEND", "").strip().lower()
    gl_flag = [f"--gl={gl_raw}"] if gl_raw in _GL_BACKENDS_VALIDOS else []
    for f_idx in frames[:4]:
        rem = timeout_s - (time.time() - t0)
        if rem < 12:
            break
        out_jpg = os.path.join(out_dir, f"qa_f{int(f_idx)}.jpg")
        try:
            subprocess.run(
                [npx_bin, "remotion", "still", "src/index.ts", composition_id, out_jpg, f"--frame={int(f_idx)}", f"--props={props_path}", "--image-format=jpeg", "--jpeg-quality=85", *gl_flag],
                cwd=remotion_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=max(15, int(rem)),
            )
            if os.path.exists(out_jpg):
                salidas.append(out_jpg)
        except Exception:
            break
    return salidas


def _extraer_hook_y_mito(cofradia: str, titular: str, laminas_texto: list[object], anio: int) -> tuple[str, str]:
    hook = titular[:44] if titular else cofradia[:44]
    mito = f"Lo que se repite habitualmente sobre {cofradia}"
    if laminas_texto and isinstance(laminas_texto[0], dict):
        cuerpo0 = str(laminas_texto[0].get("cuerpo") or "").strip()
        m_q = re.search(r"([A-ZÁÉÍÓÚÑ][^.!?\n]{14,52})", cuerpo0)
        if m_q is not None and len(hook) < 12:
            hook = m_q.group(1).strip()
        if any(k in cuerpo0.lower() for k in ("creía", "decía", "mito", "siempre", "según la tradición")):
            mito = cuerpo0.split(".")[0][:118]
    if anio > 1700 and str(anio) in hook:
        hook = re.sub(rf"\b{anio}\b[\s·:-]*", "", hook).strip() or titular[:40]
    return hook[:44], mito[:120]


def renderizar_con_departamento_audiovisual(
    *,
    modo_departamento: str,
    titulo: str,
    texto_fuente: str,
    cofradia: str,
    fecha_doc: str,
    fuente_doc: str,
    out_mp4: str,
    remotion_dir: str = "remotion_tv",
    qa_offline: bool = False,
    referencia: str = "",
) -> dict[str, object]:
    """Ejecuta los 7 agentes reales de `departamento_audiovisual.py` y devuelve su dossier."""
    if not _tiene_modulo("departamento_audiovisual"):
        raise RuntimeError("departamento_audiovisual.py no está disponible en el repositorio.")
    depto = importlib.import_module("departamento_audiovisual")
    fn_prod = getattr(depto, "producir_pieza_audiovisual", None)
    if not callable(fn_prod):
        raise RuntimeError("departamento_audiovisual no expone producir_pieza_audiovisual().")
    modo_eff = "auto" if modo_departamento.strip().upper() == "AUTO_DEPARTAMENTO" else modo_departamento.strip()
    dossier_raw: object = fn_prod(
        titulo=titulo,
        texto_fuente=texto_fuente or titulo,
        cofradia=cofradia,
        fecha_doc=fecha_doc,
        fuente_doc=fuente_doc,
        modo=modo_eff,
        remotion_dir=Path(remotion_dir),
        salida_mp4=Path(out_mp4),
        qa_offline=qa_offline,
        referencia=referencia,
    )
    dossier: dict[str, object] = {str(k): v for k, v in dossier_raw.items()} if isinstance(dossier_raw, dict) else {}
    brief_r = dossier.get("brief_showrunner")
    rigor_r = dossier.get("rigor_murciano")
    inv_r = dossier.get("inventario_visual")
    aud_r = dossier.get("audio")
    qa_r = dossier.get("qa")
    modo_usado = str((brief_r if isinstance(brief_r, dict) else {}).get("modo_remotion") or modo_eff)
    cof_usada = str((rigor_r if isinstance(rigor_r, dict) else {}).get("cofradia_key") or "otros")
    fotos_n = len(inv_r["fotos_reales"]) if isinstance(inv_r, dict) and isinstance(inv_r.get("fotos_reales"), list) else 0
    ilus_n = len(inv_r["ilustraciones"]) if isinstance(inv_r, dict) and isinstance(inv_r.get("ilustraciones"), list) else 0
    voz_m = str((aud_r if isinstance(aud_r, dict) else {}).get("motor_voz") or "-")
    qa_d = qa_r if isinstance(qa_r, dict) else {}
    aprob = bool(qa_d.get("aprobado", False))
    pendiente = bool(qa_d.get("pendiente_revision_humana", False))
    print(
        f"   [Depto Audiovisual] modo={modo_usado} | cof={cof_usada} | "
        f"fotos={fotos_n} ilus={ilus_n} | voz={voz_m} | "
        f"QA={aprob} ({qa_d.get('nota_1_10')}/10, vision={qa_d.get('vision_verificada')})"
    )
    if pendiente:
        print(
            "   [QA PENDIENTE REVISIÓN HUMANA Depto] "
            f"{redactar_secretos(str(qa_d.get('motivo') or ''))[:220]}"
        )
    elif not aprob:
        print(f"   [QA FAIL Depto] {redactar_secretos(str(qa_d.get('motivo') or ''))[:220]}")
    return dossier


def renderizar_con_remotion_lab(
    tmp_dir: str,
    estilo: str,
    orig_img: Image.Image | None,
    lamina_imgs: list[Image.Image],
    logo_img: Image.Image | None,
    escudo_img: Image.Image | None,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    laminas_texto: list[object],
    path_mp3: str,
    path_srt: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    citas_resaltar: list[str] | None = None,
    extraer_foto_periodico: bool = True,
    video_archivo: str | None = None,
    hook_titulo: str = "",
    mito_texto: str = "",
    cta_texto: str = "",
    anio_inicio: int | None = None,
    timeout_render_s: int = 300,
    video_clips: list[str] | None = None,
    mapa_puntos: list[dict[str, object]] | None = None,
    **kwargs: object,
) -> str:
    remotion_dir = os.path.abspath("remotion_tv")
    if not os.path.isfile(os.path.join(remotion_dir, "package.json")):
        raise RuntimeError("Falta remotion_tv/package.json en el repositorio.")

    dur_real_mp3 = _obtener_duracion_media(path_mp3, fallback=float(dur_audio or 0.0))
    dur_total = min(88.0, max(max(float(dur_audio or 0.0), dur_real_mp3) + 1.8, 12.0))
    total_frames = int(math.ceil(dur_total * 30))
    composicion_id = str(kwargs.get("composicion_id") or kwargs.get("composition_id") or "LabEditorial").strip()

    job_dir = os.path.join(remotion_dir, "public", "job_lab")
    if os.path.exists(job_dir):
        shutil.rmtree(job_dir, ignore_errors=True)
    os.makedirs(job_dir, exist_ok=True)
    props_path = os.path.join(remotion_dir, "props_lab.json")

    try:
        doc_base = orig_img or (lamina_imgs[-1] if lamina_imgs else None)
        orig_src, orig_aspect = "", 0.75
        cajas_ocr: list[dict[str, object]] = []
        foto_rest_img_src, foto_rest_vid_src = "", ""
        foto_caja_norm: dict[str, object] | None = None
        tit_raw = laminas_texto[0].get("titulo") if (laminas_texto and isinstance(laminas_texto[0], dict)) else ""
        titular = str(tit_raw or cofradia).strip()[:76]

        if video_archivo:
            va_ok = _ruta_clip_local_segura(video_archivo)
            if va_ok:
                shutil.copyfile(va_ok, os.path.join(job_dir, "video_archivo.mp4"))
                foto_rest_vid_src = "job_lab/video_archivo.mp4"

        clips_public: list[str] = []
        for idx_vc, vc_raw in enumerate((video_clips or [])[:4]):
            vc_ok = _ruta_clip_local_segura(vc_raw)
            if vc_ok:
                nom_vc = f"clip_archivo_{idx_vc}{Path(vc_ok).suffix.lower()}"
                shutil.copyfile(vc_ok, os.path.join(job_dir, nom_vc))
                clips_public.append(f"job_lab/{nom_vc}")
        if clips_public and not foto_rest_vid_src:
            foto_rest_vid_src = clips_public[0]

        if doc_base is not None:
            doc_rgb = doc_base.convert("RGB")
            orig_aspect = round(doc_rgb.width / max(1, doc_rgb.height), 4)
            doc_save = doc_rgb.copy()
            if max(doc_save.size) > 2200:
                doc_save.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
            doc_save.save(os.path.join(job_dir, "orig.jpg"), quality=90)
            orig_src = "job_lab/orig.jpg"

            citas_auto = list(citas_resaltar or [])
            for lt_item in laminas_texto:
                lt_d = lt_item if isinstance(lt_item, dict) else {}
                m = re.search(r"[«\"]([^»\"]{12,120})[»\"]", str(lt_d.get("cuerpo") or ""))
                if m is not None:
                    citas_auto.append(m.group(1))
            cajas_ocr = localizar_cajas_palabras_ocr(doc_rgb, citas_auto)

            if extraer_foto_periodico and not foto_rest_vid_src:
                fotos_ext = localizar_y_extraer_fotos_periodico(doc_rgb, cofradia=cofradia, titular=titular)
                if fotos_ext:
                    f_item = fotos_ext[0]
                    caja_raw = f_item.get("caja")
                    foto_caja_norm = caja_raw if isinstance(caja_raw, dict) else None
                    pil_ext = f_item.get("pil")
                    if isinstance(pil_ext, Image.Image):
                        foto_hd = mejorar_calidad_foto_superres(pil_ext)
                        foto_hd.save(os.path.join(job_dir, "foto_restaurada.jpg"), quality=92)
                        foto_rest_img_src = "job_lab/foto_restaurada.jpg"
                        try:
                            clip_p = os.path.join(job_dir, "foto_25d.mp4")
                            renderizar_clip_foto_25d(foto_hd, clip_p, dur_seg=6.0, timeout_s=65)
                            if os.path.exists(clip_p) and os.path.getsize(clip_p) > 10_000:
                                foto_rest_vid_src = "job_lab/foto_25d.mp4"
                        except Exception as e:
                            print(f"   [herramientas_lab L1474] {type(e).__name__}: {str(e)[:60]}")

        logo_src = ""
        if logo_img is not None:
            logo_img.save(os.path.join(job_dir, "logo.png"))
            logo_src = "job_lab/logo.png"

        escudo_src = ""
        if escudo_img is not None:
            escudo_img.save(os.path.join(job_dir, "escudo.png"))
            escudo_src = "job_lab/escudo.png"

        escenas: list[dict[str, str]] = []
        fuentes_lam = lamina_imgs[:-1] if len(lamina_imgs) > 1 else lamina_imgs
        for idx, im in enumerate(fuentes_lam[:6]):
            fn = f"esc_{idx}.jpg"
            im_s = im.convert("RGB").copy()
            if max(im_s.size) > 1800:
                im_s.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
            im_s.save(os.path.join(job_dir, fn), quality=90)
            lt_raw = laminas_texto[idx] if idx < len(laminas_texto) else {}
            lt = lt_raw if isinstance(lt_raw, dict) else {}
            mc = re.search(r"[«\"]([^»\"]{12,135})[»\"]", str(lt.get("cuerpo") or ""))
            escenas.append({"imgSrc": f"job_lab/{fn}", "titulo": str(lt.get("titulo") or cofradia).strip()[:76], "cita": f"«{mc.group(1)}»" if mc is not None else ""})

        bloques_srt = leer_bloques_srt(path_srt)
        palabras = extraer_palabras_sincronizadas(path_mp3, path_srt, bloques_srt=bloques_srt)
        marcas_corte = calcular_marcas_corte_inteligentes(bloques_srt, dur_total)
        anio = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
        hook_auto, mito_auto = _extraer_hook_y_mito(cofradia, titular, laminas_texto, anio)
        anio_ini_final = int(anio_inicio) if (anio_inicio is not None and int(anio_inicio) > 1600) else (max(1800, anio - 24) if anio > 1830 else 1910)
        paleta = obtener_paleta_cofradia(cofradia)

        props: dict[str, object] = {
            "durationInFrames": total_frames, "estilo": estilo or "prensa_macro",
            "cofradia": cofradia, "cofradiaNombre": cofradia, "periodico": periodico,
            "fechaDoc": fecha_doc, "anio": anio, "titular": titular,
            "tunicaHex": paleta.tunica_hex, "acentoHex": paleta.acento_hex, "fondoOscuroHex": paleta.fondo_oscuro_hex,
            "logoSrc": logo_src, "escudoSrc": escudo_src, "origSrc": orig_src, "origAspect": orig_aspect,
            "fotoRestauradaImgSrc": foto_rest_img_src, "fotoRestauradaVideoSrc": foto_rest_vid_src,
            "videoClips": clips_public, "fotoCajaNorm": foto_caja_norm, "cajasResaltado": cajas_ocr,
            "escenas": escenas, "subtitulos": bloques_srt, "palabras": palabras,
            "hookTitulo": hook_titulo or hook_auto, "mitoTexto": mito_texto or mito_auto,
            "ctaTexto": cta_texto or "Comenta «ARCHIVO» para el documento completo",
            "marcasCorte": marcas_corte, "anioInicio": anio_ini_final,
            "mostrarGuiaSafeZone": bool(kwargs.get("mostrar_guia_safe_zone", False)),
        }
        if mapa_puntos:
            props["mapaPuntos"] = mapa_puntos
        for k_ext, v_ext in kwargs.items():
            if k_ext not in props and k_ext not in ("composicion_id", "composition_id"):
                props[k_ext] = v_ext

        Path(props_path).write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
        raw_mp4 = os.path.join(tmp_dir, "remotion_lab_raw.mp4")
        subprocess.run(
            [_bin("npx"), "remotion", "render", "src/index.ts", composicion_id, raw_mp4, "--props=./props_lab.json", *_resolver_flags_remotion()],
            cwd=remotion_dir, check=True, timeout=timeout_render_s,
        )

        sfx_wav = os.path.join(tmp_dir, "sfx_lab.wav")
        marcas_sello: list[float] = []
        if composicion_id == "TikTokArchivoHook":
            marcas_sello = [0.06, round(max(1.2, dur_total - 2.9), 2)]
        elif composicion_id == "FacebookMemoria":
            marcas_sello = [0.22, round(max(2.0, dur_total - 4.3), 2)]
        elif composicion_id == "DocumentalYT16x9":
            marcas_sello = [0.18, round(dur_total * 0.65, 2)]
        elif estilo == "expediente_censurado":
            marcas_sello = [round(dur_total * 0.36, 2), round(dur_total * 0.36 + 0.22, 2)]
        elif estilo == "duelo_titulares":
            marcas_sello = [1.15]
        elif estilo == "comparativa_archivo":
            marcas_sello = [0.08]
        elif estilo == "curiosidades_cofradia" or composicion_id == "CuriosidadesCofrades":
            marcas_sello = [round(dur_total * 0.14, 2), round(dur_total * 0.86, 2)]

        generar_sfx_cinematograficos_wav(sfx_wav, dur_total=dur_total, marcas_whoosh=marcas_corte, golpe_inicio=True, marcas_sello=marcas_sello)

        inputs_all, inputs_audio_p1 = ["-i", raw_mp4, "-i", path_mp3], ["-i", path_mp3]
        idx_m_all = idx_m_p1 = None
        if audio_marcha and os.path.exists(audio_marcha):
            idx_m_all, idx_m_p1 = inputs_all.count("-i"), inputs_audio_p1.count("-i")
            ss_args = ["-ss", str(max(0, int(marcha_start or 0))), "-i", audio_marcha]
            inputs_all.extend(ss_args)
            inputs_audio_p1.extend(ss_args)

        idx_sfx_all = idx_sfx_p1 = None
        if os.path.exists(sfx_wav) and os.path.getsize(sfx_wav) > 2048:
            idx_sfx_all, idx_sfx_p1 = inputs_all.count("-i"), inputs_audio_p1.count("-i")
            inputs_all.extend(["-i", sfx_wav])
            inputs_audio_p1.extend(["-i", sfx_wav])

        af_p1 = construir_filtro_audio_sidechain_broadcast(0, idx_m_p1, idx_sfx_p1, dur_total, loudnorm_params=None)
        medicion = _medir_pass1_mix_audio(inputs_audio_p1, af_p1, dur_total, timeout_s=45)
        af_final = construir_filtro_audio_sidechain_broadcast(1, idx_m_all, idx_sfx_all, dur_total, loudnorm_params=medicion)

        subprocess.run(
            [_bin("ffmpeg"), "-y", *inputs_all, "-filter_complex", af_final, "-map", "0:v", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90,
        )
        return out_mp4
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
        _borrar_temporal_lab(props_path)


def renderizar_con_remotion_plataforma(
    *,
    plataforma: str | Plataforma,
    modo_o_estilo: str,
    tmp_dir: str,
    orig_img: Image.Image | None,
    lamina_imgs: list[Image.Image],
    logo_img: Image.Image | None,
    escudo_img: Image.Image | None,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    laminas_texto: list[object],
    path_mp3: str,
    path_srt: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    citas_resaltar: list[str] | None = None,
    video_clips: list[str] | None = None,
    mapa_puntos: list[dict[str, object]] | None = None,
    hook_titulo: str = "",
    pregunta_debate: str = "",
    capitulo_label: str = "",
    cta_texto: str = "",
    timeout_render_s: int = 300,
    texto_fuente: str = "",
    permitir_fallback_lab: bool = True,
) -> str:
    """Adaptador universal cross-plataforma: enruta los 11 modos + AUTO_DEPARTAMENTO con fallback seguro."""
    plat_enum = plataforma if isinstance(plataforma, Plataforma) else Plataforma(plataforma.strip().lower())
    modo_norm = modo_o_estilo.strip()

    for m_dep in MODOS_DEPARTAMENTO_AUDIOVISUAL:
        if modo_norm.lower() == m_dep.lower():
            tit_lam = ""
            if laminas_texto and isinstance(laminas_texto[0], dict):
                tit_lam = str(laminas_texto[0].get("titulo") or "")
            cuerpos = [
                str(x.get("cuerpo") or "").strip()
                for x in laminas_texto
                if isinstance(x, dict) and str(x.get("cuerpo") or "").strip()
            ]
            texto_doc = texto_fuente.strip() or "\n\n".join(cuerpos) or hook_titulo or cofradia
            try:
                renderizar_con_departamento_audiovisual(
                    modo_departamento=m_dep,
                    titulo=hook_titulo or tit_lam or cofradia,
                    texto_fuente=texto_doc,
                    cofradia=cofradia,
                    fecha_doc=fecha_doc,
                    fuente_doc=periodico,
                    out_mp4=out_mp4,
                )
                if Path(out_mp4).is_file() and Path(out_mp4).stat().st_size >= 30_000:
                    return out_mp4
                raise RuntimeError(f"Departamento Audiovisual ({m_dep}) no generó un MP4 válido.")
            except Exception as exc_dep:
                print(f"   [Fallback Departamento -> Lab] {redactar_secretos(str(exc_dep))[:180]}")
                if not (permitir_fallback_lab and path_mp3 and os.path.isfile(path_mp3)):
                    raise

    estilos_lab = set(_leer_estilos_remotion_reales())
    if plat_enum == Plataforma.YOUTUBE_LONG:
        comp_id, estilo_eff = "DocumentalYT16x9", "prensa_macro"
    elif modo_norm.lower() in estilos_lab:
        comp_id, estilo_eff = "LabEditorial", modo_norm.lower()
    elif modo_norm in ("FacebookMemoria", "TikTokArchivoHook", "DocumentalYT16x9", "CuriosidadesCofrades", "LabEditorial"):
        comp_id, estilo_eff = modo_norm, "prensa_macro"
    elif plat_enum == Plataforma.FACEBOOK:
        comp_id, estilo_eff = "FacebookMemoria", "prensa_macro"
    elif plat_enum in (Plataforma.TIKTOK, Plataforma.YOUTUBE_SHORTS):
        comp_id, estilo_eff = "TikTokArchivoHook", "prensa_macro"
    else:
        comp_id, estilo_eff = "LabEditorial", "prensa_macro"

    cta_default = CTAS_POR_PLATAFORMA.get(plat_enum, "Comenta «ARCHIVO» para el documento completo")
    try:
        return renderizar_con_remotion_lab(
            tmp_dir=tmp_dir, estilo=estilo_eff, orig_img=orig_img, lamina_imgs=lamina_imgs,
            logo_img=logo_img, escudo_img=escudo_img, cofradia=cofradia, periodico=periodico,
            fecha_doc=fecha_doc, laminas_texto=laminas_texto, path_mp3=path_mp3, path_srt=path_srt,
            dur_audio=dur_audio, audio_marcha=audio_marcha, marcha_start=marcha_start, out_mp4=out_mp4,
            citas_resaltar=citas_resaltar, video_clips=video_clips, mapa_puntos=mapa_puntos,
            hook_titulo=hook_titulo, cta_texto=cta_texto or cta_default,
            timeout_render_s=timeout_render_s, composicion_id=comp_id,
            preguntaDebate=pregunta_debate or "¿Lo recordabas tú o te hablaron de ello en casa?",
            capituloLabel=capitulo_label or f"ARCHIVO DOCUMENTAL · {periodico.upper()}",
        )
    except Exception as exc:
        print(f"   [Remotion {plat_enum.value}/{comp_id}] {redactar_secretos(str(exc))[:180]}")
        raise
