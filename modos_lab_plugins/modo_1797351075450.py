import re

from PIL import Image

import herramientas_lab as hl

MODO_ID = "RETRATO_PRENSA_25D"
MODO_META = {
    "nombre": "📰 Retrato Prensa 2.5D (Lab)",
    "descripcion": "Efecto Newspaper Photo Pop-Out: la foto de archivo destramada sale del papel en 2.5D con profundidad y audio sidechain -14 LUFS."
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
    # Extraer citas para posible resaltado en el video
    citas = []
    for lt in (laminas_texto or []):
        m = re.search(r"«([^»]{12,110})»", str((lt or {}).get("cuerpo") or ""))
        if m:
            citas.append(m.group(1))

    # Construir filtro de audio sidechain broadcast
    audio_filter = hl.construir_filtro_audio_sidechain_broadcast(
        path_mp3=path_mp3,
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        dur_audio=dur_audio,
    )

    # Renderizar el clip con efecto 2.5D
    return hl.renderizar_clip_foto_25d(
        tmp_dir=tmp_dir,
        orig_img=orig_img,
        lamina_imgs=lamina_imgs,
        logo_img=logo_img,
        escudo_img=escudo_img,
        cofradia=cofradia,
        periodico=periodico,
        fecha_doc=fecha_doc,
        texto_locucion=texto_locucion,
        path_mp3=path_mp3,
        path_srt=path_srt,
        path_ass=path_ass,
        dur_audio=dur_audio,
        audio_filter=audio_filter,
        citas_resaltar=citas,
        out_mp4=out_mp4,
    )


construir_retrato_prensa_25d = construir