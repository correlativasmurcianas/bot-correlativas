import math
import os
import re
import subprocess
import cv2
import numpy as np
from PIL import Image, ImageDraw
import estudio_vivo as ev

MODOS_DISPONIBLES_LAB = {
    "HEMEROTECA_LUPA_VIVA": {
        "nombre": "🔍 Hemeroteca Lupa Viva (Lab)",
        "descripcion": "Apertura rápida 0.3s con recorte ampliado, barrido de subrayado rojo sobre líneas reales de tinta, logo corporativo y subtítulos sin solape.",
    }
}


def listar_modos_lab() -> list[dict]:
    return [
        {"id": k, "nombre": v["nombre"], "descripcion": v["descripcion"]}
        for k, v in MODOS_DISPONIBLES_LAB.items()
    ]


def soporta_modo(modo: str) -> bool:
    return (modo or "").strip().upper() in MODOS_DISPONIBLES_LAB


def _detectar_bandas_tinta_y(img_rgb: np.ndarray, h_dest: int = 1140) -> list[int]:
    """Detecta las 3 coordenadas Y con mayor densidad real de texto impreso en el recorte."""
    try:
        gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
        tinta = (gray < 135).astype(np.float32)
        perfil = np.mean(tinta, axis=1)
        margen = max(40, int(h_dest * 0.12))
        cands = []
        for y in range(margen, h_dest - margen, 95):
            sc = float(np.mean(perfil[max(0, y - 16):min(h_dest, y + 16)]))
            cands.append((sc, y))
        cands.sort(reverse=True)
        ys = sorted(y for _, y in cands[:3])
        return ys if len(ys) == 3 else [int(h_dest * 0.28), int(h_dest * 0.48), int(h_dest * 0.68)]
    except Exception:
        return [int(h_dest * 0.28), int(h_dest * 0.48), int(h_dest * 0.68)]


def _preparar_logo_circular(logo_img: Image.Image | None, size: int = 86) -> Image.Image | None:
    if logo_img is None:
        return None
    im = logo_img.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out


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
    """Modo de alto ritmo: gancho visual inmediato sobre el periódico real con subrayado sobre líneas reales y logo."""
    W, H = 1080, 1920
    fps = 30
    dur_total = min(88.0, max(dur_audio + 2.0, 18.0))
    total_frames = int(math.ceil(dur_total * fps))

    base_doc = (orig_img or (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (W, H), "#EAE4D8"))).convert("RGB")
    arr_doc = np.array(base_doc.resize((1200, 1600), Image.Resampling.LANCZOS))
    escena_doc = ev.Escena25D(arr_doc, ev.estimar_profundidad_25d(arr_doc), 980, 1140, base_zoom=1.06)

    fr_ini = escena_doc.frame(0.0, amp_x=0.0, amp_y=0.0, zoom_extra=0.0)
    bandas_y = [270 + y for y in _detectar_bandas_tinta_y(fr_ini, 1140)]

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
    f_cta = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 23)
    logo_circ = _preparar_logo_circular(logo_img or escudo_img, 82)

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
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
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
                y_line = bandas_y[(f_idx // int(2.8 * fps)) % len(bandas_y)]
                roi = canvas[y_line:y_line + 30, 180:180 + rw].astype(np.float32)
                red = np.array([210.0, 45.0, 35.0], dtype=np.float32)
                canvas[y_line:y_line + 30, 180:180 + rw] = np.clip(roi * 0.65 + red * 0.35, 0, 255).astype(np.uint8)

            pil = Image.fromarray(canvas)
            draw = ImageDraw.Draw(pil)
            draw.rectangle([(36, 36), (1044, 1884)], outline="#D4AF37", width=3)
            draw.rectangle([(50, 52), (1030, 252)], fill="#EDE1C8", outline="#6E2625", width=3)
            draw.text((84, 86), f"HEMEROTECA VIVA • {periodico.upper()} ({fecha_doc})"[:50], fill="#6A1B1A", font=f_kicker)
            draw.text((84, 134), titular.upper(), fill="#241915", font=f_tit)
            draw.text((84, 198), (cofradia or "Murcia")[:42], fill="#5A4A42", font=f_cita)

            idx_cita = min(len(citas) - 1, int(prog * len(citas)))
            draw.rectangle([(50, 1425), (1030, 1515)], fill="#160B0A", outline="#D4AF37", width=2)
            draw.text((540, 1470), citas[idx_cita][:64], fill="#F5F0E6", font=f_cita, anchor="mm")

            if logo_circ is not None:
                pil.paste(logo_circ, (62, 1774), logo_circ)

            if prog > 0.78:
                draw.rounded_rectangle([(200, 1785), (960, 1848)], radius=22, fill="#6A1B1A", outline="#D4AF37", width=2)
                draw.text((580, 1816), "📂 Comenta «ARCHIVO» para el original", fill="#F5F0E6", font=f_cta, anchor="mm")

            proc.stdin.write(np.array(pil).tobytes())
        proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            err_ff = (proc.stderr.read() or b"").decode("utf-8", errors="ignore")[-400:]
            raise RuntimeError(f"FFmpeg falló ({ret}): {err_ff}")
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()


def ejecutar_modo_lab(modo: str, *args, **kwargs):
    m = (modo or "").strip().upper()
    if m == "HEMEROTECA_LUPA_VIVA":
        return construir_hemeroteca_lupa_viva(*args, **kwargs)
    raise RuntimeError(f"Modo Lab no registrado: {modo}")