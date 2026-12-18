import re
from PIL import Image
import herramientas_lab as hl

MODO_ID = "HEMEROTECA_VOX_3D"
MODO_META = {
    "nombre": "🗞️ Vox 3D (Lab)",
    "descripcion": "Animación 3D estilo Vox/Johnny Harris con FFT y OCR para titulares de cofradías murcianas."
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
    titulares = []
    for lt in (laminas_texto or []):
        cuerpo = str((lt or {}).get("cuerpo") or "")
        m = re.search(r"«([^»]{12,120})»", cuerpo)
        if m:
            titulares.append(m.group(1))
        else:
            m2 = re.search(r"([A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ\s]{10,})", cuerpo)
            if m2:
                titulares.append(m2.group(1).strip())
    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="prensa_vox_3d",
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
        citas_resaltar=titulares,
    )

construir_hemeroteca_vox_3d = construir
