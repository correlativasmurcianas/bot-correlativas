from __future__ import annotations

import re

from PIL import Image

import herramientas_lab as hl

MODO_ID = "CRONOLOGIA_ACELERADA"
MODO_META = {
    "nombre": "⏱️ Cronología Acelerada",
    "descripcion": "Odómetro mecánico del año histórico acelerado hasta la fecha del documento + carrusel dinámico con cortes rápidos en cada bloque.",
    "estilo": "cronologia_acelerada",
    "prioridad": 60,
}


def _detectar_anio_origen(fecha_doc: str, texto_locucion: str, laminas_texto: list) -> int | None:
    m_fin = re.search(r"\b(1[789]\d{2}|20[0-2]\d)\b", str(fecha_doc or ""))
    if not m_fin:
        return None
    anio_fin = int(m_fin.group(1))
    pool = str(texto_locucion or "") + " " + " ".join(str((x or {}).get("cuerpo") or "") for x in (laminas_texto or []))
    anios = [int(y) for y in re.findall(r"\b(1[6789]\d{2}|20[0-2]\d)\b", pool) if 1650 <= int(y) < anio_fin - 3]
    return min(anios) if anios else max(1800, anio_fin - 28)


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
        m = re.search(r"[«\"]([^»\"]{12,120})[»\"]", str((lt or {}).get("cuerpo") or ""))
        if m:
            citas.append(m.group(1))
    anio_ini = _detectar_anio_origen(fecha_doc, texto_locucion, laminas_texto)

    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="cronologia_acelerada",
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
        dur_audio=max(float(dur_audio or 0.0), 12.0),
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        citas_resaltar=citas,
        anio_inicio=anio_ini,
    )


construir_cronologia_acelerada = construir