import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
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

try:
    from google import genai
    from google.genai import types
except Exception:
    genai = None
    types = None

REALESRGAN_X2_ONNX_URL = "https://huggingface.co/SceneWorks/real-esrgan-onnx/resolve/main/real_esrgan_x2.onnx"
FSRCNN_X2_PB_URL = "https://github.com/Saafke/FSRCNN_Tensorflow/raw/master/models/FSRCNN_x2.pb"

_SR_ONNX_SESSION = None


def _norm_ocr(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or ""))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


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
    """Endereza páginas escaneadas ligeramente torcidas (0.3°–8°) y devuelve la matriz inversa."""
    try:
        h, w = gray.shape[:2]
        _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        # np.where devuelve (y, x) -> invertir a (x, y) para cv2.minAreaRect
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


def _proyectar_caja_inversa(x: int, y: int, bw: int, bh: int, M_inv: np.ndarray | None, w: int, h: int) -> tuple[int, int, int, int]:
    if M_inv is None:
        return x, y, x + bw, y + bh
    pts = np.array([[[x, y], [x + bw, y], [x + bw, y + bh], [x, y + bh]]], dtype=np.float32)
    orig = cv2.transform(pts, M_inv)[0]
    x1 = max(0, min(w, int(np.min(orig[:, 0]))))
    y1 = max(0, min(h, int(np.min(orig[:, 1]))))
    x2 = max(x1 + 1, min(w, int(np.max(orig[:, 0]))))
    y2 = max(y1 + 1, min(h, int(np.max(orig[:, 1]))))
    return x1, y1, x2, y2

def localizar_cajas_palabras_ocr(img_pil: Image.Image, citas_objetivo: list[str] | None = None) -> list[dict]:
    """Localiza coordenadas exactas (0..1000) de palabras clave mediante Tesseract OCR o bloques OpenCV."""
    rgb = np.array(img_pil.convert("RGB"))
    h, w = rgb.shape[:2]
    tokens_obj = set()
    for c in (citas_objetivo or []):
        for tok in re.findall(r"[a-z0-9]{4,}", _norm_ocr(c)):
            tokens_obj.add(tok)

    if pytesseract is not None and shutil.which("tesseract"):
        try:
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            gray_ocr, M_inv = _deskew_texto_ocr(gray)
            lang = "spa"
            try:
                if "spa" not in pytesseract.get_languages(config=""):
                    lang = "eng"
            except Exception:
                lang = "eng"
            data = pytesseract.image_to_data(gray_ocr, lang=lang, output_type=pytesseract.Output.DICT)
            lineas_hits = {}
            n_items = len(data.get("text") or [])
            for i in range(n_items):
                txt = str(data["text"][i] or "").strip()
                if len(txt) < 3:
                    continue
                conf = int(float(data["conf"][i])) if str(data["conf"][i]).lstrip("-").isdigit() else 0
                if conf < 25:
                    continue
                norm_t = re.sub(r"[^a-z0-9]", "", _norm_ocr(txt))
                es_hit = bool(tokens_obj and any(tok in norm_t or norm_t in tok for tok in tokens_obj if len(norm_t) >= 4))
                if not es_hit and tokens_obj:
                    continue
                key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
                x, y, bw, bh = int(data["left"][i]), int(data["top"][i]), int(data["width"][i]), int(data["height"][i])
                x1, y1, x2, y2 = _proyectar_caja_inversa(x, y, bw, bh, M_inv, w, h)
                ent = lineas_hits.setdefault(key, {"xmin": x1, "ymin": y1, "xmax": x2, "ymax": y2, "palabras": [], "hits": 0})
                ent["xmin"] = min(ent["xmin"], x1)
                ent["ymin"] = min(ent["ymin"], y1)
                ent["xmax"] = max(ent["xmax"], x2)
                ent["ymax"] = max(ent["ymax"], y2)
                ent["palabras"].append(txt)
                if es_hit:
                    ent["hits"] += 1

            cands = [v for v in lineas_hits.values() if (v["xmax"] - v["xmin"]) > 28 and (v["ymax"] - v["ymin"]) > 10]
            cands.sort(key=lambda v: (-v["hits"], v["ymin"]))
            if cands:
                return [
                    {
                        "ymin": max(0, min(1000, int((c["ymin"] / h) * 1000))),
                        "xmin": max(0, min(1000, int((c["xmin"] / w) * 1000))),
                        "ymax": max(0, min(1000, int((c["ymax"] / h) * 1000))),
                        "xmax": max(0, min(1000, int((c["xmax"] / w) * 1000))),
                        "texto": " ".join(c["palabras"])[:80],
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
        if bw < w * 0.14 or bh < h * 0.08:
            continue
        if bw > w * 0.94 and bh > h * 0.90:
            continue
        roi = gray[y:y + bh, x:x + bw]
        pct_blanco = float(np.mean(roi > 215))
        pct_medio = float(np.mean((roi >= 45) & (roi <= 195)))
        if pct_blanco < 0.45 and pct_medio > 0.35:
            cands.append([
                max(0, int((y / h) * 1000)),
                max(0, int((x / w) * 1000)),
                min(1000, int(((y + bh) / h) * 1000)),
                min(1000, int(((x + bw) / w) * 1000)),
            ])
    cands.sort(key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
    return cands[:4]


def localizar_y_extraer_fotos_periodico(orig_pil: Image.Image, cofradia: str = "", titular: str = "") -> list[dict]:
    rgb = np.array(orig_pil.convert("RGB"))
    h, w = rgb.shape[:2]
    cajas_norm = []

    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    if genai is not None and types is not None and gem_keys:
        thumb = orig_pil.convert("RGB").copy()
        thumb.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        thumb.save(buf, format="JPEG", quality=84)
        prompt_f = (
            f"Analiza esta página de periódico/documento histórico.\n"
            f"¿Contiene alguna FOTOGRAFÍA o GRABADO IMPRESO real vinculado a '{cofradia}' / '{titular}'?\n"
            "REGLAS: NO incluyas bloques de texto, anuncios comerciales ni fotografías ajenas de otra noticia.\n"
            "Si NO hay fotografía vinculada, responde exactamente: {\"fotos\": []}.\n"
            "Si SÍ hay, devuelve coordenadas 0-1000 recortando limpio sin márgenes blancos ni pie de foto:\n"
            "{\"fotos\": [{\"caja\": [ymin, xmin, ymax, xmax]}]}"
        )
        for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)[:3]:
            exito_v = False
            for k in gem_keys[:2]:
                try:
                    client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=22_000))
                    resp = client.models.generate_content(
                        model=mod,
                        contents=[types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg"), prompt_f],
                        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0),
                    )
                    d = json.loads((resp.text or "{}").strip())
                    if isinstance(d, dict) and isinstance(d.get("fotos"), list):
                        for it in d["fotos"][:2]:
                            c = it.get("caja") if isinstance(it, dict) else None
                            if isinstance(c, list) and len(c) == 4:
                                y1, x1, y2, x2 = [max(0, min(1000, int(v))) for v in c]
                                if y2 > y1 + 60 and x2 > x1 + 60:
                                    cajas_norm.append([y1, x1, y2, x2])
                        exito_v = True
                        break
                except Exception:
                    pass
            if exito_v:
                break

    if not cajas_norm:
        cajas_norm = _candidatos_fotos_opencv(rgb)[:1]

    fotos_out = []
    for y1, x1, y2, x2 in cajas_norm:
        py1, px1 = int((y1 / 1000.0) * h), int((x1 / 1000.0) * w)
        py2, px2 = int((y2 / 1000.0) * h), int((x2 / 1000.0) * w)
        if (px2 - px1) >= 80 and (py2 - py1) >= 80:
            fotos_out.append({
                "pil": orig_pil.convert("RGB").crop((px1, py1, px2, py2)),
                "caja": {"ymin": y1, "xmin": x1, "ymax": y2, "xmax": x2},
            })
    return fotos_out


def destramar_halftone_fft(img_pil: Image.Image) -> Image.Image:
    rgb = np.array(img_pil.convert("RGB"))
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)

    h, w = l_ch.shape
    f = np.fft.fft2(l_ch.astype(np.float32))
    fshift = np.fft.fftshift(f)
    mag = np.log1p(np.abs(fshift))

    cy, cx = h // 2, w // 2
    yy, xx = np.ogrid[:h, :w]
    dist = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)
    r_preservar = max(12.0, min(h, w) * 0.10)

    zona_alta = mag.copy()
    zona_alta[dist <= r_preservar] = 0.0
    if float(np.max(zona_alta)) > 0:
        umbral = float(np.mean(zona_alta[dist > r_preservar]) + 2.3 * np.std(zona_alta[dist > r_preservar]))
        picos = ((zona_alta > umbral) & (dist > r_preservar)).astype(np.uint8)
        picos = cv2.dilate(picos, np.ones((7, 7), np.uint8), iterations=1)
        fshift[picos > 0] *= 0.08

    l_clean = np.real(np.fft.ifft2(np.fft.ifftshift(fshift)))
    l_clean = np.clip(l_clean, 0, 255).astype(np.uint8)
    l_clean = cv2.bilateralFilter(l_clean, d=5, sigmaColor=24, sigmaSpace=24)

    clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
    l_eq = clahe.apply(l_clean)
    l_final = cv2.addWeighted(l_clean, 0.55, l_eq, 0.45, 0)

    merged = cv2.cvtColor(cv2.merge([l_final, a_ch, b_ch]), cv2.COLOR_LAB2RGB)
    return Image.fromarray(merged)


def _obtener_sesion_esrgan_x2():
    global _SR_ONNX_SESSION
    if _SR_ONNX_SESSION is not None:
        return _SR_ONNX_SESSION
    if ort is None:
        return None
    opt_p = "/opt/models_cache/real_esrgan_x2.onnx"
    cache_p = opt_p if (os.path.exists(opt_p) and os.path.getsize(opt_p) > 10_000_000) else os.path.join(tempfile.gettempdir(), "real_esrgan_x2.onnx")
    if not os.path.exists(cache_p) or os.path.getsize(cache_p) < 10_000_000:
        try:
            r = requests.get(REALESRGAN_X2_ONNX_URL, timeout=90, allow_redirects=True)
            if r.status_code == 200 and len(r.content) > 10_000_000:
                with open(cache_p, "wb") as fw:
                    fw.write(r.content)
        except Exception:
            pass
    if not os.path.exists(cache_p) or os.path.getsize(cache_p) < 10_000_000:
        return None
    try:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, os.cpu_count() or 2)
        _SR_ONNX_SESSION = ort.InferenceSession(cache_p, sess_options=opts, providers=["CPUExecutionProvider"])
        return _SR_ONNX_SESSION
    except Exception:
        return None


def _esrgan_tiled_x2(rgb: np.ndarray, sess) -> np.ndarray:
    h, w = rgb.shape[:2]
    in_name = sess.get_inputs()[0].name
    tile = 256
    pad = 16
    out = np.zeros((h * 2, w * 2, 3), dtype=np.uint8)
    for y0 in range(0, h, tile):
        for x0 in range(0, w, tile):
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
    if max(rgb.shape[:2]) > 900:
        scale_down = 900.0 / max(rgb.shape[:2])
        rgb = cv2.resize(rgb, (int(rgb.shape[1] * scale_down), int(rgb.shape[0] * scale_down)), interpolation=cv2.INTER_AREA)

    sess = _obtener_sesion_esrgan_x2()
    if sess is not None:
        try:
            return Image.fromarray(_esrgan_tiled_x2(rgb, sess))
        except Exception:
            pass

    if hasattr(cv2, "dnn_superres"):
        pb_path = os.path.join(tempfile.gettempdir(), "FSRCNN_x2.pb")
        if not os.path.exists(pb_path) or os.path.getsize(pb_path) < 10_000:
            try:
                r = requests.get(FSRCNN_X2_PB_URL, timeout=25, allow_redirects=True)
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
    gauss = cv2.GaussianBlur(up_l, (0, 0), 1.4)
    nit = cv2.addWeighted(up_l, 1.35, gauss, -0.35, 0)
    return Image.fromarray(np.clip(nit, 0, 255).astype(np.uint8))


def _transformar_plano_rigido(img_rgb: np.ndarray, zoom: float, dx: float, dy: float) -> np.ndarray:
    h, w = img_rgb.shape[:2]
    M = np.array([[zoom, 0.0, (1.0 - zoom) * (w * 0.5) + dx], [0.0, zoom, (1.0 - zoom) * (h * 0.5) + dy]], dtype=np.float32)
    return cv2.warpAffine(img_rgb, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def renderizar_clip_foto_25d(foto_pil: Image.Image, out_mp4: str, dur_seg: float = 6.0, out_w: int = 920, out_h: int = 860) -> str:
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

    depth = ev.estimar_profundidad_25d(crop_arr)
    umbral_fg = float(np.percentile(depth, 58))
    fg_bin = (depth >= umbral_fg).astype(np.uint8) * 255
    fg_bin = cv2.morphologyEx(fg_bin, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    fg_alpha = (cv2.GaussianBlur(fg_bin.astype(np.float32) / 255.0, (25, 25), 0))[:, :, None]

    inpaint_mask = cv2.dilate((fg_bin > 128).astype(np.uint8), np.ones((23, 23), np.uint8), iterations=1)
    bg_clean = cv2.inpaint(crop_arr, inpaint_mask, 7, cv2.INPAINT_TELEA)
    bg_bokeh = cv2.GaussianBlur(bg_clean, (5, 5), 0)

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y",
            "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{out_w}x{out_h}", "-r", str(fps), "-i", "-",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-pix_fmt", "yuv420p", out_mp4,
        ],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        for f_idx in range(total_frames):
            prog = f_idx / max(1, total_frames - 1)
            ease = 0.5 - 0.5 * math.cos(prog * math.pi)
            bg_fr = _transformar_plano_rigido(bg_bokeh, 1.01 + 0.04 * prog, dx=-10.0 * (ease - 0.5), dy=4.0 * (ease - 0.5))
            fg_fr = _transformar_plano_rigido(crop_arr, 1.03 + 0.08 * prog, dx=16.0 * (ease - 0.5), dy=-6.0 * (ease - 0.5))
            alpha_fr = _transformar_plano_rigido(np.repeat(fg_alpha, 3, axis=2), 1.03 + 0.08 * prog, dx=16.0 * (ease - 0.5), dy=-6.0 * (ease - 0.5))[:, :, 0:1]

            comp = bg_fr.astype(np.float32) * (1.0 - alpha_fr) + fg_fr.astype(np.float32) * alpha_fr
            if f_idx < 16:
                k = max(3, (9 - (f_idx // 2)) | 1)
                comp_b = cv2.GaussianBlur(comp, (k, k), 0)
                a_f = f_idx / 16.0
                comp = comp_b * (1.0 - a_f) + comp * a_f

            proc.stdin.write(np.clip(comp, 0, 255).astype(np.uint8).tobytes())
        proc.stdin.close()
        proc.wait()
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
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


def generar_sfx_cinematograficos_wav(path_wav: str, dur_total: float, marcas_whoosh: list[float] | None = None, golpe_inicio: bool = True):
    sr = 48000
    n_samples = max(sr, int(round(dur_total * sr)))
    buf = np.zeros(n_samples, dtype=np.float32)

    if golpe_inicio:
        dur_b = int(0.45 * sr)
        ts = np.arange(min(n_samples, dur_b), dtype=np.float32) / sr
        freq = 78.0 * np.exp(-ts * 5.0) + 42.0
        env = np.sin(np.linspace(0.0, math.pi, len(ts), dtype=np.float32)) * np.exp(-ts * 5.5)
        buf[:len(ts)] += np.sin(2.0 * math.pi * np.cumsum(freq) / sr) * env * 0.28

    os.makedirs(os.path.dirname(path_wav) or ".", exist_ok=True)
    pcm = np.clip(buf * 20000.0, -32767, 32767).astype(np.int16)
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def construir_filtro_audio_sidechain_broadcast(idx_voz: int, idx_marcha: int | None, idx_sfx: int | None, dur_total: float) -> str:
    cadenas = [
        f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.12,asplit=2[voz_mix][voz_sc]"
    ]
    entradas = ["[voz_mix]"]

    if idx_marcha is not None:
        fade_out = max(0.5, dur_total - 1.8)
        cadenas.append(
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out:.2f}:d=1.8,volume=0.22[mar_raw];"
            f"[mar_raw][voz_sc]sidechaincompress=threshold=0.04:ratio=3:attack=30:release=400[mar_duck]"
        )
        entradas.append("[mar_duck]")

    if idx_sfx is not None:
        cadenas.append(
            f"[{idx_sfx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.12[sfx]"
        )
        entradas.append("[sfx]")

    mix_in = "".join(entradas)
    if len(entradas) == 1:
        cadenas.append(f"{mix_in}loudnorm=I=-14:TP=-1.5:LRA=7[aout]")
    else:
        cadenas.append(
            f"{mix_in}amix=inputs={len(entradas)}:duration=longest:dropout_transition=0:normalize=0,"
            f"loudnorm=I=-14:TP=-1.5:LRA=7[aout]"
        )
    return ";".join(cadenas)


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
):
    remotion_dir = os.path.abspath("remotion_tv")
    if not os.path.isfile(os.path.join(remotion_dir, "package.json")):
        raise RuntimeError("Falta remotion_tv/package.json en el repositorio.")

    dur_total = min(88.0, max(dur_audio + 2.2, 18.0))
    total_frames = int(math.ceil(dur_total * 30))
    job_dir = os.path.join(remotion_dir, "public", "job_lab")
    if os.path.exists(job_dir):
        shutil.rmtree(job_dir, ignore_errors=True)
    os.makedirs(job_dir, exist_ok=True)

    try:
        doc_base = orig_img or (lamina_imgs[-1] if lamina_imgs else None)
        orig_src = ""
        orig_aspect = 0.75
        cajas_ocr = []
        foto_rest_img_src = ""
        foto_rest_vid_src = ""
        foto_caja_norm = None
        titular = str((laminas_texto[0] if laminas_texto else {}).get("titulo") or cofradia).strip()[:72]

        if doc_base is not None:
            doc_rgb = doc_base.convert("RGB")
            orig_aspect = round(doc_rgb.width / max(1, doc_rgb.height), 4)
            doc_rgb.save(os.path.join(job_dir, "orig.jpg"), quality=92)
            orig_src = "job_lab/orig.jpg"

            citas_auto = list(citas_resaltar or [])
            for lt in (laminas_texto or []):
                m = re.search(r"«([^»]{12,120})»", str((lt or {}).get("cuerpo") or ""))
                if m:
                    citas_auto.append(m.group(1))
            cajas_ocr = localizar_cajas_palabras_ocr(doc_rgb, citas_auto)

            if extraer_foto_periodico:
                fotos_ext = localizar_y_extraer_fotos_periodico(doc_rgb, cofradia=cofradia, titular=titular)
                if fotos_ext:
                    f_item = fotos_ext[0]
                    foto_caja_norm = f_item["caja"]
                    foto_hd = mejorar_calidad_foto_superres(f_item["pil"])
                    foto_hd.save(os.path.join(job_dir, "foto_restaurada.jpg"), quality=94)
                    foto_rest_img_src = "job_lab/foto_restaurada.jpg"
                    try:
                        clip_p = os.path.join(job_dir, "foto_25d.mp4")
                        renderizar_clip_foto_25d(foto_hd, clip_p, dur_seg=6.0)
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
        for idx, im in enumerate((fuentes_lam or [])[:4]):
            fn = f"esc_{idx}.jpg"
            im.convert("RGB").save(os.path.join(job_dir, fn), quality=92)
            lt = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            mc = re.search(r"«([^»]{12,130})»", str(lt.get("cuerpo") or ""))
            escenas.append({
                "imgSrc": f"job_lab/{fn}",
                "titulo": str(lt.get("titulo") or cofradia).strip()[:72],
                "cita": f"«{mc.group(1)}»" if mc else "",
            })

        anio = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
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
            "subtitulos": leer_bloques_srt(path_srt),
        }
        props_path = os.path.join(remotion_dir, "props_lab.json")
        with open(props_path, "w", encoding="utf-8") as fp:
            json.dump(props, fp, ensure_ascii=False)

        raw_mp4 = os.path.join(tmp_dir, "remotion_lab_raw.mp4")
        subprocess.run(
            ["npx", "remotion", "render", "src/index.ts", "LabEditorial", raw_mp4, "--props=./props_lab.json"],
            cwd=remotion_dir,
            check=True,
        )

        inputs = ["-i", raw_mp4, "-i", path_mp3]
        idx_m = None
        if audio_marcha:
            idx_m = inputs.count("-i")
            inputs.extend(["-ss", str(marcha_start), "-i", audio_marcha])

        af = construir_filtro_audio_sidechain_broadcast(1, idx_m, None, dur_total)
        subprocess.run(
            [
                "ffmpeg", "-y", *inputs,
                "-filter_complex", af,
                "-map", "0:v", "-map", "[aout]",
                "-t", f"{dur_total:.2f}", "-r", "30",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart", out_mp4,
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
        p_json = os.path.join(remotion_dir, "props_lab.json")
        if os.path.exists(p_json):
            os.remove(p_json)


def generar_diagrama_y_codigo_hydrogen(
    descripcion_arquitectura: str,
    tipo_diagrama: str = "mermaid",
    lenguaje: str = "python",
) -> dict:
    """Invoca gemini-4-hydrogen vía API para generar un diagrama UML y un snippet de arquitectura."""
    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    if genai is None or types is None or not gem_keys:
        return {
            "ok": False,
            "modelo": "gemini-4-hydrogen",
            "error": "Cliente google-genai o GEMINI_API_KEY no disponibles.",
            "diagrama": "",
            "codigo": "",
        }

    prompt = (
        f"Actúa como arquitecto de software senior. A partir de la siguiente descripción:\n"
        f"{descripcion_arquitectura}\n\n"
        f"Genera:\n"
        f"1) Un diagrama UML en formato {tipo_diagrama} claro y válido.\n"
        f"2) Un snippet de código de arquitectura limpio y funcional en {lenguaje}.\n"
        "Responde EXCLUSIVAMENTE en JSON válido con las claves exactas: "
        "{\"diagrama\": \"...\", \"codigo\": \"...\"}"
    )

    ultimo_error = ""
    for key in gem_keys[:2]:
        try:
            client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=30_000))
            resp = client.models.generate_content(
                model="gemini-4-hydrogen",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            data = json.loads((resp.text or "{}").strip())
            if isinstance(data, dict):
                return {
                    "ok": True,
                    "modelo": "gemini-4-hydrogen",
                    "diagrama": str(data.get("diagrama") or ""),
                    "codigo": str(data.get("codigo") or ""),
                }
        except Exception as exc:
            ultimo_error = str(exc)

    return {
        "ok": False,
        "modelo": "gemini-4-hydrogen",
        "error": ultimo_error or "No se pudo obtener respuesta válida de gemini-4-hydrogen.",
        "diagrama": "",
        "codigo": "",
    }
