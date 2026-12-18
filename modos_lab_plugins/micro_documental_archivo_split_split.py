import re
from PIL import Image
import herramientas_lab as hl

MODO_ID = "MICRO_DOCUMENTAL_ARCHIVO_SPLIT_SPLIT"
MODO_META = {
    "nombre": "📽️ Micro‑Documental Split‑Screen 9:16",
    "descripcion": "Split‑screen 9:16 con parallax Ken‑Burns arriba y escaneo hemerográfico tipográfico abajo."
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
    """Construye el video split‑screen 9:16.

    - Parte superior (60 %): capas de `orig_img` y `lamina_imgs` con fondo removido
      y efecto Ken‑Burns rápido (parallax).
    - Parte inferior (40 %): texto de `texto_locucion` renderizado con tipografía
      manuscrita sobre textura de papel envejecido y animación de tipeo a 30 fps.

    Todo el proceso delega a ``hl.renderizar_con_remotion_lab`` que ya contiene
    los componentes de Remotion necesarios; sólo se indica el estilo
    ``split_kinetic`` y se pasan los recursos.
    """
    # Preparar lista de capas para la zona superior (remoción de fondo se hace dentro de la librería)
    capas_superior = []
    if orig_img:
        capas_superior.append(orig_img)
    if lamina_imgs:
        capas_superior.extend(lamina_imgs)

    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="split_kinetic",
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
        texto_locucion=texto_locucion,
        split_config={"top_ratio": 0.6, "bottom_ratio": 0.4},
        **kwargs,
    )
