import math
import os
import wave

import cv2
import numpy as np
from PIL import Image, ImageDraw

import estudio_vivo as ev


def detector_zonas_texto_y_titular(img_rgb: np.ndarray) -> dict:
    """Localiza el titular superior y hasta 3 bloques reales de texto impreso en un documento."""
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


def rack_focus_25d(
    img_rgb: np.ndarray,
    depth_map: np.ndarray,
    foco_profundidad: float = 0.75,
    blur_max: int = 19,
) -> np.ndarray:
    """Simula enfoque selectivo de lente real (bokeh) usando el mapa de profundidad 2.5D."""
    k = max(3, blur_max | 1)
    blurred = cv2.GaussianBlur(img_rgb, (k, k), 0)
    dist = np.abs(depth_map.astype(np.float32) - float(np.clip(foco_profundidad, 0.0, 1.0)))
    alpha_blur = np.clip((dist - 0.12) * 2.2, 0.0, 1.0)[:, :, None]
    out = img_rgb.astype(np.float32) * (1.0 - alpha_blur) + blurred.astype(np.float32) * alpha_blur
    return np.clip(out, 0, 255).astype(np.uint8)


def efecto_lupa_optica(
    canvas_rgb: np.ndarray,
    img_hd_rgb: np.ndarray,
    cx: int,
    cy: int,
    radio: int,
    src_cx: int | None = None,
    src_cy: int | None = None,
    zoom: float = 2.3,
    borde_rgb: tuple[int, int, int] = (212, 175, 55),
) -> np.ndarray:
    """Dibuja una lupa óptica con distorsión convexa real, sombra proyectada y aro metálico."""
    H, W = canvas_rgb.shape[:2]
    sh, sw = img_hd_rgb.shape[:2]
    r = max(40, int(radio))
    sx_c = int(src_cx if src_cx is not None else (cx * sw / max(1, W)))
    sy_c = int(src_cy if src_cy is not None else (cy * sh / max(1, H)))

    x1, y1 = max(0, cx - r - 18), max(0, cy - r - 18)
    x2, y2 = min(W, cx + r + 24), min(H, cy + r + 24)
    if x2 <= x1 + 10 or y2 <= y1 + 10:
        return canvas_rgb

    out = canvas_rgb.copy()
    roi = out[y1:y2, x1:x2]
    rh, rw = roi.shape[:2]
    gy, gx = np.mgrid[y1:y2, x1:x2].astype(np.float32)

    # Sombra proyectada debajo de la lente
    dist_sh = np.sqrt((gx - (cx + 8)) ** 2 + (gy - (cy + 10)) ** 2)
    sh_alpha = np.clip((r + 14 - dist_sh) / 18.0, 0.0, 1.0) * 0.42
    roi = (roi.astype(np.float32) * (1.0 - sh_alpha[:, :, None])).astype(np.uint8)

    dx = (gx - cx) / float(r)
    dy = (gy - cy) / float(r)
    rad2 = dx * dx + dy * dy
    in_lens = rad2 <= 1.0

    # Distorsión óptica de barril suave en los bordes de la lente
    factor = (1.0 - 0.16 * (1.0 - rad2)) / max(1.1, float(zoom))
    map_x = (sx_c + dx * float(r) * factor).astype(np.float32)
    map_y = (sy_c + dy * float(r) * factor).astype(np.float32)
    lens_patch = cv2.remap(img_hd_rgb, map_x, map_y, interpolation=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)

    # Brillo especular suave arriba-izquierda
    glare = np.exp(-(((dx + 0.38) ** 2 + (dy + 0.38) ** 2) / 0.12)) * 0.22
    lens_f = np.clip(lens_patch.astype(np.float32) + glare[:, :, None] * 255.0, 0, 255)

    mask_lens = np.clip((1.0 - np.sqrt(np.maximum(0.0, rad2))) * 14.0, 0.0, 1.0) * in_lens.astype(np.float32)
    blended = roi.astype(np.float32) * (1.0 - mask_lens[:, :, None]) + lens_f * mask_lens[:, :, None]
    out[y1:y2, x1:x2] = np.clip(blended, 0, 255).astype(np.uint8)

    cv2.circle(out, (cx, cy), r, borde_rgb, max(4, r // 24), lineType=cv2.LINE_AA)
    cv2.circle(out, (cx, cy), max(2, r - 6), (55, 25, 22), 2, lineType=cv2.LINE_AA)
    return out


def subrayado_tinta_organica(
    canvas_rgb: np.ndarray,
    x1: int,
    x2: int,
    y: int,
    grosor: int = 28,
    progreso: float = 1.0,
    color_rgb: tuple[int, int, int] = (198, 46, 38),
) -> np.ndarray:
    """Resaltado tipo marcador/tinta orgánico (multiply) que deja nítidas las letras negras."""
    p = float(np.clip(progreso, 0.0, 1.0))
    if p <= 0.01 or x2 <= x1:
        return canvas_rgb
    H, W = canvas_rgb.shape[:2]
    xa = max(0, int(x1))
    xb = min(W, int(x1 + (x2 - x1) * p))
    ya = max(0, int(y - grosor // 2))
    yb = min(H, int(y + grosor // 2))
    if xb <= xa + 4 or yb <= ya + 4:
        return canvas_rgb

    out = canvas_rgb.copy()
    roi = out[ya:yb, xa:xb].astype(np.float32)
    rh, rw = roi.shape[:2]
    xs = np.linspace(0.0, 1.0, rw, dtype=np.float32)[None, :]
    ys = np.linspace(-1.0, 1.0, rh, dtype=np.float32)[:, None]
    onda = 0.14 * np.sin(xs * 22.0)
    band = np.clip((0.92 - np.abs(ys + onda)) * 4.5, 0.0, 1.0)
    alpha = (band * 0.44)[:, :, None]

    tinta = np.array(color_rgb, dtype=np.float32)
    mult = np.minimum(roi, roi * (tinta / 215.0) + tinta * 0.18)
    out[ya:yb, xa:xb] = np.clip(roi * (1.0 - alpha) + mult * alpha, 0, 255).astype(np.uint8)
    return out


def tipografia_cinetica_tarjeta(
    canvas_rgb: np.ndarray,
    titulo: str,
    subtitulo: str,
    y_centro: int,
    progreso_entrada: float,
    ancho_caja: int = 920,
) -> np.ndarray:
    """Superpone tarjeta editorial translúcida con entrada ease-out cúbica sin cortar texto."""
    p = float(np.clip(progreso_entrada, 0.0, 1.0))
    ease = 1.0 - (1.0 - p) ** 3
    if ease <= 0.02:
        return canvas_rgb

    H, W = canvas_rgb.shape[:2]
    offset_y = int(round((1.0 - ease) * 44))
    yc = int(np.clip(y_centro + offset_y, 120, H - 140))
    bx1 = (W - ancho_caja) // 2
    bx2 = bx1 + ancho_caja
    by1, by2 = yc - 68, yc + 68

    pil = Image.fromarray(canvas_rgb).convert("RGBA")
    capa = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(capa)

    alp_bg = int(215 * ease)
    alp_fg = int(250 * ease)
    draw.rounded_rectangle(
        [(bx1, by1), (bx2, by2)],
        radius=16,
        fill=(22, 12, 11, alp_bg),
        outline=(212, 175, 55, alp_bg),
        width=2,
    )
    f_tit = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 34)
    f_sub = ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 23)
    draw.text((W // 2, yc - 22), str(titulo or "")[:44], fill=(245, 240, 230, alp_fg), font=f_tit, anchor="mm")
    if subtitulo:
        draw.text((W // 2, yc + 24), str(subtitulo or "")[:58], fill=(224, 169, 109, alp_fg), font=f_sub, anchor="mm")

    comp = Image.alpha_composite(pil, capa)
    return np.array(comp.convert("RGB"))


def split_screen_comparativo(
    img_a_rgb: np.ndarray,
    img_b_rgb: np.ndarray,
    progreso: float,
    etiqueta_a: str = "DOCUMENTO ORIGINAL",
    etiqueta_b: str = "HISTORIA EN MURCIA",
) -> np.ndarray:
    """Pantalla partida vertical u horizontal animada con barra dorada divisoria."""
    H, W = img_a_rgb.shape[:2]
    b_res = cv2.resize(img_b_rgb, (W, H), interpolation=cv2.INTER_LINEAR)
    ease = 0.5 - 0.5 * math.cos(float(np.clip(progreso, 0.0, 1.0)) * math.pi)
    split_x = int(np.clip(W * (0.12 + 0.76 * ease), 60, W - 60))

    out = b_res.copy()
    out[:, :split_x] = img_a_rgb[:, :split_x]
    cv2.line(out, (split_x, 0), (split_x, H), (212, 175, 55), 5)

    pil = Image.fromarray(out)
    draw = ImageDraw.Draw(pil)
    f_lbl = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 20)
    if split_x > 260 and etiqueta_a:
        draw.rectangle([(24, 34), (24 + 230, 72)], fill="#160B0A", outline="#D4AF37", width=2)
        draw.text((139, 53), etiqueta_a[:22], fill="#F5F0E6", font=f_lbl, anchor="mm")
    if (W - split_x) > 260 and etiqueta_b:
        draw.rectangle([(W - 254, 34), (W - 24, 72)], fill="#6A1B1A", outline="#D4AF37", width=2)
        draw.text((W - 139, 53), etiqueta_b[:22], fill="#F5F0E6", font=f_lbl, anchor="mm")
    return np.array(pil)


def grano_y_vineta_cine(
    frame_rgb: np.ndarray,
    f_idx: int,
    intensidad_grano: float = 5.0,
    intensidad_vineta: float = 0.28,
) -> np.ndarray:
    """Aplica grano de película 35mm y viñeta cinematográfica ligera."""
    H, W = frame_rgb.shape[:2]
    rng = np.random.default_rng(1920 + f_idx)
    gh, gw = max(1, H // 4), max(1, W // 4)
    grano = rng.normal(0.0, intensidad_grano, (gh, gw, 1)).astype(np.float32)
    grano_up = cv2.resize(grano, (W, H), interpolation=cv2.INTER_NEAREST)[:, :, None]

    ys = np.linspace(-1.0, 1.0, H, dtype=np.float32)[:, None]
    xs = np.linspace(-1.0, 1.0, W, dtype=np.float32)[None, :]
    vig = np.clip(1.0 - (xs * xs + ys * ys) * float(intensidad_vineta), 0.55, 1.0)[:, :, None]

    out = frame_rgb.astype(np.float32) * vig + grano_up
    return np.clip(out, 0, 255).astype(np.uint8)


def generar_sfx_cinematograficos_wav(
    path_wav: str,
    dur_total: float,
    marcas_whoosh: list[float] | None = None,
    golpe_inicio: bool = True,
):
    """Sintetiza WAV con golpe grave sutil en 0.0s (hook) y whooshes en los cambios de escena."""
    sr = 44100
    n_samples = max(sr, int(round(dur_total * sr)))
    buf = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(1946)

    if golpe_inicio:
        dur_b = int(0.45 * sr)
        ts = np.arange(min(n_samples, dur_b), dtype=np.float32) / sr
        freq = 92.0 * np.exp(-ts * 4.5) + 36.0
        boom = np.sin(2.0 * math.pi * np.cumsum(freq) / sr) * np.exp(-ts * 6.5) * 0.55
        buf[:len(boom)] += boom

    for t_w in (marcas_whoosh or []):
        i0 = int(max(0.0, float(t_w) - 0.15) * sr)
        dur_w = int(0.36 * sr)
        i1 = min(n_samples, i0 + dur_w)
        if i1 > i0 + 100:
            L = i1 - i0
            env = np.sin(np.linspace(0.0, math.pi, L, dtype=np.float32)) ** 2
            noise = rng.normal(0.0, 1.0, L).astype(np.float32)
            suave = np.convolve(noise, np.ones(18, dtype=np.float32) / 18.0, mode="same")
            buf[i0:i1] += suave * env * 0.30

    os.makedirs(os.path.dirname(path_wav) or ".", exist_ok=True)
    peak = float(np.max(np.abs(buf))) or 1.0
    pcm = np.clip((buf / max(1.0, peak)) * 24000.0, -32767, 32767).astype(np.int16)
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def construir_filtro_audio_broadcast(
    idx_voz: int,
    idx_marcha: int | None,
    idx_sfx: int | None,
    dur_total: float,
) -> str:
    """Mezcla voz + música + SFX con normalización real a -14 LUFS para Instagram Reels."""
    cadenas = [
        f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"adelay=200|200,apad,atrim=0:{dur_total:.2f},volume=1.35[voz]"
    ]
    entradas_mix = ["[voz]"]

    if idx_marcha is not None:
        fade_out = max(0.5, dur_total - 1.8)
        cadenas.append(
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},afade=t=in:st=0:d=0.6,afade=t=out:st={fade_out:.2f}:d=1.8,volume=0.16[mar]"
        )
        entradas_mix.append("[mar]")

    if idx_sfx is not None:
        cadenas.append(
            f"[{idx_sfx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"apad,atrim=0:{dur_total:.2f},volume=0.22[sfx]"
        )
        entradas_mix.append("[sfx]")

    n_in = len(entradas_mix)
    mix_str = "".join(entradas_mix)
    if n_in == 1:
        cadenas.append(f"{mix_str}loudnorm=I=-14:TP=-1.5:LRA=9[aout]")
    else:
        cadenas.append(f"{mix_str}amix=inputs={n_in}:duration=longest:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=9[aout]")
    return ";".join(cadenas)