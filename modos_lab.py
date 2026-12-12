import math
import os
import re
import subprocess
import numpy as np
from PIL import Image, ImageDraw, ImageOps
import estudio_vivo as ev

MODOS_DISPONIBLES_LAB = {
    "HEMEROTECA_LUPA_VIVA": {
        "nombre": "🔍 Hemeroteca Lupa Viva (Lab)",
        "descripcion": "Apertura rápida 0.3s con recorte ampliado y barrido de subrayado rojo sobre el documento real + subtítulos de alto contraste.",
    },
    "ARCHIVO_CHOQUE_9_16": {
        "nombre": "⚡ Archivo Choque 9:16 (Lab)",
        "descripcion": "Reel vertical 1080x1920 (16-22s) en 5 beats rápidos con zoom dinámico, recortes rotados a -3°, subrayados amarillos y cierre en pantalla partida con CTA 'ARCHIVO'.",
    }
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


def construir_archivo_choque_9_16(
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
    """Reel vertical de alta retención de 16-22s estructurado en 5 tarjetas rápidas."""
    W, H = 1080, 1920
    fps = 30
    # Duración estricta entre 16 y 22 segundos
    dur_total = min(22.0, max(16.0, dur_audio + 1.0 if dur_audio > 0 else 18.0))
    total_frames = int(math.ceil(dur_total * fps))

    doc_pil = (orig_img or (lamina_imgs[0] if lamina_imgs else Image.new("RGB", (W, H), "#EAE4D8"))).convert("RGB")
    fotos = [img.convert("RGB") for img in (lamina_imgs or [doc_pil])]

    # Fuentes
    f_gancho = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 46)
    f_kicker = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 22)
    f_subtit = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 36)
    f_cta = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 30)

    # Titular provocador de máx 6 palabras
    raw_tit = (laminas_texto[0].get("titulo") if laminas_texto else cofradia) or "DOCUMENTO INÉDITO REVELADO"
    palabras_tit = raw_tit.strip().split()
    titular_gancho = " ".join(palabras_tit[:6]).upper()

    # Cierre / Año para CTA
    anio_match = re.search(r"\b(18\d{2}|19\d{2})\b", fecha_doc or "")
    anio_doc = anio_match.group(1) if anio_match else "1897"

    ass_esc = path_ass.replace("\\", "/").replace(":", "\\:")
    use_ass = bool(path_ass and os.path.exists(path_ass))

    inputs = [
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-i", path_mp3,
    ] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else [])

    idx_m = 2 if audio_marcha else None
    af = (
        f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,adelay=100|100,apad,atrim=0:{dur_total:.2f},volume=1.4[voz];"
        + (f"[{idx_m}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},afade=t=in:st=0:d=0.4,afade=t=out:st={max(0.5, dur_total-1.5):.2f}:d=1.5,volume=0.20[mar];[voz][mar]amix=inputs=2:duration=longest,volume=1.8[aout]" if idx_m else "[voz]volume=1.5[aout]")
    )
    vf = f"[0:v]ass='{ass_esc}'[vout]" if use_ass else "[0:v]copy[vout]"
    proc = subprocess.Popen(
        ["ffmpeg", "-y", *inputs, "-filter_complex", f"{vf};{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out_mp4],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    # Preparación de recortes
    # Recorte de cabecera en ángulo -3 grados
    cabecera_crop = ImageOps.fit(doc_pil, (900, 360), method=Image.Resampling.LANCZOS)
    cabecera_rot = cabecera_crop.rotate(-3, expand=True, resample=Image.Resampling.BICUBIC)

    try:
        for f_idx in range(total_frames):
            t = f_idx / fps
            canvas = Image.new("RGB", (W, H), (15, 12, 10))
            draw = ImageDraw.Draw(canvas)

            # --- BEAT 1 (0.0s - 2.5s): Gancho visual en B&N con zoom 1.0 -> 1.18 y rotación --- #
            if t < 2.5:
                prog_b1 = t / 2.5
                zoom = 1.0 + 0.18 * prog_b1
                zw, zh = int(W * zoom), int(H * zoom)

                foto_bg = ImageOps.fit(fotos[0], (zw, zh), method=Image.Resampling.LANCZOS).convert("L").convert("RGB")
                cx, cy = (zw - W) // 2, (zh - H) // 2
                canvas.paste(foto_bg.crop((cx, cy, cx + W, cy + H)), (0, 0))

                # Viñeta oscura
                draw.rectangle([(0, 0), (W, H)], fill=None, outline=None)
                vignette = Image.new("RGBA", (W, H), (0, 0, 0, 160))
                canvas.paste(vignette, (0, 0), vignette)

                # Overlay cabecera rotada
                rot_w, rot_h = cabecera_rot.size
                rx = (W - rot_w) // 2
                canvas.paste(cabecera_rot, (rx, 340))

                # Titular provocador
                draw.rectangle([(60, 800), (1020, 1040)], fill=(20, 10, 8, 220))
                draw.text((W // 2, 920), titular_gancho, fill="#F5EAD4", font=f_gancho, anchor="mm")
                draw.text((W // 2, 750), f"HEMEROTECA DE MURCIA • {fecha_doc}".upper(), fill="#D4AF37", font=f_kicker, anchor="mm")

            # --- BEATS 2-4 (2.5s - 15.0s): Cortes dinámicos cada 3.5s con subrayado y fotos full --- #
            elif t < 15.0:
                rel_t = t - 2.5
                beat_idx = int(rel_t // 3.5)  # 0, 1, 2
                beat_t = rel_t % 3.5

                # Transición de Wipe horizontal rápido (8 frames = 0.26s al inicio del beat)
                wipe_px = W
                if beat_t < 0.26 and beat_idx > 0:
                    wipe_px = int(W * (beat_t / 0.26))

                if beat_idx % 2 == 0:
                    # Fragmento de prensa subrayado en amarillo translúcido
                    doc_resized = ImageOps.fit(doc_pil, (W, H), method=Image.Resampling.LANCZOS)
                    canvas.paste(doc_resized, (0, 0))

                    # Subrayado animado
                    p_sub = min(1.0, beat_t / 2.0)
                    sub_w = int(820 * p_sub)
                    overlay_sub = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                    d_sub = ImageDraw.Draw(overlay_sub)
                    d_sub.rectangle([(130, 880), (130 + sub_w, 940)], fill=(255, 235, 59, 140))
                    canvas.paste(overlay_sub, (0, 0), overlay_sub)

                    # Subtítulo tercio inferior
                    draw.rectangle([(50, 1480), (1030, 1640)], fill=(15, 10, 8, 230), outline="#D4AF37", width=2)
                    txt_cuerpo = (laminas_texto[min(beat_idx, len(laminas_texto) - 1)].get("cuerpo") if laminas_texto else periodico) or ""
                    draw.text((W // 2, 1560), txt_cuerpo[:48], fill="#F5F0E6", font=f_subtit, anchor="mm")
                else:
                    # Foto de época full screen
                    idx_f = min(beat_idx, len(fotos) - 1)
                    foto_full = ImageOps.fit(fotos[idx_f], (W, H), method=Image.Resampling.LANCZOS)
                    canvas.paste(foto_full, (0, 0))

                    draw.rectangle([(50, 1480), (1030, 1640)], fill=(15, 10, 8, 230), outline="#D4AF37", width=2)
                    txt_tit = (laminas_texto[min(beat_idx, len(laminas_texto) - 1)].get("titulo") if laminas_texto else cofradia) or ""
                    draw.text((W // 2, 1560), txt_tit[:44], fill="#F5F0E6", font=f_subtit, anchor="mm")

                # Aplicar wipe si corresponde
                if wipe_px < W:
                    prev_canvas = Image.new("RGB", (W, H), (20, 15, 12))
                    canvas.paste(prev_canvas, (wipe_px, 0))

            # --- BEAT 5 (15.0s - final): Pantalla partida + CTA directo --- #
            else:
                # Mitad superior: Documento real
                doc_top = ImageOps.fit(doc_pil, (1080, 900), method=Image.Resampling.LANCZOS)
                canvas.paste(doc_top, (0, 0))

                # Mitad inferior: Foto de época
                foto_bot = ImageOps.fit(fotos[-1], (1080, 1020), method=Image.Resampling.LANCZOS)
                canvas.paste(foto_bot, (0, 900))

                # Línea divisoria dorada
                draw.line([(0, 900), (W, 900)], fill="#D4AF37", width=6)

                # Tarjeta CTA en tercio inferior
                draw.rounded_rectangle([(70, 1520), (1010, 1780)], radius=20, fill=(106, 27, 26, 240), outline="#D4AF37", width=3)
                draw.text((W // 2, 1600), "📌 GUÁRDALO Y COMENTA", fill="#F5F0E6", font=f_cta, anchor="mm")
                draw.text((W // 2, 1690), f"«ARCHIVO» para recibir el PDF de {anio_doc}", fill="#FDF0CD", font=f_subtit, anchor="mm")

            proc.stdin.write(np.array(canvas).tobytes())
        proc.stdin.close()
        proc.wait()
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()


def ejecutar_modo_lab(modo: str, *args, **kwargs):
    m = (modo or "").strip().upper()
    if m == "HEMEROTECA_LUPA_VIVA":
        return construir_hemeroteca_lupa_viva(*args, **kwargs)
    elif m == "ARCHIVO_CHOQUE_9_16":
        return construir_archivo_choque_9_16(*args, **kwargs)
    raise RuntimeError(f"Modo Lab no registrado: {modo}")
