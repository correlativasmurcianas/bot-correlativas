import re
from PIL import Image
import herramientas_lab as hl

MODO_ID = "HEMEROTECA_POPOUT_OCR"
MODO_META = {
    "nombre": "🔎 Hemeroteca Pop‑out OCR (Lab)",
    "descripcion": "Zoom dinámico y pop‑out sincronizado con cada frase del SRT sobre el periódico."
}

def _parse_srt(path):
    entries = []
    try:
        with open(path, encoding="utf-8") as f:
            blocks = f.read().strip().split("\n\n")
        for blk in blocks:
            lines = blk.splitlines()
            if len(lines) >= 3:
                times = lines[1]
                start_str = times.split(" --> ")[0].replace(",", ".")
                h, m, s = start_str.split(":")
                start = int(h) * 3600 + int(m) * 60 + float(s)
                text = " ".join(lines[2:])
                entries.append((start, text))
    except Exception:
        pass
    return entries

def construir(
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
    cajas_resaltar = []
    if orig_img is not None and path_srt:
        for inicio, frase in _parse_srt(path_srt):
            caja = hl.localizar_cajas_palabras_ocr(orig_img, frase)
            if caja:
                cajas_resaltar.append({"inicio": inicio, "caja": caja, "texto": frase})
    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="prensa_macro",
        orig_img=orig_img,
        lamina_imgs=lamina_imgs,
        logo_img=logo_img,
        escudo_img=escudo_img,
        cofradia=cofradia,
        periodico=periodico,
        fecha_doc=fecha_doc,
        laminas_texto=laminas_texto,
        path_mp3=path_mp3,
        path_srt=path_srt,
        dur_audio=dur_audio,
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        cajas_resaltar=cajas_resaltar,
    )

construir_hemeroteca_popout_ocr = construir