import math
import os
import re
import subprocess
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont
import estudio_vivo as ev

MODOS_DISPONIBLES_LAB = {
    "HEMEROTECA_LUPA_VIVA": {
        "nombre": "🔍 Hemeroteca Lupa Viva (Lab)",
        "descripcion": "Apertura rápida 0.3s con recorte ampliado y barrido de subrayado rojo sobre el documento real + subtítulos de alto contraste.",
    },
    "EXPEDIENTE_SECRETO_CLARABOYA": {
        "nombre": "🕵️ Expediente Secreto Claraboya (Lab)",
        "descripcion": "Mesa de investigación en penumbra con haz cenital dinámico (Bézier), estampado de sello parroquial en t=1.2s y marcador 'Murcia, 1936-1939' con micro-vibración.",
    },
}


def listar_modos_lab() -> list[dict]:
    return [
        {"id": k, "nombre": v["nombre"], "descripcion": v["descripcion"]}
        for k, v in MODOS_DISPONIBLES_LAB.items()
    ]


def soporta_modo(modo: str) -> bool:
    return (modo or "").strip().upper() in MODOS_DISPONIBLES_LAB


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


def _generar_sello_rojo(tamano: int = 240, texto: str = "ARCHIVUM DIOCESANUM") -> Image.Image:
    sello = Image.new("RGBA", (tamano, tamano), (0, 0, 0, 0))
    draw = ImageDraw.Draw(sello)
    c = tamano // 2
    r = tamano // 2 - 12
    red = (180, 28, 28, 220)
    draw.ellipse([(c - r, c - r), (c + r, c + r)], outline=red, width=6)
    draw.ellipse([(c - r + 12, c - r + 12), (c + r - 12, c + r - 12)], outline=red, width=2)
    f_sello = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 18)
    draw.text((c, c - 24), "CONFIDENCIAL", fill=red, font=f_sello, anchor="mm")
    draw.text((c, c), "EXPOLIO 1936", fill=red, font=f_sello, anchor="mm")
    draw.text((c, c + 24), texto[:20].upper(), fill=red, font=f_sello, anchor="mm")
    return sello


def construir_expediente_secreto_claraboya(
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
    """Modo Expediente Secreto Claraboya: Mesa de investigación en penumbra con haz cenital dinámico, estampación de sello y marcador de época."""
    W, H = 1080, 1920
    fps = 30
    dur_total = min(88.0, max(dur_audio + 2.0, 18.0))
    total_frames = int(math.ceil(dur_total * fps))

    doc_img = (orig_img or (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (W, H), "#C8BCA8"))).convert("RGB")
    doc_resized = np.array(doc_img.resize((960, 1380), Image.Resampling.LANCZOS))

    # 1) Capa base: fondo oscuro de terciopelo/madera vieja (brillo 0.2)
    fondo_base = np.zeros((H, W, 3), dtype=np.uint8)
    fondo_base[:, :] = (20, 14, 10)
    # Insertar el documento al centro con brillo atenuado (0.2)
    y0, x0 = 260, 60
    fondo_base[y0:y0 + 1380, x0:x0 + 960] = (doc_resized.astype(np.float32) * 0.22).astype(np.uint8)

    # Puntos Bezier para el movimiento de la luz cenital/lupa por la mesa de evidencias
    P0 = np.array([320.0, 480.0])
    P1 = np.array([850.0, 720.0])
    P2 = np.array([280.0, 1350.0])
    P3 = np.array([540.0, 960.0])

    sello_base = _generar_sello_rojo(260, cofradia or "MURCIA")

    f_kicker = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 22)
    f_tit = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 36)
    f_stamp_tag = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 26)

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

    stamp_frame_target = int(1.2 * fps)

    try:
        for f_idx in range(total_frames):
            t = f_idx / max(1, total_frames - 1)

            # 4) Perlin-like micro-vibración de cámara (sine combination)
            vib_x = int(math.sin(f_idx * 0.4) * 3 + math.cos(f_idx * 0.9) * 2)
            vib_y = int(math.cos(f_idx * 0.5) * 3 + math.sin(f_idx * 1.1) * 2)

            # 2) Máscara elíptica radial dinámica (luz cenital) por trayecto Bézier
            bt = (1 - t) ** 3 * P0 + 3 * (1 - t) ** 2 * t * P1 + 3 * (1 - t) * t ** 2 * P2 + t ** 3 * P3
            cx, cy = int(bt[0]), int(bt[1])

            # Generar foco con gradiente gaussiano
            spotlight = np.zeros((H, W), dtype=np.float32)
            cv2.ellipse(spotlight, (cx, cy), (280, 220), 15.0, 0, 360, 1.0, -1)
            spotlight = cv2.GaussianBlur(spotlight, (201, 201), 75)
            spotlight = np.clip(spotlight * 0.85 + 0.15, 0.15, 1.0)
            spot_3d = np.dstack([spotlight] * 3)

            # Aplicar iluminador sobre fondo base de penumbra
            canvas_lit = np.clip(fondo_base.astype(np.float32) * spot_3d, 0, 255).astype(np.uint8)

            pil = Image.fromarray(canvas_lit)
            draw = ImageDraw.Draw(pil)

            # 3) Superposición de sello rojo parroquial con animación de estampado en t=1.2s
            if f_idx >= stamp_frame_target:
                dt_stamp = (f_idx - stamp_frame_target) / float(fps)
                if dt_stamp < 0.25:
                    scale_factor = 2.4 - (dt_stamp / 0.25) * 1.4
                    rot_angle = (1.0 - (dt_stamp / 0.25)) * 30.0
                else:
                    scale_factor = 1.0
                    rot_angle = 0.0

                sello_cur = sello_base.rotate(rot_angle, resample=Image.Resampling.BICUBIC, expand=True)
                sw, sh = int(sello_cur.width * scale_factor), int(sello_cur.height * scale_factor)
                if sw > 10 and sh > 10:
                    sello_scaled = sello_cur.resize((sw, sh), Image.Resampling.LANCZOS)
                    pos_sello = (680 + vib_x - sw // 2, 420 + vib_y - sh // 2)
                    pil.paste(sello_scaled, pos_sello, sello_scaled)

            # Marco del expediente confidencial
            draw.rectangle([(30 + vib_x, 30 + vib_y), (1050 + vib_x, 1890 + vib_y)], outline="#4A3B32", width=3)
            draw.rectangle([(50 + vib_x, 50 + vib_y), (1030 + vib_x, 210 + vib_y)], fill="#120D0A", outline="#8B0000", width=2)

            titular = str((laminas_texto[0] if laminas_texto else {}).get("titulo") or cofradia).strip()[:42]
            draw.text((80 + vib_x, 80 + vib_y), "EXPEDIENTE CLASIFFICADO • ARCHIVO HISTÓRICO", fill="#B22222", font=f_kicker)
            draw.text((80 + vib_x, 120 + vib_y), titular.upper(), fill="#E8DDD3", font=f_tit)

            # 4) Marcador temporal obligatorio con micro-vibración
            draw.rectangle([(60 + vib_x, 1780 + vib_y), (520 + vib_x, 1850 + vib_y)], fill="#180000", outline="#B22222", width=2)
            draw.text((80 + vib_x, 1800 + vib_y), "📍 Murcia, 1936-1939", fill="#F5E6D3", font=f_stamp_tag)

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
    elif m == "EXPEDIENTE_SECRETO_CLARABOYA":
        return construir_expediente_secreto_claraboya(*args, **kwargs)
    raise RuntimeError(f"Modo Lab no registrado: {modo}")
