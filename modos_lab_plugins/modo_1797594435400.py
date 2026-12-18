import re

from PIL import Image

import herramientas_lab as hl

MODO_ID = "PRENSA_BN_RESALTADO_ORGANICO"
MODO_META = {
    "nombre": "📰 Prensa B/N Resaltado Orgánico (Lab)",
    "descripcion": "Modo documental de archivo: detecta fechas y cofradías en prensa antigua, las resalta con trazo Rough.js y separa el sujeto fotográfico en primer plano.",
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
    # 1. Extracción de términos clave para resaltado (Fechas y Cofradías)
    terminos_resaltar = []
    
    # Añadir cofradía si está disponible
    if cofradia:
        terminos_resaltar.append(cofradia)
    
    # Añadir fecha si está disponible
    if fecha_doc:
        terminos_resaltar.append(fecha_doc)

    # Buscar fechas adicionales en el texto de las láminas (formato dd/mm/aaaa o dd-mm-aaaa)
    fechas_detectadas = set()
    for lt in (laminas_texto or []):
        cuerpo = str((lt or {}).get("cuerpo") or "")
        # Regex para fechas comunes en prensa antigua
        matches_fecha = re.findall(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", cuerpo)
        for f in matches_fecha:
            fechas_detectadas.add(f)
            if len(terminos_resaltar) < 5: # Limitar cantidad de resaltados para legibilidad
                terminos_resaltar.append(f)

    # 2. Localización de cajas OCR para los términos detectados
    cajas_ocr = []
    if orig_img and terminos_resaltar:
        try:
            # Usar la herramienta de localización de palabras OCR
            cajas_ocr = hl.localizar_cajas_palabras_ocr(
                img=orig_img,
                terminos=terminos_resaltar,
                tmp_dir=tmp_dir
            )
        except Exception:
            cajas_ocr = []

    # 3. Procesamiento de la imagen: Separación de sujeto y mejora
    img_procesada = orig_img
    if orig_img:
        # Intentar extraer/separar el sujeto fotográfico principal
        try:
            img_sujeto = hl.localizar_y_extraer_fotos_periodico(
                img=orig_img,
                tmp_dir=tmp_dir
            )
            if img_sujeto:
                # Mejorar calidad de la foto extraída
                img_sujeto = hl.mejorar_calidad_foto_superres(
                    img=img_sujeto,
                    tmp_dir=tmp_dir
                )
                # Guardar la imagen procesada para uso en Remotion
                img_sujeto.save(f"{tmp_dir}/sujeto_prensa_bn.png")
                img_procesada = img_sujeto
        except Exception:
            # Si falla la extracción, usar la original
            pass

    # 4. Renderizado con Remotion Lab
    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="prensa_bn_organico",
        orig_img=img_procesada,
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
        cajas_resaltar=cajas_ocr,
        terminos_resaltar=terminos_resaltar,
        separar_sujeto=True,
    )


construir_prensa_bn_resaltado_organico = construir