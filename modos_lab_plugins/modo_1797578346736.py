import herramientas_lab as hl
from PIL import Image

MODO_ID = "CRONICA_IMPRENTA_3D"
MODO_META = {
    "nombre": "📜 Cronica Imprenta 3D (Lab)",
    "descripcion": "Pop-out multicapa de recortes periodísticos con cámara cinemática a 24fps."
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
    for lt in laminas_texto or []:
        cuerpo = lt.get("cuerpo") if lt else ""
        if cuerpo:
            citas.append(cuerpo.strip())
    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="cronica_imprenta_3d",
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