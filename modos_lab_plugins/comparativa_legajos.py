from __future__ import annotations

import re

from PIL import Image

import herramientas_lab as hl

MODO_ID = "COMPARATIVA_LEGAJOS"
MODO_META = {
    "nombre": "🗂️ Expediente Notarial",
    "descripcion": "Sello de año con impacto en 0.3s y carpetas de archivo con perspectiva suave que recorren cada página o lámina documental.",
    "estilo": "comparativa_archivo",
    "prioridad": 70,
}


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
    citas = []
    for lt in (laminas_texto or []):
        m = re.search(r"[«\"]([^»\"]{12,120})[»\"]", str((lt or {}).get("cuerpo") or ""))
        if m:
            citas.append(m.group(1))

    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="comparativa_archivo",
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
        dur_audio=max(float(dur_audio or 0.0), 12.0),
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        citas_resaltar=citas,
    )


construir_comparativa_legajos = construir