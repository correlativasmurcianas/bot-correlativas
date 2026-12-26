from __future__ import annotations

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

import cv2
import numpy as np
import requests
from PIL import Image

import estudio_vivo as ev
import ia_comite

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

_SR_ONNX_SESSION = None
_DEPTH_ONNX_SESSION = None
_SEG_ONNX_SESSION = None
_PADDLE_OCR_ENGINE = None

_STOPWORDS_ES = {
    "para", "como", "pero", "sobre", "entre", "desde", "hasta", "todos", "todas",
    "este", "esta", "estos", "estas", "esos", "esas", "unos", "unas", "otro", "otra",
    "otros", "otras", "muy", "mas", "sin", "con", "por", "los", "las", "del", "que",
    "una", "uno", "sus", "les", "nos", "cuando", "donde", "habia", "habian", "fueron",
    "fuera", "sido", "tiene", "tienen", "hacer", "hizo", "solo", "también", "tambien",
    "puede", "pueden", "dijo", "dice", "bajo", "cada", "cual", "cuyo", "todo", "toda",
    "mismo", "misma", "antes", "despues", "después", "ahora", "aqui", "aquí", "años",
    "anos", "dias", "días", "tras", "hacia", "ante", "segun", "según", "contra",
}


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


def _ruta_modelo_cache(nombre_archivo: str) -> str:
    for d in (_MODELS_DIR, tempfile.gettempdir()):
        p = os.path.join(d, nombre_archivo)
        if os.path.exists(p) and os.path.getsize(p) > 500_000:
            return p
    return ""


def _leer_estilos_remotion_reales(remotion_dir: str = "remotion_tv") -> list[str]:
    tsx = os.path.join(remotion_dir, "src", "LabEditorial.tsx")
    if not os.path.isfile(tsx):
        return ["prensa_macro", "cronica_3d", "comparativa_archivo", "dossier_citas"]
    try:
        with open(tsx, "r", encoding="utf-8") as fh:
            src = fh.read()
        m = re.search(r"export\s+type\s+EstiloLabEditorial\s*=([\s\S]*?);", src)
        if m:
            estilos = re.findall(r"'([a-z0-9_]+)'", m.group(1))
            if estilos:
                return estilos
    except Exception:
        pass
    return [
        "prensa_macro",
        "cronica_3d",
        "comparativa_archivo",
        "dossier_citas",
        "expediente_censurado",
        "duelo_titulares",
        "cronologia_acelerada",
    ]


def obtener_capacidades_reales_lab() -> dict:
    """Inventario VERÍDICO de binarios, librerías y modelos disponibles en este entorno."""
    plugins_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modos_lab_plugins")
    plugins = sorted(
        f"modos_lab_plugins/{fn}"
        for fn in os.listdir(plugins_dir)
        if fn.endswith(".py") and fn != "__init__.py"
    ) if os.path.isdir(plugins_dir) else []

    return {
        "motor_video": "Remotion v4 + FFmpeg EBU R128 2-Pass + Sidechain + SFX procedurales",
        "estilos_remotion_reales": _leer_estilos_remotion_reales(),
        "ocr": {
            "tesseract": bool(pytesseract is not None and shutil.which("tesseract")),
            "paddleocr": _tiene_modulo("paddleocr"),
        },
        "alineacion_palabras": {
            "whisperx": _tiene_modulo("whisperx"),
            "faster_whisper": _tiene_modulo("faster_whisper"),
            "fallback_silabico_srt": True,
        },
        "vision_25d_onnx": {
            "onnxruntime": ort is not None,
            "real_esrgan_x2": bool(_ruta_modelo_cache("real_esrgan_x2.onnx")),
            "depth_anything_v2": bool(_ruta_modelo_cache("depth_anything_v2_small.onnx")),
            "birefnet_lite": bool(_ruta_modelo_cache("birefnet_lite.onnx")),
            "lama_inpaint": bool(_ruta_modelo_cache("lama_fp32.onnx")),
        },
        "binarios": {
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "ffprobe": bool(shutil.which("ffprobe")),
            "node": bool(shutil.which("node")),
            "npx": bool(shutil.which("npx")),
            "yt_dlp": bool(shutil.which("yt-dlp")),
        },
        "plugins_activos": plugins,
        "cpu_count": max(1, os.cpu_count() or 2),
    }


def _obtener_duracion_media(path_media: str, fallback: float = 0.0) -> float:
    if not path_media or not os.path.exists(path_media) or not shutil.which("ffprobe"):
        return fallback
    try:
        p = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                path_media,
            ],
            capture_output=True, text=True, timeout=15,
        )
        val = float((p.stdout or "").strip())
        return val if val > 0.1 else fallback
    except Exception:
        return fallback


def calcular_dhash_frame(img_arr: np.ndarray, hash_size: int = 8) -> int:
    """Hash perceptual rápido (64 bits) para detectar modos/vídeos clonados."""
    if img_arr is None or img_arr.size == 0:
        return 0
    gray = cv2.cvtColor(img_arr, cv2.COLOR_BGR2GRAY) if img_arr.ndim == 3 else img_arr
    small = cv2.resize(gray, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    diff = small[:, 1:] > small[:, :-1]
    val = 0
    for bit in diff.flatten():
        val = (val << 1) | int(bool(bit))
    return val


def similitud_dhash(h1: int, h2: int, bits: int = 64) -> float:
    """Devuelve similitud en [0.0, 1.0] (1.0 = idénticos)."""
    if not h1 and not h2:
        return 1.0
    dist = (int(h1) ^ int(h2)).bit_count()
    return round(1.0 - (dist / float(max(1, bits))), 4)


def generar_proxy_analisis_mp4(
    mp4_bytes: bytes,
    out_path: str = "",
    width: int = 360,
    height: int = 640,
    fps: int = 10,
    timeout_s: int = 45,
) -> bytes:
    """
    Genera un proxy ligero 360x640 @ 10fps (audio mono 16kHz) para auditoría IA.
    Reduce ~80-85% el peso de subida a Gemini Files API y evita timeouts PROCESSING.
    """
    if not mp4_bytes or not shutil.which("ffmpeg"):
        return mp4_bytes
    with tempfile.NamedTemporaryFile(suffix="_in.mp4", delete=False) as tf_in:
        tf_in.write(mp4_bytes)
        p_in = tf_in.name
    p_out = out_path or (p_in.replace("_in.mp4", "_proxy.mp4"))
    try:
        cmd = [
            "ffmpeg", "-y", "-i", p_in,
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps={fps}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "31", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ac", "1", "-ar", "16000", "-b:a", "48k",
            "-movflags", "+faststart",
            p_out,
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout_s)
        if os.path.exists(p_out) and os.path.getsize(p_out) > 10_000:
            with open(p_out, "rb") as fh:
                datos = fh.read()
            # Solo devolver proxy si realmente pesa menos
            return datos if len(datos) < len(mp4_bytes) else mp4_bytes
    except Exception:
        pass
    finally:
        if os.path.exists(p_in):
            try:
                os.remove(p_in)
            except Exception:
                pass
        if not out_path and os.path.exists(p_out):
            try:
                os.remove(p_out)
            except Exception:
                pass
    return mp4_bytes


def detector_zonas_texto_y_titular(img_rgb: np.ndarray) -> dict:
    """Detecta el titular superior y bloques de texto impreso en un documento histórico."""
    h, w = img_rgb.shape[:2]
    try:
        gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
        inv = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 12
        )
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(12, w // 42), max(4, h // 160)))
        dil = cv2.dilate(inv, kernel, iterations=2)
        cnts, _ = cv2.findContours(dil, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        cajas = []
        area_min = (w * h) * 0.0025
        for c in cnts:
            x, y, bw, bh = cv2.boundingRect(c)
            if bw * bh < area_min or bw < w * 0.14 or bh < 14:
                continue
            if y < int(h * 0.03) or y > int(h * 0.94):
                continue
            roi = gray[y:y + bh, x:x + bw]
            tinta = float(np.mean(roi < 140))
            if 0.03 < tinta < 0.65:
                cajas.append((y, x, y + bh, x + bw, bw * bh))

        cajas.sort(key=lambda b: (b[0], -b[4]))
        titular = cajas[0][:4] if cajas else (int(h * 0.08), int(w * 0.10), int(h * 0.22), int(w * 0.90))
        cuerpo = [b[:4] for b in sorted(cajas[1:], key=lambda z: -z[4])[:3]]
        if not cuerpo:
            cuerpo = [
                (int(h * 0.25), int(w * 0.12), int(h * 0.42), int(w * 0.88)),
                (int(h * 0.45), int(w * 0.12), int(h * 0.62), int(w * 0.88)),
                (int(h * 0.65), int(w * 0.12), int(h * 0.82), int(w * 0.88)),
            ]
        return {"titular": titular, "parrafos": sorted(cuerpo, key=lambda b: b[0])}
    except Exception:
        return {
            "titular": (int(h * 0.08), int(w * 0.10), int(h * 0.22), int(w * 0.90)),
            "parrafos": [
                (int(h * 0.25), int(w * 0.12), int(h * 0.42), int(w * 0.88)),
                (int(h * 0.45), int(w * 0.12), int(h * 0.62), int(w * 0.88)),
                (int(h * 0.65), int(w * 0.12), int(h * 0.82), int(w * 0.88)),
            ],
        }


def _deskew_texto_ocr(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    """Endereza páginas escaneadas ligeramente torcidas (0.3°-8°) y devuelve matriz inversa."""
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
        M = cv2.getRotationMatrix2D((w * 0.5, h * 0.5), angle, 1.0)
        rot = cv2.warpAffine(gray, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        return rot, cv2.invertAffineTransform(M)
    except Exception:
        return gray, None


def _proyectar_caja_inversa(
    x: int, y: int, bw: int, bh: int, M_inv: np.ndarray | None, w: int, h: int
) -> tuple[int, int, int, int]:
    if M_inv is None:
        return x, y, x + bw, y + bh
    pts = np.array([[[x, y], [x + bw, y], [x + bw, y + bh], [x, y + bh]]], dtype=np.float32)
    orig = cv2.transform(pts, M_inv)[0]
    x1 = max(0, min(w, int(np.min(orig[:, 0]))))
    y1 = max(0, min(h, int(np.min(orig[:, 1]))))
    x2 = max(x1 + 1, min(w, int(np.max(orig[:, 0]))))
    y2 = max(y1 + 1, min(h, int(np.max(orig[:, 1]))))
    return x1, y1, x2, y2


def _tokens_objetivo_limpios(citas_objetivo: list[str] | None) -> set[str]:
    tokens = set()
    for c in (citas_objetivo or []):
        for tok in re.findall(r"[a-z0-9]{4,}", _norm_ocr(c)):
            if tok not in _STOPWORDS_ES:
                tokens.add(tok)
    return tokens


def _token_coincide_estricto(norm_t: str, tokens_obj: set[str]) -> bool:
    """Coincidencia sin falsos positivos: exacta o raíz común >= 5 caracteres."""
    if len(norm_t) < 4 or norm_t in _STOPWORDS_ES:
        return False
    if norm_t in tokens_obj:
        return True
    for tok in tokens_obj:
        if len(tok) >= 5 and len(norm_t) >= 5:
            if tok.startswith(norm_t[:5]) or norm_t.startswith(tok[:5]):
                return True
    return False


def _localizar_cajas_paddleocr(rgb: np.ndarray, tokens_obj: set[str]) -> list[dict]:
    """Hook automático a PaddleOCR si está instalado (mejor lectura en periódicos históricos)."""
    global _PADDLE_OCR_ENGINE
    if not _tiene_modulo("paddleocr"):
        return []
    try:
        if _PADDLE_OCR_ENGINE is None:
            from paddleocr import PaddleOCR
            _PADDLE_OCR_ENGINE = PaddleOCR(use_angle_cls=True, lang="es", show_log=False)
        h, w = rgb.shape[:2]
        res = _PADDLE_OCR_ENGINE.ocr(rgb, cls=True)
        if not res or not res[0]:
            return []
        cands = []
        for item in res[0]:
            if not item or len(item) < 2:
                continue
            pts, (txt, conf) = item[0], item[1]
            if float(conf or 0) < 0.50:
                continue
            palabras = [re.sub(r"[^a-z0-9]", "", _norm_ocr(t)) for t in str(txt).split()]
            hits = sum(1 for p in palabras if _token_coincide_estricto(p, tokens_obj)) if tokens_obj else 1
            if tokens_obj and hits == 0:
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            cands.append({
                "ymin": max(0, min(1000, int((min(ys) / h) * 1000))),
                "xmin": max(0, min(1000, int((min(xs) / w) * 1000))),
                "ymax": max(0, min(1000, int((max(ys) / h) * 1000))),
                "xmax": max(0, min(1000, int((max(xs) / w) * 1000))),
                "texto": str(txt).strip()[:100],
                "hits": hits,
            })
        cands.sort(key=lambda c: (-c["hits"], c["ymin"]))
        return [{k: v for k, v in c.items() if k != "hits"} for c in cands[:4]]
    except Exception:
        return []


def localizar_cajas_palabras_ocr(
    img_pil: Image.Image, citas_objetivo: list[str] | None = None
) -> list[dict]:
    """Localiza coordenadas exactas (0..1000) con PaddleOCR -> Tesseract deskew -> bloques OpenCV."""
    rgb = np.array(img_pil.convert("RGB"))
    h, w = rgb.shape[:2]
    tokens_obj = _tokens_objetivo_limpios(citas_objetivo)

    # 1. PaddleOCR automático si está instalado
    p_cands = _localizar_cajas_paddleocr(rgb, tokens_obj)
    if p_cands:
        return p_cands

    # 2. Tesseract con enderezado y matching estricto sin falsos positivos
    if pytesseract is not None and shutil.which("tesseract"):
        try:
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            # Limitar escala OCR para evitar timeouts en escaneos de 6000px
            scale = 1.0
            if max(h, w) > 2200:
                scale = 2200.0 / max(h, w)
                gray_in = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
            else:
                gray_in = gray
            gray_ocr, M_inv = _deskew_texto_ocr(gray_in)
            gh, gw = gray_ocr.shape[:2]
            lang = "spa"
            try:
                if "spa" not in pytesseract.get_languages(config=""):
                    lang = "eng"
            except Exception:
                lang = "eng"
            data = pytesseract.image_to_data(
                gray_ocr, lang=lang, output_type=pytesseract.Output.DICT, timeout=22
            )
            lineas_all: dict = {}
            n_items = len(data.get("text") or [])
            for i in range(n_items):
                txt = str(data["text"][i] or "").strip()
                if len(txt) < 2:
                    continue
                conf_raw = str(data["conf"][i])
                conf = int(float(conf_raw)) if conf_raw.lstrip("-").isdigit() else 0
                if conf < 30:
                    continue
                norm_t = re.sub(r"[^a-z0-9]", "", _norm_ocr(txt))
                es_hit = bool(tokens_obj and _token_coincide_estricto(norm_t, tokens_obj))
                key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
                x, y, bw, bh = int(data["left"][i]), int(data["top"][i]), int(data["width"][i]), int(data["height"][i])
                x1, y1, x2, y2 = _proyectar_caja_inversa(x, y, bw, bh, M_inv, gw, gh)
                # Devolver al espacio de imagen original
                if scale != 1.0:
                    x1, y1 = int(x1 / scale), int(y1 / scale)
                    x2, y2 = int(x2 / scale), int(y2 / scale)
                ent = lineas_all.setdefault(
                    key, {"xmin": x1, "ymin": y1, "xmax": x2, "ymax": y2, "palabras": [], "hits": 0}
                )
                ent["xmin"] = min(ent["xmin"], x1)
                ent["ymin"] = min(ent["ymin"], y1)
                ent["xmax"] = max(ent["xmax"], x2)
                ent["ymax"] = max(ent["ymax"], y2)
                ent["palabras"].append(txt)
                if es_hit:
                    ent["hits"] += 1

            cands = [
                v for v in lineas_all.values()
                if (v["xmax"] - v["xmin"]) > 36 and (v["ymax"] - v["ymin"]) > 10 and len(v["palabras"]) >= 2
            ]
            if tokens_obj:
                con_hit = [v for v in cands if v["hits"] > 0]
                if con_hit:
                    cands = con_hit
            cands.sort(key=lambda v: (-v["hits"], -len(v["palabras"]), v["ymin"]))
            if cands:
                return [
                    {
                        "ymin": max(0, min(1000, int((c["ymin"] / h) * 1000))),
                        "xmin": max(0, min(1000, int((c["xmin"] / w) * 1000))),
                        "ymax": max(0, min(1000, int((c["ymax"] / h) * 1000))),
                        "xmax": max(0, min(1000, int((c["xmax"] / w) * 1000))),
                        "texto": " ".join(c["palabras"])[:95],
                    }
                    for c in cands[:4]
                ]
        except Exception:
            pass

    zonas = detector_zonas_texto_y_titular(rgb)
    out = []
    for b in ([zonas["titular"]] + zonas["parrafos"])[:4]:
        y1, x1, y2, x2 = b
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
    gx = cv2.Sobel(blur, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    med = cv2.GaussianBlur(mag, (21, 21), 0)
    mask = ((med > np.percentile(med, 62)) & (gray < 238)).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(14, w // 40), max(14, h // 40)))
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    cands = []
    for c in cnts:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw < w * 0.14 or bh < h * 0.09:
            continue
        if bw > w * 0.94 and bh > h * 0.90:
            continue
        roi = gray[y:y + bh, x:x + bw]
        pct_blanco = float(np.mean(roi > 215))
        pct_medio = float(np.mean((roi >= 40) & (roi <= 198)))
        if pct_blanco < 0.42 and pct_medio > 0.38:
            cands.append([
                max(0, int((y / h) * 1000)),
                max(0, int((x / w) * 1000)),
                min(1000, int(((y + bh) / h) * 1000)),
                min(1000, int(((x + bw) / w) * 1000)),
            ])
    cands.sort(key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
    return cands[:4]


def localizar_y_extraer_fotos_periodico(
    orig_pil: Image.Image, cofradia: str = "", titular: str = ""
) -> list[dict]:
    """
    Pre-filtro OpenCV (20ms, 0 tokens) + verificación visual vía ia_comite
    (sin bypass de claves ni timeouts de 132s en páginas de puro texto).
    """
    rgb = np.array(orig_pil.convert("RGB"))
    h, w = rgb.shape[:2]
    cands_cv = _candidatos_fotos_opencv(rgb)
    if not cands_cv:
        return []

    cajas_norm: list[list[int]] = []
    thumb = orig_pil.convert("RGB").copy()
    thumb.thumbnail((1150, 1150), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    thumb.save(buf, format="JPEG", quality=80)
    prompt_f = (
        f"Página de periódico histórico. ¿Hay alguna FOTOGRAFÍA o GRABADO IMPRESO vinculado a "
        f"'{cofradia}' / '{titular}'?\n"
        "Ignora texto, anuncios y fotos ajenas.\n"
        "SOLO JSON: {\"fotos\": []} o {\"fotos\": [{\"caja\": [ymin, xmin, ymax, xmax]}]} (0-1000)."
    )
    d = ia_comite.analizar_documento_multimotor(
        buf.getvalue(),
        "image/jpeg",
        prompt_f,
        max_seg=38,
        max_tokens=500,
        tarea="extraer",
        nivel_razonamiento="MINIMAL",
        claves_requeridas=("fotos",),
    )
    if isinstance(d, dict) and isinstance(d.get("fotos"), list):
        for it in d["fotos"][:2]:
            c = it.get("caja") if isinstance(it, dict) else None
            if isinstance(c, list) and len(c) == 4:
                try:
                    y1, x1, y2, x2 = [max(0, min(1000, int(v))) for v in c]
                    if y2 > y1 + 70 and x2 > x1 + 70:
                        cajas_norm.append([y1, x1, y2, x2])
                except Exception:
                    pass
    elif d is None:
        # Solo si no hay API visual disponible, usar mejor candidato OpenCV
        cajas_norm = cands_cv[:1]

    fotos_out = []
    for y1, x1, y2, x2 in cajas_norm:
        py1, px1 = int((y1 / 1000.0) * h), int((x1 / 1000.0) * w)
        py2, px2 = int((y2 / 1000.0) * h), int((x2 / 1000.0) * w)
        if (px2 - px1) >= 85 and (py2 - py1) >= 85:
            fotos_out.append({
                "pil": orig_pil.convert("RGB").crop((px1, py1, px2, py2)),
                "caja": {"ymin": y1, "xmin": x1, "ymax": y2, "xmax": x2},
            })
    return fotos_out


def destramar_halftone_fft(img_pil: Image.Image) -> Image.Image:
    rgb = np.array(img_pil.convert("RGB"))
    if max(rgb.shape[:2]) > 960:
        sc = 960.0 / max(rgb.shape[:2])
        rgb = cv2.resize(rgb, (int(rgb.shape[1] * sc), int(rgb.shape[0] * sc)), interpolation=cv2.INTER_AREA)

    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)

    h, w = l_ch.shape
    f = np.fft.fft2(l_ch.astype(np.float32))
    fshift = np.fft.fftshift(f)
    mag = np.log1p(np.abs(fshift))

    cy, cx = h // 2, w // 2
    yy, xx = np.ogrid[:h, :w]
    dist = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)
    r_preservar = max(14.0, min(h, w) * 0.14)

    zona_alta = mag.copy()
    zona_alta[dist <= r_preservar] = 0.0
    if float(np.max(zona_alta)) > 0:
        base_vals = zona_alta[dist > r_preservar]
        umbral = float(np.mean(base_vals) + 2.6 * np.std(base_vals))
        picos = ((zona_alta > umbral) & (dist > r_preservar)).astype(np.uint8)
        picos = cv2.dilate(picos, np.ones((5, 5), np.uint8), iterations=1)
        fshift[picos > 0] *= 0.16

    l_clean = np.real(np.fft.ifft2(np.fft.ifftshift(fshift)))
    l_clean = np.clip(l_clean, 0, 255).astype(np.uint8)
    l_clean = cv2.bilateralFilter(l_clean, d=5, sigmaColor=20, sigmaSpace=20)

    clahe = cv2.createCLAHE(clipLimit=1.7, tileGridSize=(8, 8))
    l_eq = clahe.apply(l_clean)
    l_final = cv2.addWeighted(l_clean, 0.58, l_eq, 0.42, 0)

    merged = cv2.cvtColor(cv2.merge([l_final, a_ch, b_ch]), cv2.COLOR_LAB2RGB)
    return Image.fromarray(merged)


def _obtener_sesion_esrgan_x2():
    global _SR_ONNX_SESSION
    if _SR_ONNX_SESSION is not None:
        return _SR_ONNX_SESSION
    if ort is None:
        return None
    cache_p = _ruta_modelo_cache("real_esrgan_x2.onnx")
    if not cache_p and _AUTO_DL_MODELS:
        dest = os.path.join(tempfile.gettempdir(), "real_esrgan_x2.onnx")
        try:
            r = requests.get(REALESRGAN_X2_ONNX_URL, timeout=60, allow_redirects=True)
            if r.status_code == 200 and len(r.content) > 10_000_000:
                with open(dest, "wb") as fw:
                    fw.write(r.content)
                cache_p = dest
        except Exception:
            pass
    if not cache_p:
        return None
    try:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, min(4, os.cpu_count() or 2))
        _SR_ONNX_SESSION = ort.InferenceSession(cache_p, sess_options=opts, providers=["CPUExecutionProvider"])
        return _SR_ONNX_SESSION
    except Exception:
        return None


def _esrgan_tiled_x2(rgb: np.ndarray, sess, max_seg: float = 25.0) -> np.ndarray | None:
    t0 = time.time()
    h, w = rgb.shape[:2]
    in_name = sess.get_inputs()[0].name
    tile, pad = 256, 16
    out = np.zeros((h * 2, w * 2, 3), dtype=np.uint8)
    for y0 in range(0, h, tile):
        for x0 in range(0, w, tile):
            if (time.time() - t0) > max_seg:
                return None
            y1, x1 = min(h, y0 + tile), min(w, x0 + tile)
            py0, px0 = max(0, y0 - pad), max(0, x0 - pad)
            py1, px1 = min(h, y1 + pad), min(w, x1 + pad)
            patch = rgb[py0:py1, px0:px1].astype(np.float32) / 255.0
            inp = np.transpose(patch, (2, 0, 1))[None, ...].astype(np.float32)
            pred = sess.run(None, {in_name: inp})[0][0]
            pred_rgb = np.clip(np.transpose(pred, (1, 2, 0)) * 255.0, 0, 255).astype(np.uint8)
            oy0, ox0 = (y0 - py0) * 2, (x0 - px0) * 2
            out[y0 * 2:y1 * 2, x0 * 2:x1 * 2] = pred_rgb[oy0:oy0 + (y1 - y0) * 2, ox0:ox0 + (x1 - x0) * 2]
    return out


def mejorar_calidad_foto_superres(img_pil: Image.Image) -> Image.Image:
    limpia = destramar_halftone_fft(img_pil)
    rgb = np.array(limpia)
    if max(rgb.shape[:2]) > 820:
        scale_down = 820.0 / max(rgb.shape[:2])
        rgb = cv2.resize(rgb, (int(rgb.shape[1] * scale_down), int(rgb.shape[0] * scale_down)), interpolation=cv2.INTER_AREA)

    sess = _obtener_sesion_esrgan_x2()
    if sess is not None:
        try:
            up_sr = _esrgan_tiled_x2(rgb, sess, max_seg=25.0)
            if up_sr is not None:
                return Image.fromarray(up_sr)
        except Exception:
            pass

    if hasattr(cv2, "dnn_superres"):
        pb_path = os.path.join(tempfile.gettempdir(), "FSRCNN_x2.pb")
        if not os.path.exists(pb_path) and _AUTO_DL_MODELS:
            try:
                r = requests.get(FSRCNN_X2_PB_URL, timeout=20, allow_redirects=True)
                if r.status_code == 200 and len(r.content) > 10_000:
                    with open(pb_path, "wb") as fb:
                        fb.write(r.content)
            except Exception:
                pass
        if os.path.exists(pb_path) and os.path.getsize(pb_path) > 10_000:
            try:
                sr = cv2.dnn_superres.DnnSuperResImpl_create()
                sr.readModel(pb_path)
                sr.setModel("fsrcnn", 2)
                up = sr.upsample(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
                return Image.fromarray(cv2.cvtColor(up, cv2.COLOR_BGR2RGB))
            except Exception:
                pass

    up_l = cv2.resize(rgb, (rgb.shape[1] * 2, rgb.shape[0] * 2), interpolation=cv2.INTER_LANCZOS4)
    gauss = cv2.GaussianBlur(up_l, (0, 0), 1.3)
    nit = cv2.addWeighted(up_l, 1.34, gauss, -0.34, 0)
    return Image.fromarray(np.clip(nit, 0, 255).astype(np.uint8))


def _estimar_profundidad_onnx_si_existe(rgb: np.ndarray) -> np.ndarray | None:
    """Usa depth_anything_v2_small.onnx si está preinstalado en caché (100% CPU)."""
    global _DEPTH_ONNX_SESSION
    if ort is None:
        return None
    p = _ruta_modelo_cache("depth_anything_v2_small.onnx")
    if not p:
        return None
    try:
        if _DEPTH_ONNX_SESSION is None:
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = max(1, min(4, os.cpu_count() or 2))
            _DEPTH_ONNX_SESSION = ort.InferenceSession(p, sess_options=opts, providers=["CPUExecutionProvider"])
        h, w = rgb.shape[:2]
        inp = cv2.resize(rgb, (518, 518), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
        tensor = np.transpose((inp - mean) / std, (2, 0, 1))[None, ...].astype(np.float32)
        in_name = _DEPTH_ONNX_SESSION.get_inputs()[0].name
        pred = _DEPTH_ONNX_SESSION.run(None, {in_name: tensor})[0]
        depth = np.squeeze(pred).astype(np.float32)
        depth = (depth - float(np.min(depth))) / max(1e-6, float(np.max(depth) - np.min(depth)))
        return cv2.resize(depth, (w, h), interpolation=cv2.INTER_CUBIC)
    except Exception:
        return None


def _estimar_mascara_birefnet_si_existe(rgb: np.ndarray) -> np.ndarray | None:
    """Usa birefnet_lite.onnx para recorte fino del sujeto si está cacheado en disco."""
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
        h, w = rgb.shape[:2]
        in_info = _SEG_ONNX_SESSION.get_inputs()[0]
        sz = 512
        if isinstance(in_info.shape[-1], int) and in_info.shape[-1] in (256, 384, 512, 768, 1024):
            sz = in_info.shape[-1]
        inp = cv2.resize(rgb, (sz, sz), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
        tensor = np.transpose(inp, (2, 0, 1))[None, ...].astype(np.float32)
        pred = np.squeeze(_SEG_ONNX_SESSION.run(None, {in_info.name: tensor})[0]).astype(np.float32)
        if pred.min() < 0 or pred.max() > 1.2:
            pred = 1.0 / (1.0 + np.exp(-np.clip(pred, -20, 20)))
        return np.clip(cv2.resize(pred, (w, h), interpolation=cv2.INTER_LINEAR), 0.0, 1.0)
    except Exception:
        return None


def _transformar_plano_rigido(img_rgb: np.ndarray, zoom: float, dx: float, dy: float) -> np.ndarray:
    h, w = img_rgb.shape[:2]
    M = np.array(
        [[zoom, 0.0, (1.0 - zoom) * (w * 0.5) + dx], [0.0, zoom, (1.0 - zoom) * (h * 0.5) + dy]],
        dtype=np.float32,
    )
    return cv2.warpAffine(img_rgb, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def renderizar_clip_foto_25d(
    foto_pil: Image.Image,
    out_mp4: str,
    dur_seg: float = 6.0,
    out_w: int = 920,
    out_h: int = 860,
    timeout_s: int = 75,
) -> str:
    """Render 2.5D rápido (inpaint a mitad de escala 4x más rápido + timeout estricto FFmpeg)."""
    fps = 30
    total_frames = max(60, int(round(dur_seg * fps)))
    src = foto_pil.convert("RGB")
    r_img = src.width / max(1, src.height)
    tw = max(out_w, int(round(out_h * r_img)))
    th = int(round(tw / max(0.1, r_img)))
    if th < out_h:
        th = out_h
        tw = int(round(th * r_img))

    arr_base = np.array(src.resize((tw, th), Image.Resampling.LANCZOS))
    cx0, cy0 = (tw - out_w) // 2, (th - out_h) // 2
    crop_arr = arr_base[cy0:cy0 + out_h, cx0:cx0 + out_w]

    # Auto-upgrade silencioso: BiRefNet-lite -> Depth Anything V2 -> estudio_vivo
    mask_bi = _estimar_mascara_birefnet_si_existe(crop_arr)
    if mask_bi is not None and 0.08 < float(np.mean(mask_bi > 0.5)) < 0.85:
        fg_bin = (mask_bi > 0.45).astype(np.uint8) * 255
        fg_alpha = cv2.GaussianBlur(mask_bi.astype(np.float32), (17, 17), 0)[:, :, None]
    else:
        depth = _estimar_profundidad_onnx_si_existe(crop_arr)
        if depth is None:
            depth = ev.estimar_profundidad_25d(crop_arr)
        umbral_fg = float(np.percentile(depth, 58))
        fg_bin = (depth >= umbral_fg).astype(np.uint8) * 255
        fg_bin = cv2.morphologyEx(fg_bin, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
        fg_alpha = (cv2.GaussianBlur(fg_bin.astype(np.float32) / 255.0, (25, 25), 0))[:, :, None]

    # Inpaint a media escala -> ~4x más rápido en CPU con bokeh prácticamente idéntico
    hw, hh = max(64, out_w // 2), max(64, out_h // 2)
    small_arr = cv2.resize(crop_arr, (hw, hh), interpolation=cv2.INTER_AREA)
    small_mask = cv2.dilate(cv2.resize((fg_bin > 128).astype(np.uint8), (hw, hh), interpolation=cv2.INTER_NEAREST), np.ones((13, 13), np.uint8))
    bg_small = cv2.inpaint(small_arr, small_mask, 5, cv2.INPAINT_TELEA)
    bg_clean = cv2.resize(bg_small, (out_w, out_h), interpolation=cv2.INTER_LINEAR)
    bg_bokeh = cv2.GaussianBlur(bg_clean, (5, 5), 0)
    fg_alpha_3 = np.repeat(fg_alpha, 3, axis=2)

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y",
            "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{out_w}x{out_h}", "-r", str(fps), "-i", "-",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_mp4,
        ],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    t_inicio = time.time()
    try:
        for f_idx in range(total_frames):
            if (time.time() - t_inicio) > timeout_s:
                raise TimeoutError(f"renderizar_clip_foto_25d superó {timeout_s}s")
            prog = f_idx / max(1, total_frames - 1)
            ease = 0.5 - 0.5 * math.cos(prog * math.pi)
            bg_fr = _transformar_plano_rigido(bg_bokeh, 1.01 + 0.04 * prog, dx=-10.0 * (ease - 0.5), dy=4.0 * (ease - 0.5))
            fg_fr = _transformar_plano_rigido(crop_arr, 1.03 + 0.08 * prog, dx=16.0 * (ease - 0.5), dy=-6.0 * (ease - 0.5))
            alpha_fr = _transformar_plano_rigido(fg_alpha_3, 1.03 + 0.08 * prog, dx=16.0 * (ease - 0.5), dy=-6.0 * (ease - 0.5))[:, :, 0:1]

            comp = bg_fr.astype(np.float32) * (1.0 - alpha_fr) + fg_fr.astype(np.float32) * alpha_fr
            # Arranca nítido (sin blur en frame 0!)
            if proc.stdin:
                proc.stdin.write(np.clip(comp, 0, 255).astype(np.uint8).tobytes())
        if proc.stdin:
            proc.stdin.close()
        proc.wait(timeout=max(10, timeout_s - int(time.time() - t_inicio)))
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise
    finally:
        if proc.stdin and not proc.stdin.closed:
            try:
                proc.stdin.close()
            except Exception:
                pass
    return out_mp4


def leer_bloques_srt(path_srt: str) -> list[dict]:
    bloques = []
    if not path_srt or not os.path.exists(path_srt):
        return bloques
    with open(path_srt, "r", encoding="utf-8") as f_srt:
        raw_srt = f_srt.read().strip()
    for blk in re.split(r"\n\s*\n", raw_srt):
        ls = [l.strip() for l in blk.splitlines() if l.strip()]
        if len(ls) < 3:
            continue
        m = re.match(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)", ls[1])
        if m:
            h1, m1, s1, ms1, h2, m2, s2, ms2 = [int(x) for x in m.groups()]
            bloques.append({
                "start": round(h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0, 3),
                "end": round(h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0, 3),
                "text": " ".join(ls[2:]),
            })
    return bloques


def _interpolar_palabras_srt(bloques_srt: list[dict]) -> list[dict]:
    """Reparte tiempos de cada subtítulo según peso silábico/puntuación (0ms CPU, siempre activo)."""
    palabras: list[dict] = []
    for b in (bloques_srt or []):
        tokens = [t for t in str(b.get("text") or "").split() if t.strip()]
        if not tokens:
            continue
        ini = float(b.get("start") or 0.0)
        fin = max(ini + 0.15, float(b.get("end") or ini + 0.5))
        dur = fin - ini
        pesos = []
        for t in tokens:
            p = max(1.0, len(re.sub(r"[^a-zA-ZáéíóúüñÁÉÍÓÚÜÑ0-9]", "", t)) * 0.75)
            if t.endswith((",", ";", ":")):
                p += 1.6
            elif t.endswith((".", "!", "?", "»")):
                p += 2.2
            pesos.append(p)
        tot = sum(pesos) or 1.0
        cursor = ini
        for t, w_p in zip(tokens, pesos):
            d_w = dur * (w_p / tot)
            palabras.append({
                "start": round(cursor, 3),
                "end": round(cursor + d_w, 3),
                "text": t,
            })
            cursor += d_w
    return palabras


def extraer_palabras_sincronizadas(
    path_mp3: str,
    path_srt: str,
    bloques_srt: list[dict] | None = None,
    timeout_s: int = 45,
) -> list[dict]:
    """
    Alineación palabra a palabra para subtítulos cinéticos:
    1) Si faster_whisper está instalado y activado (LAB_USE_WHISPER=1), usa tiempos acústicos reales.
    2) Respaldo ultrarrápido ponderado desde SRT.
    """
    usar_whisper = os.environ.get("LAB_USE_WHISPER", "0").strip() == "1"
    if usar_whisper and path_mp3 and os.path.exists(path_mp3) and _tiene_modulo("faster_whisper"):
        try:
            from faster_whisper import WhisperModel

            t0 = time.time()
            model = WhisperModel("base", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(path_mp3, language="es", word_timestamps=True, vad_filter=True)
            out_w = []
            for seg in segments:
                if (time.time() - t0) > timeout_s:
                    break
                for w in (seg.words or []):
                    txt = str(getattr(w, "word", "") or "").strip()
                    if txt:
                        out_w.append({
                            "start": round(float(w.start), 3),
                            "end": round(max(float(w.end), float(w.start) + 0.08), 3),
                            "text": txt,
                        })
            if len(out_w) >= 3:
                return out_w
        except Exception:
            pass

    bloques = bloques_srt if bloques_srt is not None else leer_bloques_srt(path_srt)
    return _interpolar_palabras_srt(bloques)


def calcular_marcas_corte_inteligentes(
    bloques_srt: list[dict], dur_total: float, min_cortes: int = 3, max_cortes: int = 7
) -> list[float]:
    """Calcula tiempos de corte alineados a pausas naturales (ritmo ~3.0-4.5s por plano)."""
    n_objetivo = max(min_cortes, min(max_cortes, int(round(dur_total / 4.0))))
    if n_objetivo <= 1:
        return []
    ideales = [(dur_total * i) / float(n_objetivo) for i in range(1, n_objetivo)]
    fronteras = [float(b["start"]) for b in (bloques_srt or []) if 1.6 < float(b.get("start") or 0.0) < dur_total - 1.5]
    marcas: list[float] = []
    for ideal in ideales:
        snap = min(fronteras, key=lambda x: abs(x - ideal)) if fronteras else ideal
        elegido = snap if (fronteras and abs(snap - ideal) <= 1.25) else ideal
        if not marcas or (elegido - marcas[-1]) >= 2.0:
            marcas.append(round(elegido, 2))
    return marcas


def _mezclar_pulso(buf: np.ndarray, t_ini: float, clip: np.ndarray, ganancia: float = 1.0, sr: int = 48000):
    i0 = max(0, int(round(t_ini * sr)))
    if i0 >= len(buf):
        return
    n = min(len(clip), len(buf) - i0)
    if n > 0:
        buf[i0:i0 + n] += clip[:n] * ganancia


def generar_sfx_cinematograficos_wav(
    path_wav: str,
    dur_total: float,
    marcas_whoosh: list[float] | None = None,
    golpe_inicio: bool = True,
    marcas_sello: list[float] | None = None,
):
    """Sintetizador SFX broadcast ligero (0 dependencias externas): golpe, paper-whoosh y sello."""
    sr = 48000
    n_samples = max(sr, int(round(dur_total * sr)))
    buf = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(1929)

    if golpe_inicio:
        dur_b = int(0.42 * sr)
        ts = np.arange(min(n_samples, dur_b), dtype=np.float32) / sr
        freq = 86.0 * np.exp(-ts * 5.6) + 40.0
        env = np.sin(np.linspace(0.0, math.pi, len(ts), dtype=np.float32)) * np.exp(-ts * 4.8)
        boom = np.sin(2.0 * math.pi * np.cumsum(freq) / sr) * env
        _mezclar_pulso(buf, 0.0, boom, ganancia=0.38, sr=sr)

    # Paper-whoosh suave en cada cambio de plano/beat
    if marcas_whoosh:
        dur_w = int(0.28 * sr)
        ruido_base = rng.standard_normal(dur_w).astype(np.float32)
        # Paso-banda simple por media móvil + diferencia (textura de folio)
        k_smooth = np.ones(18, dtype=np.float32) / 18.0
        suave = np.convolve(ruido_base, k_smooth, mode="same")
        k_low = np.ones(95, dtype=np.float32) / 95.0
        banda = suave - np.convolve(suave, k_low, mode="same")
        env_w = np.sin(np.linspace(0.0, math.pi, dur_w, dtype=np.float32)) ** 1.7
        whoosh = banda * env_w
        peak_w = float(np.max(np.abs(whoosh))) or 1.0
        whoosh = whoosh / peak_w
        for t_w in marcas_whoosh:
            if 0.6 <= float(t_w) <= dur_total - 0.5:
                _mezclar_pulso(buf, max(0.0, float(t_w) - 0.12), whoosh, ganancia=0.22, sr=sr)

    # Golpe seco de sello notarial (desclasificación / VS)
    if marcas_sello:
        dur_s = int(0.18 * sr)
        ts_s = np.arange(dur_s, dtype=np.float32) / sr
        golpe_f = 165.0 * np.exp(-ts_s * 18.0) + 58.0
        env_s = np.exp(-ts_s * 21.0)
        thud = np.sin(2.0 * math.pi * np.cumsum(golpe_f) / sr) * env_s
        click = rng.standard_normal(dur_s).astype(np.float32) * np.exp(-ts_s * 65.0) * 0.25
        sello = thud + click
        peak_s = float(np.max(np.abs(sello))) or 1.0
        sello = sello / peak_s
        for t_s in marcas_sello:
            if 0.3 <= float(t_s) <= dur_total - 0.4:
                _mezclar_pulso(buf, float(t_s), sello, ganancia=0.36, sr=sr)

    peak_tot = float(np.max(np.abs(buf)))
    if peak_tot > 0.88:
        buf = buf * (0.88 / peak_tot)

    os.makedirs(os.path.dirname(path_wav) or ".", exist_ok=True)
    pcm = np.clip(buf * 32000.0, -32767, 32767).astype(np.int16)
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def construir_filtro_audio_sidechain_broadcast(
    idx_voz: int,
    idx_marcha: int | None,
    idx_sfx: int | None,
    dur_total: float,
    loudnorm_params: dict | None = None,
) -> str:
    """Sidechain limpio con arranque de voz casi instantáneo (40ms, cero retraso muerto)."""
    cadenas = [
        f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"adelay=40|40,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,"
        f"highpass=f=75,volume=1.12,asplit=2[voz_mix][voz_sc]"
    ]
    entradas = ["[voz_mix]"]

    if idx_marcha is not None:
        fade_out = max(0.5, dur_total - 1.8)
        cadenas.append(
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.6,afade=t=out:st={fade_out:.2f}:d=1.8,volume=0.20[mar_raw];"
            f"[mar_raw][voz_sc]sidechaincompress=threshold=0.035:ratio=3.5:attack=25:release=380[mar_duck]"
        )
        entradas.append("[mar_duck]")

    if idx_sfx is not None:
        cadenas.append(
            f"[{idx_sfx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.32[sfx]"
        )
        entradas.append("[sfx]")

    if loudnorm_params and all(k in loudnorm_params for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")):
        ln = (
            f"loudnorm=I=-14:TP=-1.5:LRA=7:"
            f"measured_I={loudnorm_params['input_i']}:"
            f"measured_TP={loudnorm_params['input_tp']}:"
            f"measured_LRA={loudnorm_params['input_lra']}:"
            f"measured_thresh={loudnorm_params['input_thresh']}:"
            f"offset={loudnorm_params['target_offset']}:linear=true"
        )
    else:
        ln = "loudnorm=I=-14:TP=-1.5:LRA=7"

    mix_in = "".join(entradas)
    if len(entradas) == 1:
        cadenas.append(f"{mix_in}{ln}[aout]")
    else:
        cadenas.append(
            f"{mix_in}amix=inputs={len(entradas)}:duration=longest:dropout_transition=0:normalize=0,{ln}[aout]"
        )
    return ";".join(cadenas)


def medir_loudness_ebur128(path_audio: str, timeout_s: int = 30) -> dict:
    """Mide loudness real EBU R128 (I, TP, LRA) con FFmpeg loudnorm JSON."""
    if not path_audio or not os.path.exists(path_audio) or not shutil.which("ffmpeg"):
        return {}
    try:
        p = subprocess.run(
            [
                "ffmpeg", "-i", path_audio, "-vn",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json",
                "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=timeout_s,
        )
        m = re.search(r"(\{[\s\S]*?\"input_i\"[\s\S]*?\})", p.stderr or "")
        if m:
            return json.loads(m.group(1))
    except Exception:
        pass
    return {}


def _medir_pass1_mix_audio(inputs_audio: list[str], af_pass1: str, dur_total: float, timeout_s: int = 45) -> dict | None:
    try:
        af_json = af_pass1.replace(
            "loudnorm=I=-14:TP=-1.5:LRA=7[aout]",
            "loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json[aout]",
        )
        p = subprocess.run(
            ["ffmpeg", "-y", *inputs_audio, "-filter_complex", af_json, "-map", "[aout]", "-t", f"{dur_total:.2f}", "-f", "null", "-"],
            capture_output=True, text=True, timeout=timeout_s,
        )
        m = re.search(r"(\{[\s\S]*?\"input_i\"[\s\S]*?\})", p.stderr or "")
        if m:
            d = json.loads(m.group(1))
            if str(d.get("input_i", "")).strip() not in ("-inf", "inf", ""):
                return d
    except Exception:
        pass
    return None


def _resolver_flags_remotion() -> list[str]:
    cpus = max(1, os.cpu_count() or 2)
    conc = max(1, min(4, cpus))
    # Cap de 512MB evita OOM en runners gratuitos de GitHub Actions
    return [
        f"--concurrency={conc}",
        "--offthreadvideo-cache-size-in-bytes=536870912",
        "--offthreadvideo-video-threads=2",
        "--codec=h264",
        "--crf=20",
    ]


def renderizar_fotogramas_qa_remotion(
    remotion_dir: str,
    props_path: str,
    frames: list[int],
    out_dir: str,
    composition_id: str = "LabEditorial",
    timeout_s: int = 90,
) -> list[str]:
    """Renderiza stills QA ultrarrápidos (npx remotion still) para validar safe zones y anti-clon."""
    os.makedirs(out_dir, exist_ok=True)
    salidas = []
    t0 = time.time()
    for f_idx in frames[:4]:
        rem = timeout_s - (time.time() - t0)
        if rem < 12:
            break
        out_jpg = os.path.join(out_dir, f"qa_f{int(f_idx)}.jpg")
        try:
            subprocess.run(
                [
                    "npx", "remotion", "still", "src/index.ts", composition_id, out_jpg,
                    f"--frame={int(f_idx)}",
                    f"--props={props_path}",
                    "--image-format=jpeg",
                    "--jpeg-quality=85",
                ],
                cwd=remotion_dir,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=max(15, int(rem)),
            )
            if os.path.exists(out_jpg):
                salidas.append(out_jpg)
        except Exception:
            break
    return salidas


def _extraer_hook_y_mito(cofradia: str, titular: str, laminas_texto: list, anio: int) -> tuple[str, str]:
    hook = titular[:44] if titular else cofradia[:44]
    mito = f"Lo que se repite habitualmente sobre {cofradia}"
    if laminas_texto and isinstance(laminas_texto[0], dict):
        cuerpo0 = str(laminas_texto[0].get("cuerpo") or "").strip()
        m_q = re.search(r"([A-ZÁÉÍÓÚÑ][^.!?\n]{14,52})", cuerpo0)
        if m_q and len(hook) < 12:
            hook = m_q.group(1).strip()
        if any(k in cuerpo0.lower() for k in ("creía", "decía", "mito", "siempre", "según la tradición")):
            mito = cuerpo0.split(".")[0][:118]
    if anio > 1700 and str(anio) in hook:
        hook = re.sub(rf"\b{anio}\b[\s·:-]*", "", hook).strip() or titular[:40]
    return hook[:44], mito[:120]


def renderizar_con_remotion_lab(
    tmp_dir: str,
    estilo: str,
    orig_img: Image.Image | None,
    lamina_imgs: list,
    logo_img: Image.Image | None,
    escudo_img: Image.Image | None,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    laminas_texto: list,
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
    timeout_render_s: int = 300,
    **kwargs,
):
    """
    Motor unificado Remotion Lab v2:
    - Acepta video_archivo y **kwargs (compatibilidad total con hemeroteca_lupa_viva.py y plugins futuros).
    - SFX reales sincronizados a cortes y sellos.
    - Mastering EBU R128 de 2 pasadas real (-14 LUFS, -1.5 dBTP).
    - Timeouts estrictos en Remotion y FFmpeg.
    """
    remotion_dir = os.path.abspath("remotion_tv")
    if not os.path.isfile(os.path.join(remotion_dir, "package.json")):
        raise RuntimeError("Falta remotion_tv/package.json en el repositorio.")

    dur_real_mp3 = _obtener_duracion_media(path_mp3, fallback=float(dur_audio or 0.0))
    dur_base = max(float(dur_audio or 0.0), dur_real_mp3)
    dur_total = min(88.0, max(dur_base + 1.8, 12.0))
    total_frames = int(math.ceil(dur_total * 30))

    job_dir = os.path.join(remotion_dir, "public", "job_lab")
    if os.path.exists(job_dir):
        shutil.rmtree(job_dir, ignore_errors=True)
    os.makedirs(job_dir, exist_ok=True)
    props_path = os.path.join(remotion_dir, "props_lab.json")

    try:
        doc_base = orig_img or (lamina_imgs[-1] if lamina_imgs else None)
        orig_src = ""
        orig_aspect = 0.75
        cajas_ocr: list[dict] = []
        foto_rest_img_src = ""
        foto_rest_vid_src = ""
        foto_caja_norm = None
        titular = str((laminas_texto[0] if laminas_texto else {}).get("titulo") or cofradia).strip()[:76]

        if video_archivo and os.path.isfile(video_archivo) and os.path.getsize(video_archivo) > 10_000:
            dst_va = os.path.join(job_dir, "video_archivo.mp4")
            shutil.copyfile(video_archivo, dst_va)
            foto_rest_vid_src = "job_lab/video_archivo.mp4"

        if doc_base is not None:
            doc_rgb = doc_base.convert("RGB")
            orig_aspect = round(doc_rgb.width / max(1, doc_rgb.height), 4)
            # Redimensionar escaneos gigantes (>2200px) acelera Chromium sin perder nitidez en 1080p
            if max(doc_rgb.size) > 2200:
                doc_save = doc_rgb.copy()
                doc_save.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
                doc_save.save(os.path.join(job_dir, "orig.jpg"), quality=90)
            else:
                doc_rgb.save(os.path.join(job_dir, "orig.jpg"), quality=90)
            orig_src = "job_lab/orig.jpg"

            citas_auto = list(citas_resaltar or [])
            for lt in (laminas_texto or []):
                m = re.search(r"[«\"]([^»\"]{12,120})[»\"]", str((lt or {}).get("cuerpo") or ""))
                if m:
                    citas_auto.append(m.group(1))
            cajas_ocr = localizar_cajas_palabras_ocr(doc_rgb, citas_auto)

            if extraer_foto_periodico and not foto_rest_vid_src:
                fotos_ext = localizar_y_extraer_fotos_periodico(doc_rgb, cofradia=cofradia, titular=titular)
                if fotos_ext:
                    f_item = fotos_ext[0]
                    foto_caja_norm = f_item["caja"]
                    foto_hd = mejorar_calidad_foto_superres(f_item["pil"])
                    foto_hd.save(os.path.join(job_dir, "foto_restaurada.jpg"), quality=92)
                    foto_rest_img_src = "job_lab/foto_restaurada.jpg"
                    try:
                        clip_p = os.path.join(job_dir, "foto_25d.mp4")
                        renderizar_clip_foto_25d(foto_hd, clip_p, dur_seg=6.0, timeout_s=65)
                        if os.path.exists(clip_p) and os.path.getsize(clip_p) > 10_000:
                            foto_rest_vid_src = "job_lab/foto_25d.mp4"
                    except Exception:
                        pass

        logo_src = ""
        if logo_img is not None:
            logo_img.save(os.path.join(job_dir, "logo.png"))
            logo_src = "job_lab/logo.png"

        escudo_src = ""
        if escudo_img is not None:
            escudo_img.save(os.path.join(job_dir, "escudo.png"))
            escudo_src = "job_lab/escudo.png"

        escenas = []
        fuentes_lam = lamina_imgs[:-1] if len(lamina_imgs) > 1 else lamina_imgs
        for idx, im in enumerate((fuentes_lam or [])[:6]):
            fn = f"esc_{idx}.jpg"
            im_s = im.convert("RGB")
            if max(im_s.size) > 1800:
                im_s = im_s.copy()
                im_s.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
            im_s.save(os.path.join(job_dir, fn), quality=90)
            lt = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            mc = re.search(r"[«\"]([^»\"]{12,135})[»\"]", str(lt.get("cuerpo") or ""))
            escenas.append({
                "imgSrc": f"job_lab/{fn}",
                "titulo": str(lt.get("titulo") or cofradia).strip()[:76],
                "cita": f"«{mc.group(1)}»" if mc else "",
            })

        bloques_srt = leer_bloques_srt(path_srt)
        palabras = extraer_palabras_sincronizadas(path_mp3, path_srt, bloques_srt=bloques_srt)
        marcas_corte = calcular_marcas_corte_inteligentes(bloques_srt, dur_total)
        anio = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
        hook_auto, mito_auto = _extraer_hook_y_mito(cofradia, titular, laminas_texto, anio)

        props = {
            "durationInFrames": total_frames,
            "estilo": estilo or "prensa_macro",
            "cofradia": cofradia,
            "periodico": periodico,
            "fechaDoc": fecha_doc,
            "anio": anio,
            "titular": titular,
            "logoSrc": logo_src,
            "escudoSrc": escudo_src,
            "origSrc": orig_src,
            "origAspect": orig_aspect,
            "fotoRestauradaImgSrc": foto_rest_img_src,
            "fotoRestauradaVideoSrc": foto_rest_vid_src,
            "fotoCajaNorm": foto_caja_norm,
            "cajasResaltado": cajas_ocr,
            "escenas": escenas,
            "subtitulos": bloques_srt,
            "palabras": palabras,
            "hookTitulo": hook_titulo or hook_auto,
            "mitoTexto": mito_texto or mito_auto,
            "ctaTexto": cta_texto or "Comenta «ARCHIVO» para el documento completo",
            "marcasCorte": marcas_corte,
            "anioInicio": max(1800, anio - 28) if anio > 1830 else 1910,
            "mostrarGuiaSafeZone": bool(kwargs.get("mostrar_guia_safe_zone", False)),
        }
        with open(props_path, "w", encoding="utf-8") as fp:
            json.dump(props, fp, ensure_ascii=False)

        raw_mp4 = os.path.join(tmp_dir, "remotion_lab_raw.mp4")
        cmd_remotion = [
            "npx", "remotion", "render", "src/index.ts", "LabEditorial", raw_mp4,
            "--props=./props_lab.json",
            *_resolver_flags_remotion(),
        ]
        subprocess.run(cmd_remotion, cwd=remotion_dir, check=True, timeout=timeout_render_s)

        # Generar SFX reales sincronizados a los cortes y revelaciones
        sfx_wav = os.path.join(tmp_dir, "sfx_lab.wav")
        marcas_sello = []
        if estilo == "expediente_censurado":
            marcas_sello = [round(dur_total * 0.36, 2), round(dur_total * 0.36 + 0.22, 2)]
        elif estilo == "duelo_titulares":
            marcas_sello = [1.15]
        elif estilo == "comparativa_archivo":
            marcas_sello = [0.08]
        generar_sfx_cinematograficos_wav(
            sfx_wav,
            dur_total=dur_total,
            marcas_whoosh=marcas_corte,
            golpe_inicio=True,
            marcas_sello=marcas_sello,
        )

        # Pass 1 & 2 EBU R128 broadcast real (-14 LUFS, -1.5 dBTP)
        inputs_all = ["-i", raw_mp4, "-i", path_mp3]
        inputs_audio_p1 = ["-i", path_mp3]
        idx_m_all = idx_m_p1 = None
        if audio_marcha and os.path.exists(audio_marcha):
            idx_m_all = inputs_all.count("-i")
            idx_m_p1 = inputs_audio_p1.count("-i")
            inputs_all.extend(["-ss", str(max(0, int(marcha_start or 0))), "-i", audio_marcha])
            inputs_audio_p1.extend(["-ss", str(max(0, int(marcha_start or 0))), "-i", audio_marcha])

        idx_sfx_all = idx_sfx_p1 = None
        if os.path.exists(sfx_wav) and os.path.getsize(sfx_wav) > 2048:
            idx_sfx_all = inputs_all.count("-i")
            idx_sfx_p1 = inputs_audio_p1.count("-i")
            inputs_all.extend(["-i", sfx_wav])
            inputs_audio_p1.extend(["-i", sfx_wav])

        af_p1 = construir_filtro_audio_sidechain_broadcast(0, idx_m_p1, idx_sfx_p1, dur_total, loudnorm_params=None)
        medicion = _medir_pass1_mix_audio(inputs_audio_p1, af_p1, dur_total, timeout_s=45)
        af_final = construir_filtro_audio_sidechain_broadcast(1, idx_m_all, idx_sfx_all, dur_total, loudnorm_params=medicion)

        subprocess.run(
            [
                "ffmpeg", "-y", *inputs_all,
                "-filter_complex", af_final,
                "-map", "0:v", "-map", "[aout]",
                "-t", f"{dur_total:.2f}", "-r", "30",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                "-movflags", "+faststart", out_mp4,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=90,
        )
        return out_mp4
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
        if os.path.exists(props_path):
            try:
                os.remove(props_path)
            except Exception:
                pass