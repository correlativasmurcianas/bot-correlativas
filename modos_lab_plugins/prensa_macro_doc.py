from __future__ import annotations

import re

from PIL import Image

import herramientas_lab as hl

MODO_ID = "PRENSA_MACRO_DOC"
MODO_META = {
    "nombre": "📰 Mesa Forense Documental",
    "descripcion": "Apertura nítida en frame 0, cortes multi-beat entre plana, pop-out 3D OCR con subrayado Rough.js, foto 2.5D restaurada y SFX EBU R128.",
    "estilo": "prensa_macro",
    "prioridad": 10,
}


def _extraer_citas_limpias(laminas_texto: list, limite: int = 4) -> list[str]:
    citas: list[str] = []
    for lt in (laminas_texto or []):
        cuerpo = str((lt or {}).get("cuerpo") or "").strip()
        if not cuerpo:
            continue
        encontradas = re.findall(r"[«\"]([^»\"]{12,125})[»\"]", cuerpo)
        if encontradas:
            citas.extend(c.strip() for c in encontradas)
        else:
            frases = [f.strip() for f in re.split(r"[.!?\n]+", cuerpo) if len(f.strip()) >= 18]
            if frases:
                citas.append(frases[0][:115])
        if len(citas) >= limite:
            break
    return citas[:limite]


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
    citas = _extraer_citas_limpias(laminas_texto)
    dur_efectiva = max(float(dur_audio or 0.0), 12.0)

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
        dur_audio=dur_efectiva,
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        citas_resaltar=citas,
    )


construir_prensa_macro_doc = construir