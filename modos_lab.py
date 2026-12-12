import math
import os
import re
import subprocess
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import estudio_vivo as ev

MODOS_DISPONIBLES_LAB = {
    "HEMEROTECA_LUPA_VIVA": {
        "nombre": "🔍 Hemeroteca Lupa Viva (Lab)",
        "descripcion": "Apertura rápida 0.3s con recorte ampliado y barrido de subrayado rojo sobre el documento real + subtítulos de alto contraste.",
    },
    "HEMEROTECA_FORENSE_V2": {
        "nombre": "🔬 Hemeroteca Forense V2 (Lab)",
        "descripcion": "Investigación pericial: Zoom crash 1.0->2.3x (0-1.5s), subrayado edding amarillo translúcido (1.5-3s), lupa óptica 1.4x y badge EXPEDIENTE HEMEROTECA.",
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


def construir_hemeroteca_forense_v2(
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
    """Modo Hemeroteca Forense V2: Zoom crash initial (0-1.5s), resalte amarillo edding (1.5-3s), y lupa pericial (3s+)."""
    W, H = 1080, 1920
    fps = 30
    dur_total = min(88.0, max(dur_audio + 2.0, 18.0))
    total_frames = int(math.ceil(dur_total * fps))

    base_doc = (orig_img or (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (W, H), "#EAE4D8"))).convert("RGB")
    doc_w, doc_h = 980, 1200
    doc_img = base_doc.resize((doc_w, doc_h), Image.Resampling.LANCZOS)
    doc_arr = np.array(doc_img, dtype=np.float32)

    titular = str((laminas_texto[0] if laminas_texto else {}).get("titulo") or cofradia).strip()[:48]
    citas = []
    for lt in (laminas_texto or []):
        m = re.search(r"«([^»]{12,110})»", str(lt.get("cuerpo") or ""))
        if m:
            citas.append(f"«{m.group(1)}»")
    if not citas:
        citas = [f"{periodico} • {fecha_doc}".strip(" •") or "Documento Histórico de Murcia"]

    f_kicker = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 22)
    f_tit = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 38)
    f_cita = ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 25)
    f_badge = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 20)
    f_cta = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 24)

    fondo_base = np.full((H, W, 3), (18, 14, 12), dtype=np.uint8)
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

    lens_r = 170
    lens_dia = lens_r * 2
    y_grid, x_grid = np.ogrid[-lens_r:lens_r, -lens_r:lens_r]
    lens_mask = (x_grid**2 + y_grid**2) <= lens_r**2

    try:
        for f_idx in range(total_frames):
            t = f_idx / float(fps)
            prog = f_idx / max(1, total_frames - 1)
            canvas = fondo_base.copy()

            # 1) Frame 0-1.5s: Zoom crash 1.0 -> 2.3x
            if t <= 1.5:
                p_zoom = t / 1.5
                scale = 1.0 + 1.3 * (1.0 - math.pow(1.0 - p_zoom, 2))
            else:
                scale = 1.15 + 0.05 * math.sin((t - 1.5) * 0.8)

            cw = int(doc_w / scale)
            ch = int(doc_h / scale)
            cx = int(doc_w * 0.5)
            cy = int(doc_h * 0.35)
            x1 = max(0, min(doc_w - cw, cx - cw // 2))
            y1 = max(0, min(doc_h - ch, cy - ch // 2))

            crop_doc = doc_arr[y1:y1 + ch, x1:x1 + cw]
            rendered_doc = np.array(
                Image.fromarray(crop_doc.astype(np.uint8)).resize((doc_w, doc_h), Image.Resampling.BILINEAR),
                dtype=np.float32
            )

            # 2) Seg 1.5-3.0s: Resaltado amarillo translúcido (#FFE800 con alpha 0.45)
            if t >= 1.5:
                p_hl = min(1.0, (t - 1.5) / 1.5)
                hl_width = int(doc_w * 0.75 * p_hl)
                if hl_width > 10:
                    y_h1, y_h2 = int(doc_h * 0.38), int(doc_h * 0.44)
                    x_h1 = int(doc_w * 0.12)
                    x_h2 = min(doc_w, x_h1 + hl_width)
                    sub_region = rendered_doc[y_h1:y_h2, x_h1:x_h2]
                    yellow_tint = np.array([1.0, 0.91, 0.0], dtype=np.float32) * 0.45 + 0.55
                    rendered_doc[y_h1:y_h2, x_h1:x_h2] = np.clip(sub_region * yellow_tint, 0, 255)

            # 3) Seg 3.0+: Lupa pericial 1.4x con borde cobrizo
            lx, ly = int(doc_w * 0.5), int(doc_h * 0.5)
            if t >= 3.0:
                t_lupa = t - 3.0
                lx = int(doc_w * 0.3 + doc_w * 0.4 * math.sin(t_lupa * 0.7))
                ly = int(doc_h * 0.4 + doc_h * 0.25 * math.cos(t_lupa * 0.5))

                l_crop_w = int(lens_dia / 1.4)
                l_crop_h = int(lens_dia / 1.4)
                lx1 = max(0, min(doc_w - l_crop_w, lx - l_crop_w // 2))
                ly1 = max(0, min(doc_h - l_crop_h, ly - l_crop_h // 2))

                zoom_patch = np.array(
                    Image.fromarray(rendered_doc[ly1:ly1 + l_crop_h, lx1:lx1 + l_crop_w].astype(np.uint8))
                    .resize((lens_dia, lens_dia), Image.Resampling.BILINEAR),
                    dtype=np.float32
                )

                ly1_c = max(0, ly - lens_r)
                ly2_c = min(doc_h, ly + lens_r)
                lx1_c = max(0, lx - lens_r)
                lx2_c = min(doc_w, lx + lens_r)

                my1 = ly1_c - (ly - lens_r)
                my2 = my1 + (ly2_c - ly1_c)
                mx1 = lx1_c - (lx - lens_r)
                mx2 = mx1 + (lx2_c - lx1_c)

                if my2 > my1 and mx2 > mx1:
                    m_sub = lens_mask[my1:my2, mx1:mx2]
                    target_patch = rendered_doc[ly1_c:ly2_c, lx1_c:lx2_c]
                    source_patch = zoom_patch[my1:my2, mx1:mx2]
                    target_patch[m_sub] = source_patch[m_sub]
                    rendered_doc[ly1_c:ly2_c, lx1_c:lx2_c] = target_patch

            doc_final_np = np.clip(rendered_doc, 0, 255).astype(np.uint8)
            canvas[250:1450, 50:1030] = doc_final_np

            pil = Image.fromarray(canvas)
            draw = ImageDraw.Draw(pil)

            if t >= 3.0:
                l_screen_x = 50 + lx
                l_screen_y = 250 + ly
                draw.ellipse(
                    [(l_screen_x - lens_r, l_screen_y - lens_r), (l_screen_x + lens_r, l_screen_y + lens_r)],
                    outline="#B87333", width=6
                )
                draw.ellipse(
                    [(l_screen_x - lens_r + 2, l_screen_y - lens_r + 2), (l_screen_x + lens_r - 2, l_screen_y + lens_r - 2)],
                    outline="#D4AF37", width=2
                )

            draw.rectangle([(36, 36), (1044, 1884)], outline="#D4AF37", width=3)
            draw.rectangle([(50, 52), (1030, 230)], fill="#EFE8DA", outline="#5B2C2B", width=3)
            draw.rectangle([(70, 70), (330, 102)], fill="#5B2C2B")
            draw.text((200, 86), "EXPEDIENTE HEMEROTECA", fill="#F5F0E6", font=f_badge, anchor="mm")
            draw.text((350, 86), f"• {periodico.upper()} ({fecha_doc})"[:36], fill="#6A1B1A", font=f_kicker, anchor="lm")
            draw.text((70, 132), titular.upper(), fill="#1C1412", font=f_tit)

            idx_cita = min(len(citas) - 1, int(prog * len(citas)))
            draw.rectangle([(50, 1470), (1030, 1585)], fill="#140B0A", outline="#D4AF37", width=2)
            draw.text((540, 1527), citas[idx_cita][:64], fill="#F5F0E6", font=f_cita, anchor="mm")

            if prog > 0.78:
                draw.rounded_rectangle([(190, 1745), (890, 1815)], radius=24, fill="#6A1B1A", outline="#D4AF37", width=2)
                draw.text((540, 1780), "📂 Comenta «ARCHIVO» para el original", fill="#F5F0E6", font=f_cta, anchor="mm")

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
    elif m == "HEMEROTECA_FORENSE_V2":
        return construir_hemeroteca_forense_v2(*args, **kwargs)
    raise RuntimeError(f"Modo Lab no registrado: {modo}")
