import re
from PIL import Image
import herramientas_lab as hl

MODO_ID = "ARCHIVO_NARRADO_CON_VOZ_Y_KINETIC_TY"
MODO_META = {
    "nombre": "🎬 Archivo Narrado con Voz y Kinetic Typography (Lab)",
    "descripcion": "Reel de 15 s que combina fotos de archivo con zoom progresivo, tipografía cinética y narración en off."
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
    """Construye el reel narrado con tipografía cinética.

    Selecciona hasta tres imágenes de alta resolución, aplica zoom‑pan, superpone
    texto animado carácter a carácter, sincroniza la locución y los efectos de
    sonido, y exporta el video final en 1080x1920 a 30 fps.
    """
    fotos = (lamina_imgs or [])[:3]
    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="narrado_kinetic",
        orig_img=orig_img,
        lamina_imgs=fotos,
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
        texto_locucion=texto_locucion,
        **kwargs,
    )

construir_archivo_narrado_con_voz_y_kinetic_ty = construir