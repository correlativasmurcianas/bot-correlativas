import re
from PIL import Image
import herramientas_lab as hl

MODO_ID = "EL_PROFETA_2_5D"
MODO_META = {
    "nombre": "🎬 El Profeta 2.5D (Lab)",
    "descripcion": "Pop‑out 2.5D del recorte del periódico histórico con Real‑ESRGAN, sombra y animación suave."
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
    # Mejorar calidad de la imagen original con Real‑ESRGAN (super‑res)
    img_mejorada = hl.mejorar_calidad_foto_superres(orig_img) if orig_img else None

    # Generar clip 2.5D: translateZ 0→30px en 2 s, fade‑in 0.5 s, sombra paralela
    clip_2_5d_path = f"{tmp_dir}/clip_2_5d.mp4"
    hl.renderizar_clip_foto_25d(
        tmp_dir=tmp_dir,
        img=img_mejorada,
        depth_px=30,
        dur=2.0,
        fade_in=0.5,
        sombra=True,
        out_path=clip_2_5d_path,
    )

    # Construir filtro audio sidechain con ganancia -10 dB
    filtro_audio = hl.construir_filtro_audio_sidechain_broadcast(
        path_mp3=path_mp3,
        target_gain_db=-10.0,
    )

    # Render final con Remotion Lab, pasando el clip 2.5D y el filtro de audio
    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="prensa_2_5d",
        orig_img=img_mejorada,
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
        extra_clip_path=clip_2_5d_path,
        audio_filter=filtro_audio,
        **kwargs,
    )

construir_el_profeta_2_5d = construir