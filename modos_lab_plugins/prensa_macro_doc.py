import re

from PIL import Image

import herramientas_lab as hl

MODO_ID = "PRENSA_MACRO_DOC"
MODO_META = {
    "nombre": "📰 Prensa Macro Documental (Lab)",
    "descripcion": "Destramado FFT 2D, Real-ESRGAN x2, rack-focus 0.4s al titular, párrafo 3D pop-out con subrayado Rough.js en tinta oscura y audio -14 LUFS.",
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
        cuerpo = str((lt or {}).get("cuerpo") or "")
        m = re.search(r"[«\"]([^»\"]{12,110})[»\"]", cuerpo)
        if m:
            citas.append(m.group(1))

    dur_efectiva = min(float(dur_audio or 18.0), 18.0)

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
        dur_audio=dur_efectiva,
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        citas_resaltar=citas,
    )


construir_prensa_macro_doc = construir
