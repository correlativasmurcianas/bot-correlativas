import re

from PIL import Image

import herramientas_lab as hl

MODO_ID = "CRONICA_3DLAYER"
MODO_META = {
    "nombre": "🎬 Crónica 3D-Layer (Lab)",
    "descripcion": "Separación de capas 3D, fondo inpainted con Real-ESRGAN, texto OCR subrayado en dorado y sincronización con narración limpia y ducking.",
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
    # Extraer citas o textos clave para el subrayado dorado
    textos_resaltar = []
    for lt in (laminas_texto or []):
        cuerpo = str((lt or {}).get("cuerpo") or "")
        # Buscar frases entre comillas o párrafos destacados
        m = re.search(r"«([^»]{10,100})»", cuerpo)
        if m:
            textos_resaltar.append(m.group(1))
        else:
            # Si no hay comillas, tomar la primera frase significativa
            frases = re.split(r"[.!?]", cuerpo)
            for f in frases:
                f_clean = f.strip()
                if len(f_clean) > 15 and len(f_clean) < 80:
                    textos_resaltar.append(f_clean)
                    break

    # Delegar la construcción al motor de Remotion Lab
    # El estilo 'cronica_3dlayer' debe estar soportado en el frontend Remotion
    # o mapeado a un estilo existente con parámetros específicos de profundidad
    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="cronica_3dlayer",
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
        # Parámetros específicos del modo Crónica 3D
        profundidad_25d=True,
        aplicar_inpainting_fondo=True,
        superresolucion_fondo="realesrgan_x2",
        texto_ocr_subrayado=textos_resaltar,
        color_subrayado="#FFD700",  # Dorado
        sincronizar_ducking_audio=True,
    )


construir_cronica_3dlayer = construir