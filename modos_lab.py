import math
import os
import re
import subprocess
import wave
import numpy as np
from PIL import Image, ImageDraw
import estudio_vivo as ev

try:
    import cv2
except ImportError:
    cv2 = None

MODOS_DISPONIBLES_LAB = {
    "HEMEROTECA_LUPA_VIVA": {
        "nombre": "🔍 Hemeroteca Lupa Viva (Lab)",
        "descripcion": "Apertura rápida 0.3s con recorte ampliado y barrido de subrayado rojo sobre el documento real + subtítulos de alto contraste.",
    },
    "EXAMEN_DOCUMENTAL_ARCHIVO": {
        "nombre": "📜 Examen Documental Archivo (Lab)",
        "descripcion": "Mesa de conservación 2.5D con despliegue 3D del legajo en los primeros 2s, foco de luz direccional sobre firmas/sellos y SFX de papel antiguo.",
    },
}


def listar_modos_lab() -> list[dict]:
    return [
        {"id": k, "nombre": v["nombre"], "descripcion": v["descripcion"]}
        for k, v in MODOS_DISPONIBLES_LAB.items()
    ]


def soporta_modo(modo: str) -> bool:
    return (modo or "").strip().upper() in MODOS_DISPONIBLES_LAB


def _generar_sfx_archivo_wav(out_wav: str, dur_total: float, sample_rate: int = 48000) -> str:
    """Sintetiza SFX sincronizados de despliegue de papel antiguo (0-2s) y trazos de inspección."""
    n_samples = max(1, int(dur_total * sample_rate))
    rng = np.random.default_rng(42)
    t = np.linspace(0.0, dur_total, n_samples, endpoint=False, dtype=np.float32)
    ruido = rng.normal(0.0, 1.0, n_samples).astype(np.float32)
    # Suavizado pasa-banda simple para textura de pergamino/papel
    papel_suave = np.convolve(ruido, np.array([0.2, -0.4, 0.4, -0.2], dtype=np.float32), mode="same")

    env = np.zeros(n_samples, dtype=np.float32)
    # 1) Despliegue inicial de legajo (0.05s - 2.05s)
    m1 = (t >= 0.05) & (t <= 2.05)
    if np.any(m1):
        p1 = (t[m1] - 0.05) / 2.0
        env[m1] += 0.34 * np.sin(np.pi * p1) * (0.65 + 0.35 * np.sin(2.0 * np.pi * 6.5 * p1))

    # 2) Trazos suaves de marcador / inspección sobre firma y sello
    for st, dur_s in [(2.6, 0.55), (5.4, 0.60), (8.8, 0.55)]:
        if st < dur_total:
            ms = (t >= st) & (t <= min(dur_total, st + dur_s))
            if np.any(ms):
                ps = (t[ms] - st) / max(0.05, dur_s)
                env[ms] += 0.24 * np.sin(np.pi * ps) * np.sin(2.0 * np.pi * 14.0 * ps)

    mono = np.clip(papel_suave * env, -0.85, 0.85)
    stereo = np.stack([mono, np.roll(mono, 18)], axis=1)
    pcm = (stereo * 32767.0).astype(np.int16)
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return out_wav


def _crear_mesa_conservacion(W: int, H: int) -> np.ndarray:
    """Genera textura de mesa de conservación en madera oscura y lino archivístico."""
    rng = np.random.default_rng(7)
    y = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    x = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
    veta = 0.5 + 0.5 * np.sin(x * 46.0 + 1.8 * np.sin(y * 9.0))
    trama_lino = 0.5 + 0.5 * np.sin(x * 340.0) * np.cos(y * 340.0)
    grano = rng.normal(0.0, 3.2, (H, W, 1)).astype(np.float32)

    base = np.zeros((H, W, 3), dtype=np.float32)
    base[:, :, 0] = 28.0 + 12.0 * veta + 3.0 * trama_lino
    base[:, :, 1] = 20.0 + 8.0 * veta + 2.5 * trama_lino
    base[:, :, 2] = 16.0 + 5.0 * veta + 2.0 * trama_lino
    base += grano

    # Paño central de conservación (terciopelo/lino oscuro)
    pad_x0, pad_x1 = 64, W - 64
    pad_y0, pad_y1 = 275, 1485
    base[pad_y0:pad_y1, pad_x0:pad_x1, 0] *= 0.82
    base[pad_y0:pad_y1, pad_x0:pad_x1, 1] *= 0.78
    base[pad_y0:pad_y1, pad_x0:pad_x1, 2] *= 0.80
    return np.clip(base, 0, 255).astype(np.uint8)


def _calcular_coeffs_pil(dst_pts: np.ndarray, src_pts: np.ndarray) -> list[float]:
    """Resuelve coeficientes proyectivos para PIL.Image.transform(PERSPECTIVE)."""
    matrix = []
    for p_dst, p_src in zip(dst_pts, src_pts):
        matrix.append([p_dst[0], p_dst[1], 1, 0, 0, 0, -p_src[0] * p_dst[0], -p_src[0] * p_dst[1]])
        matrix.append([0, 0, 0, p_dst[0], p_dst[1], 1, -p_src[1] * p_dst[0], -p_src[1] * p_dst[1]])
    A = np.array(matrix, dtype=np.float64)
    B = np.array(src_pts, dtype=np.float64).reshape(8)
    res = np.linalg.solve(A, B)
    return res.tolist()


def _warp_documento_3d(doc_rgba: Image.Image, W: int, H: int, dst_pts: np.ndarray) -> np.ndarray:
    """Proyecta el legajo con transformación matricial 3D (OpenCV o fallback PIL)."""
    dw, dh = doc_rgba.size
    src_pts = np.array([[0, 0], [dw, 0], [dw, dh], [0, dh]], dtype=np.float32)
    if cv2 is not None:
        M = cv2.getPerspectiveTransform(src_pts, dst_pts.astype(np.float32))
        arr = np.array(doc_rgba)
        return cv2.warpPerspective(arr, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))

    coeffs = _calcular_coeffs_pil(dst_pts, src_pts)
    persp_flag = getattr(getattr(Image, "Transform", Image), "PERSPECTIVE")
    bilib_flag = getattr(getattr(Image, "Resampling", Image), "BILINEAR")
    warped = doc_rgba.transform((W, H), persp_flag, coeffs, resample=bilib_flag)
    return np.array(warped)


def construir_hemeroteca_lupa_viva(
    tmp_dir: str,
    orig_img: Image.Image | None,
    lamina_imgs: list,
    logo_img: Image.Image | None,
    escudo_img: Image.Image | None,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    texto_locucion: str,
    laminas_texto: list,
    path_mp3: str,
    path_srt: str,
    path_ass: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    **kwargs,
):
    """Modo de alto ritmo: gancho visual inmediato sobre el periódico real con barrido de lupa y subrayado rojo."""
    W, H = 1080, 1920
    fps = 30
    dur_total = min(88.0, max(dur_audio + 2.0, 18.0))
    total_frames = int(math.ceil(dur_total * fps))

    base_doc = (orig_img or (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (W, H), "#EAE4D8"))).convert("RGB")
    escena_doc = ev.Escena25D(np.array(base_doc.resize((1200, 1600), Image.Resampling.LANCZOS)), ev.estimar_profundidad_25d(np.array(base_doc.resize((1200, 1600), Image.Resampling.LANCZOS))), 980, 1140, base_zoom=1.06)

    titular = str((laminas_texto[0] if laminas_texto else {}).get("titulo") or cofradia).strip()[:48]
    citas = []
    for lt in (laminas_texto or []):
        m = re.search(r"«([^»]{12,110})»", str(lt.get("cuerpo") or ""))
        if m:
            citas.append(f"«{m.group(1)}»")
    if not citas:
        citas = [f"{periodico} • {fecha_doc}".strip(" •") or "Documento Histórico de Murcia"]

    f_kicker = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 22)
    f_tit = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 40)
    f_cita = ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 26)
    f_cta = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 24)

    fondo_base = np.full((H, W, 3), (24, 14, 12), dtype=np.uint8)
    ass_esc = path_ass.replace("\\", "/").replace(":", "\\:")
    use_ass = bool(path_ass and os.path.exists(path_ass))

    inputs = [
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-i", path_mp3,
    ] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else [])

    idx_m = 2 if audio_marcha else None
    af = (
        f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,adelay=200|200,apad,atrim=0:{dur_total:.2f},volume=1.3[voz];"
        + (f"[{idx_m}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},afade=t=in:st=0:d=0.6,afade=t=out:st={max(0.5, dur_total-1.6):.2f}:d=1.6,volume=0.18[mar];[voz][mar]amix=inputs=2:duration=longest,volume=1.9[aout]" if idx_m else "[voz]volume=1.5[aout]")
    )
    vf = f"[0:v]ass='{ass_esc}'[vout]" if use_ass else "[0:v]copy[vout]"
    proc = subprocess.Popen(
        ["ffmpeg", "-y", *inputs, "-filter_complex", f"{vf};{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out_mp4],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    try:
        for f_idx in range(total_frames):
            prog = f_idx / max(1, total_frames - 1)
            canvas = fondo_base.copy()
            fr_doc = escena_doc.frame(prog, amp_x=28.0, amp_y=18.0, zoom_extra=0.32)
            canvas[270:1410, 50:1030] = fr_doc

            # Barrido de subrayado rojo sobre el documento en los primeros 6 segundos
            if f_idx < int(8.5 * fps):
                p_sub = min(1.0, (f_idx % int(2.8 * fps)) / float(int(2.2 * fps)))
                rw = max(20, int(680 * p_sub))
                y_line = 580 + ((f_idx // int(2.8 * fps)) % 3) * 140
                roi = canvas[y_line:y_line + 34, 180:180 + rw].astype(np.float32)
                red = np.array([210.0, 45.0, 35.0], dtype=np.float32)
                canvas[y_line:y_line + 34, 180:180 + rw] = np.clip(roi * 0.65 + red * 0.35, 0, 255).astype(np.uint8)

            pil = Image.fromarray(canvas)
            draw = ImageDraw.Draw(pil)
            draw.rectangle([(36, 36), (1044, 1884)], outline="#D4AF37", width=3)
            draw.rectangle([(50, 52), (1030, 252)], fill="#EDE1C8", outline="#6E2625", width=3)
            draw.text((84, 86), f"HEMEROTECA VIVA • {periodico.upper()} ({fecha_doc})"[:50], fill="#6A1B1A", font=f_kicker)
            draw.text((84, 134), titular.upper(), fill="#241915", font=f_tit)
            draw.text((84, 198), (cofradia or "Murcia")[:42], fill="#5A4A42", font=f_cita)

            idx_cita = min(len(citas) - 1, int(prog * len(citas)))
            draw.rectangle([(50, 1430), (1030, 1525)], fill="#160B0A", outline="#D4AF37", width=2)
            draw.text((540, 1478), citas[idx_cita][:64], fill="#F5F0E6", font=f_cita, anchor="mm")

            if prog > 0.78:
                draw.rounded_rectangle([(190, 1745), (890, 1815)], radius=24, fill="#6A1B1A", outline="#D4AF37", width=2)
                draw.text((540, 1780), "📂 Comenta «ARCHIVO» para el original", fill="#F5F0E6", font=f_cta, anchor="mm")

            proc.stdin.write(np.array(pil).tobytes())
        proc.stdin.close()
        proc.wait()
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()


def construir_examen_documental_archivo(
    tmp_dir: str,
    orig_img: Image.Image | None,
    lamina_imgs: list,
    logo_img: Image.Image | None,
    escudo_img: Image.Image | None,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    texto_locucion: str,
    laminas_texto: list,
    path_mp3: str,
    path_srt: str,
    path_ass: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    **kwargs,
):
    """Modo Examen Documental Archivo: despliegue 3D del manuscrito sobre mesa de conservación e inspección con foco direccional."""
    W, H = 1080, 1920
    fps = 30
    dur_total = min(88.0, max(float(dur_audio or 0.0) + 2.0, 18.0))
    total_frames = int(math.ceil(dur_total * fps))

    os.makedirs(tmp_dir, exist_ok=True)
    sfx_wav = _generar_sfx_archivo_wav(os.path.join(tmp_dir, "sfx_archivo.wav"), dur_total)

    base_doc = (orig_img or (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (900, 1200), "#E8DEC8"))).convert("RGBA")
    doc_w, doc_h = 840, 1120
    doc_rgba = base_doc.resize((doc_w, doc_h), Image.Resampling.LANCZOS)
    # Marco sutil de folio archivístico
    doc_draw = ImageDraw.Draw(doc_rgba)
    doc_draw.rectangle([(0, 0), (doc_w - 1, doc_h - 1)], outline="#5C4938", width=6)

    mesa_base = _crear_mesa_conservacion(W, H)

    # Rejilla 1/4 para foco direccional y viñeteado rápido
    lw, lh = W // 4, H // 4
    gx = np.linspace(0, W, lw, dtype=np.float32)[None, :]
    gy = np.linspace(0, H, lh, dtype=np.float32)[:, None]

    titular = str((laminas_texto[0] if laminas_texto else {}).get("titulo") or cofradia or "Legajo Inédito").strip()[:44]
    citas = []
    for lt in (laminas_texto or []):
        m = re.search(r"«([^»]{12,110})»", str(lt.get("cuerpo") or ""))
        if m:
            citas.append(f"«{m.group(1)}»")
    if not citas:
        citas = [f"Folio conservado • {periodico or 'Archivo Parroquial'} ({fecha_doc or 's.f.'})"]

    f_kicker = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 21)
    f_tit = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 38)
    f_cita = ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 25)
    f_cta = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 23)

    ass_esc = (path_ass or "").replace("\\", "/").replace(":", "\\:")
    use_ass = bool(path_ass and os.path.exists(path_ass))

    inputs = [
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
        "-i", path_mp3,
        "-i", sfx_wav,
    ] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else [])

    if audio_marcha:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,adelay=200|200,apad,atrim=0:{dur_total:.2f},volume=1.35[voz];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},volume=0.55[sfx];"
            f"[3:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},afade=t=in:st=0:d=0.6,afade=t=out:st={max(0.5, dur_total-1.6):.2f}:d=1.6,volume=0.16[mar];"
            "[voz][sfx][mar]amix=inputs=3:duration=longest,volume=1.8[aout]"
        )
    else:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,adelay=200|200,apad,atrim=0:{dur_total:.2f},volume=1.35[voz];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},volume=0.55[sfx];"
            "[voz][sfx]amix=inputs=2:duration=longest,volume=1.5[aout]"
        )

    vf = f"[0:v]ass='{ass_esc}'[vout]" if use_ass else "[0:v]copy[vout]"
    proc = subprocess.Popen(
        ["ffmpeg", "-y", *inputs, "-filter_complex", f"{vf};{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out_mp4],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    # Puntos finales del legajo en perspectiva 2.5D sobre la mesa
    dst_final = np.array([[138, 325], [942, 342], [978, 1415], [102, 1398]], dtype=np.float32)
    dst_inicio = np.array([[360, 820], [720, 820], [920, 1395], [160, 1395]], dtype=np.float32)

    try:
        for f_idx in range(total_frames):
            t_sec = f_idx / float(fps)
            prog = f_idx / max(1, total_frames - 1)

            # 1) Primeros 2.0 segundos: despliegue 3D del documento
            if t_sec < 2.0:
                p_unfold = 1.0 - (1.0 - t_sec / 2.0) ** 3
                cur_pts = dst_inicio + (dst_final - dst_inicio) * p_unfold
            else:
                # Respiración 2.5D sutil tras el despliegue
                sway_x = 10.0 * math.sin((t_sec - 2.0) * 0.55)
                sway_y = 7.0 * math.cos((t_sec - 2.0) * 0.42)
                cur_pts = dst_final + np.array([[sway_x, sway_y], [sway_x, -sway_y * 0.5], [-sway_x * 0.4, sway_y], [-sway_x * 0.4, -sway_y]], dtype=np.float32)

            warped = _warp_documento_3d(doc_rgba, W, H, cur_pts)
            alpha = warped[:, :, 3:4].astype(np.float32) / 255.0

            canvas = mesa_base.astype(np.float32)
            # Sombra proyectada suave bajo el legajo
            sh_x, sh_y = 14, 18
            shadow_mask = np.zeros((H, W, 1), dtype=np.float32)
            shadow_mask[sh_y:, sh_x:, 0] = alpha[:H - sh_y, :W - sh_x, 0] * 0.46
            canvas *= (1.0 - shadow_mask)
            canvas = canvas * (1.0 - alpha) + warped[:, :, :3].astype(np.float32) * alpha

            # 2) Foco de luz direccional dinámico y viñeteado móvil sobre firmas/sellos
            if t_sec >= 1.6:
                spot_mix = min(1.0, (t_sec - 1.6) / 1.0)
                # Trayectoria deliberada: cabecera -> sello parroquial (inf-der) -> firma (inf-izq) -> barrido
                t_ins = max(0.0, t_sec - 2.0)
                lx = 540.0 + 250.0 * math.sin(t_ins * 0.85) + 75.0 * math.cos(t_ins * 1.6)
                ly = 880.0 + 290.0 * math.sin(t_ins * 0.62 - 0.7)
                sx = 1.0 + 0.08 * math.sin(t_ins)
                dist2 = ((gx - lx) / (260.0 * sx)) ** 2 + ((gy - ly) / 220.0) ** 2
                beam = np.exp(-0.75 * dist2)
                # Sombra direccional opuesta al foco
                vignette = np.clip(0.30 + 0.92 * beam, 0.28, 1.24)
                light_low = np.stack([vignette * 1.05, vignette * 1.00, vignette * 0.91], axis=2)
                light_low = (1.0 - spot_mix) + spot_mix * light_low

                if cv2 is not None:
                    light_full = cv2.resize(light_low, (W, H), interpolation=cv2.INTER_LINEAR)
                else:
                    light_img = Image.fromarray(np.clip(light_low * 128.0, 0, 255).astype(np.uint8)).resize((W, H), Image.Resampling.BILINEAR)
                    light_full = np.array(light_img, dtype=np.float32) / 128.0
                canvas = np.clip(canvas * light_full, 0, 255)
            else:
                lx, ly = 540.0, 900.0

            pil = Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8))
            draw = ImageDraw.Draw(pil)

            # Marcador sutil de inspección cuando el foco pasa por zonas de firma/sello
            if 2.5 <= t_sec <= 11.0 and ((int(t_sec * 10) % 28) < 16):
                ix, iy = int(lx), int(ly)
                draw.ellipse([(ix - 95, iy - 95), (ix + 95, iy + 95)], outline="#D4AF37", width=3)
                draw.text((ix, iy + 112), "SELLO / RÚBRICA ORIGINAL", fill="#F5E6C4", font=f_kicker, anchor="mm")

            # Encabezado y pie de archivo
            draw.rectangle([(36, 36), (1044, 1884)], outline="#C9A44C", width=3)
            draw.rectangle([(52, 52), (1028, 250)], fill="#1B1310", outline="#C9A44C", width=2)
            draw.text((84, 84), f"EXAMEN DOCUMENTAL • {(periodico or 'ARCHIVO').upper()} ({fecha_doc})"[:50], fill="#D4AF37", font=f_kicker)
            draw.text((84, 130), titular.upper(), fill="#F7F0E2", font=f_tit)
            draw.text((84, 196), (cofradia or "Archivo Histórico de Murcia")[:44], fill="#CFC2B0", font=f_cita)

            idx_cita = min(len(citas) - 1, int(prog * len(citas)))
            draw.rectangle([(52, 1445), (1028, 1538)], fill="#160F0D", outline="#C9A44C", width=2)
            draw.text((540, 1492), citas[idx_cita][:64], fill="#F5F0E6", font=f_cita, anchor="mm")

            if prog > 0.72:
                draw.rounded_rectangle([(140, 1742), (940, 1818)], radius=24, fill="#5E1E1D", outline="#D4AF37", width=2)
                draw.text((540, 1780), "📩 Guarda y envía DM «ORIGINAL» para recibir el folio", fill="#F5F0E6", font=f_cta, anchor="mm")

            proc.stdin.write(np.array(pil).tobytes())
        proc.stdin.close()
        proc.wait()
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()


def ejecutar_modo_lab(modo: str, *args, **kwargs):
    m = (modo or "").strip().upper()
    if m == "HEMEROTECA_LUPA_VIVA":
        return construir_hemeroteca_lupa_viva(*args, **kwargs)
    if m == "EXAMEN_DOCUMENTAL_ARCHIVO":
        return construir_examen_documental_archivo(*args, **kwargs)
    raise RuntimeError(f"Modo Lab no registrado: {modo}")
