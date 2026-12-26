from __future__ import annotations

import re

from PIL import Image

import herramientas_lab as hl

MODO_ID = "VOX_NEWSPAPER_POP_OUT"
MODO_META = {
    "nombre": "📜 Dossier Citas Claro (NYT/Vox)",
    "descripcion": "Fondo pergamino editorial luminoso con plana alineada al píxel, subrayado Rough.js exacto y tarjetas de cita tipográfica gigante.",
    "estilo": "dossier_citas",
    "prioridad": 30,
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
    citas: list[str] = []
    for lt in (laminas_texto or []):
        cuerpo = str((lt or {}).get("cuerpo") or "").strip()
        m = re.search(r"[«\"]([^»\"]{10,130})[»\"]", cuerpo)
        if m:
            citas.append(m.group(1).strip())
        elif cuerpo:
            frases = [f.strip() for f in re.split(r"[.!?\n]+", cuerpo) if len(f.strip()) >= 16]
            if frases:
                citas.append(frases[0][:120])

    duracion_real = max(float(dur_audio or 0.0), 12.0)

    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="dossier_citas",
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
        dur_audio=duracion_real,
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        citas_resaltar=citas,
    )


construir_vox_newspaper_pop_out = construir