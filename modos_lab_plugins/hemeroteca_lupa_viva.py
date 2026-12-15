import re

from PIL import Image

import herramientas_lab as hl

MODO_ID = "HEMEROTECA_LUPA_VIVA"
MODO_META = {
    "nombre": "🔍 Hemeroteca Lupa Viva (Lab)",
    "descripcion": "Cámara 3D sobre el periódico real con rack-focus inicial, subrayado orgánico Rough.js sobre coordenadas OCR reales de la cita y audio sidechain -14 LUFS.",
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
        m = re.search(r"«([^»]{12,110})»", str((lt or {}).get("cuerpo") or ""))
        if m:
            citas.append(m.group(1))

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
        citas_resaltar=citas,
    )


construir_hemeroteca_lupa_viva = construir