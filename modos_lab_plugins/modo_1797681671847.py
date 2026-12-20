import re
from PIL import Image
import herramientas_lab as hl

MODO_ID = "VOX_NEWSPAPER_POP_OUT"
MODO_META = {
    "nombre": "📰 Vox Newspaper Pop-Out",
    "descripcion": "Animación estilo documental Vox con rack-focus sobre el documento de prensa, efecto pop-out 3D y subrayado dinámico Rough.js adaptado a la locución.",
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
        m = re.search(r"«([^»]{8,120})»", cuerpo)
        if m:
            citas.append(m.group(1))
        elif cuerpo:
            frases = [f.strip() for f in cuerpo.split(".") if len(f.strip()) >= 15]
            if frases:
                citas.append(frases[0][:100])

    duracion_real = float(dur_audio) if dur_audio and dur_audio > 0 else 6.0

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
        dur_audio=duracion_real,
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        citas_resaltar=citas,
    )
